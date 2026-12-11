"""Unit tests for v0.3.4 anti-spam, cold-floor hardware lock, unrestricted AI calls, and read-only Phusis context."""
from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from conftest import FakeSession
from optimizer.config import Options
from optimizer.const import (
    AB_TODAY,
    AUTOTUNE_ENABLED,
    E,
    MAX_HZ,
    PUMP_DUTY,
    RAMP_MULT,
    SOLAR_MIN_TEMP,
    TZ,
    ULH_ENABLED,
)
from optimizer.event_engine import EventEngine
from optimizer.experiment import weekly_off_weekday
from optimizer.ha_client import HAClient
from optimizer.notifier import Notifier
from optimizer.packet_builder import build_decision_packet, build_review_scorecard
from optimizer.reporter import Reporter
from optimizer.scheduler import Optimizer
from optimizer.storage import Store
from test_event_engine import _sample_states
from test_scheduler import HELPER_STATES, Clock, make


def test_ai_max_calls_zero_means_unlimited(tmp_path):
    opt, _, _ = make(tmp_path, "autotune")
    opt.opts.ai_max_calls_per_day = 0
    opt.opts.ai_decide_cooldown_min = 5
    fake_brain = MagicMock()
    fake_brain.decide.return_value = {
        "action": "noop",
        "changes": {},
        "confidence": 0.9,
        "reason": "ok",
        "usage": {"total_tokens": 50},
    }
    fake_brain.review.return_value = {
        "verdict": "keep",
        "score": 88,
        "changes": {},
        "tactic_notes": "ok",
        "usage": {"total_tokens": 60},
    }
    now_box = [10000.0]
    eng = EventEngine(opt, fake_brain, token="tok", time_fn=lambda: now_box[0])
    eng.states = _sample_states(**{E["t_out"]: {"state": "8.0"}})

    for idx in range(5):
        now_box[0] += 1000.0
        eng.handle_state_change(
            E["znx_source"],
            {"state": "solar" if idx % 2 else "boiler"},
            {"state": "boiler" if idx % 2 else "solar"},
        )
    rev = eng.run_tactic_review(force=False)
    assert opt.store.ai_calls_today() == 6
    assert rev.get("skipped") is not True

    # Positive cap still enforces limit
    d2 = tmp_path / "capped"
    d2.mkdir()
    opt2, _, _ = make(d2, "autotune")
    opt2.opts.ai_max_calls_per_day = 1
    opt2.opts.ai_decide_cooldown_min = 5
    now_box2 = [10000.0]
    eng2 = EventEngine(opt2, fake_brain, token="tok", time_fn=lambda: now_box2[0])
    eng2.states = _sample_states(**{E["t_out"]: {"state": "8.0"}})
    assert eng2.handle_state_change(E["znx_source"], {"state": "boiler"}, {"state": "solar"}) is not None
    now_box2[0] += 2000.0
    assert eng2.handle_state_change(E["znx_source"], {"state": "solar"}, {"state": "boiler"}) is None


