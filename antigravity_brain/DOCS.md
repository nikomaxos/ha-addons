# 🧠 Antigravity Brain v3.4.0 — Pure CLI Host & Low-Token AI Gateway

[![Open Web UI](https://img.shields.io/badge/Open-Web%20UI-41BDF5?style=for-the-badge&logo=home-assistant&logoColor=white)](/api/hassio_ingress/3210f28f_antigravity_brain/)
[![Version](https://img.shields.io/badge/Version-3.4.0-blue?style=for-the-badge)](#)

---

## 🎯 Ρόλος Add-on (v3.4.0)

Το **Antigravity Brain** λειτουργεί αποκλειστικά ως **Multi-CLI Host & Low-Token AI Gateway** για όλο το Home Assistant (π.χ. **Kopanos HP Optimizer**, **JARVIS Hub**, Automations/Scripts). Δεν εκτελεί TTS, μουσική ή αναπαραγωγή φωνής.

### Φιλοξενούμενα CLIs (Persistent `/data/cli` + `/opt/cli`)
- **OpenAI Codex CLI** (`@openai/codex`)
- **Anthropic Claude Code CLI** (`@anthropic-ai/claude-code`)
- **Google Gemini CLI** (`@google/gemini-cli`)

---

## 🔑 Σύνδεση & Αναβαθμίσεις από το Ingress Web UI

1. Ανοίξτε το **Antigravity Brain** από το Home Assistant Sidebar ή από το **OPEN WEB UI** (Ingress) / Port `8000`.
2. **Σύνδεση CLIs (Ingress-Safe):**
   - **OpenAI Codex:** Πατήστε **`🔄 Start Login`** → αντιγράψτε τον 8-ψήφιο κωδικό και ανοίξτε το clickable link (`https://auth.openai.com/codex/device`) ή επικολλήστε API Key (`sk-...`).
   - **Google Gemini CLI:** Πατήστε **`🔄 Start Login`** → ανοίξτε το clickable Google OAuth link και επικολλήστε τον κωδικό (ή ολόκληρο το callback URL `http://localhost...?code=...`) στο πεδίο **Submit Code**, ή δώστε Gemini API Key (`AIza...`).
   - **Anthropic Claude CLI:** Πατήστε **`🔄 Start Login`** (`claude setup-token`) → ανοίξτε το clickable OAuth link και επικολλήστε τον κωδικό/token, ή δώστε `CLAUDE_CODE_OAUTH_TOKEN` / `ANTHROPIC_API_KEY`.
3. **⬆️ Upgrade CLI Versions:** Αναβαθμίζει όλα τα εγκατεστημένα NPM CLI πακέτα στο persistent `/data/cli`.
4. **🔄 Auto-Update Models:** Τραβάει δυναμικά τα νεότερα διαθέσιμα μοντέλα από Gemini, OpenAI και Anthropic APIs στο `/data/models_cache.json`.

---

## 🔌 Κύρια API Endpoints

- `GET /health` & `GET /api/status` — Κατάσταση CLIs, versions, auth, token budget και recent telemetry.
- `POST /api/cli/upgrade` & `GET /api/cli/versions` — Έλεγχος και upgrade CLI εκδόσεων.
- `GET /api/models` & `POST /api/models/refresh` — Κατάλογος & auto-update μοντέλων.
- `POST /api/v1/cli/run` — Εκτέλεση read-only ή εξουσιοδοτημένου CLI prompt (χρήση από JARVIS Hub / HA).
- `POST /api/v1/optimize/decide` — Ultra-compact JSON decision endpoint για HP & ΖΝΧ Optimizer (με ημερήσιο token budget guard).
- `POST /api/v1/optimize/review` — Περιοδική αξιολόγηση τακτικής (Safety > Comfort > Economy).
- `POST /v1/chat/completions` & `GET /v1/models` — OpenAI-compatible AI Gateway.
