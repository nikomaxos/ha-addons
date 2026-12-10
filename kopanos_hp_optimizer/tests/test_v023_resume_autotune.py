from datetime import date, datetime, timedelta

import pytest

from conftest import FakeSession
from optimizer.config import Options
from optimizer.const import (AB_TODAY, AUTOTUNE_ENABLED, E, HEARTBEAT, MAX_HZ, PUMP_DUTY, QUIET3, RAMP_MULT,
                            SAFE_DEFAULTS, STEP_INTERVAL, TUNED_INCUMBENT_DEFAULTS, TZ, ULH_ENABLED, ULH_PHASE)
from optimizer.ha_client import HAClient
from optimizer.mqtt_entities import COMMANDS, ENTITIES, discovery_payloads
from optimizer.notifier import Notifier
from optimizer.reporter import Reporter
from optimizer.scheduler import Optimizer, last_cycle_end
from optimizer.storage import Store
from optimizer import tuner as T

HELPER_STATES = {
    ULH_ENABLED: "on",
    ULH_PHASE: "tuned",
    MAX_HZ: "22.0",
    RAMP_MULT: "2.0",
    STEP_INTERVAL: "30.0",
    QUIET3: "-2.0",
    PUMP_DUTY: "112.0",
    AUTOTUNE_ENABLED: "on",
    HEARTBEAT: "2026-11-15 10:00:00",
    AB_TODAY: "ON",
    E["freq"]: "20",
    E["heat_power"]: "800",
    E["t_out"]: "10",
}


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make_opt(tmp_path, mode="autotune", history=None, now=datetime(2026, 11, 15, 11, 0, tzinfo=TZ)):
    sess = FakeSession(states=dict(HELPER_STATES), history=history or {})
    ha = HAClient("http://supervisor/core/api", "tok", session=sess)
    store = Store(str(tmp_path / "opt_test.db"))
    opts = Options(mode=mode, notify_targets=["notify.mobile_app_phone"], llm_provider="none")
    notifier = Notifier(ha, opts.notify_targets, None, event_cb=store.event)
    clock = Clock(now)
    opt = Optimizer(opts, ha, store, notifier, Reporter(), now_fn=clock)
    return opt, sess, clock


def test_tuned_incumbent_defaults_vs_safe_defaults():
    assert TUNED_INCUMBENT_DEFAULTS[PUMP_DUTY] == 112.0
    assert SAFE_DEFAULTS[PUMP_DUTY] == 150.0

    st = T.new_state()
    for z, zs in st["zones"].items():
        assert zs["incumbent"][PUMP_DUTY] == 112.0
        assert zs["incumbent"][MAX_HZ] == 22.0
        assert zs["incumbent"][RAMP_MULT] == 2.0
        assert zs["incumbent"][STEP_INTERVAL] == 30.0
        assert zs["incumbent"][QUIET3] == -2.0

    # Seed ladder value
    st_seeded = T.new_state(seed={RAMP_MULT: 2.5, PUMP_DUTY: 105.0})
    for z, zs in st_seeded["zones"].items():
        assert zs["incumbent"][RAMP_MULT] == 2.5
        assert zs["incumbent"][PUMP_DUTY] == 105.0


def test_rollback_restores_safe_defaults_150(tmp_path):
    opt, sess, clock = make_opt(tmp_path, mode="autotune")
    # Apply some edits
    assert opt.apply(RAMP_MULT, 2.5, "test")
    assert opt.apply(PUMP_DUTY, 112.0, "test")
    # Rollback must restore factory-safe defaults (150.0 for pump duty)
    res = opt.rollback()
    assert float(sess.states[PUMP_DUTY]) == 150.0
    assert opt.paused is True
    assert res["restored"][PUMP_DUTY] == 150.0