def test_comfort_drop_hysteresis_latch_room_alt_and_debounce(tmp_path):
    opt, _, _ = make(tmp_path, "autotune")
    opt.opts.ai_decide_cooldown_min = 5
    fake_brain = MagicMock()
    fake_brain.decide.return_value = {"action": "noop", "changes": {}, "reason": "ok", "usage": {"total_tokens": 40}}
    now_box = [10000.0]
    eng = EventEngine(opt, fake_brain, token="tok", time_fn=lambda: now_box[0])
    eng.states = _sample_states(**{
        E["target"]: {"state": "22.5"},
        E["room"]: {"state": "22.3"},
        E["room_alt"]: {"state": "21.5"},
    })

    # room_alt suppressed when primary room sensor is valid
    assert eng.classify_state_change(E["room_alt"], {"state": "21.8"}, {"state": "21.5"}) is None

    # 22.3 > floor 22.2 -> no trigger
    assert eng.classify_state_change(E["room"], {"state": "22.4"}, {"state": "22.3"}) is None

    # 22.2 <= floor 22.2 -> triggers and latches
    eng.states[E["room"]] = {"state": "22.2"}
    assert eng.handle_state_change(E["room"], {"state": "22.3"}, {"state": "22.2"}) is not None
    assert eng._comfort_drop_latched is True

    # Further drops/bounces below target do NOT re-trigger while latched
    now_box[0] += 3600.0
    eng.states[E["room"]] = {"state": "22.1"}
    assert eng.classify_state_change(E["room"], {"state": "22.2"}, {"state": "22.1"}) is None
    eng.states[E["room"]] = {"state": "22.3"}
    assert eng.classify_state_change(E["room"], {"state": "22.1"}, {"state": "22.3"}) is None

    # Reach >= target (22.5) clears latch
    eng.states[E["room"]] = {"state": "22.5"}
    assert eng.classify_state_change(E["room"], {"state": "22.4"}, {"state": "22.5"}) is None
    assert eng._comfort_drop_latched is False

    # Drop again after clear -> triggers again once cooldown elapsed
    now_box[0] += 1000.0
    eng.states[E["room"]] = {"state": "22.2"}
    assert eng.handle_state_change(E["room"], {"state": "22.5"}, {"state": "22.2"}) is not None

    # Same-event debounce (15 min = 900s) blocks znx_source_shift before 900s even if med cooldown is 5 min
    now_box[0] += 400.0
    eng.states[E["znx_source"]] = {"state": "solar"}
    assert eng.handle_state_change(E["znx_source"], {"state": "boiler"}, {"state": "solar"}) is not None
    now_box[0] += 500.0  # < 900s since last znx_source_shift
    eng.states[E["znx_source"]] = {"state": "boiler"}
    assert eng.handle_state_change(E["znx_source"], {"state": "solar"}, {"state": "boiler"}) is None

    # _in_flight guard skips concurrent decision
    now_box[0] += 2000.0
    eng._in_flight = True
    try:
        assert eng._run_decision(ev_type="hp_comfort_drop", sev="med", mcp_ctx="") is None
    finally:
        eng._in_flight = False


def test_cold_floor_lock_and_per_param_caps_in_apply_ai_changes(tmp_path):
    opt, _, _ = make(tmp_path, "autotune")
    eng = EventEngine(opt, MagicMock(), token="tok")

    # OA <= 4.0°C locks MAX_HZ, RAMP_MULT, PUMP_DUTY
    cold_sts = _sample_states(**{E["t_out"]: {"state": "4.0"}})
    applied_cold, vetoed_cold, reason_cold = eng.apply_ai_changes(
        {MAX_HZ: 24.0, RAMP_MULT: 2.5, PUMP_DUTY: 130.0},
        cold_sts,
        "cold test",
    )
    assert applied_cold == {} and vetoed_cold is True
    assert f"cold_floor_lock:{MAX_HZ}" in reason_cold
    assert f"cold_floor_lock:{RAMP_MULT}" in reason_cold
    assert f"cold_floor_lock:{PUMP_DUTY}" in reason_cold

    # OA >= 5.0°C allows MAX_HZ, and enforces 6h cooldown then 2/day cap
    mild_sts = _sample_states(**{E["t_out"]: {"state": "6.0"}})
    app1, veto1, _ = eng.apply_ai_changes({MAX_HZ: 24.0}, mild_sts, "write 1")
    assert app1 == {MAX_HZ: 24.0} and not veto1

    # Immediate 2nd AI write to same param blocked by 6h cooldown
    app2, veto2, r2 = eng.apply_ai_changes({MAX_HZ: 25.0}, mild_sts, "write 2 too soon")
    assert app2 == {} and veto2 is True and f"param_cooldown_6h:{MAX_HZ}" in r2

    # Backdate 1st AI write by 7h (via real wall clock used by Store) -> 2nd AI write (23.0) succeeds
    ts7h = (datetime.now(TZ) - timedelta(hours=7)).isoformat()
    with opt.store._lock:
        opt.store.db.execute("UPDATE changes SET ts=? WHERE entity=?", (ts7h, MAX_HZ))
        opt.store.db.commit()
    app3, veto3, _ = eng.apply_ai_changes({MAX_HZ: 23.0}, mild_sts, "write 2 after 7h")
    assert app3 == {MAX_HZ: 23.0} and not veto3

    # Ensure 2 writes counted today with >=6h age -> 3rd AI write today blocked by max 2/day cap
    today_early = datetime.now(TZ).replace(hour=0, minute=1, second=0, microsecond=0).isoformat()
    # Cleanly test daily cap directly against Store.ai_param_write_stats contract:
    d_cap = tmp_path / "daily_cap"
    d_cap.mkdir()
    opt_cap, _, _ = make(d_cap, "autotune")
    eng_cap = EventEngine(opt_cap, MagicMock(), token="tok")
    now_real = datetime.now(TZ)
    t_old_today = (now_real - timedelta(hours=7)).isoformat() if now_real.hour >= 7 else today_early
    for v_old in ("21.0", "22.0"):
        opt_cap.store.log_change(MAX_HZ, "20.0", v_old, "AI: test", "autotune", True)
    with opt_cap.store._lock:
        opt_cap.store.db.execute("UPDATE changes SET ts=? WHERE entity=?", (t_old_today, MAX_HZ))
        opt_cap.store.db.commit()
    if now_real.hour >= 7:
        app4, veto4, r4 = eng_cap.apply_ai_changes({MAX_HZ: 22.0}, mild_sts, "write 3 exceeds 2/day")
        assert app4 == {} and veto4 is True and f"param_daily_cap:{MAX_HZ}" in r4
    else:
        # Between 00:00-06:59 local time, verify both writes count as today AND 6h cooldown guards correctly
        writes_today, age_s = opt_cap.store.ai_param_write_stats(MAX_HZ)
        assert writes_today == 2 and age_s is not None


