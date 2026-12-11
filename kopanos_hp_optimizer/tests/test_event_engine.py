"""Unit tests for v0.3.0 Event-Driven HP + ZNX Engine, Packet Builder, Brain Client & Safety Veto."""
from __future__ import annotations

from datetime import datetime
import json
from unittest.mock import MagicMock

import pytest

from optimizer.brain_client import BrainClient
from optimizer.const import AB_TODAY, BOILER_TARGET, E, MAX_HZ, RAMP_MULT, SOLAR_MIN_TEMP, TZ, ULH_ENABLED, WATCHDOG_REASON
from optimizer.event_engine import EventEngine
from optimizer.ha_client import HAClient, WriteRejected
from optimizer.packet_builder import build_decision_packet, build_review_scorecard
from test_scheduler import make


def _sample_states(**overrides):
    base = {
        E["freq"]: {"state": "21"},
        E["t_out"]: {"state": "2.5"},
        E["room"]: {"state": "20.8"},
        E["target"]: {"state": "21.0"},
        E["flow"]: {"state": "14.2"},
        E["heat_power"]: {"state": "850"},
        E["eeprom"]: {"state": "4"},
        E["error"]: {"state": "No error"},
        WATCHDOG_REASON: {"state": ""},
        E["solar_temp"]: {"state": "50.3"},
        E["boiler_temp"]: {"state": "44.0"},
        E["solar_gain"]: {"state": "1.8"},
        E["znx_source"]: {"state": "solar"},
        E["znx_threeway"]: {"state": "Solar"},
        E["znx_legionella_active"]: {"state": "off"},
        E["boiler_power"]: {"state": "0"},
        E["solar_power"]: {"state": "12"},
        E["znx_boiler_kwh"]: {"state": "0.5"},
        E["znx_solar_kwh"]: {"state": "3.2"},
        SOLAR_MIN_TEMP: {"state": "42.0"},
        BOILER_TARGET: {"state": "47.0"},
        MAX_HZ: {"state": "22.0"},
        RAMP_MULT: {"state": "2.0"},
    }
    base.update(overrides)
    return base


def test_packet_and_scorecard_compact_token_budget(tmp_path):
    opt, _, _ = make(tmp_path, "autotune")
    sts = _sample_states()
    pkt = build_decision_packet(
        ev_type="znx_source_shift",
        sev="med",
        states=sts,
        mode="autotune",
        zone="<3",
        store=opt.store,
        mcp_ctx="Recent trace ok; boiler idle 3h",
    )
    raw_pkt = json.dumps(pkt, ensure_ascii=False, separators=(",", ":"))
    assert len(raw_pkt) < 1600  # ~<400 tokens
    assert pkt["znx"]["solar_c"] == 50.3
    assert pkt["hp"]["ee"] == 4.0

    sc = build_review_scorecard(
        window_hours=6.0,
        states=sts,
        mode="autotune",
        zone="<3",
        store=opt.store,
        kwh_per_hdd_7d=2.68,
    )
    raw_sc = json.dumps(sc, ensure_ascii=False, separators=(",", ":"))
    assert len(raw_sc) < 2000


def test_brain_client_fail_fast_fallback():
    sess = MagicMock()
    sess.post.side_effect = RuntimeError("connection refused")
    bc = BrainClient("http://brain:8000", session=sess)
    d = bc.decide({"ev": {}})
    assert d["action"] == "noop" and d["fallback"] is True
    r = bc.review({"win_h": 6})
    assert r["verdict"] == "keep" and r["fallback"] is True


def test_fire_event_allowlist(tmp_path):
    opt, sess, _ = make(tmp_path, "autotune")
    ha = HAClient("http://x/api", "tok", session=sess)
    ha.fire_event("kopanos_hp_opt_decision", {"action": "noop"})
    assert sess.posts[-1][0].endswith("/events/kopanos_hp_opt_decision")
    with pytest.raises(WriteRejected):
        ha.fire_event("homeassistant_stop", {})


def test_event_engine_safety_vetos_and_legionella(tmp_path):
    opt, sess, _ = make(tmp_path, "observe")
    sts = _sample_states()
    fake_brain = MagicMock()
    eng = EventEngine(opt, fake_brain, token="tok")
    eng.states = sts

    # Observe mode -> veto writes
    applied, vetoed, reason = eng.apply_ai_changes({MAX_HZ: 23.0}, sts, "test")
    assert applied == {} and vetoed is True and "observe" in reason

    # Autotune mode -> legionella active blocks ZNX writes but allows HP tunable
    auto_dir = tmp_path / "auto"
    auto_dir.mkdir(parents=True, exist_ok=True)
    opt_auto, sess2, _ = make(auto_dir, "autotune")
    eng2 = EventEngine(opt_auto, fake_brain, token="tok")
    sts_leg = _sample_states(**{E["t_out"]: {"state": "8.0"}, E["znx_legionella_active"]: {"state": "on"}})
    applied2, _, veto2 = eng2.apply_ai_changes(
        {BOILER_TARGET: 50.0, MAX_HZ: 21.0, "switch.znx_boiler_heater": True},
        sts_leg,
        "test",
    )
    assert BOILER_TARGET not in applied2
    assert "legionella_lock" in veto2
    assert "non-tunable:switch.znx_boiler_heater" in veto2
    assert applied2.get(MAX_HZ) == 21.0

    # EEPROM >= 85% budget -> block all non-safety writes
    sts_ee = _sample_states(**{E["eeprom"]: {"state": "14.5"}})
    applied3, vetoed3, reason3 = eng2.apply_ai_changes({MAX_HZ: 21.0}, sts_ee, "test")
    assert applied3 == {} and vetoed3 is True and "eeprom" in reason3