def test_resume_clears_pause_replans_active_cycle_and_is_idempotent(tmp_path, real_history):
    opt, sess, clock = make_opt(tmp_path, mode="autotune", history=real_history, now=datetime(2026, 11, 15, 11, 0, tzinfo=TZ))
    # Close cycle 2026-11-15
    res = opt.close_cycle()
    assert res["cycle_date"] == "2026-11-15"
    initial_cycles = opt.store.cycles(5)
    assert len(initial_cycles) == 1
    c9 = initial_cycles[0]
    assert c9["cycle_date"] == "2026-11-15"

    # Now pause
    opt.pause("test pause")
    assert opt.paused is True
    opt.store.save_plan("2026-11-16", "PAUSED", None, None, None, None)
    paused_plan = opt.store.plan("2026-11-16")
    assert paused_plan["assignment"] == "PAUSED"

    # Resume
    opt.command("resume")
    assert opt.paused is False
    assert opt.store.get("pause_reason") == ""

    # Check plan for 2026-11-16 was replanned
    active_plan = opt.store.plan("2026-11-16")
    assert active_plan is not None
    assert active_plan["assignment"] in ("ON", "OFF")
    if active_plan["assignment"] == "ON":
        assert active_plan["arm"] in ("trial", "control")
        assert active_plan["applied"][PUMP_DUTY] == 112.0

    # Check cycle 2026-11-15 was NOT altered
    cycles_after = opt.store.cycles(5)
    assert len(cycles_after) == 1
    assert cycles_after[0]["cycle_date"] == "2026-11-15"
    assert cycles_after[0]["kpi"] == c9["kpi"]
    assert cycles_after[0]["valid"] == c9["valid"]

    # Idempotency: second resume call
    st_before = opt.tuner_state()
    plan_before = dict(opt.store.plan("2026-11-16"))
    events_count_before = len(opt.store.events(50))

    opt.command("resume")

    st_after = opt.tuner_state()
    plan_after = dict(opt.store.plan("2026-11-16"))
    events_count_after = len(opt.store.events(50))

    assert st_before == st_after
    assert plan_before == plan_after
    assert events_count_after == events_count_before


def test_resume_during_phase1_when_last_cycle_paused(tmp_path, real_history):
    opt, sess, clock = make_opt(tmp_path, mode="campaign", history=real_history, now=datetime(2026, 11, 12, 11, 0, tzinfo=TZ))
    opt.store.put("campaign_phase", "quiet")
    # Simulate last cycle 2026-11-12 was PAUSED
    opt.store.save_cycle("2026-11-12", "2026-11-11T10:30:00", "2026-11-12T10:30:00",
                         {"kwh": 0.0, "hdd": 5.0}, mode="campaign", assignment="PAUSED",
                         pair_id=None, arm=None, zone="7–12", applied=None, valid=False, exclusions=["paused"])
    opt.store.save_plan("2026-11-13", "PAUSED", None, None, None, None)
    opt.store.put("paused", True)

    opt.resume()
    assert opt.paused is False
    plan = opt.store.plan("2026-11-13")
    # Must NOT skip to ramp; must stay/reapply quiet
    assert plan["applied"][ULH_PHASE] == "quiet"
    assert opt.store.get("campaign_phase") == "quiet"


def test_mqtt_resume_button_discovery_and_command(tmp_path):
    assert "resume" in COMMANDS
    assert "resume" in ENTITIES
    assert ENTITIES["resume"] == ("button", "HP Opt Resume", {"icon": "mdi:play"})

    payloads = discovery_payloads()
    disc_key = "homeassistant/button/kopanos_hp_optimizer/hp_opt_resume/config"
    assert disc_key in payloads
    p = payloads[disc_key]
    assert p["name"] == "HP Opt Resume"
    assert p["command_topic"] == "kopanos_hp_optimizer/cmd/resume"
    assert p["payload_press"] == "PRESS"
    assert p["availability_topic"] == "kopanos_hp_optimizer/availability"


def test_autotune_cycle_preserves_quiet3_minus2_and_migrates_v031_plan(tmp_path, real_history):
    for legacy_val in (6.0, 6.4):
        sub_dir = tmp_path / f"v_{legacy_val}"
        sub_dir.mkdir(parents=True, exist_ok=True)
        opt, sess, clock = make_opt(sub_dir, mode="autotune", history=real_history, now=datetime(2026, 12, 10, 10, 31, tzinfo=TZ))
        # Simulate legacy v0.3.1 DB state where incumbent and today's active plan recorded a legacy QUIET3 ladder value, while HA live helper is -2.0
        st = T.new_state()
        for zs in st["zones"].values():
            zs["incumbent"][QUIET3] = legacy_val
        opt.store.put("tuner_state", st)
        opt.store.save_plan("2026-12-10", "ON", None, "incumbent", "7–12", {ULH_ENABLED: True, AB_TODAY: "ON", QUIET3: legacy_val})

        res = opt.close_cycle()
        assert res["cycle_date"] == "2026-12-10"
        assert opt.paused is False
        assert float(sess.states[QUIET3]) == -2.0
        next_plan = opt.store.plan("2026-12-11")
        assert next_plan is not None
        if next_plan.get("applied") and QUIET3 in next_plan["applied"]:
            assert float(next_plan["applied"][QUIET3]) in T.LADDERS[QUIET3]
            assert float(next_plan["applied"][QUIET3]) == float(sess.states[QUIET3])