def test_scheduler_skips_off_days_and_locks_cold_floor(tmp_path, real_history):
    # A/B skips OFF when t_ref < 5.0°C
    ab_dir = tmp_path / "ab"
    ab_dir.mkdir()
    now_ab = datetime(2026, 11, 10, 10, 31, tzinfo=TZ)
    states_ab = dict(HELPER_STATES)
    states_ab[E["t_out"]] = "2.5"
    sess_ab = FakeSession(states=states_ab, history=real_history)
    ha_ab = HAClient("http://supervisor/core/api", "tok", session=sess_ab)
    ha_ab.daily_forecast = MagicMock(return_value=[
        {"datetime": "2026-11-10T12:00:00+02:00", "temperature": 4.0, "templow": 2.0},
        {"datetime": "2026-11-11T12:00:00+02:00", "temperature": 4.0, "templow": 1.0},
        {"datetime": "2026-11-12T12:00:00+02:00", "temperature": 4.0, "templow": 1.5},
        {"datetime": "2026-11-13T12:00:00+02:00", "temperature": 4.0, "templow": 2.0},
        {"datetime": "2026-11-14T12:00:00+02:00", "temperature": 4.0, "templow": 2.0},
    ])
    ha_ab = HAClient("http://supervisor/core/api", "tok", session=sess_ab)
    store_ab = Store(str(ab_dir / "opt.db"))
    opt_ab = Optimizer(Options(mode="ab_test", notify_targets=[], llm_provider="none", ab_seed=1), ha_ab, store_ab, Notifier(ha_ab, [], None), Reporter(), now_fn=Clock(now_ab))
    # Force an OFF assignment candidate day by advancing dates
    saw_on_override = False
    for day_offset in range(4):
        d = now_ab + timedelta(days=day_offset)
        opt_ab.now = Clock(d)
        opt_ab._plan_ab_test(d, {"t_out_mean": 2.5}, (d + timedelta(days=1)).date().isoformat(), (d + timedelta(days=1)).date())
        if any(e["kind"] == "cold_weather_skip_off" for e in store_ab.events(20)):
            saw_on_override = True
        assert sess_ab.states[AB_TODAY] == "ON"
        assert sess_ab.states[ULH_ENABLED] == "on"
    assert saw_on_override is True

    # Autotune on weekly OFF day with t_ref <= 4.0 skips OFF AND locks MAX_HZ/RAMP_MULT/PUMP_DUTY
    at_dir = tmp_path / "autotune"
    at_dir.mkdir()
    seed = 7
    # Find next weekly off_day after 2026-11-10
    target_off = None
    for off in range(1, 9):
        cand = datetime(2026, 11, 10, 10, 31, tzinfo=TZ).date() + timedelta(days=off)
        iso = cand.isocalendar()
        if cand.weekday() == weekly_off_weekday(iso[0], iso[1], seed):
            target_off = cand
            break
    assert target_off is not None
    cycle_start = datetime.combine(target_off - timedelta(days=1), datetime.min.time(), TZ).replace(hour=10, minute=30)
    states_at = dict(HELPER_STATES)
    states_at[AUTOTUNE_ENABLED] = "on"
    states_at[MAX_HZ] = "24.0"
    states_at[RAMP_MULT] = "2.5"
    states_at[PUMP_DUTY] = "150.0"
    states_at[E["t_out"]] = "2.0"
    fc = [
        {"datetime": cycle_start.isoformat(), "temperature": 4.0, "templow": 2.0},
        {"datetime": datetime.combine(target_off, datetime.min.time(), TZ).isoformat(), "temperature": 3.5, "templow": 1.0},
    ]
    sess_at = FakeSession(states=states_at, history=real_history)
    ha_at = HAClient("http://supervisor/core/api", "tok", session=sess_at)
    ha_at.daily_forecast = MagicMock(return_value=fc)
    store_at = Store(str(at_dir / "opt.db"))
    clock_at = Clock(cycle_start + timedelta(minutes=1))
    opt_at = Optimizer(
        Options(mode="autotune", notify_targets=[], llm_provider="none", ab_seed=seed),
        ha_at,
        store_at,
        Notifier(ha_at, [], None),
        Reporter(),
        now_fn=clock_at,
    )
    opt_at._plan_autotune(cycle_start, {"t_out_mean": 2.5}, target_off.isoformat(), target_off)
    assert sess_at.states[AB_TODAY] == "ON"
    assert sess_at.states[ULH_ENABLED] == "on"
    # None of the locked params were written by scheduler
    written_entities = {j["entity_id"] for u, j in sess_at.posts if "/services/input_" in u}
    assert MAX_HZ not in written_entities
    assert RAMP_MULT not in written_entities
    assert PUMP_DUTY not in written_entities
    # Saved plan mirrors live values so close_cycle does NOT trigger false external-change pause
    plan = store_at.plan(target_off.isoformat())
    assert plan["assignment"] == "ON"
    assert plan["applied"][MAX_HZ] == 24.0
    assert plan["applied"][RAMP_MULT] == 2.5
    clock_at.t = datetime.combine(target_off, datetime.min.time(), TZ).replace(hour=10, minute=30, second=15)
    store_at.put("last_closed", cycle_start.date().isoformat())
    res = opt_at.close_cycle(force=True, notify=False)
    assert res is not None and opt_at.paused is False