def test_event_engine_decision_and_review_flow(tmp_path):
    opt, sess, _ = make(tmp_path, "autotune")
    fake_brain = MagicMock()
    fake_brain.decide.return_value = {
        "action": "adjust",
        "changes": {SOLAR_MIN_TEMP: 41.0},
        "znx_hint": "Μείωση ορίου ηλιακού για εξοικονόμηση",
        "confidence": 0.9,
        "reason": "Υψηλή ηλιακή απόδοση",
        "usage": {"total_tokens": 310},
    }
    fake_brain.review.return_value = {
        "verdict": "keep",
        "score": 91,
        "changes": {},
        "tactic_notes": "Ασφαλής & αποδοτική λειτουργία",
        "usage": {"total_tokens": 380},
    }

    now_box = [10000.0]
    eng = EventEngine(opt, fake_brain, token="tok", time_fn=lambda: now_box[0])
    eng.states = _sample_states()

    res = eng.handle_state_change(E["znx_source"], {"state": "boiler"}, {"state": "solar"})
    assert res["action"] == "adjust"
    assert len(opt.store.recent_ai_decisions(5)) == 1
    # Check HA event fired
    assert any(p[0].endswith("/events/kopanos_hp_opt_decision") for p in sess.posts)

    # Cooldown prevents duplicate immediate med decision
    res2 = eng.handle_state_change(E["znx_source"], {"state": "solar"}, {"state": "boiler"})
    assert res2 is None

    # Force tactic review
    rev = eng.run_tactic_review(force=True)
    assert rev["verdict"] == "keep" and rev["score"] == 91
    assert len(opt.store.recent_tactic_reviews(5)) == 1
    assert opt.store.ai_calls_today() == 2


def test_ai_helper_writes_sync_active_plan_and_avoid_false_pause(tmp_path, real_history):
    opt, sess, clock = make(
        tmp_path,
        "autotune",
        real_history,
        now=datetime(2026, 11, 10, 9, 34, tzinfo=TZ),
    )
    opt.store.put("last_closed", "2026-11-09")
    opt.store.save_plan(
        "2026-11-10",
        "ON",
        None,
        "trial",
        "7–12",
        {MAX_HZ: 22.0, RAMP_MULT: 2.5, ULH_ENABLED: True, AB_TODAY: "ON"},
    )
    sess.states[ULH_ENABLED] = "on"
    sess.states[AB_TODAY] = "ON"
    sess.states[MAX_HZ] = "22.0"
    sess.states[RAMP_MULT] = "2.5"

    eng = EventEngine(opt, MagicMock(), token="tok")
    sts = _sample_states(**{E["t_out"]: {"state": "8.0"}})
    applied, vetoed, reason = eng.apply_ai_changes(
        {MAX_HZ: 24.0, RAMP_MULT: 2.88},
        sts,
        "comfort recovery",
    )
    assert not vetoed and reason == ""
    assert applied == {MAX_HZ: 24.0, RAMP_MULT: 3.0}
    plan = opt.store.plan("2026-11-10")
    assert plan["applied"][MAX_HZ] == 24.0
    assert plan["applied"][RAMP_MULT] == 3.0

    # Sync mock HA states after apply() (FakeSession keeps mocked read state unless updated)
    sess.states[MAX_HZ] = "24.0"
    sess.states[RAMP_MULT] = "3.0"

    clock.t = datetime(2026, 11, 10, 10, 30, 11, tzinfo=TZ)
    res = opt.close_cycle(force=True, notify=False)
    assert res is not None
    assert opt.paused is False
    assert "external_change" not in res["exclusions"]


def test_ai_write_in_pre_close_race_window_syncs_unclosed_plan(tmp_path, real_history):
    opt, sess, _ = make(
        tmp_path,
        "autotune",
        real_history,
        now=datetime(2026, 11, 10, 10, 30, 5, tzinfo=TZ),
    )
    opt.store.put("last_closed", "2026-11-09")
    opt.store.save_plan(
        "2026-11-10",
        "ON",
        None,
        "trial",
        "7–12",
        {MAX_HZ: 22.0, ULH_ENABLED: True, AB_TODAY: "ON"},
    )
    eng = EventEngine(opt, MagicMock(), token="tok")
    applied, _, _ = eng.apply_ai_changes({MAX_HZ: 23.0}, _sample_states(**{E["t_out"]: {"state": "8.0"}}), "race window")
    assert applied == {MAX_HZ: 23.0}
    assert opt.store.plan("2026-11-10")["applied"][MAX_HZ] == 23.0


def test_pause_notification_includes_deeplink_and_is_idempotent(tmp_path):
    opt, sess, _ = make(tmp_path, "autotune")
    opt.pause("test reason", notify=True)
    opt.pause("test reason", notify=True)
    mobile_posts = [(u, j) for u, j in sess.posts if u.endswith("/notify/mobile_app_phone")]
    assert len(mobile_posts) == 1
    payload = mobile_posts[0][1]
    assert payload.get("data") == {
        "url": "/heat-pump/optimizer",
        "clickAction": "/heat-pump/optimizer",
    }
    assert "/heat-pump/optimizer" in payload.get("message", "")
