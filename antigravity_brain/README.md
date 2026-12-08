# 🧠 Antigravity Brain v3.4.0 — Pure CLI Host & AI Gateway

[![Open Web UI](https://img.shields.io/badge/Open-Web%20UI-41BDF5?style=for-the-badge&logo=home-assistant&logoColor=white)](/api/hassio_ingress/3210f28f_antigravity_brain/)
[![Version](https://img.shields.io/badge/Version-3.4.0-blue?style=for-the-badge)](#)

Κεντρικός διακομιστής φιλοξενίας AI CLIs (**OpenAI Codex CLI**, **Anthropic Claude Code CLI**, **Google Gemini CLI**) και Low-Token AI Gateway (port `8000`) για το Home Assistant ecosystem (**Kopanos HP Optimizer**, **JARVIS Hub**, και Automations).

## Βασικά Χαρακτηριστικά v3.4.0
- **Pure CLI Host (Zero Voice / Zero TTS):** Ο φωνητικός βοηθός (`JARVIS Hub`) και τα υπόλοιπα add-ons καλούν το Brain ως εργαλείο/gateway.
- **Persistent CLI Upgrades:** Εγκατεστημένα στο `/opt/cli` + persistent upgrades στο `/data/cli` με το κουμπί **Upgrade CLI Versions**.
- **Dynamic 2026 Model Catalog + Auto-Update Models:** Gemini 4 (Hydrogen/Neon/Carbon/Argon), GPT-6/6.1 (Luna/Terra/Sol/Astra), Claude 5.5/4.6 (Haiku/Sonnet/Opus) με live refresh (`/api/models/refresh`).
- **Ingress-Safe Login Flows:** Clickable + copyable OAuth URLs, device codes, callback URL parsing & direct token entry για Codex, Google Gemini και Claude.
- **Low-Token HP + DHW Optimization Endpoints:** `/api/v1/optimize/decide` & `/api/v1/optimize/review` με daily token budget guard.

Αναλυτικές οδηγίες στο [DOCS.md](DOCS.md).
