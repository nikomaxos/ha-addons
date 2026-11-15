# Changelog

## 0.2.3
- Added `button.hp_opt_resume` MQTT discovery entity and wired `resume` command with idempotency guard.
- Added `TUNED_INCUMBENT_DEFAULTS` with `PUMP_DUTY = 112.0` (preserving factory-safe `SAFE_DEFAULTS` 150.0 on rollback).
- Implemented `replan_active_cycle()` on resume: replans current open cycle without re-closing or re-evaluating closed cycles.
- Added pause guard in Phase I: prevents advancing campaign phase on a paused cycle.
- Preserves Phase I tuned `hp_ramp_multiplier` into Phase II tuner state.

## 0.2.2
- Remote TTS default updated to `tts.google_ai_tts` with voice `laomedeia`.
- Auto-normalization for `llm_brain_url`: endpoints ending with `/v1` or `/v1/` automatically append `/chat/completions`.
- Pre-TTS Bluetooth speaker A2DP profile switch (`shell_command.lva_bt_set_profile_a2dp`) for high-fidelity speech delivery.
- Enhanced natural Greek fallback wording eliminating robotic pause fragments (`"παύση μέχρι συνέχιση."`).

## 0.2.1
- Helper allowlist updates for `input_number.hp_space_heat_pump_duty` and autotune ladders.
- Autonomous Phase I campaign progression (`fixes` -> `quiet` -> `ramp` -> `tuned`) with daily 24h KPI safety checks (H62/H75, watchdog trips, minimum flow, EEPROM writes budget, comfort).
- Dynamic tuning of `input_number.hp_ramp_multiplier` upon entering `tuned` based on room start frequency and comfort.
- Autonomous seamless transition to Phase II (`autotune` / `ab_test`) upon completing the `tuned` cycle.
- Restored `input_select.hp_ultra_low_phase` to helper allowlist with dedicated `campaign` mode.

## 0.1.0
- Initial release: KPI engine, A/B experiment (OLS, 90% CI), per-zone tuner, scheduler (cycle close at report_hour,
  health 6h, heartbeat 5'), MQTT discovery (hp_opt_*), notifier (+ remote TTS interface), reporter (+ LLM wording
  with deterministic fallback), ingress dashboard, SQLite storage. Default mode: observe.
