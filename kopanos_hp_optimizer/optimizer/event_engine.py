"""Asynchronous Event-Driven Engine: HA WebSocket listener, Significance Filter, Hard Safety Veto & Tactic Review."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from .const import (
    ALL_AI_TUNABLE,
    COLD_FLOOR_LOCKED_PARAMS,
    E,
    SOLAR_MIN_TEMP,
    WATCHDOG_REASON,
    ZNX_TUNABLE_PARAMS,
    zone_for,
)
from .ha_client import WriteRejected, validate_helper_value
from .packet_builder import build_decision_packet, build_review_scorecard, _sf, _ss, _eeprom_budget

log = logging.getLogger(__name__)

WATCHED_ENTITIES = frozenset({
    E["freq"],
    E["t_out"],
    E["flow"],
    E["error"],
    E["room"],
    E["room_alt"],
    E["control_mode"],
    E["target"],
    E["eeprom"],
    E["defrost"],
    WATCHDOG_REASON,
    E["solar_temp"],
    E["boiler_temp"],
    E["znx_source"],
    E["znx_threeway"],
    E["znx_legionella_active"],
    E["solar_auto"],
    E["boiler_auto"],
})


class EventEngine:
    """Async HA WebSocket listener + low-token AI decision & periodic tactic review loop."""

    def __init__(
        self,
        opt: Any,
        brain_client: Any,
        ws_url: str = "ws://supervisor/core/websocket",
        token: str = "",
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.opt = opt
        self.brain = brain_client
        self.ws_url = ws_url
        self.token = token
        self.time_fn = time_fn

        self.states: Dict[str, dict] = {}
        self.ws_connected: bool = False
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()

        self._last_high_ts: float = -1e9
        self._last_med_ts: float = -1e9
        self._last_ev_ts: Dict[str, float] = {}
        self._comfort_drop_latched: bool = False
        self._in_flight: bool = False
        self._last_zone: Optional[str] = None
        self._applied_since_review: int = 0
        self._last_review_ts: float = self.time_fn()

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._run_thread, daemon=True, name="hp-opt-event-engine")
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _run_thread(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._ws_loop())
        except Exception as exc:  # noqa: BLE001
            log.warning("EventEngine loop stopped: %s", exc)
        finally:
            loop.close()

    async def _ws_loop(self) -> None:
        import websockets  # local import keeps lightweight test paths independent

        backoff = 2.0
        while not self._stop_evt.is_set():
            try:
                async with websockets.connect(self.ws_url, max_size=8 * 1024 * 1024, ping_interval=30) as ws:
                    auth_req = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                    if auth_req.get("type") == "auth_required":
                        await ws.send(json.dumps({"type": "auth", "access_token": self.token}))
                        auth_ok = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                        if auth_ok.get("type") != "auth_ok":
                            raise RuntimeError(f"HA WS auth failed: {auth_ok}")

                    self.ws_connected = True
                    backoff = 2.0
                    msg_id = 1

                    # Initial state snapshot
                    await ws.send(json.dumps({"id": msg_id, "type": "get_states"}))
                    msg_id += 1
                    # Subscribe state_changed and JARVIS bridge signals
                    sub_state_id = msg_id
                    await ws.send(json.dumps({"id": sub_state_id, "type": "subscribe_events", "event_type": "state_changed"}))
                    msg_id += 1
                    sub_sig_id = msg_id
                    await ws.send(json.dumps({"id": sub_sig_id, "type": "subscribe_events", "event_type": "kopanos_jarvis_hp_znx_signal"}))
                    msg_id += 1

                    while not self._stop_evt.is_set():
                        # Check periodic tactic review
                        interval_sec = max(1, int(getattr(self.opt.opts, "ai_review_interval_hours", 6))) * 3600
                        if self.time_fn() - self._last_review_ts >= interval_sec:
                            await asyncio.to_thread(self.run_tactic_review, False)

                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                        except asyncio.TimeoutError:
                            continue

                        pkt = json.loads(raw)
                        ptype = pkt.get("type")
                        if ptype == "result" and pkt.get("id") == 1 and pkt.get("success"):
                            rows = pkt.get("result") or []
                            with self._lock:
                                for st in rows:
                                    if isinstance(st, dict) and st.get("entity_id"):
                                        self.states[st["entity_id"]] = st
                                t_out = _sf(self.states, E["t_out"], 1)
                                self._last_zone = zone_for(t_out)
                        elif ptype == "event":
                            ev = pkt.get("event") or {}
                            ev_type = ev.get("event_type")
                            ev_data = ev.get("data") or {}
                            if ev_type == "state_changed":
                                eid = ev_data.get("entity_id")
                                new_st = ev_data.get("new_state")
                                old_st = ev_data.get("old_state")
                                if eid and isinstance(new_st, dict):
                                    with self._lock:
                                        self.states[eid] = new_st
                                    if eid in WATCHED_ENTITIES:
                                        await asyncio.to_thread(self.handle_state_change, eid, old_st, new_st)
                            elif ev_type == "kopanos_jarvis_hp_znx_signal":
                                await asyncio.to_thread(self.handle_jarvis_signal, ev_data)
            except Exception as exc:  # noqa: BLE001
                self.ws_connected = False
                log.warning("EventEngine WS reconnecting in %.0fs (%s)", backoff, type(exc).__name__)
                self._stop_evt.wait(backoff)
                backoff = min(60.0, backoff * 2.0)

    # ---------------------------------------------------------------- significance filtering
    def classify_state_change(
        self, eid: str, old_st: Optional[dict], new_st: dict, states: Optional[Mapping[str, dict]] = None
    ) -> Optional[Tuple[str, str]]:
        """Return (event_type, severity) or None if non-significant."""
        st_map = states if states is not None else self.states
        new_val = str((new_st or {}).get("state") or "").strip()
        old_val = str((old_st or {}).get("state") or "").strip() if old_st else ""
        if new_val in ("unknown", "unavailable", "") or new_val == old_val:
            return None

        if eid == WATCHDOG_REASON and new_val:
            return ("hp_watchdog_trip", "high")
        if eid == E["error"] and new_val.lower() not in ("no error", "none", "ok", "0", ""):
            return ("hp_error", "high")
        if eid == E["flow"]:
            flow = _sf(st_map, E["flow"], 1)
            freq = _sf(st_map, E["freq"], 1) or 0.0
            if flow is not None and flow < 11.0 and freq > 0:
                return ("hp_low_flow", "high")
        if eid == E["eeprom"]:
            ee = _sf(st_map, E["eeprom"], 1) or 0.0
            cap = _eeprom_budget(st_map)
            if ee >= 0.85 * cap:
                return ("hp_eeprom_near_cap", "high")

        # Medium priority operational shifts
        if eid == E["t_out"]:
            t_out = _sf(st_map, E["t_out"], 1)
            new_z = zone_for(t_out)
            if new_z and self._last_zone and new_z != self._last_zone:
                self._last_zone = new_z
                return ("hp_zone_shift", "med")
            if new_z and not self._last_zone:
                self._last_zone = new_z

        if eid in (E["room"], E["room_alt"]):
            if eid == E["room_alt"] and _sf(st_map, E["room"], 2) is not None:
                return None
            room = _sf(st_map, eid, 2)
            tgt = _sf(st_map, E["target"], 2)
            if room is not None and tgt is not None:
                if room >= tgt:
                    self._comfort_drop_latched = False
                    return None
                floor = round(tgt - 0.3, 2)
                if room <= floor and not self._comfort_drop_latched:
                    self._comfort_drop_latched = True
                    return ("hp_comfort_drop", "med")
            return None

        if eid in (E["znx_source"], E["znx_threeway"]):
            return ("znx_source_shift", "med")

        if eid == E["solar_temp"]:
            sol = _sf(st_map, E["solar_temp"], 1)
            s_min = _sf(st_map, SOLAR_MIN_TEMP, 1) or 42.0
            if sol is not None and abs(sol - s_min) <= 1.5:
                return ("znx_solar_threshold", "med")

        if eid == E["znx_legionella_active"] and new_val == "on":
            return ("znx_legionella_started", "med")

        return None

    def _cooldown_ok(self, sev: str, ev_type: Optional[str] = None) -> bool:
        now = self.time_fn()
        if sev == "high":
            return (now - self._last_high_ts) >= 300.0
        med_cd = max(5, int(getattr(self.opt.opts, "ai_decide_cooldown_min", 20))) * 60.0
        if (now - self._last_med_ts) < med_cd:
            return False
        if ev_type and ev_type != "hp_zone_shift":
            if (now - self._last_ev_ts.get(ev_type, -1e9)) < 900.0:
                return False
        return True

    def _mark_called(self, sev: str, ev_type: Optional[str] = None) -> None:
        now = self.time_fn()
        if sev == "high":
            self._last_high_ts = now
        else:
            self._last_med_ts = now
        if ev_type:
            self._last_ev_ts[ev_type] = now

    # ---------------------------------------------------------------- hard safety veto
    def apply_ai_changes(
        self,
        changes: Mapping[str, Any],
        states: Mapping[str, dict],
        reason: str,
    ) -> Tuple[Dict[str, Any], bool, str]:
        """Validate AI proposed changes against Hard Safety Veto and write only allowed helpers."""
        if not changes:
            return {}, False, ""

        if self.opt.is_manual_control_mode(states):
            return {}, True, "manual_control_mode"

        if self.opt.mode == "observe" or self.opt.paused:
            return {}, True, f"read-only ({'paused' if self.opt.paused else 'observe'})"

        ee = _sf(states, E["eeprom"], 1) or 0.0
        cap = _eeprom_budget(states)
        if ee >= 0.85 * cap:
            return {}, True, f"eeprom budget veto ({ee}/{cap})"

        leg_active = _ss(states, E["znx_legionella_active"], 8) == "on"
        t_out = _sf(states, E["t_out"], 1)
        if t_out is None:
            t_out = _sf(states, E["t_eff"], 1)
        applied: Dict[str, Any] = {}
        veto_notes = []

        for eid, val in changes.items():
            if eid not in ALL_AI_TUNABLE:
                veto_notes.append(f"non-tunable:{eid}")
                continue
            if t_out is not None and t_out <= 4.0 and eid in COLD_FLOOR_LOCKED_PARAMS:
                veto_notes.append(f"cold_floor_lock:{eid}")
                continue
            if leg_active and eid in ZNX_TUNABLE_PARAMS:
                veto_notes.append(f"legionella_lock:{eid}")
                continue
            if hasattr(self.opt.store, "ai_param_write_stats"):
                writes_today, age_sec = self.opt.store.ai_param_write_stats(eid)
                if writes_today >= 2:
                    veto_notes.append(f"param_daily_cap:{eid}")
                    continue
                if age_sec is not None and age_sec < 21600.0:
                    veto_notes.append(f"param_cooldown_6h:{eid}")
                    continue
            try:
                num_val = float(val)
            except (TypeError, ValueError):
                veto_notes.append(f"non-numeric:{eid}")
                continue
            try:
                _, _, _, norm_val = validate_helper_value(eid, num_val)
            except WriteRejected:
                veto_notes.append(f"invalid:{eid}")
                continue
            if self.opt.apply(eid, norm_val, f"AI: {reason[:80]}", sync_plan=True):
                applied[eid] = norm_val

        vetoed = bool(veto_notes) and not applied
        return applied, vetoed, ",".join(veto_notes)

    # ---------------------------------------------------------------- event handlers
    def handle_state_change(self, eid: str, old_st: Optional[dict], new_st: dict) -> Optional[dict]:
        with self._lock:
            res = self.classify_state_change(eid, old_st, new_st, self.states)
            if not res:
                return None
            ev_type, sev = res
            zone_shifted = ev_type == "hp_zone_shift"
            if not self._cooldown_ok(sev, ev_type):
                return None
            out = self._run_decision(ev_type=ev_type, sev=sev, mcp_ctx="")
            if zone_shifted and self._applied_since_review > 0:
                self.run_tactic_review(force=True)
            return out

    def handle_jarvis_signal(self, signal_data: Mapping[str, Any]) -> Optional[dict]:
        with self._lock:
            ev_type = str(signal_data.get("event_type") or "jarvis_signal")[:48]
            sev = str(signal_data.get("severity") or "med").lower()
            if sev not in ("high", "med", "low"):
                sev = "med"
            mcp_ctx = str(signal_data.get("mcp_summary") or "")[:350]
            if not self._cooldown_ok(sev, ev_type):
                return None
            # Refresh snapshot via HA REST if WS map is cold
            if not self.states:
                try:
                    for st in self.opt.ha.get_states():
                        if isinstance(st, dict) and st.get("entity_id"):
                            self.states[st["entity_id"]] = st
                except Exception:  # noqa: BLE001
                    pass
            return self._run_decision(ev_type=ev_type, sev=sev, mcp_ctx=mcp_ctx)

    def _run_decision(self, *, ev_type: str, sev: str, mcp_ctx: str) -> Optional[dict]:
        if self.opt.is_manual_control_mode(self.states):
            log.info("Manual/Pure-Curve control mode active; skipping AI decision %s", ev_type)
            return None

        if self._in_flight:
            log.info("AI decision already in-flight; skipping %s", ev_type)
            return None

        max_calls = int(getattr(self.opt.opts, "ai_max_calls_per_day", 24))
        if max_calls > 0 and self.opt.store.ai_calls_today() >= max_calls:
            log.info("AI daily call cap reached (%d); skipping %s", max_calls, ev_type)
            return None

        self._mark_called(sev, ev_type)
        packet = build_decision_packet(
            ev_type=ev_type,
            sev=sev,
            states=self.states,
            mode=self.opt.mode,
            zone=self.opt.store.get("zone") or self._last_zone,
            store=self.opt.store,
            mcp_ctx=mcp_ctx,
        )
        self._in_flight = True
        try:
            res = self.brain.decide(packet)
        finally:
            self._in_flight = False
        action = str(res.get("action") or "noop")
        changes = res.get("changes") if isinstance(res.get("changes"), dict) else {}
        reason = str(res.get("reason") or "")
        znx_hint = str(res.get("znx_hint") or "")
        conf = float(res.get("confidence") or 0.0)
        tot_tok = int((res.get("usage") or {}).get("total_tokens") or 0)

        applied: Dict[str, Any] = {}
        vetoed = False
        veto_reason = ""
        if action == "adjust" and changes:
            applied, vetoed, veto_reason = self.apply_ai_changes(changes, self.states, reason)
            if applied:
                self._applied_since_review += 1
        elif action == "pause" and self.opt.mode != "observe" and not self.opt.paused:
            self.opt.pause(f"AI Safety Pause: {reason[:120]}")

        self.opt.store.save_ai_decision(
            event_type=ev_type,
            severity=sev,
            action=action,
            changes=changes,
            applied=applied,
            znx_hint=znx_hint,
            reason=reason,
            confidence=conf,
            tokens_total=tot_tok,
            vetoed=vetoed,
            veto_reason=veto_reason,
        )
        summary = f"{action}: {reason[:90]}" + (" [VETO]" if vetoed else "")
        self.opt.store.put("last_ai_decision", {"text": summary, "ts": self.opt.now().isoformat(), "sev": sev})

        self._emit_decision_event({
            "kind": "decision",
            "event_type": ev_type,
            "severity": sev,
            "action": action,
            "applied": applied,
            "vetoed": vetoed,
            "veto_reason": veto_reason,
            "znx_hint": znx_hint,
            "reason": reason[:180],
            "tokens": tot_tok,
        })
        try:
            self.opt.publish_status()
        except Exception:  # noqa: BLE001
            pass

        if self._applied_since_review >= 4:
            self.run_tactic_review(force=True)
        return res

    def run_tactic_review(self, force: bool = False) -> Dict[str, Any]:
        with self._lock:
            if self.opt.is_manual_control_mode(self.states):
                return {"verdict": "keep", "skipped": True, "reason": "manual_control_mode"}

            now = self.time_fn()
            win_h = max(0.5, (now - self._last_review_ts) / 3600.0)
            if not force and win_h < 0.25:
                return {"verdict": "keep", "skipped": True}

            max_calls = int(getattr(self.opt.opts, "ai_max_calls_per_day", 24))
            if not force and max_calls > 0 and self.opt.store.ai_calls_today() >= max_calls:
                return {"verdict": "keep", "skipped": True, "reason": "daily_cap"}

            if not self.states:
                try:
                    for st in self.opt.ha.get_states():
                        if isinstance(st, dict) and st.get("entity_id"):
                            self.states[st["entity_id"]] = st
                except Exception:  # noqa: BLE001
                    pass

            scorecard = build_review_scorecard(
                window_hours=win_h,
                states=self.states,
                mode=self.opt.mode,
                zone=self.opt.store.get("zone") or self._last_zone,
                store=self.opt.store,
                kwh_per_hdd_7d=self.opt.kwh_per_hdd_7d(),
            )
            res = self.brain.review(scorecard)
            verdict = str(res.get("verdict") or "keep")
            score = int(res.get("score") if res.get("score") is not None else 75)
            changes = res.get("changes") if isinstance(res.get("changes"), dict) else {}
            notes = str(res.get("tactic_notes") or "")
            tot_tok = int((res.get("usage") or {}).get("total_tokens") or 0)

            applied: Dict[str, Any] = {}
            if verdict == "tune" and changes:
                applied, _, _ = self.apply_ai_changes(changes, self.states, f"Review tune: {notes[:60]}")
            elif verdict == "pause" and self.opt.mode != "observe" and not self.opt.paused:
                self.opt.pause(f"AI Review Pause: {notes[:120]}")
            elif verdict == "rollback_last" and self.opt.mode != "observe":
                self.opt.rollback()

            self._last_review_ts = now
            self._applied_since_review = 0

            self.opt.store.save_tactic_review(
                window_hours=win_h,
                verdict=verdict,
                score=score,
                changes=changes,
                applied=applied,
                tactic_notes=notes,
                tokens_total=tot_tok,
            )
            self.opt.store.put("last_tactic_review", {
                "score": score,
                "verdict": verdict,
                "notes": notes[:160],
                "ts": self.opt.now().isoformat(),
            })
            self._emit_decision_event({
                "kind": "review",
                "event_type": "tactic_review",
                "severity": "high" if verdict in ("pause", "rollback_last") else "med",
                "action": verdict,
                "score": score,
                "applied": applied,
                "reason": notes[:180],
                "tokens": tot_tok,
            })
            try:
                self.opt.publish_status()
            except Exception:  # noqa: BLE001
                pass
            return res

    def _emit_decision_event(self, payload: Dict[str, Any]) -> None:
        try:
            self.opt.ha.fire_event("kopanos_hp_opt_decision", payload)
        except Exception as exc:  # noqa: BLE001
            log.debug("fire_event skipped: %s", exc)
