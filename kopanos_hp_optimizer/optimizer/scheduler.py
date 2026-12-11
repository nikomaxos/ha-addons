"""Orchestration: cycle close (report_hour Europe/Athens), health (6h), heartbeat (5'), A/B + autotune
planning, pause / resume / rollback. All helper writes go through HAClient.set_helper()."""
from __future__ import annotations

import json
import logging
import random
import threading
from datetime import date, datetime, time, timedelta
from statistics import mean
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import tuner as T
from .const import (AB_TODAY, ALLOWLIST, AUTOTUNE_ENABLED, COLD_FLOOR_LOCKED_PARAMS, E, HEARTBEAT, MANUAL_CONTROL_MODES,
                    MAX_HZ, PUMP_DUTY, QUIET3, RAMP_MULT, THERMAL_BATTERY_STATUS, TUNABLE_PARAMS, TZ, ULH_ENABLED,
                    ULH_PHASE, WATCHDOG_AUTOMATION, WATCHDOG_REASON, ZONES, zone_for)
from .experiment import day_exclusions, fit_effect, valid_pair_days, weekly_off_weekday
from .ha_client import WriteRejected
from .kpi import compute_kpis, needed_entities, to_float

log = logging.getLogger(__name__)
HEARTBEAT_EVERY = timedelta(minutes=5)
HEALTH_EVERY = timedelta(hours=6)


# ---------------------------------------------------------------- pure helpers (tested)
def last_cycle_end(now: datetime, report_hour: str) -> datetime:
    hh, mm = (int(x) for x in report_hour.split(":"))
    local = now.astimezone(TZ)
    end = datetime.combine(local.date(), time(hh, mm), TZ)
    if end > local:
        end -= timedelta(days=1)
    return end


def due_jobs(now: datetime, last_hb: Optional[datetime], last_health: Optional[datetime],
             last_closed: Optional[str], report_hour: str) -> List[str]:
    jobs = []
    if last_hb is None or now - last_hb >= HEARTBEAT_EVERY:
        jobs.append("heartbeat")
    if last_health is None or now - last_health >= HEALTH_EVERY:
        jobs.append("health")
    if last_closed != last_cycle_end(now, report_hour).date().isoformat():
        jobs.append("report")
    return jobs


def ab_assignment(start: date, seed: int, d: date) -> Tuple[str, str]:
    """Randomized order within each consecutive pair of days. Returns (ON|OFF, pair_id)."""
    idx = (d - start).days
    if idx < 0:
        raise ValueError("date before A/B start")
    pair = idx // 2
    first = random.Random(f"{seed}-{pair}").choice(("ON", "OFF"))
    a = first if idx % 2 == 0 else ("OFF" if first == "ON" else "ON")
    return a, f"P{start.isoformat()}-{pair}"


def helper_value(entity_id: str, state: Optional[dict]) -> Any:
    if not state:
        return None
    s = state.get("state")
    if s in (None, "unknown", "unavailable"):
        return None
    kind = ALLOWLIST[entity_id].kind if entity_id in ALLOWLIST else "text"
    if kind == "bool":
        return s == "on"
    if kind == "number":
        return to_float(s)
    return s


