"""Ultra-compact JSON packet & scorecard builders for low-token Brain optimization calls."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from .const import (
    BOILER_HP_DUR,
    BOILER_HP_SHIFT,
    BOILER_TARGET,
    E,
    MAX_HZ,
    PUMP_DUTY,
    QUIET3,
    RAMP_MULT,
    SOLAR_HYST,
    SOLAR_MIN_TEMP,
    STEP_INTERVAL,
    WATCHDOG_REASON,
)


def _sf(states: Mapping[str, dict], entity_id: str, digits: int = 2) -> Optional[float]:
    st = states.get(entity_id)
    if not isinstance(st, dict):
        return None
    raw = st.get("state")
    if raw in (None, "unknown", "unavailable", ""):
        return None
    try:
        return round(float(raw), digits)
    except (TypeError, ValueError):
        return None


def _ss(states: Mapping[str, dict], entity_id: str, maxlen: int = 80) -> str:
    st = states.get(entity_id)
    if not isinstance(st, dict):
        return ""
    raw = str(st.get("state") or "").strip()
    if raw in ("unknown", "unavailable"):
        return ""
    return raw[:maxlen]


def _eeprom_budget(states: Mapping[str, dict]) -> float:
    override_dt = _ss(states, "input_datetime.hp_eeprom_override_until")
    if override_dt and override_dt > "2020-01-01":
        # Check budget override sensor/number if present, fallback 40 when override active
        return 40.0
    return 16.0


def _logos_context(states: Mapping[str, dict]) -> Optional[Dict[str, Any]]:
    """Build read-only ΛΟΓΟΣ Phusis context if any phusis telemetry entity is present."""
    cal_w = _sf(states, E["logos_calorimetric_w"], 0)
    alarm_raw = _ss(states, E["logos_parity_alarm"], 8)
    diag = _ss(states, E["logos_diagnosis"], 64)
    mode_s = _ss(states, E["logos_op_mode"], 32)
    days = _sf(states, E["logos_trained_days"], 1)
    if cal_w is None and not alarm_raw and not diag and not mode_s and days is None:
        return None
    freq = _sf(states, E["freq"], 1) or 0.0
    defrost_on = _ss(states, E["defrost"], 8) == "on"
    return {
        "cal_w": cal_w,
        "alarm": alarm_raw == "on",
        "diag": diag,
        "mode": mode_s,
        "days": days,
        "masked": defrost_on or freq < 15.0,
    }


def build_decision_packet(
    *,
    ev_type: str,
    sev: str,
    states: Mapping[str, dict],
    mode: str,
    zone: Optional[str],
    store: Any,
    mcp_ctx: str = "",
) -> Dict[str, Any]:
    """Build ~250-380 token compact JSON snapshot covering HP + ZNX + recent decisions."""
    room = _sf(states, E["room"])
    if room is None:
        room = _sf(states, E["room_alt"])
    ee_val = _sf(states, E["eeprom"], 1) or 0.0
    ee_cap = _eeprom_budget(states)
    ee_pct = round(min(999.0, (ee_val / max(1.0, ee_cap)) * 100.0), 1)

    recent_raw = store.recent_ai_decisions(limit=3) if store else []
    hist: List[Dict[str, Any]] = [
        {
            "ev": d.get("event_type"),
            "act": d.get("action"),
            "chg": d.get("changes"),
            "veto": bool(d.get("vetoed")),
        }
        for d in recent_raw
    ]

    packet: Dict[str, Any] = {
        "ev": {"type": ev_type[:48], "sev": sev[:12]},
        "hp": {
            "mode": mode,
            "zone": zone or "?",
            "freq": _sf(states, E["freq"], 1),
            "t_out": _sf(states, E["t_out"], 1),
            "room": room,
            "target": _sf(states, E["target"], 1),
            "flow": _sf(states, E["flow"], 1),
            "h_kw": _sf(states, E["heat_power"], 0),
            "ee": ee_val,
            "ee_pct": ee_pct,
            "err": _ss(states, E["error"], 40),
            "wd": _ss(states, WATCHDOG_REASON, 90),
            "cfg": {
                "max_hz": _sf(states, MAX_HZ, 0),
                "ramp": _sf(states, RAMP_MULT, 2),
                "step_m": _sf(states, STEP_INTERVAL, 0),
                "q3": _sf(states, QUIET3, 1),
                "duty": _sf(states, PUMP_DUTY, 0),
            },
        },
        "znx": {
            "src": _ss(states, E["znx_source"], 32),
            "3w": _ss(states, E["znx_threeway"], 24),
            "solar_c": _sf(states, E["solar_temp"], 1),
            "boiler_c": _sf(states, E["boiler_temp"], 1),
            "gain": _sf(states, E["solar_gain"], 2),
            "leg_act": _ss(states, E["znx_legionella_active"], 8) == "on",
            "b_w": _sf(states, E["boiler_power"], 0),
            "s_w": _sf(states, E["solar_power"], 0),
            "b_kwh": _sf(states, E["znx_boiler_kwh"], 2),
            "s_kwh": _sf(states, E["znx_solar_kwh"], 2),
            "cfg": {
                "s_min": _sf(states, SOLAR_MIN_TEMP, 1),
                "s_hys": _sf(states, SOLAR_HYST, 1),
                "b_tgt": _sf(states, BOILER_TARGET, 1),
                "b_shf": _sf(states, BOILER_HP_SHIFT, 1),
                "b_dur": _sf(states, BOILER_HP_DUR, 0),
            },
        },
        "hist": hist,
    }
    logos_ctx = _logos_context(states)
    if logos_ctx:
        packet["logos"] = logos_ctx
    if mcp_ctx:
        packet["mcp"] = mcp_ctx[:350]
    return packet


def build_review_scorecard(
    *,
    window_hours: float,
    states: Mapping[str, dict],
    mode: str,
    zone: Optional[str],
    store: Any,
    kwh_per_hdd_7d: Optional[float] = None,
) -> Dict[str, Any]:
    """Build ~350-500 token periodic tactic scorecard (Safety > Comfort > Economy)."""
    ee_val = _sf(states, E["eeprom"], 1) or 0.0
    ee_cap = _eeprom_budget(states)
    recent_dec = store.recent_ai_decisions(limit=6) if store else []
    recent_cyc = store.cycles(limit=3) if store else []

    room = _sf(states, E["room"])
    if room is None:
        room = _sf(states, E["room_alt"])

    b_kwh = _sf(states, E["znx_boiler_kwh"], 2) or 0.0
    s_kwh = _sf(states, E["znx_solar_kwh"], 2) or 0.0
    znx_tot = b_kwh + s_kwh
    solar_share = round((s_kwh / znx_tot) * 100.0, 1) if znx_tot > 0 else None

    sc: Dict[str, Any] = {
        "win_h": round(float(window_hours), 1),
        "mode": mode,
        "zone": zone or "?",
        "safety": {
            "ee": ee_val,
            "ee_pct": round((ee_val / max(1.0, ee_cap)) * 100.0, 1),
            "wd": _ss(states, WATCHDOG_REASON, 80),
            "err": _ss(states, E["error"], 40),
            "leg_act": _ss(states, E["znx_legionella_active"], 8) == "on",
        },
        "comfort": {
            "room": room,
            "target": _sf(states, E["target"], 1),
            "boiler_c": _sf(states, E["boiler_temp"], 1),
            "solar_c": _sf(states, E["solar_temp"], 1),
        },
        "econ": {
            "kwh_hdd_7d": kwh_per_hdd_7d,
            "znx_solar_share_pct": solar_share,
            "znx_b_kwh": b_kwh,
            "znx_s_kwh": s_kwh,
            "recent_cycles": [
                {
                    "d": c.get("cycle_date"),
                    "kwh_hdd": (c.get("kpi") or {}).get("kwh_per_hdd"),
                    "starts": (c.get("kpi") or {}).get("starts"),
                    "ok": c.get("valid"),
                }
                for c in recent_cyc
            ],
        },
        "decs": [
            {"ev": d.get("event_type"), "act": d.get("action"), "chg": d.get("applied"), "veto": d.get("vetoed")}
            for d in recent_dec
        ],
    }
    logos_ctx = _logos_context(states)
    if logos_ctx:
        sc["logos"] = logos_ctx
    return sc