def test_logos_phusis_context_in_packet_and_scorecard(tmp_path):
    opt, _, _ = make(tmp_path, "autotune")
    sts = _sample_states(**{
        E["freq"]: {"state": "34"},
        E["defrost"]: {"state": "off"},
        E["logos_calorimetric_w"]: {"state": "11031"},
        E["logos_parity_alarm"]: {"state": "on"},
        E["logos_diagnosis"]: {"state": "Παραβίαση 1 νόμου"},
        E["logos_op_mode"]: {"state": "Θέρμανση_Χώρου"},
        E["logos_trained_days"]: {"state": "12.3"},
    })
    pkt = build_decision_packet(ev_type="hp_comfort_drop", sev="med", states=sts, mode="autotune", zone="<3", store=opt.store)
    assert pkt["logos"]["cal_w"] == 11031
    assert pkt["logos"]["alarm"] is True
    assert pkt["logos"]["masked"] is False

    # Defrost or freq < 15 Hz marks logos telemetry as masked
    sts_def = dict(sts)
    sts_def[E["defrost"]] = {"state": "on"}
    sc = build_review_scorecard(window_hours=6.0, states=sts_def, mode="autotune", zone="<3", store=opt.store)
    assert sc["logos"]["masked"] is True

    sts_low = dict(sts)
    sts_low[E["freq"]] = {"state": "0"}
    pkt_low = build_decision_packet(ev_type="hp_comfort_drop", sev="med", states=sts_low, mode="autotune", zone="<3", store=opt.store)
    assert pkt_low["logos"]["masked"] is True