def same_value(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-6
    return a == b


def forecast_temp(forecast: List[dict], start_day: date, end_day: date) -> Optional[float]:
    """Heuristic zone temperature for the next cycle: mean(start-day high+low)/2 and end-day low."""
    by_day: Dict[date, dict] = {}
    for f in forecast or []:
        try:
            d = datetime.fromisoformat(str(f["datetime"]).replace("Z", "+00:00")).astimezone(TZ).date()
        except Exception:  # noqa: BLE001
            continue
        by_day.setdefault(d, f)
    vals = []
    s = by_day.get(start_day)
    if s and s.get("temperature") is not None and s.get("templow") is not None:
        vals.append((float(s["temperature"]) + float(s["templow"])) / 2)
    e = by_day.get(end_day)
    if e and e.get("templow") is not None:
        vals.append(float(e["templow"]))
    return round(mean(vals), 2) if vals else None


def is_cycle_safe(kpi: Dict[str, Any], watchdog_trip: Optional[str] = None,
                  eeprom_budget: float = 16.0) -> Tuple[bool, List[str]]:
    reasons: List[str] = []
    if kpi.get("error_h62_h75") or any(("H62" in str(e) or "H75" in str(e)) for e in kpi.get("errors", [])):
        reasons.append("σφάλμα H62/H75")
    if watchdog_trip:
        reasons.append(f"watchdog trip ({watchdog_trip})")
    min_flow = kpi.get("min_flow_running_room")
    if min_flow is not None and min_flow < 11.0:
        reasons.append(f"ροή < 11 L/min ({min_flow:.1f} L/min)")
    elif (kpi.get("low_flow_minutes_room") or 0) >= 5.0:
        reasons.append(f"χαμηλή ροή ({kpi.get('low_flow_minutes_room')} min)")
    ee_daily = kpi.get("eeprom_max_daily") or 0
    ee_writes = kpi.get("eeprom_writes") or 0
    if ee_daily > eeprom_budget or ee_writes > eeprom_budget:
        reasons.append(f"υπέρβαση eeprom ({max(ee_daily, ee_writes)} > {eeprom_budget:.0f})")
    cold_min = kpi.get("cold_minutes") or 0.0
    comfort = kpi.get("comfort_within_03_pct")
    if cold_min > 60.0:
        reasons.append(f"υπερβολικό κρύο ({cold_min:.0f} min κάτω από στόχο -1.2°C)")
    if comfort is not None and comfort < 50.0 and (kpi.get("running_hours") or 0.0) >= 2.0:
        reasons.append(f"χαμηλή άνεση ({comfort:.1f}%)")
    return (len(reasons) == 0, reasons)


# ---------------------------------------------------------------- optimizer
class Optimizer:
    def __init__(self, opts: Any, ha: Any, store: Any, notifier: Any, reporter: Any, mqtt: Any = None,
                 now_fn: Callable[[], datetime] = lambda: datetime.now(TZ), event_engine: Any = None):
        self.opts, self.ha, self.store, self.notifier, self.reporter = opts, ha, store, notifier, reporter
        self.mqtt = mqtt
        self.now = now_fn
        self.event_engine = event_engine
        self.lock = threading.RLock()

    # -- state -------------------------------------------------------------------
    @property
    def mode(self) -> str:
        if self.opts.mode == "campaign" and self.store.get("campaign_completed"):
            return self.store.get("ab_mode") or ("autotune" if self._read(AUTOTUNE_ENABLED) is True else "ab_test")
        return self.opts.mode

    @property
    def paused(self) -> bool:
        return bool(self.store.get("paused", False))

    def is_paused(self) -> bool:
        return self.paused

    def is_manual_control_mode(self, states: Optional[Dict[str, dict]] = None) -> bool:
        if states and E["control_mode"] in states:
            val = str((states[E["control_mode"]] or {}).get("state") or "").strip()
            if val and val not in ("unknown", "unavailable"):
                return val in MANUAL_CONTROL_MODES
        try:
            st = self.ha.get_state(E["control_mode"])
            val = str((st or {}).get("state") or "").strip()
            return val in MANUAL_CONTROL_MODES
        except Exception:  # noqa: BLE001
            return False

    def _migrate_quiet3_v032(self) -> None:
        if self.store.get("migrated_quiet3_v032"):
            return
        legacy_q3 = (5.5, 6.0, 6.4, 6.8, 7.2)
        st = self.store.get("tuner_state")
        if isinstance(st, dict):
            changed_st = False
            for zs in (st.get("zones") or {}).values():
                if not isinstance(zs, dict):
                    continue
                inc = zs.get("incumbent")
                if isinstance(inc, dict) and inc.get(QUIET3) in legacy_q3:
                    inc[QUIET3] = -2.0
                    changed_st = True
                tr = zs.get("trial")
                if isinstance(tr, dict) and tr.get("param") == QUIET3 and tr.get("val") not in T.LADDERS[QUIET3]:
                    zs["trial"] = None
                    changed_st = True
            if changed_st:
                self.store.put("tuner_state", st)
        live_q3 = self._read(QUIET3)
        if live_q3 is not None and -5.0 <= live_q3 <= 0.0:
            with self.store._lock:
                rows = self.store.db.execute("SELECT * FROM plans").fetchall()
            for r in rows:
                applied = json.loads(r["applied_json"] or "null")
                if isinstance(applied, dict) and applied.get(QUIET3) in legacy_q3:
                    applied[QUIET3] = float(live_q3)
                    self.store.save_plan(r["plan_date"], r["assignment"], r["pair_id"], r["arm"], r["zone"], applied)
        self.store.put("migrated_quiet3_v032", True)

    def tuner_state(self, seed: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        self._migrate_quiet3_v032()
        st = self.store.get("tuner_state")
        if seed is None:
            live_ramp = self._read(RAMP_MULT)
            if live_ramp is not None and live_ramp in T.LADDERS[RAMP_MULT]:
                seed = {RAMP_MULT: float(live_ramp)}
        if not st:
            st = T.new_state(seed=seed)
        else:
            zones = st.setdefault("zones", {})
            for z in ZONES:
                if z not in zones:
                    zones[z] = T.new_zone_state(seed=seed)
        return st

    def _pub(self, key: str, state: Any, attrs: Optional[dict] = None) -> None:
        if self.mqtt:
            try:
                self.mqtt.publish(key, state, attrs)
            except Exception as e:  # noqa: BLE001
                log.warning("mqtt publish %s: %s", key, type(e).__name__)

    def _event(self, kind: str, msg: str) -> None:
        log.info("%s: %s", kind, msg)
        self.store.event(kind, msg)

    def _read(self, eid: str) -> Any:
        try:
            return helper_value(eid, self.ha.get_state(eid))
        except Exception:  # noqa: BLE001
            return None

    # -- writes -----------------------------------------------------------------
    def apply(self, eid: str, value: Any, reason: str, restore: bool = False, sync_plan: bool = False) -> bool:
        old = None if eid == HEARTBEAT else self._read(eid)
        try:
            norm = self.ha.set_helper(eid, value, mode=self.mode, paused=self.paused, restore=restore)
        except WriteRejected as e:
            self.store.log_change(eid, old, value if not isinstance(value, datetime) else value.isoformat(),
                                  reason, self.mode, False, str(e))
            self._event("write_rejected", f"{eid}: {e}")
            return False
        except Exception as e:  # noqa: BLE001
            self.store.log_change(eid, old, str(value), reason, self.mode, False, type(e).__name__)
            self._event("write_error", f"{eid}: {type(e).__name__}")
            return False
        if eid != HEARTBEAT:
            if not same_value(old, norm):
                self.store.log_change(eid, old, norm, reason, self.mode, True)
                txt = f"{eid.split('.', 1)[1]} {old} → {norm} ({reason})"
                self.store.put("last_action", {"text": txt, "ts": self.now().isoformat()})
                self._pub("last_action", txt[:255], {"timestamp": self.now().isoformat(), "reason": reason})
            if sync_plan:
                self._sync_active_plan_applied(eid, norm)
        return True

    def _sync_active_plan_applied(self, eid: str, norm: Any) -> None:
        """Keep the open cycle's plan['applied'] aligned with optimizer-owned AI writes
        so close_cycle() does not flag them as external user edits."""
        with self.lock:
            end = last_cycle_end(self.now(), self.opts.report_hour)
            cdate = end.date().isoformat()
            # Cover both normal cycle hours and the 0-20s race window after report_hour
            # before Runner.tick() closes `cdate`.
            if self.store.get("last_closed") != cdate and self.store.plan(cdate) is not None:
                target_date = cdate
            else:
                target_date = (end + timedelta(days=1)).date().isoformat()
            plan = self.store.plan(target_date)
            if not plan or not isinstance(plan.get("applied"), dict):
                return
            if eid not in plan["applied"]:
                return
            if same_value(plan["applied"][eid], norm):
                return
            updated = dict(plan["applied"])
            updated[eid] = norm
            self.store.save_plan(
                plan["plan_date"],
                plan["assignment"],
                plan.get("pair_id"),
                plan.get("arm"),
                plan.get("zone"),
                updated,
            )

    # -- jobs -------------------------------------------------------------------
    def heartbeat(self) -> None:
        now = self.now()
        with self.lock:
            if self.apply(HEARTBEAT, now, "heartbeat"):
                self.store.put("last_heartbeat", now.isoformat())
        if self.mqtt:
            self.mqtt.online()
            try:
                self.publish_status()
            except Exception:  # noqa: BLE001
                pass
        try:
            self.notifier.retry_pending(now)
        except Exception:  # noqa: BLE001
            pass

    def health(self) -> List[str]:
        issues: List[str] = []
        if not self.ha.ping():
            issues.append("HA API unreachable")
        else:
            for eid in ALLOWLIST:
                try:
                    if self.ha.get_state(eid) is None:
                        issues.append(f"missing helper {eid}")
                except Exception:  # noqa: BLE001
                    issues.append(f"read error {eid}")
            for key in ("freq", "heat_power", "t_out"):
                st = self.ha.get_state(E[key])
                if not st or st.get("state") in ("unknown", "unavailable"):
                    issues.append(f"sensor unavailable {E[key]}")
        if self.mqtt and not self.mqtt.connected:
            issues.append("MQTT disconnected")
        prev = self.store.get("health_issues", [])
        self.store.put("health_issues", issues)
        self.store.put("last_health", self.now().isoformat())
        if issues != prev:
            if issues:
                self.notifier.notify("health", "⚠️ HP Optimizer · Έλεγχος υγείας", "\n".join(f"- {i}" for i in issues))
            elif prev:
                self.notifier.notify("health", "✅ HP Optimizer · Υγεία OK", "Όλα τα προβλήματα επιλύθηκαν.")
        return issues

    # -- pause / resume / rollback ----------------------------------------------------
    def pause(self, reason: str, notify: bool = True) -> None:
        with self.lock:
            already_same = self.paused and (self.store.get("pause_reason", "") == reason)
            self.store.put("paused", True)
            self.store.put("pause_reason", reason)
            self._event("pause", reason)
            self._pub("last_action", f"Παύση: {reason}"[:255], {"timestamp": self.now().isoformat()})
        if notify and not already_same:
            self.notifier.notify(
                "pause",
                "⏸️ HP Optimizer — Σε Παύση",
                f"Αιτία: {reason}. Ελέγξτε τις ρυθμίσεις και πατήστε «Συνέχιση Optimizer» στο /heat-pump/optimizer.",
                data={"url": "/heat-pump/optimizer", "clickAction": "/heat-pump/optimizer"},
            )

    def resume(self) -> None:
        with self.lock:
            now = self.now()
            end = last_cycle_end(now, self.opts.report_hour)
            active_plan_date = (end + timedelta(days=1)).date().isoformat()
            existing_plan = self.store.plan(active_plan_date)

            if not self.paused and existing_plan is not None and existing_plan.get("assignment") != "PAUSED":
                self.publish_status()
                return

            self.store.put("paused", False)
            self.store.put("pause_reason", "")
            self._event("resume", "resumed by user")
            self.replan_active_cycle()
            self.publish_status()

        self.notifier.notify("pause", "▶️ HP Optimizer συνεχίζει", "Η βελτιστοποίηση συνεχίζει.")

    def replan_active_cycle(self) -> Tuple[str, str]:
        """Replan helpers for the current active/open cycle after resume.

        Determines the current open cycle's plan_date using the exact boundary
        math: end = last_cycle_end(now, report_hour), active_plan_date = end + 1d.
        Does NOT re-close or modify cycles table, and does NOT call T.record_day.
        """
        now = self.now()
        end = last_cycle_end(now, self.opts.report_hour)
        cdate = end.date().isoformat()
        closed = next((c for c in self.store.cycles(5) if c["cycle_date"] == cdate), None)
        kpi = closed.get("kpi") if closed else {}
        return self._plan_next(end, kpi)

    def rollback(self) -> Dict[str, Any]:
        with self.lock:
            restored, skipped = {}, {}
            for eid, old in self.store.first_old_values().items():
                if eid == HEARTBEAT or eid not in ALLOWLIST or old is None:
                    continue
                if ALLOWLIST[eid].off_only and old is True:
                    skipped[eid] = "consent switch: only OFF allowed"
                    continue
                if self.apply(eid, old, "rollback", restore=True):
                    restored[eid] = old
                else:
                    skipped[eid] = "rejected"
            if PUMP_DUTY not in restored:
                if self.apply(PUMP_DUTY, 150.0, "rollback restore baseline 150", restore=True):
                    restored[PUMP_DUTY] = 150.0
            st = self.tuner_state()
            T.rollback_trials(st, self.now().date().isoformat())
            self.store.put("tuner_state", st)
        self.pause("rollback", notify=False)
        msg = ("Επαναφορά: " + (", ".join(f"{k.split('.', 1)[1]}={v}" for k, v in restored.items()) or "τίποτα προς επαναφορά")
               + (f"\nΠαραλείφθηκαν: {skipped}" if skipped else "") + "\nΤο add-on είναι σε παύση.")
        self.notifier.notify("rollback", "↩️ HP Optimizer · Rollback", msg)
        return {"restored": restored, "skipped": skipped}

    # -- cycle close ------------------------------------------------------------------
    def _detect_external_change(self, plan: Optional[dict]) -> List[str]:
        if not plan or not plan.get("applied") or self.mode == "observe":
            return []
        diffs = []
        for eid, want in plan["applied"].items():
            cur = self._read(eid)
            if cur is not None and not same_value(cur, want):
                diffs.append(f"{eid}={cur} (αναμενόταν {want})")
        return diffs

    def _detect_watchdog_trip(self, plan: Optional[dict]) -> Optional[str]:
        if not plan or not plan.get("applied") or self.mode == "observe":
            return None
        want_ulh = plan["applied"].get(ULH_ENABLED)
        if want_ulh is True and self._read(ULH_ENABLED) is False:
            try:
                reason = str(self._read(WATCHDOG_REASON) or "").strip()
                if reason and reason.lower() not in ("none", "unknown", "unavailable", "idle", "off", "ok", ""):
                    return reason
            except Exception:
                pass
            try:
                st = self.ha.get_state(WATCHDOG_AUTOMATION) or {}
                lt = (st.get("attributes") or {}).get("last_triggered")
                if lt:
                    return f"safety_trip_{str(lt)[:19]}"
            except Exception:
                pass
            return None
        return None

    def _eeprom_budget(self) -> float:
        try:
            st = self.ha.get_state(THERMAL_BATTERY_STATUS) or {}
            attrs = (st.get("attributes") or {}) if isinstance(st, dict) else {}
            val = attrs.get("eeprom_budget_max") or attrs.get("budget_max")
            if val is not None:
                return float(val)
        except Exception:
            pass
        return 16.0

    def _history(self, start: datetime, end: datetime) -> Dict[str, list]:
        em = {"person": self.opts.person_entity} if self.opts.person_entity else None
        hist = self.ha.history(needed_entities(em), start, end)
        try:
            w = self.ha.history([E["weather"]], start, end, attributes=True)
            hist[E["weather"]] = [(t, (a or {}).get("cloud_coverage")) for t, a in w.get(E["weather"], [])]
        except Exception as e:  # noqa: BLE001
            self._event("history_warning", f"weather: {type(e).__name__}")
        return hist

    def _baseline(self, exclude_date: str) -> Dict[str, Any]:
        rows = [c for c in self.store.cycles(30)
                if c["cycle_date"] != exclude_date and c["valid"] and c["assignment"] in (None, "NA", "OFF", "PAUSED")][:7]
        if not rows:
            return {}
        out: Dict[str, Any] = {}
        for key in ("kwh_per_hdd", "kwh", "cost_eur", "starts", "max_hz_after_start_mean", "low_hz_ratio_pct",
                    "comfort_within_03_pct"):
            vals = [c["kpi"].get(key) for c in rows if c["kpi"].get(key) is not None]
            out[key] = round(mean(vals), 3) if vals else None
        out["n"] = len(rows)
        return out

    def _ab_result(self) -> Dict[str, Any]:
        days = []
        for c in self.store.cycles(400):
            if c["assignment"] in ("ON", "OFF") and c["pair_id"]:
                k = c["kpi"]
                days.append({"pair": c["pair_id"], "assignment": c["assignment"], "valid": c["valid"],
                             "hdd": k.get("hdd"), "kwh": k.get("kwh"), "solar": k.get("solar_index"),
                             "boiler": k.get("kwh_boiler")})
        vd, n = valid_pair_days(days)
        return fit_effect(vd, n)

    def kwh_per_hdd_7d(self) -> Optional[float]:
        rows = [c for c in self.store.cycles(7) if c["valid"]]
        kwh = sum(c["kpi"].get("kwh_heat") or 0 for c in rows)
        hdd = sum(c["kpi"].get("hdd") or 0 for c in rows)
        return round(kwh / hdd, 3) if hdd >= 1 else None

    def close_cycle(self, force: bool = False, notify: bool = True) -> Optional[Dict[str, Any]]:
        with self.lock:
            now = self.now()
            end = last_cycle_end(now, self.opts.report_hour)
            start = end - timedelta(days=1)
            cdate = end.date().isoformat()
            if self.store.has_cycle(cdate) and not force:
                self.store.put("last_closed", cdate)
                return None
            self._migrate_quiet3_v032()
            max_hz = self._read(MAX_HZ) or 22.0
            em = {"person": self.opts.person_entity} if self.opts.person_entity else None
            kpi = compute_kpis(self._history(start, end), start, end, max_hz=max_hz, entity_map=em)
            plan = self.store.plan(cdate)
            ext = self._detect_external_change(plan)
            watchdog_trip = self._detect_watchdog_trip(plan)
            if watchdog_trip:
                ext = [d for d in ext if not d.startswith(f"{ULH_ENABLED}=")]
            manual_mode = self.is_manual_control_mode()
            if manual_mode:
                ext = []
            excl = day_exclusions(kpi, bool(ext), self.opts.away_exclusion)
            if watchdog_trip:
                excl.append(f"watchdog:{watchdog_trip}")
            if manual_mode:
                excl.append("manual_control_mode")
            valid = not excl
            zone = zone_for(kpi.get("t_out_mean"))
            self.store.save_cycle(cdate, start.isoformat(), end.isoformat(), kpi, mode=self.mode,
                                  assignment=(plan or {}).get("assignment"), pair_id=(plan or {}).get("pair_id"),
                                  arm=(plan or {}).get("arm"), zone=zone, applied=(plan or {}).get("applied"),
                                  valid=valid, exclusions=excl)
            self.store.put("last_closed", cdate)
            if ext:
                self.pause("εξωτερική αλλαγή helper: " + "; ".join(ext), notify=True)
            elif watchdog_trip:
                self.notifier.notify("watchdog", "⚠️ HP Optimizer · Watchdog Trip",
                                     f"Η ασφάλεια έκλεισε το Ultra-Low Hz ({watchdog_trip}). Η μέρα εξαιρείται, η βελτιστοποίηση συνεχίζει κανονικά.")
            ab = self._ab_result() if self.mode != "observe" else None
            if ab is not None:
                self.store.put("ab_result", ab)
            decision = None
            if plan and plan.get("arm") in ("trial", "control", "incumbent") and plan.get("zone"):
                st = self.tuner_state()
                params = {k: v for k, v in (plan.get("applied") or {}).items() if k in TUNABLE_PARAMS}
                if plan["zone"] == zone:
                    decision = T.record_day(st, zone, plan["arm"], params, kpi, valid, cdate,
                                            eeprom_budget=self._eeprom_budget())
                    self.store.put("tuner_state", st)
                    if decision:
                        self._event("tuner", str(decision))
                elif zone is not None and valid:
                    zs = st.get("zones", {}).get(zone, {})
                    remapped_arm = None
                    if zs.get("trial") is not None and params == T._trial_set(zs):
                        remapped_arm = "trial"
                    elif zs.get("incumbent") and params == zs["incumbent"]:
                        remapped_arm = "control" if zs.get("trial") is not None else "incumbent"
                    if remapped_arm:
                        decision = T.record_day(st, zone, remapped_arm, params, kpi, valid, cdate,
                                                eeprom_budget=self._eeprom_budget())
                        self.store.put("tuner_state", st)
                        self._event("tuner", f"zone mismatch remapped ({plan['zone']} -> {zone} as {remapped_arm}): {decision}")
                    else:
                        self._event("tuner", f"zone mismatch: planned {plan['zone']} actual {zone} — day not used")
                else:
                    self._event("tuner", f"zone mismatch: planned {plan['zone']} actual {zone} — day not used")
            action, next_text = self._plan_next(end, kpi)
            if decision:
                verdict = "αποδεκτή" if decision["accepted"] else "απορρίφθηκε"
                action = (f"{decision['param'].split('.', 1)[1]} {decision['from']} → {decision['to']} {verdict} "
                          f"({decision['reason']}) · " + action)
            rep = self.reporter.build(cycle_date=cdate, mode=self.mode, assignment=(plan or {}).get("assignment"),
                                      zone=zone, action=action, kpi=kpi, baseline=self._baseline(cdate), ab=ab,
                                      next_text=next_text, exclusions=excl, max_hz=max_hz,
                                      eeprom_budget_max=int(self._eeprom_budget()))
            self.store.put("last_report", rep)
            self.store.put("zone", zone)
            self.publish_status()
        if notify:
            self.notifier.notify("report", rep["title"], rep["markdown"], tts=rep["tts"], defer_tts=True)
        return {"cycle_date": cdate, "kpi": kpi, "valid": valid, "exclusions": excl, "report": rep}

    def _is_cycle_safe(self, kpi: Dict[str, Any], watchdog_trip: Optional[str] = None) -> Tuple[bool, List[str]]:
        return is_cycle_safe(kpi, watchdog_trip, self._eeprom_budget())

    def _plan_ab_test(self, cycle_start: datetime, kpi: Dict[str, Any], key: str, nd: date) -> Tuple[str, str]:
        if self.store.get("ab_mode") != "ab_test" or not self.store.get("ab_start"):
            self.store.put("ab_start", key)
        self.store.put("ab_mode", "ab_test")
        t_fc = forecast_temp(self.ha.daily_forecast(E["weather"]), cycle_start.date(), nd)
        t_ref = t_fc if t_fc is not None else kpi.get("t_out_mean")
        a, pair = ab_assignment(date.fromisoformat(self.store.get("ab_start")), self.opts.ab_seed, nd)
        if a == "OFF" and t_ref is not None and t_ref < 5.0:
            a = "ON"
            self._event("cold_weather_skip_off", f"A/B OFF skipped at t_ref={t_ref}°C (<5.0°C)")
        ok1 = self.apply(ULH_ENABLED, a == "ON", f"A/B {a}")
        ok2 = self.apply(AB_TODAY, a, f"A/B {a}")
        self.store.save_plan(key, a, pair, None, None, {ULH_ENABLED: a == "ON", AB_TODAY: a})
        self._pub("ab_today", a)
        return (f"A/B: σήμερα {a}" + ("" if ok1 and ok2 else " (κάποια εγγραφή απέτυχε)")), f"μέρα {a} (ζεύγος {pair.rsplit('-', 1)[1]})"

    def _plan_autotune(self, cycle_start: datetime, kpi: Dict[str, Any], key: str, nd: date) -> Tuple[str, str]:
        self.store.put("ab_mode", "autotune")
        if self._read(AUTOTUNE_ENABLED) is not True:
            self.store.save_plan(key, "NA", None, None, None, None)
            return "Καμία (διακόπτης autotune off)", "αναμονή συγκατάθεσης (input_boolean.hp_optimizer_autotune_enabled)"

        t_fc = forecast_temp(self.ha.daily_forecast(E["weather"]), cycle_start.date(), nd)
        t_ref = t_fc if t_fc is not None else kpi.get("t_out_mean")

        iso = nd.isocalendar()
        pair = f"W{iso[0]}-{iso[1]}"
        off_day = weekly_off_weekday(iso[0], iso[1], self.opts.ab_seed)
        if nd.weekday() == off_day:
            if t_ref is None or t_ref >= 5.0:
                self.apply(ULH_ENABLED, False, "autotune weekly OFF control day")
                self.apply(AB_TODAY, "OFF", "autotune weekly OFF control day")
                self.store.save_plan(key, "OFF", pair, None, None, {ULH_ENABLED: False, AB_TODAY: "OFF"})
                return "Εβδομαδιαία μέρα ελέγχου OFF", "μέρα OFF (έλεγχος)"
            self._event("cold_weather_skip_off", f"Autotune weekly OFF skipped at t_ref={t_ref}°C (<5.0°C)")

        prev = nd - timedelta(days=1)
        prev_plan = self.store.plan(prev.isoformat())
        prev_iso = prev.isocalendar()
        prev_off_day = weekly_off_weekday(prev_iso[0], prev_iso[1], self.opts.ab_seed)
        if prev.weekday() == prev_off_day or (prev_plan and prev_plan.get("assignment") == "OFF"):
            pair_id = f"W{prev_iso[0]}-{prev_iso[1]}"
        else:
            pair_id = None
        zone = zone_for(t_ref) or "7–12"
        cold_floor_locked = (zone == "<3") or (t_ref is not None and t_ref <= 4.0)
        st = self.tuner_state()
        params, arm = T.plan_day(st, zone)
        if cold_floor_locked:
            trial = st.get("zones", {}).get(zone, {}).get("trial")
            if isinstance(trial, dict) and trial.get("param") in COLD_FLOOR_LOCKED_PARAMS:
                st["zones"][zone]["trial"] = None
                arm = "incumbent"
            eff_params: Dict[str, Any] = {}
            apply_params: Dict[str, Any] = {}
            for eid, v in params.items():
                if eid in COLD_FLOOR_LOCKED_PARAMS:
                    live_v = self._read(eid)
                    eff_params[eid] = live_v if live_v is not None else v
                else:
                    eff_params[eid] = v
                    apply_params[eid] = v
            self._event("cold_floor_lock", f"Autotune locked {sorted(COLD_FLOOR_LOCKED_PARAMS)} at zone={zone}, t_ref={t_ref}")
        else:
            eff_params = dict(params)
            apply_params = dict(params)
        self.store.put("tuner_state", st)
        oks = [self.apply(eid, v, f"autotune {zone} {arm}") for eid, v in apply_params.items()]
        oks.append(self.apply(ULH_ENABLED, True, f"autotune {zone}"))
        oks.append(self.apply(AB_TODAY, "ON", f"autotune {zone}"))
        applied = {**eff_params, ULH_ENABLED: True, AB_TODAY: "ON"}
        self.store.save_plan(key, "ON", pair_id, arm, zone, applied)
        self.store.put("zone_planned", zone)
        p = ", ".join(f"{k.split('.', 1)[1]}={v}" for k, v in eff_params.items())
        return (f"Autotune ζώνη {zone} ({arm}): {p}" + ("" if all(oks) else " (κάποια εγγραφή απέτυχε)")), f"ζώνη {zone}, {arm}"

    def _reapply_campaign_phase(self, phase: str, key: str) -> Tuple[str, str]:
        if phase not in ("fixes", "quiet", "ramp", "tuned"):
            phase = "fixes"
        cur_duty = self._read(PUMP_DUTY)
        duty_applied = 112.0 if (cur_duty is None or cur_duty >= 149.0) else cur_duty
        self.apply(ULH_PHASE, phase, f"campaign resume {phase}")
        self.apply(ULH_ENABLED, True, f"campaign resume {phase}")
        self.apply(AB_TODAY, "ON", f"campaign resume {phase}")
        applied: Dict[str, Any] = {ULH_ENABLED: True, AB_TODAY: "ON", ULH_PHASE: phase}
        if phase in ("quiet", "ramp", "tuned"):
            if cur_duty is None or cur_duty >= 149.0:
                self.apply(PUMP_DUTY, 112.0, f"campaign resume {phase} pump duty eco")
            applied[PUMP_DUTY] = duty_applied
        if phase == "tuned":
            cur_mult = self._read(RAMP_MULT) or 2.0
            applied[RAMP_MULT] = cur_mult
        self.store.put("campaign_phase", phase)
        self.store.save_plan(key, "ON", None, f"campaign_{phase}", None, applied)
        return f"Campaign: Επαναφορά/Συνέχιση Φάσης I ({phase}) μετά από παύση", f"φάση {phase}"

    def _plan_campaign(self, cycle_start: datetime, kpi: Dict[str, Any], key: str, nd: date) -> Tuple[str, str]:
        # If Phase I is already marked completed, continue Phase II
        if self.store.get("campaign_completed"):
            if self._read(AUTOTUNE_ENABLED) is True:
                act, nxt = self._plan_autotune(cycle_start, kpi, key, nd)
                return f"Phase II (Autotune) · {act}", f"Phase II: {nxt}"
            act, nxt = self._plan_ab_test(cycle_start, kpi, key, nd)
            return f"Phase II (A/B test) · {act}", f"Phase II: {nxt}"

        cdate = cycle_start.date().isoformat()
        prev_plan = self.store.plan(cdate)
        prev_applied = (prev_plan or {}).get("applied") or {}
        evaluated_phase = (prev_applied.get(ULH_PHASE)
                           or self.store.get("campaign_phase")
                           or self._read(ULH_PHASE)
                           or "fixes")
        if evaluated_phase not in ("fixes", "quiet", "ramp", "tuned"):
            evaluated_phase = "fixes"

        closed_cycle_row = next((c for c in self.store.cycles(5) if c["cycle_date"] == cdate), None)
        prev_paused = (
            (prev_plan and prev_plan.get("assignment") == "PAUSED")
            or (closed_cycle_row and closed_cycle_row.get("assignment") == "PAUSED")
        )
        if prev_paused:
            current_phase = self.store.get("campaign_phase") or evaluated_phase
            return self._reapply_campaign_phase(current_phase, key)

        watchdog_trip = self._detect_watchdog_trip(prev_plan)
        is_safe, reasons = self._is_cycle_safe(kpi, watchdog_trip)

        # Baseline / Day 0 launch: if closing baseline cycle before 11/11, launch/maintain fixes
        if cdate <= "2026-11-10" and evaluated_phase == "fixes" and not self.store.has_cycle("2026-11-11"):
            self.apply(ULH_PHASE, "fixes", "campaign launch fixes")
            self.apply(ULH_ENABLED, True, "campaign launch fixes")
            self.apply(AB_TODAY, "ON", "campaign launch fixes")
            self.store.put("campaign_phase", "fixes")
            applied = {ULH_ENABLED: True, AB_TODAY: "ON", ULH_PHASE: "fixes"}
            self.store.save_plan(key, "ON", None, "campaign_fixes", None, applied)
            return "Campaign: Έναρξη Φάσης I (fixes) · Παρακολούθηση 24ώρου μέχρι Τετάρτη 10:30", "φάση fixes"

        if not is_safe:
            self._event("campaign_safety", f"Cycle {cdate} unsafe: {', '.join(reasons)}")
            severe = bool(watchdog_trip or kpi.get("error_h62_h75") or any(("H62" in str(e) or "H75" in str(e)) for e in kpi.get("errors", [])))
            if severe:
                rollback_map = {"tuned": "ramp", "ramp": "quiet", "quiet": "fixes", "fixes": "fixes"}
                next_phase = rollback_map.get(evaluated_phase, "fixes")
                act = f"⚠️ Campaign: Μη ασφαλής κύκλος {evaluated_phase} ({', '.join(reasons)}) → Rollback σε {next_phase}"
            else:
                next_phase = evaluated_phase
                act = f"⚠️ Campaign: Μη ασφαλής κύκλος {evaluated_phase} ({', '.join(reasons)}) → Παραμονή στη φάση {next_phase} για επανέλεγχο"
            self.apply(ULH_PHASE, next_phase, f"campaign hold/rollback {next_phase}")
            self.apply(ULH_ENABLED, True, f"campaign hold/rollback {next_phase}")
            self.apply(AB_TODAY, "ON", f"campaign hold/rollback {next_phase}")
            self.store.put("campaign_phase", next_phase)
            applied = {ULH_ENABLED: True, AB_TODAY: "ON", ULH_PHASE: next_phase}
            if next_phase == "off":
                self.apply(PUMP_DUTY, 150.0, "rollback off pump duty restore")
                applied[PUMP_DUTY] = 150.0
            self.store.save_plan(key, "ON", None, f"campaign_{next_phase}", None, applied)
            return act, f"φάση {next_phase}"

        # Safe progression
        if evaluated_phase == "fixes":
            next_phase = "quiet"
            self.apply(ULH_PHASE, "quiet", "campaign safe progression fixes -> quiet")
            self.apply(ULH_ENABLED, True, "campaign quiet")
            self.apply(AB_TODAY, "ON", "campaign quiet")
            cur_duty = self._read(PUMP_DUTY)
            duty_applied = 112.0 if (cur_duty is None or cur_duty >= 149.0) else cur_duty
            if cur_duty is None or cur_duty >= 149.0:
                self.apply(PUMP_DUTY, 112.0, "campaign quiet pump duty eco")
            self.store.put("campaign_phase", "quiet")
            applied = {ULH_ENABLED: True, AB_TODAY: "ON", ULH_PHASE: "quiet", PUMP_DUTY: duty_applied}
            self.store.save_plan(key, "ON", None, "campaign_quiet", None, applied)
            return "Campaign: Ασφαλής κύκλος fixes → Αυτόματη προώθηση σε quiet", "φάση quiet"

        if evaluated_phase == "quiet":
            next_phase = "ramp"
            self.apply(ULH_PHASE, "ramp", "campaign safe progression quiet -> ramp")
            self.apply(ULH_ENABLED, True, "campaign ramp")
            self.apply(AB_TODAY, "ON", "campaign ramp")
            cur_duty = self._read(PUMP_DUTY)
            duty_applied = 112.0 if (cur_duty is None or cur_duty >= 149.0) else cur_duty
            if cur_duty is None or cur_duty >= 149.0:
                self.apply(PUMP_DUTY, 112.0, "campaign ramp pump duty eco")
            self.store.put("campaign_phase", "ramp")
            applied = {ULH_ENABLED: True, AB_TODAY: "ON", ULH_PHASE: "ramp", PUMP_DUTY: duty_applied}
            self.store.save_plan(key, "ON", None, "campaign_ramp", None, applied)
            return "Campaign: Ασφαλής κύκλος quiet → Αυτόματη προώθηση σε ramp", "φάση ramp"

        if evaluated_phase == "ramp":
            next_phase = "tuned"
            starts_room = kpi.get("starts_room") or kpi.get("starts") or 0
            run_h = (kpi.get("running_hours") or 0.0) - ((kpi.get("tank_minutes") or 0.0) / 60.0)
            starts_per_h = (starts_room / run_h) if run_h >= 1.0 else (starts_room / (kpi.get("hours") or 24.0))
            comfort = kpi.get("comfort_within_03_pct")
            cold_min = kpi.get("cold_minutes") or 0.0
            dev = kpi.get("comfort_mean_dev")

            if (starts_per_h > 0.8 or (kpi.get("max_starts_per_hour_room") or 0) > 0.8) and (comfort is None or comfort >= 70.0):
                new_mult = 2.5
                reason = f"starts/h={starts_per_h:.2f} > 0.8 & άνεση {comfort or 100}% -> αύξηση σε 2.5"
            elif cold_min > 30.0 or (dev is not None and dev < -0.3):
                new_mult = 1.75
                reason = f"καθυστέρηση θέρμανσης (cold={cold_min:.0f}m, dev={dev}°C) -> μείωση σε 1.75"
            else:
                new_mult = 2.0
                reason = "διατήρηση 2.0 (ισορροπημένο)"

            cur_duty = self._read(PUMP_DUTY)
            duty_applied = 112.0 if (cur_duty is None or cur_duty >= 149.0) else cur_duty
            if cur_duty is None or cur_duty >= 149.0:
                self.apply(PUMP_DUTY, 112.0, "campaign tuned pump duty eco")
            self.apply(RAMP_MULT, new_mult, f"campaign tuned ramp_multiplier ({reason})")
            self.apply(ULH_PHASE, "tuned", "campaign safe progression ramp -> tuned")
            self.apply(ULH_ENABLED, True, "campaign tuned")
            self.apply(AB_TODAY, "ON", "campaign tuned")
            self.store.put("campaign_phase", "tuned")
            applied = {ULH_ENABLED: True, AB_TODAY: "ON", ULH_PHASE: "tuned", RAMP_MULT: new_mult, PUMP_DUTY: duty_applied}
            self.store.save_plan(key, "ON", None, "campaign_tuned", None, applied)
            return f"Campaign: Ασφαλής κύκλος ramp → Προώθηση σε tuned · ramp_multiplier={new_mult} ({reason})", f"φάση tuned (ramp_multiplier={new_mult})"

        # evaluated_phase == "tuned"
        self.store.put("campaign_completed", True)
        self.store.put("campaign_completed_date", cdate)
        self._event("campaign", f"Campaign Phase I completed on {cdate}. Transitioning to Phase II.")
        live_ramp = self._read(RAMP_MULT)
        seed = {RAMP_MULT: float(live_ramp)} if (live_ramp is not None and live_ramp in T.LADDERS[RAMP_MULT]) else None
        st = self.tuner_state(seed=seed)
        if seed and RAMP_MULT in seed:
            for zs in st.get("zones", {}).values():
                if zs.get("param_idx", 0) == 0 and zs.get("trial") is None:
                    zs.setdefault("incumbent", {})[RAMP_MULT] = seed[RAMP_MULT]
            self.store.put("tuner_state", st)
        if self._read(AUTOTUNE_ENABLED) is True:
            act, nxt = self._plan_autotune(cycle_start, kpi, key, nd)
            return f"🎉 Ολοκλήρωση Phase I (tuned OK) → Αυτόματη μετάβαση σε Phase II (Autotune) · {act}", f"Phase II: {nxt}"
        act, nxt = self._plan_ab_test(cycle_start, kpi, key, nd)
        return f"🎉 Ολοκλήρωση Phase I (tuned OK) → Αυτόματη μετάβαση σε Phase II (A/B test) · {act}", f"Phase II: {nxt}"

    def _plan_next(self, cycle_start: datetime, kpi: Dict[str, Any]) -> Tuple[str, str]:
        """Plan + apply helpers for the cycle [cycle_start, cycle_start+1d). Returns (action, next_text)."""
        nd = (cycle_start + timedelta(days=1)).date()
        key = nd.isoformat()
        if self.paused:
            self.store.save_plan(key, "PAUSED", None, None, None, None)
            return "Καμία (παύση)", "παύση μέχρι συνέχιση"
        if self.is_manual_control_mode():
            self.store.save_plan(key, "MANUAL", None, None, None, None)
            return "Καμία (χειροκίνητος έλεγχος Α/Θ)", "χειροκίνητος έλεγχος — αναμονή αυτόματου"
        if self.mode == "observe":
            self.store.save_plan(key, "NA", None, None, None, None)
            return "Καμία (observe)", "συνέχεια παρατήρησης"
        if self.mode == "campaign":
            return self._plan_campaign(cycle_start, kpi, key, nd)
        if self.mode == "ab_test":
            return self._plan_ab_test(cycle_start, kpi, key, nd)
        # autotune
        return self._plan_autotune(cycle_start, kpi, key, nd)

    # -- status ---------------------------------------------------------------------------
    def publish_status(self) -> Dict[str, Any]:
        ab = self.store.get("ab_result") or {}
        rep = self.store.get("last_report") or {}
        last = (self.store.cycles(1) or [None])[0]
        la = self.store.get("last_action") or {}
        last_ai = self.store.get("last_ai_decision") or {}
        last_rev = self.store.get("last_tactic_review") or {}
        ai_calls = self.store.ai_calls_today() if hasattr(self.store, "ai_calls_today") else 0

        znx_txt = "idle"
        if self.event_engine and getattr(self.event_engine, "states", None):
            sts = self.event_engine.states
            src = (sts.get(E["znx_source"]) or {}).get("state", "?")
            sol = (sts.get(E["solar_temp"]) or {}).get("state", "?")
            boi = (sts.get(E["boiler_temp"]) or {}).get("state", "?")
            znx_txt = f"{src} · S:{sol}°C B:{boi}°C"[:120]

        st = {
            "mode": self.mode + (" (paused)" if self.paused else ""),
            "phase": self._read(ULH_PHASE),
            "ab_today": self._read(AB_TODAY),
            "zone": self.store.get("zone"),
            "effect_pct": ab.get("effect_pct"),
            "kwh_per_hdd_7d": self.kwh_per_hdd_7d(),
            "last_cycle_kwh": last["kpi"].get("kwh") if last else None,
            "last_cycle_cost": last["kpi"].get("cost_eur") if last else None,
            "last_action": la.get("text"),
            "last_report": rep.get("short"),
            "last_ai_decision": last_ai.get("text") or "Αναμονή συμβάντος",
            "tactic_score": last_rev.get("score"),
            "znx_status": znx_txt,
            "ai_calls_today": ai_calls,
        }
        self._pub("mode", st["mode"], {"paused": self.paused, "pause_reason": self.store.get("pause_reason", "")})
        self._pub("phase", st["phase"])
        self._pub("ab_today", st["ab_today"])
        self._pub("zone", st["zone"])
        self._pub("effect_pct", st["effect_pct"], {"ci_low": ab.get("ci_low_pct"), "ci_high": ab.get("ci_high_pct"),
                                                   "n_pairs": ab.get("n_pairs"), "confirmed": ab.get("confirmed")})
        self._pub("kwh_per_hdd_7d", st["kwh_per_hdd_7d"])
        self._pub("last_cycle_kwh", st["last_cycle_kwh"])
        self._pub("last_cycle_cost", st["last_cycle_cost"])
        self._pub("last_action", st["last_action"], {"timestamp": la.get("ts")})
        self._pub("last_report", st["last_report"], {"markdown": rep.get("markdown"), "title": rep.get("title")})
        self._pub("last_ai_decision", st["last_ai_decision"], {"timestamp": last_ai.get("ts"), "sev": last_ai.get("sev")})
        self._pub("tactic_score", st["tactic_score"], {"verdict": last_rev.get("verdict"), "notes": last_rev.get("notes"), "timestamp": last_rev.get("ts")})
        self._pub("znx_status", st["znx_status"])
        self._pub("ai_calls_today", st["ai_calls_today"])
        return st

    # -- commands (MQTT buttons / web) ---------------------------------------------------------
    def command(self, name: str) -> Any:
        if name == "pause":
            return self.pause("κουμπί Pause")
        if name == "resume":
            return self.resume()
        if name == "rollback":
            return self.rollback()
        if name == "run_report_now":
            return self.close_cycle(force=True)
        if name == "run_tactic_review":
            if self.event_engine:
                return self.event_engine.run_tactic_review(force=True)
            return {"verdict": "keep", "skipped": True}
        raise ValueError(name)


class Runner(threading.Thread):
    def __init__(self, opt: Optimizer, interval: float = 20.0):
        super().__init__(daemon=True, name="hp-optimizer-scheduler")
        self.opt = opt
        self.interval = interval
        self.stop_evt = threading.Event()

    def _dt(self, key: str) -> Optional[datetime]:
        v = self.opt.store.get(key)
        return datetime.fromisoformat(v) if v else None

    def tick(self) -> List[str]:
        now = self.opt.now()
        if self.opt.mode == "campaign" and not self.opt.paused and not self.opt.store.get("campaign_completed"):
            if self.opt._read(ULH_PHASE) in (None, "off"):
                self.opt.apply(ULH_PHASE, "fixes", "campaign tick init fixes")
                self.opt.store.put("campaign_phase", "fixes")
        jobs = due_jobs(now, self._dt("last_heartbeat_attempt"), self._dt("last_health"),
                        self.opt.store.get("last_closed"), self.opt.opts.report_hour)
        for job in jobs:
            try:
                if job == "heartbeat":
                    self.opt.store.put("last_heartbeat_attempt", now.isoformat())
                    self.opt.heartbeat()
                elif job == "health":
                    self.opt.health()
                elif job == "report":
                    self.opt.close_cycle()
            except Exception as e:  # noqa: BLE001
                log.exception("job %s failed", job)
                self.opt.store.event("job_error", f"{job}: {type(e).__name__}: {str(e)[:300]}")
                if job == "health":
                    self.opt.store.put("last_health", now.isoformat())
                if job == "report":  # avoid hot loop; retry after 30 min
                    self.opt.store.put("report_retry_after", (now + timedelta(minutes=30)).isoformat())
        return jobs

    def run(self) -> None:
        while not self.stop_evt.is_set():
            retry = self._dt("report_retry_after")
            if retry and self.opt.now() < retry:
                # only heartbeat/health while waiting for report retry
                try:
                    now = self.opt.now()
                    if (self._dt("last_heartbeat_attempt") is None
                            or now - self._dt("last_heartbeat_attempt") >= HEARTBEAT_EVERY):
                        self.opt.store.put("last_heartbeat_attempt", now.isoformat())
                        self.opt.heartbeat()
                    if (self._dt("last_health") is None
                            or now - self._dt("last_health") >= HEALTH_EVERY):
                        self.opt.health()
                except Exception:  # noqa: BLE001
                    log.exception("heartbeat/health failed")
            else:
                self.tick()
            self.stop_evt.wait(self.interval)
