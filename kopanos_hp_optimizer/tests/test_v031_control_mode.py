"""Unit tests for kopanos_hp_optimizer v0.3.1: primary room sensor, control_mode guards & zone mismatch remapping."""
from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import MagicMock

from optimizer import tuner as T
from optimizer.const import (
    ALLOWLIST,
    CONTROL_MODE,
    E,
    HEARTBEAT,
    MANUAL_CONTROL_MODES,
    MAX_HZ,
    RAMP_MULT,
    TZ,
    VERSION,
)
from optimizer.event_engine import WATCHED_ENTITIES, EventEngine
from test_scheduler import HELPER_STATES, make


def test_const_v031_room_swap_and_control_mode_readonly():
    assert VERSION == "0.3.4"
    assert E["room"] == "sensor.hp_room_temp_average"
    assert E["room_alt"] == "sensor.hp_room_temp_precision"
    assert E["control_mode"] == CONTROL_MODE
    assert CONTROL_MODE in WATCHED_ENTITIES
    assert CONTROL_MODE not in ALLOWLIST
    assert len(ALLOWLIST) == 15


def test_is_manual_control_mode_and_plan_guard(tmp_path, real_history):
    opt, sess, _ = make(tmp_path, "autotune", real_history)
    assert opt.is_manual_control_mode() is False

    for m in MANUAL_CONTROL_MODES:
        sess.states[CONTROL_MODE] = m
        assert opt.is_manual_control_mode() is True

    act, _ = opt._plan_next(datetime(2026, 11, 10, 10, 30, tzinfo=TZ), {})
    assert "χειροκίνητος" in act
    plan = opt.store.plan("2026-11-11")
    assert plan is not None and plan["assignment"] == "MANUAL"
    helper_posts = [u for u, _ in sess.posts if "/services/input_" in u]
    assert helper_posts == []

    # close_cycle under manual mode adds exclusion and avoids external-change pause
    sess.states[CONTROL_MODE] = MANUAL_CONTROL_MODES[0]
    res = opt.close_cycle(force=True, notify=False)
    assert res is not None
    assert "manual_control_mode" in res["exclusions"]
    assert opt.paused is False


def test_event_engine_respects_manual_control_mode(tmp_path):
    opt, sess, _ = make(tmp_path, "autotune")
    fake_brain = MagicMock()
    eng = EventEngine(opt, fake_brain, token="tok")
    eng.states = {
        CONTROL_MODE: {"state": "Χειροκίνητη Δοκιμή (Manual)"},
        E["freq"]: {"state": "20"},
        E["t_out"]: {"state": "8.0"},
        E["room"]: {"state": "22.5"},
        E["target"]: {"state": "23.0"},
        E["eeprom"]: {"state": "2"},
    }
    applied, vetoed, reason = eng.apply_ai_changes({MAX_HZ: 21.0}, eng.states, "test")
    assert applied == {} and vetoed is True and reason == "manual_control_mode"
    assert eng._run_decision(ev_type="hp_comfort_drop", sev="med", mcp_ctx="") is None
    rev = eng.run_tactic_review(force=True)
    assert rev["skipped"] is True and rev["reason"] == "manual_control_mode"
    fake_brain.decide.assert_not_called()
    fake_brain.review.assert_not_called()


def test_zone_mismatch_remapping_in_close_cycle(tmp_path, real_history):
    opt, sess, clock = make(tmp_path, "autotune", real_history)
    sess.states[CONTROL_MODE] = "Αυτόματο (Οικονομία)"
    st = opt.tuner_state()
    actual_zone = "7–12"  # matches real_history ~10°C
    planned_zone = "3–7"
    trial_params, _ = T.plan_day(st, actual_zone)
    opt.store.put("tuner_state", st)
    opt.store.save_plan("2026-11-10", "ON", None, "trial", planned_zone, trial_params)
    for k, v in trial_params.items():
        sess.states[k] = str(v)

    res = opt.close_cycle(force=True, notify=False)
    assert res is not None and res["valid"] is True
    st_after = opt.store.get("tuner_state")
    assert len(st_after["zones"][actual_zone]["trial"]["trial_days"]) == 1
    assert any("zone mismatch remapped" in ev["message"] for ev in opt.store.events(20))

    # Also test incumbent/control remapping when actual zone runs incumbent params
    c2_dir = tmp_path / "c2"
    c2_dir.mkdir(parents=True, exist_ok=True)
    opt2, sess2, _ = make(c2_dir, "autotune", real_history)
    sess2.states[CONTROL_MODE] = "Αυτόματο (Οικονομία)"
    st2 = opt2.tuner_state()
    inc_params = dict(st2["zones"][actual_zone]["incumbent"])
    opt2.store.save_plan("2026-11-10", "ON", None, "control", planned_zone, inc_params)
    for k, v in inc_params.items():
        sess2.states[k] = str(v)

    res2 = opt2.close_cycle(force=True, notify=False)
    assert res2 is not None and res2["valid"] is True
    st2_after = opt2.store.get("tuner_state")
    assert len(st2_after["zones"][actual_zone]["baseline_days"]) == 1
