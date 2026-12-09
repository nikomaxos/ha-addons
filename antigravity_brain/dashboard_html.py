"""Ingress Web Dashboard HTML Generator for Antigravity Brain v3.5.0 (CLI Host, Web Terminal & AI Gateway)."""


def get_dashboard_html() -> str:
    return """<!DOCTYPE html>
<html lang="el">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Antigravity Brain v3.5.0 · CLI Host, Web Terminal &amp; AI Gateway</title>
  <style>
    :root {
      --bg: #0b1120;
      --card-bg: #162033;
      --card-border: #28354d;
      --text: #f8fafc;
      --text-muted: #94a3b8;
      --primary: #3b82f6;
      --primary-hover: #2563eb;
      --success: #10b981;
      --warning: #f59e0b;
      --error: #ef4444;
      --purple: #8b5cf6;
      --code-bg: #080d1a;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
    body { background: var(--bg); color: var(--text); padding: 20px; line-height: 1.5; }
    .container { max-width: 1120px; margin: 0 auto; }
    header { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid var(--card-border); }
    .logo-area { display: flex; align-items: center; gap: 12px; }
    .logo-icon { font-size: 30px; }
    h1 { font-size: 21px; font-weight: 700; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }

    .badge { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 9999px; font-size: 11px; font-weight: 700; text-transform: uppercase; }
    .badge-success { background: rgba(16, 185, 129, 0.16); color: var(--success); border: 1px solid rgba(16, 185, 129, 0.35); }
    .badge-warning { background: rgba(245, 158, 11, 0.16); color: var(--warning); border: 1px solid rgba(245, 158, 11, 0.35); }
    .badge-error { background: rgba(239, 68, 68, 0.16); color: var(--error); border: 1px solid rgba(239, 68, 68, 0.35); }
    .badge-info { background: rgba(59, 130, 246, 0.16); color: #60a5fa; border: 1px solid rgba(59, 130, 246, 0.35); }

    .section-title { font-size: 15px; font-weight: 700; margin: 22px 0 12px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
    .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 16px; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; }
    .card { background: var(--card-bg); border: 1px solid var(--card-border); border-radius: 12px; padding: 18px; }
    .card-title { font-size: 15px; font-weight: 600; margin-bottom: 10px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }

    .btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 8px 13px; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; text-decoration: none; border: none; transition: 0.15s ease; }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-primary { background: var(--primary); color: #fff; }
    .btn-primary:hover { background: var(--primary-hover); }
    .btn-warning { background: var(--warning); color: #000; }
    .btn-success { background: var(--success); color: #fff; }
    .btn-purple { background: var(--purple); color: #fff; }
    .btn-outline { background: transparent; border: 1px solid var(--card-border); color: var(--text); }
    .btn-outline:hover { background: rgba(255,255,255,0.06); }
    .btn-danger-outline { background: transparent; border: 1px solid rgba(239, 68, 68, 0.45); color: #fca5a5; }
    .btn-sm { padding: 6px 10px; font-size: 12px; }

    .cli-meta { font-size: 12px; color: var(--text-muted); margin-bottom: 10px; display: flex; justify-content: space-between; gap: 8px; }
    .cli-auth-box { background: rgba(8, 13, 26, 0.72); border: 1px solid var(--card-border); border-radius: 10px; padding: 12px; margin-top: 12px; }
    .code-display { font-family: monospace; font-size: 22px; font-weight: 700; background: var(--code-bg); padding: 8px 14px; border-radius: 8px; border: 1px dashed var(--warning); letter-spacing: 2px; color: #fbbf24; text-align: center; margin: 8px 0; }
    .url-box { font-family: monospace; font-size: 11px; background: var(--code-bg); border: 1px solid var(--card-border); padding: 7px 9px; border-radius: 6px; color: #93c5fd; word-break: break-all; margin: 6px 0; max-height: 74px; overflow-y: auto; }
    .err-box { background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.35); color: #fecaca; padding: 8px 10px; border-radius: 8px; font-size: 12px; margin-top: 10px; word-break: break-word; }
    .input-field { width: 100%; padding: 9px 12px; background: var(--code-bg); border: 1px solid var(--card-border); color: white; border-radius: 8px; font-family: monospace; font-size: 13px; margin: 6px 0; }
    .input-field:focus { outline: none; border-color: var(--primary); }

    .progress-bar { width: 100%; height: 10px; background: var(--code-bg); border-radius: 999px; overflow: hidden; border: 1px solid var(--card-border); margin: 8px 0; }
    .progress-fill { height: 100%; background: linear-gradient(90deg, var(--success), var(--primary)); transition: width 0.3s ease; }

    .log-box { background: var(--code-bg); border: 1px solid var(--card-border); border-radius: 8px; padding: 10px 12px; font-family: monospace; font-size: 12px; color: #cbd5e1; white-space: pre-wrap; max-height: 180px; overflow-y: auto; margin-top: 10px; }
    .req-item { border-bottom: 1px solid var(--card-border); padding: 10px 0; font-size: 13px; }
    .req-item:last-child { border-bottom: none; }
    .toast { position: fixed; bottom: 20px; right: 20px; background: var(--success); color: white; padding: 10px 16px; border-radius: 8px; font-size: 13px; font-weight: 600; opacity: 0; transition: opacity 0.25s ease; pointer-events: none; z-index: 200; }
    .toast.show { opacity: 1; }

    /* Interactive CLI Terminal Window */
    .term-card { background: #070b14; border: 1px solid #2b3a55; border-radius: 14px; overflow: hidden; margin-bottom: 20px; box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45); }
    .term-chrome { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; padding: 10px 14px; background: #0f172a; border-bottom: 1px solid #1e293b; }
    .term-dots { display: flex; align-items: center; gap: 7px; }
    .term-dot { width: 11px; height: 11px; border-radius: 50%; display: inline-block; }
    .term-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 10px 14px; background: #0c1322; border-bottom: 1px solid #1e293b; }
    .term-select { padding: 5px 9px; background: #080d1a; border: 1px solid #28354d; color: #e2e8f0; border-radius: 7px; font-size: 12px; font-family: monospace; }
    .term-output { min-height: 360px; max-height: 620px; overflow-y: auto; resize: vertical; padding: 14px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 13px; line-height: 1.55; color: #e2e8f0; background: #050911; }
    .term-entry { margin-bottom: 14px; padding-bottom: 10px; border-bottom: 1px dashed rgba(148, 163, 184, 0.16); }
    .term-entry:last-child { border-bottom: none; margin-bottom: 0; }
    .term-meta { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; font-size: 11px; color: #94a3b8; margin-bottom: 4px; }
    .term-prompt { color: #38bdf8; font-weight: 700; }
    .term-role-assistant { color: #34d399; font-weight: 700; }
    .term-role-error { color: #f87171; font-weight: 700; }
    .term-body { white-space: pre-wrap; word-break: break-word; font-family: inherit; margin-top: 3px; }
    .term-mem-pill { display: inline-block; font-size: 11px; padding: 2px 8px; border-radius: 999px; background: rgba(139, 92, 246, 0.18); color: #c4b5fd; border: 1px solid rgba(139, 92, 246, 0.35); margin-top: 5px; margin-right: 5px; }
    .term-chips { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 14px; background: #0a101d; border-top: 1px solid #1e293b; }
    .term-chip { background: rgba(59, 130, 246, 0.12); color: #93c5fd; border: 1px solid rgba(59, 130, 246, 0.3); border-radius: 999px; padding: 3px 10px; font-size: 11px; font-family: monospace; cursor: pointer; }
    .term-chip:hover { background: rgba(59, 130, 246, 0.25); }
    .term-input-row { display: flex; gap: 10px; align-items: flex-end; padding: 12px 14px; background: #0f172a; border-top: 1px solid #1e293b; }
    .term-textarea { flex: 1; min-height: 44px; max-height: 140px; resize: vertical; padding: 10px 12px; background: #060a13; border: 1px solid #2b3a55; color: #f8fafc; border-radius: 8px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 13px; line-height: 1.45; }
    .term-textarea:focus { outline: none; border-color: var(--primary); }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="logo-area">
        <span class="logo-icon">🧠</span>
        <div>
          <h1>Antigravity Brain <span style="font-size: 13px; color: var(--text-muted); font-weight: 500;">v3.5.0</span></h1>
          <p style="font-size: 12px; color: var(--text-muted);">Multi-CLI Host (Codex · Claude · Gemini), Interactive Web Terminal &amp; Shared MCP Long-Term Memory</p>
        </div>
      </div>
      <div class="toolbar">
        <button id="btn-upgrade-clis" class="btn btn-purple" onclick="upgradeAllCLIs()">⬆️ Upgrade CLI Versions</button>
        <button id="btn-refresh-models" class="btn btn-primary" onclick="refreshModels()">🔄 Auto-Update Models</button>
        <span id="system-badge" class="badge badge-success">Online</span>
      </div>
    </header>

    <div id="action-log-card" class="card" style="display: none; margin-bottom: 18px;">
      <div class="card-title">
        <span id="action-log-title">Κατάσταση Ενημέρωσης</span>
        <button class="btn btn-outline btn-sm" onclick="document.getElementById('action-log-card').style.display='none'">Κλείσιμο</button>
      </div>
      <div id="action-log-body" class="log-box"></div>
    </div>

    <!-- CLI CARDS -->
    <div class="section-title">
      <span>🔌 Hosted AI CLIs (Εκδόσεις &amp; Συνδέσεις)</span>
      <span style="font-size: 12px; font-weight: normal; color: var(--text-muted);">Ingress-safe σύνδεση: ανοίξτε το link σε νέα καρτέλα ή αντιγράψτε το URL</span>
    </div>

    <div class="grid-3">
      <!-- CODEX CLI -->
      <div class="card" id="card-codex">
        <div class="card-title">
          <span>⚙️ OpenAI Codex CLI</span>
          <span id="codex-badge" class="badge badge-warning">Έλεγχος...</span>
        </div>
        <div class="cli-meta">
          <span>Έκδοση: <strong id="codex-ver">—</strong></span>
          <span id="codex-src" class="badge badge-info">—</span>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap;">
          <button id="btn-codex-start" class="btn btn-warning btn-sm" onclick="startAuth('codex')">🔑 Σύνδεση</button>
          <button class="btn btn-outline btn-sm" onclick="testCli('codex')">🧪 Test</button>
          <button class="btn btn-danger-outline btn-sm" onclick="logoutCli('codex')">Αποσύνδεση</button>
        </div>
        <div id="codex-pending" class="cli-auth-box" style="display: none;">
          <div style="font-size: 12px; color: var(--warning); font-weight: 600;">OpenAI Device Auth:</div>
          <div id="codex-code" class="code-display">----</div>
          <div id="codex-url-box" class="url-box">https://auth.openai.com/codex/device</div>
          <div style="display: flex; gap: 6px; flex-wrap: wrap;">
            <a id="codex-link" href="https://auth.openai.com/codex/device" target="_blank" rel="noopener noreferrer" class="btn btn-warning btn-sm" style="flex: 1;">🚀 Άνοιγμα</a>
            <button class="btn btn-outline btn-sm" onclick="copyText(currentAuthUrls.codex || 'https://auth.openai.com/codex/device', 'URL')">📋 Αντιγραφή URL</button>
            <button class="btn btn-outline btn-sm" onclick="copyText(currentCodexCode, 'Κωδικός')">📋 Κωδικός</button>
          </div>
          <div style="margin-top: 6px; font-size: 11px; color: var(--text-muted); display: flex; justify-content: space-between;">
            <span>Υπολειπόμενος χρόνος:</span>
            <span id="codex-timer" style="font-family: monospace; color: #fbbf24;">15:00</span>
          </div>
        </div>
        <details style="margin-top: 10px; font-size: 12px; color: var(--text-muted);">
          <summary style="cursor: pointer;">Ή εισαγωγή OpenAI API Key</summary>
          <input id="codex-token-input" type="password" class="input-field" placeholder="sk-...">
          <button class="btn btn-outline btn-sm" style="width: 100%;" onclick="submitToken('codex')">Αποθήκευση Key</button>
        </details>
        <div id="codex-err" class="err-box" style="display: none;"></div>
      </div>

      <!-- GOOGLE GEMINI CLI -->
      <div class="card" id="card-gemini">
        <div class="card-title">
          <span>🌐 Google Gemini CLI</span>
          <span id="gemini-badge" class="badge badge-warning">Έλεγχος...</span>
        </div>
        <div class="cli-meta">
          <span>Έκδοση: <strong id="gemini-ver">—</strong></span>
          <span id="gemini-src" class="badge badge-info">—</span>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap;">
          <button id="btn-gemini-start" class="btn btn-primary btn-sm" onclick="startAuth('gemini')">🔑 Σύνδεση με Google</button>
          <button class="btn btn-outline btn-sm" onclick="testCli('gemini')">🧪 Test</button>
          <button class="btn btn-danger-outline btn-sm" onclick="logoutCli('gemini')">Αποσύνδεση</button>
        </div>
        <div id="gemini-pending" class="cli-auth-box" style="display: none;">
          <div style="font-size: 12px; color: #60a5fa; font-weight: 600;">Google OAuth Σύνδεση:</div>
          <div id="gemini-url-box" class="url-box">Αναμονή συνδέσμου...</div>
          <div style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px;">
            <a id="gemini-link" href="#" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm" style="flex: 1;">🚀 Άνοιγμα Google</a>
            <button class="btn btn-outline btn-sm" onclick="copyText(currentAuthUrls.gemini, 'Google URL')">📋 Αντιγραφή URL</button>
          </div>
          <input id="gemini-code-input" type="text" class="input-field" placeholder="Επικολλήστε code ή callback URL">
          <button class="btn btn-success btn-sm" style="width: 100%;" onclick="submitCode('gemini')">✅ Υποβολή Κωδικού</button>
          <div style="margin-top: 6px; font-size: 11px; color: var(--text-muted); display: flex; justify-content: space-between;">
            <span>Υπολειπόμενος χρόνος:</span>
            <span id="gemini-timer" style="font-family: monospace; color: #fbbf24;">05:00</span>
          </div>
        </div>
        <details style="margin-top: 10px; font-size: 12px; color: var(--text-muted);">
          <summary style="cursor: pointer;">Ή εισαγωγή Gemini API Key</summary>
          <input id="gemini-token-input" type="password" class="input-field" placeholder="AIza...">
          <button class="btn btn-outline btn-sm" style="width: 100%;" onclick="submitToken('gemini')">Αποθήκευση Key</button>
        </details>
        <div id="gemini-err" class="err-box" style="display: none;"></div>
      </div>

      <!-- ANTHROPIC CLAUDE CLI -->
      <div class="card" id="card-claude">
        <div class="card-title">
          <span>🟣 Anthropic Claude CLI</span>
          <span id="claude-badge" class="badge badge-warning">Έλεγχος...</span>
        </div>
        <div class="cli-meta">
          <span>Έκδοση: <strong id="claude-ver">—</strong></span>
          <span id="claude-src" class="badge badge-info">—</span>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap;">
          <button id="btn-claude-start" class="btn btn-purple btn-sm" onclick="startAuth('claude')">🔑 Σύνδεση Claude</button>
          <button class="btn btn-outline btn-sm" onclick="testCli('claude')">🧪 Test</button>
          <button class="btn btn-danger-outline btn-sm" onclick="logoutCli('claude')">Αποσύνδεση</button>
        </div>
        <div id="claude-pending" class="cli-auth-box" style="display: none;">
          <div style="font-size: 12px; color: #c4b5fd; font-weight: 600;">Claude OAuth / Setup-Token:</div>
          <div id="claude-url-box" class="url-box">Αναμονή συνδέσμου...</div>
          <div style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px;">
            <a id="claude-link" href="#" target="_blank" rel="noopener noreferrer" class="btn btn-purple btn-sm" style="flex: 1;">🚀 Άνοιγμα Claude</a>
            <button class="btn btn-outline btn-sm" onclick="copyText(currentAuthUrls.claude, 'Claude URL')">📋 Αντιγραφή URL</button>
          </div>
          <input id="claude-code-input" type="text" class="input-field" placeholder="Επικολλήστε code ή callback URL">
          <button class="btn btn-success btn-sm" style="width: 100%;" onclick="submitCode('claude')">✅ Υποβολή Κωδικού</button>
          <div style="margin-top: 6px; font-size: 11px; color: var(--text-muted); display: flex; justify-content: space-between;">
            <span>Υπολειπόμενος χρόνος:</span>
            <span id="claude-timer" style="font-family: monospace; color: #fbbf24;">05:00</span>
          </div>
        </div>
        <details style="margin-top: 10px; font-size: 12px; color: var(--text-muted);">
          <summary style="cursor: pointer;">Ή επικόλληση Token / API Key</summary>
          <input id="claude-token-input" type="password" class="input-field" placeholder="sk-ant-oat01-... ή sk-ant-api03-...">
          <button class="btn btn-outline btn-sm" style="width: 100%;" onclick="submitToken('claude')">Αποθήκευση Token</button>
        </details>
        <div id="claude-err" class="err-box" style="display: none;"></div>
      </div>
    </div>

    <!-- INTERACTIVE CLI CHAT TERMINAL -->
    <div class="section-title">
      <span>💻 Interactive CLI Chat Terminal (Codex · Claude · Gemini + MCP Memory)</span>
      <span style="font-size: 12px; font-weight: normal; color: var(--text-muted);">Enter = Αποστολή · Shift+Enter = Νέα γραμμή · ↑/↓ = Ιστορικό · Ctrl+L = Καθαρισμός</span>
    </div>

    <div class="term-card">
      <div class="term-chrome">
        <div class="term-dots">
          <span class="term-dot" style="background:#ef4444;"></span>
          <span class="term-dot" style="background:#f59e0b;"></span>
          <span class="term-dot" style="background:#10b981;"></span>
          <span style="margin-left:8px;font-family:monospace;font-size:12px;color:#cbd5e1;font-weight:700;">nick@antigravity-brain:~/cli-terminal</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span id="term-mcp-badge" class="badge badge-warning">🧠 MCP Memory: Έλεγχος...</span>
          <span id="term-running-timer" style="display:none;font-family:monospace;font-size:12px;color:#fbbf24;">⏳ 0.0s</span>
        </div>
      </div>

      <div class="term-toolbar">
        <label style="font-size:11px;color:#94a3b8;">CLI:</label>
        <select id="term-cli" class="term-select" onchange="populateTermModels()">
          <option value="gemini" selected>gemini</option>
          <option value="codex">codex</option>
          <option value="claude">claude</option>
          <option value="auto">auto</option>
        </select>

        <label style="font-size:11px;color:#94a3b8;">Model:</label>
        <select id="term-model" class="term-select"></select>

        <label style="font-size:11px;color:#94a3b8;">Effort:</label>
        <select id="term-effort" class="term-select">
          <option value="low" selected>low</option>
          <option value="medium">medium</option>
          <option value="high">high</option>
          <option value="xhigh">xhigh</option>
        </select>

        <button id="term-mode-btn" class="btn btn-outline btn-sm" onclick="toggleTermMode()" title="Εναλλαγή Read-Only / Full">🔒 Read-Only</button>

        <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;color:#cbd5e1;cursor:pointer;margin-left:4px;">
          <input id="term-use-memory" type="checkbox" checked> 🧠 MCP Memory
        </label>

        <div style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap;">
          <button class="btn btn-outline btn-sm" onclick="sendQuickCommand('/memories')">🧠 Memories</button>
          <button class="btn btn-outline btn-sm" onclick="clearTerminalSession()">🧹 Clear</button>
          <button id="term-stop-btn" class="btn btn-danger-outline btn-sm" onclick="abortTerminalTurn()" disabled>⏹ Stop</button>
        </div>
      </div>

      <div id="term-output" class="term-output"></div>

      <div class="term-chips">
        <button class="term-chip" onclick="sendQuickCommand('/help')">/help</button>
        <button class="term-chip" onclick="sendQuickCommand('/memories')">/memories</button>
        <button class="term-chip" onclick="prefillTerminal('/remember ')">/remember ...</button>
        <button class="term-chip" onclick="prefillTerminal('/recall ')">/recall ...</button>
        <button class="term-chip" onclick="sendQuickCommand('/status')">/status</button>
        <button class="term-chip" onclick="clearTerminalSession()">/clear</button>
      </div>

      <div class="term-input-row">
        <textarea id="term-input" class="term-textarea" rows="2" placeholder="Γράψτε εντολή ή μήνυμα προς το επιλεγμένο CLI (π.χ. /memories, /remember ..., ή ερώτηση)..."></textarea>
        <button id="term-send-btn" class="btn btn-primary" onclick="sendTerminalMessage()">▶ Αποστολή</button>
      </div>
    </div>

    <!-- GATEWAY ROUTING & TOKEN BUDGET -->
    <div class="section-title">
      <span>🧭 Δρομολόγηση Gateway &amp; Κατάλογος Μοντέλων</span>
      <span id="models-updated-label" style="font-size: 12px; font-weight: normal; color: var(--text-muted);">Φόρτωση μοντέλων...</span>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-title"><span>⚡ Προεπιλογή Gateway (/v1/chat/completions)</span></div>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
          <div>
            <label style="font-size: 12px; color: var(--text-muted);">Provider:</label>
            <select id="gw-provider" class="input-field" onchange="populateModelsFor('gw-provider', 'gw-model')"></select>
          </div>
          <div>
            <label style="font-size: 12px; color: var(--text-muted);">Model:</label>
            <select id="gw-model" class="input-field"></select>
          </div>
          <div>
            <label style="font-size: 12px; color: var(--text-muted);">Thinking / Effort:</label>
            <select id="gw-thinking" class="input-field">
              <option value="none">none</option>
              <option value="low">low</option>
              <option value="medium">medium</option>
              <option value="high">high</option>
              <option value="xhigh">xhigh</option>
            </select>
          </div>
          <div>
            <label style="font-size: 12px; color: var(--text-muted);">Daily Token Budget:</label>
            <input id="gw-budget" type="number" class="input-field" min="1000" step="5000">
          </div>
        </div>
        <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; margin-top: 6px;">
          <div>
            <label style="font-size: 12px; color: var(--text-muted);">Optimizer Provider:</label>
            <select id="opt-provider" class="input-field" onchange="populateModelsFor('opt-provider', 'opt-model', true)"></select>
          </div>
          <div>
            <label style="font-size: 12px; color: var(--text-muted);">Optimizer Model:</label>
            <select id="opt-model" class="input-field"></select>
          </div>
          <div>
            <label style="font-size: 12px; color: var(--text-muted);">Optimizer Thinking:</label>
            <select id="opt-thinking" class="input-field">
              <option value="none">none</option>
              <option value="low">low</option>
              <option value="medium">medium</option>
              <option value="high">high</option>
            </select>
          </div>
        </div>
        <button class="btn btn-primary" style="width: 100%; margin-top: 8px;" onclick="saveGatewaySettings()">💾 Αποθήκευση Ρυθμίσεων Gateway</button>
        <div id="gw-save-msg" style="display: none; color: var(--success); font-size: 12px; margin-top: 8px;">✅ Αποθηκεύτηκε επιτυχώς!</div>
      </div>

      <div class="card">
        <div class="card-title">
          <span>📊 Minimal-Token Telemetry &amp; Budget</span>
          <span id="budget-pct-badge" class="badge badge-success">0%</span>
        </div>
        <div class="progress-bar"><div id="budget-bar" class="progress-fill" style="width: 0%;"></div></div>
        <div class="cli-meta">
          <span>Σημερινά Tokens: <strong id="usage-tokens">0</strong></span>
          <span>Όριο: <strong id="usage-limit">250000</strong></span>
        </div>
        <div class="cli-meta">
          <span>Αιτήματα Optimizer (/decide + /review):</span>
          <strong id="usage-opt-calls">0</strong>
        </div>
        <div class="cli-meta">
          <span>Εκτελέσεις CLIs (/api/v1/cli/run):</span>
          <strong id="usage-cli-calls">0</strong>
        </div>
        <div style="margin-top: 12px; font-size: 12px; color: var(--text-muted);">
          <strong>Ενεργά Endpoints:</strong><br>
          <code>POST /v1/chat/completions</code> · <code>POST /api/v1/cli/run</code><br>
          <code>POST /api/terminal/chat/stream</code> · <code>POST /api/v1/optimize/decide</code>
        </div>
      </div>
    </div>

    <!-- SHARED LONG-TERM MEMORY MCP CARD -->
    <div class="section-title">
      <span>🧠 Κοινή Μακροπρόθεσμη Μνήμη (JARVIS MCP Server)</span>
      <span id="mem-card-status" style="font-size: 12px; font-weight: normal; color: var(--text-muted);">Συγχρονίζει Brain CLIs + JARVIS Hub</span>
    </div>
    <div class="card">
      <div style="display: grid; grid-template-columns: 2fr 1.5fr 1fr; gap: 10px;">
        <div>
          <label style="font-size: 12px; color: var(--text-muted);">JARVIS MCP URL:</label>
          <input id="mem-url" type="text" class="input-field" placeholder="http://local-jarvis-hub:8098/mcp">
        </div>
        <div>
          <label style="font-size: 12px; color: var(--text-muted);">MCP Bearer Token (προαιρετικό αν ήδη ορίστηκε):</label>
          <input id="mem-token" type="password" class="input-field" placeholder="Επικόλληση νέου token για αλλαγή">
        </div>
        <div>
          <label style="font-size: 12px; color: var(--text-muted);">Project Namespace:</label>
          <input id="mem-project" type="text" class="input-field" placeholder="kopanos-home">
        </div>
      </div>
      <div style="display: flex; gap: 10px; flex-wrap: wrap; margin-top: 8px;">
        <button class="btn btn-outline btn-sm" onclick="testMemoryMcp()">🔍 Δοκιμή MCP</button>
        <button class="btn btn-purple btn-sm" onclick="saveMemorySettings()">💾 Αποθήκευση &amp; Sync CLIs</button>
        <span id="mem-save-msg" style="font-size: 12px; color: var(--success); align-self: center; display: none;">✅ Συγχρονίστηκε!</span>
      </div>
    </div>

    <!-- RECENT REQUESTS -->
    <div class="section-title">
      <span>📋 Πρόσφατες Εκτελέσεις Gateway / Optimizer / CLI</span>
      <button class="btn btn-outline btn-sm" onclick="fetchStatus()">Ανανέωση</button>
    </div>
    <div class="card" id="recent-list">
      <p style="font-size: 13px; color: var(--text-muted);">Καμία πρόσφατη εκτέλεση ακόμη.</p>
    </div>
  </div>

  <div id="toast" class="toast">OK</div>

  <script>
    let modelsCatalog = { providers: {} };
    let settingsLoaded = false;
    let currentCodexCode = "";
    let currentAuthUrls = { codex: "", gemini: "", claude: "" };
    let timers = { codex: 0, gemini: 0, claude: 0 };
    let termReadOnly = true;
    let termBusy = false;
    let termElapsedTimer = null;
    let termStartedAt = 0;
    let termHistory = [];
    let termHistoryIdx = -1;
    let termSessionId = localStorage.getItem("agy_brain_term_session_id");
    if (!termSessionId) {
      termSessionId = "term-" + Math.random().toString(36).slice(2, 10);
      localStorage.setItem("agy_brain_term_session_id", termSessionId);
    }
    let memSettingsLoaded = false;

    const PROVIDERS = [
      { id: "gemini_api", name: "Google Gemini API" },
      { id: "openai_api", name: "OpenAI API" },
      { id: "anthropic_api", name: "Anthropic Claude API" },
      { id: "codex_cli", name: "OpenAI Codex CLI" },
      { id: "claude_cli", name: "Anthropic Claude CLI" },
      { id: "gemini_cli", name: "Google Gemini CLI" }
    ];

    function initProviderSelects() {
      const gw = document.getElementById("gw-provider");
      const opt = document.getElementById("opt-provider");
      gw.innerHTML = PROVIDERS.map(p => `<option value="${p.id}">${p.name}</option>`).join("");
      opt.innerHTML = `<option value="auto">Auto (Ελάχιστο Κόστος / Διαθέσιμο)</option>` +
        PROVIDERS.map(p => `<option value="${p.id}">${p.name}</option>`).join("");
    }

    function populateModelsFor(provSelId, modelSelId, allowAuto = false, selectedModel = "") {
      const prov = document.getElementById(provSelId).value;
      const sel = document.getElementById(modelSelId);
      const list = (modelsCatalog.providers && modelsCatalog.providers[prov]) || [];
      let html = allowAuto ? `<option value="auto">auto (Προτεινόμενο)</option>` : "";
      html += list.map(m => `<option value="${m.id}">${m.name || m.id}</option>`).join("");
      if (!html) html = `<option value="auto">auto</option>`;
      sel.innerHTML = html;
      if (selectedModel) {
        const has = Array.from(sel.options).some(o => o.value === selectedModel);
        if (!has) {
          const extra = document.createElement("option");
          extra.value = selectedModel;
          extra.textContent = selectedModel;
          sel.appendChild(extra);
        }
        sel.value = selectedModel;
      }
    }

    function showToast(msg) {
      const el = document.getElementById("toast");
      el.textContent = msg;
      el.classList.add("show");
      setTimeout(() => el.classList.remove("show"), 2600);
    }

    function copyText(txt, label = "Κείμενο") {
      if (!txt) return;
      navigator.clipboard.writeText(txt).then(() => showToast(`${label} αντιγράφηκε!`));
    }

    function fmtTimer(sec) {
      const m = Math.floor(sec / 60).toString().padStart(2, "0");
      const s = (sec % 60).toString().padStart(2, "0");
      return `${m}:${s}`;
    }

    function renderCliCard(name, info) {
      const badge = document.getElementById(`${name}-badge`);
      const ver = document.getElementById(`${name}-ver`);
      const src = document.getElementById(`${name}-src`);
      const pendingBox = document.getElementById(`${name}-pending`);
      const errBox = document.getElementById(`${name}-err`);

      ver.textContent = info.installed ? (info.version || "installed") : "Μη εγκατεστημένο";
      src.textContent = info.source || "missing";

      if (!info.available) {
        badge.className = "badge badge-error";
        badge.textContent = "Λείπει Binary";
      } else if (info.auth_state === "pending") {
        badge.className = "badge badge-warning";
        badge.textContent = "Εκκρεμεί Login";
      } else if (info.authenticated) {
        badge.className = "badge badge-success";
        badge.textContent = "Συνδεδεμένο";
      } else if (info.auth_state === "expired") {
        badge.className = "badge badge-warning";
        badge.textContent = "Έληξε";
      } else if (info.auth_state === "error") {
        badge.className = "badge badge-error";
        badge.textContent = "Σφάλμα";
      } else {
        badge.className = "badge badge-error";
        badge.textContent = "Μη Συνδεδεμένο";
      }

      if (info.auth_state === "pending") {
        pendingBox.style.display = "block";
        timers[name] = info.remaining_seconds || 0;
        const timerEl = document.getElementById(`${name}-timer`);
        if (timerEl) timerEl.textContent = fmtTimer(timers[name]);

        currentAuthUrls[name] = info.auth_url || "";
        const urlBox = document.getElementById(`${name}-url-box`);
        const link = document.getElementById(`${name}-link`);
        if (urlBox) urlBox.textContent = info.auth_url || "Δημιουργία συνδέσμου... περιμένετε 2-3 δευτ.";
        if (link && info.auth_url) link.href = info.auth_url;
        if (name === "codex") {
          currentCodexCode = info.device_code || "";
          document.getElementById("codex-code").textContent = info.device_code || "----";
        }
      } else {
        pendingBox.style.display = "none";
      }

      if (info.last_error) {
        errBox.style.display = "block";
        errBox.textContent = info.last_error;
      } else {
        errBox.style.display = "none";
      }
    }

    async function fetchModels() {
      try {
        const res = await fetch("api/models");
        if (!res.ok) return;
        modelsCatalog = await res.json();
        const upd = modelsCatalog.updated_at ? modelsCatalog.updated_at.slice(0, 19).replace("T", " ") + " UTC" : "Curated 2026 Default";
        const srcText = Object.entries(modelsCatalog.sources || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
        document.getElementById("models-updated-label").textContent = `Τελ. ενημέρωση: ${upd}${srcText ? " (" + srcText + ")" : ""}`;
      } catch (e) { console.error(e); }
    }

    async function fetchStatus() {
      if (document.hidden) return;
      try {
        const res = await fetch("api/status");
        if (!res.ok) return;
        const data = await res.json();
        if (data.clis) {
          ["codex", "gemini", "claude"].forEach(name => {
            if (data.clis[name]) renderCliCard(name, data.clis[name]);
          });
        }
        if (data.gateway && !settingsLoaded) {
          document.getElementById("gw-provider").value = data.gateway.default_provider || "gemini_api";
          populateModelsFor("gw-provider", "gw-model", false, data.gateway.default_model || "");
          document.getElementById("gw-thinking").value = data.gateway.default_thinking || "low";
          document.getElementById("gw-budget").value = data.gateway.daily_token_budget || 250000;
          document.getElementById("opt-provider").value = data.gateway.optimizer_provider || "auto";
          populateModelsFor("opt-provider", "opt-model", true, data.gateway.optimizer_model || "auto");
          document.getElementById("opt-thinking").value = data.gateway.optimizer_thinking || "low";
          settingsLoaded = true;
        }
        if (data.usage_today) {
          const u = data.usage_today;
          const total = u.total_tokens || 0;
          const limit = (data.gateway && data.gateway.daily_token_budget) || 250000;
          const pct = Math.min(100, Math.round((total / Math.max(1, limit)) * 100));
          document.getElementById("usage-tokens").textContent = total.toLocaleString();
          document.getElementById("usage-limit").textContent = limit.toLocaleString();
          document.getElementById("usage-opt-calls").textContent = u.optimize_calls || 0;
          document.getElementById("usage-cli-calls").textContent = u.cli_calls || 0;
          document.getElementById("budget-bar").style.width = `${pct}%`;
          const bBadge = document.getElementById("budget-pct-badge");
          bBadge.textContent = `${pct}%`;
          bBadge.className = `badge ${pct >= 90 ? "badge-error" : (pct >= 70 ? "badge-warning" : "badge-success")}`;
        }
        if (data.memory_mcp) {
          renderMemoryMcpBadge(data.memory_mcp);
          if (!memSettingsLoaded) {
            const urlEl = document.getElementById("mem-url");
            const projEl = document.getElementById("mem-project");
            if (urlEl && data.memory_mcp.url) urlEl.value = data.memory_mcp.url;
            if (projEl && data.memory_mcp.project) projEl.value = data.memory_mcp.project;
            memSettingsLoaded = true;
          }
        }
        const recEl = document.getElementById("recent-list");
        if (data.recent_requests && data.recent_requests.length) {
          recEl.innerHTML = data.recent_requests.map(r => `
            <div class="req-item">
              <div style="display:flex;justify-content:space-between;color:var(--text-muted);font-size:12px;">
                <span>${r.ts || ""} · <strong>${r.kind || ""}</strong> (${r.provider || ""}/${r.model || ""})</span>
                <span>${r.tokens || 0} tok · ${r.duration_sec || 0}s</span>
              </div>
              <div style="margin-top:4px;color:#e2e8f0;">${r.summary || ""}</div>
            </div>
          `).join("");
        }
      } catch (e) { console.error(e); }
    }

    async function startAuth(cli) {
      const btn = document.getElementById(`btn-${cli}-start`);
      if (btn) btn.disabled = true;
      try {
        await fetch(`api/auth/${cli}/start`, { method: "POST" });
        showToast(`Εκκινήθηκε η σύνδεση ${cli}...`);
        for (let i = 0; i < 4; i++) {
          await new Promise(r => setTimeout(r, 900));
          await fetchStatus();
        }
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    async function submitCode(cli) {
      const val = document.getElementById(`${cli}-code-input`).value.trim();
      if (!val) return alert("Εισάγετε κωδικό ή callback URL.");
      const res = await fetch(`api/auth/${cli}/submit-code`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: val })
      });
      const data = await res.json();
      showToast(data.message || data.status || "Υποβλήθηκε");
      await fetchStatus();
    }

    async function submitToken(cli) {
      const el = document.getElementById(`${cli}-token-input`);
      const val = el ? el.value.trim() : "";
      if (!val) return alert("Εισάγετε κλειδί/token.");
      const res = await fetch(`api/auth/${cli}/set-token`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: val })
      });
      const data = await res.json();
      if (el) el.value = "";
      showToast(data.message || "Αποθηκεύτηκε");
      await fetchStatus();
    }

    async function logoutCli(cli) {
      await fetch(`api/auth/${cli}/logout`, { method: "POST" });
      showToast(`Αποσυνδέθηκε το ${cli}`);
      await fetchStatus();
    }

    async function testCli(cli) {
      const card = document.getElementById("action-log-card");
      const title = document.getElementById("action-log-title");
      const body = document.getElementById("action-log-body");
      card.style.display = "block";
      title.textContent = `🧪 Δοκιμή ${cli.toUpperCase()} CLI`;
      body.textContent = "Εκτέλεση smoke test...";
      const res = await fetch("api/cli/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cli })
      });
      const data = await res.json();
      body.textContent = JSON.stringify(data, null, 2);
      await fetchStatus();
    }

    async function upgradeAllCLIs() {
      const btn = document.getElementById("btn-upgrade-clis");
      const card = document.getElementById("action-log-card");
      const title = document.getElementById("action-log-title");
      const body = document.getElementById("action-log-body");
      btn.disabled = true;
      btn.textContent = "⏳ Αναβάθμιση CLIs...";
      card.style.display = "block";
      title.textContent = "⬆️ Αναβάθμιση Codex, Claude & Gemini CLIs (/data/cli)";
      body.textContent = "Εκτελείται npm install -g --prefix /data/cli ... Παρακαλώ περιμένετε 30-90 δευτερόλεπτα.";
      try {
        const res = await fetch("api/cli/upgrade", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        const data = await res.json();
        body.textContent = `Κατάσταση: ${data.status} (${data.duration_sec || 0}s)\nΠριν: ${JSON.stringify(data.before)}\nΜετά: ${JSON.stringify(data.after)}\n\n${data.log_tail || data.message || ""}`;
        showToast(data.status === "ok" ? "Τα CLIs αναβαθμίστηκαν!" : "Σφάλμα αναβάθμισης CLIs");
        await fetchStatus();
      } finally {
        btn.disabled = false;
        btn.textContent = "⬆️ Upgrade CLI Versions";
      }
    }

    async function refreshModels() {
      const btn = document.getElementById("btn-refresh-models");
      btn.disabled = true;
      btn.textContent = "⏳ Ενημέρωση...";
      try {
        const res = await fetch("api/models/refresh", { method: "POST" });
        const data = await res.json();
        modelsCatalog = data;
        settingsLoaded = false;
        await fetchModels();
        await fetchStatus();
        showToast("Τα μοντέλα ενημερώθηκαν!");
      } finally {
        btn.disabled = false;
        btn.textContent = "🔄 Auto-Update Models";
      }
    }

    async function saveGatewaySettings() {
      const payload = {
        default_provider: document.getElementById("gw-provider").value,
        default_model: document.getElementById("gw-model").value,
        default_thinking: document.getElementById("gw-thinking").value,
        daily_token_budget: parseInt(document.getElementById("gw-budget").value || "250000", 10),
        optimizer_provider: document.getElementById("opt-provider").value,
        optimizer_model: document.getElementById("opt-model").value,
        optimizer_thinking: document.getElementById("opt-thinking").value,
      };
      const res = await fetch("api/settings/gateway", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        const msg = document.getElementById("gw-save-msg");
        msg.style.display = "block";
        setTimeout(() => { msg.style.display = "none"; }, 3500);
        showToast("Οι ρυθμίσεις αποθηκεύτηκαν!");
        fetchStatus();
      }
    }

    setInterval(() => {
      ["codex", "gemini", "claude"].forEach(name => {
        if (timers[name] > 0) {
          timers[name]--;
          const el = document.getElementById(`${name}-timer`);
          if (el) el.textContent = fmtTimer(timers[name]);
        }
      });
    }, 1000);

    // --- Interactive Terminal & MCP Memory Helpers (Strict XSS-safe textContent) ---
    function renderMemoryMcpBadge(mm) {
      const badge = document.getElementById("term-mcp-badge");
      const statusTxt = document.getElementById("mem-card-status");
      if (!badge) return;
      if (!mm || !mm.configured) {
        badge.className = "badge badge-warning";
        badge.textContent = "🧠 MCP Memory: Μη ρυθμισμένο";
        if (statusTxt) statusTxt.textContent = "Εισάγετε MCP Bearer Token για σύνδεση με JARVIS Hub";
      } else if (mm.ok) {
        badge.className = "badge badge-success";
        badge.textContent = `🧠 MCP Memory: Online (${mm.memory_count || 0})`;
        if (statusTxt) statusTxt.textContent = `Συνδεδεμένο (${mm.memory_count || 0} μνήμες) · ${mm.url || ""}`;
      } else {
        badge.className = "badge badge-error";
        badge.textContent = "🧠 MCP Memory: Offline";
        if (statusTxt) statusTxt.textContent = mm.error || "Αδυναμία σύνδεσης";
      }
    }

    function populateTermModels() {
      const cli = document.getElementById("term-cli").value;
      const sel = document.getElementById("term-model");
      const mapProv = { gemini: "gemini_cli", codex: "codex_cli", claude: "claude_cli" };
      const provKey = mapProv[cli];
      const list = (provKey && modelsCatalog.providers && modelsCatalog.providers[provKey]) || [];
      sel.innerHTML = `<option value="auto">auto (Προεπιλογή)</option>` +
        list.map(m => `<option value="${m.id}">${m.name || m.id}</option>`).join("");
    }

    function toggleTermMode() {
      termReadOnly = !termReadOnly;
      const btn = document.getElementById("term-mode-btn");
      btn.textContent = termReadOnly ? "🔒 Read-Only" : "🛠️ Full";
      btn.className = termReadOnly ? "btn btn-outline btn-sm" : "btn btn-warning btn-sm";
    }

    function appendTerminalEntry(role, label, text, metaExtra = "", recalledCount = 0, storedFacts = []) {
      const box = document.getElementById("term-output");
      if (!box) return;
      const entry = document.createElement("div");
      entry.className = "term-entry";

      const meta = document.createElement("div");
      meta.className = "term-meta";

      const left = document.createElement("span");
      left.className = role === "user" ? "term-prompt" : (role === "error" ? "term-role-error" : "term-role-assistant");
      left.textContent = label;
      meta.appendChild(left);

      const rightWrap = document.createElement("span");
      rightWrap.style.display = "inline-flex";
      rightWrap.style.gap = "8px";
      rightWrap.style.alignItems = "center";

      if (metaExtra) {
        const right = document.createElement("span");
        right.textContent = metaExtra;
        rightWrap.appendChild(right);
      }

      if (role !== "user" && text) {
        const cpBtn = document.createElement("button");
        cpBtn.className = "btn btn-outline btn-sm";
        cpBtn.style.padding = "2px 7px";
        cpBtn.style.fontSize = "11px";
        cpBtn.textContent = "📋";
        cpBtn.onclick = () => copyText(text, "Απάντηση");
        rightWrap.appendChild(cpBtn);
      }
      meta.appendChild(rightWrap);
      entry.appendChild(meta);

      const body = document.createElement("div");
      body.className = "term-body";
      body.textContent = text || "";
      entry.appendChild(body);

      if (recalledCount > 0 || (storedFacts && storedFacts.length > 0)) {
        const pills = document.createElement("div");
        if (recalledCount > 0) {
          const p1 = document.createElement("span");
          p1.className = "term-mem-pill";
          p1.textContent = `🔍 ${recalledCount} μνήμες ανακλήθηκαν`;
          pills.appendChild(p1);
        }
        if (storedFacts && storedFacts.length > 0) {
          const p2 = document.createElement("span");
          p2.className = "term-mem-pill";
          p2.textContent = `🧠 +${storedFacts.length} μνήμη αποθηκεύτηκε`;
          pills.appendChild(p2);
        }
        entry.appendChild(pills);
      }

      box.appendChild(entry);
      box.scrollTop = box.scrollHeight;
    }

    function setTerminalBusy(busy) {
      termBusy = busy;
      const sendBtn = document.getElementById("term-send-btn");
      const stopBtn = document.getElementById("term-stop-btn");
      const timerEl = document.getElementById("term-running-timer");
      if (sendBtn) sendBtn.disabled = busy;
      if (stopBtn) stopBtn.disabled = !busy;
      if (termElapsedTimer) {
        clearInterval(termElapsedTimer);
        termElapsedTimer = null;
      }
      if (busy) {
        termStartedAt = Date.now();
        if (timerEl) {
          timerEl.style.display = "inline";
          timerEl.textContent = "⏳ 0.0s";
        }
        termElapsedTimer = setInterval(() => {
          if (timerEl) timerEl.textContent = `⏳ ${((Date.now() - termStartedAt) / 1000).toFixed(1)}s`;
        }, 250);
      } else if (timerEl) {
        timerEl.style.display = "none";
      }
    }

    function prefillTerminal(txt) {
      const inp = document.getElementById("term-input");
      if (!inp) return;
      inp.value = txt;
      inp.focus();
    }

    function sendQuickCommand(cmd) {
      const inp = document.getElementById("term-input");
      if (!inp) return;
      inp.value = cmd;
      sendTerminalMessage();
    }

    async function loadTerminalSession() {
      const box = document.getElementById("term-output");
      if (!box) return;
      box.innerHTML = "";
      appendTerminalEntry("assistant", "system@antigravity-brain", "Καλώς ήρθατε στο Interactive CLI Terminal (v3.5.0). Πληκτρολογήστε /help για εντολές μνήμης ή συνομιλήστε με Gemini, Codex ή Claude CLI.");
      try {
        const res = await fetch(`api/terminal/session/${encodeURIComponent(termSessionId)}`);
        if (!res.ok) return;
        const data = await res.json();
        (data.turns || []).forEach(t => {
          if (t.role === "user") {
            appendTerminalEntry("user", `nick@antigravity[${t.cli || "cli"}]:~$`, t.content || "", t.ts || "");
          } else {
            appendTerminalEntry(
              "assistant",
              `${t.cli || "cli"} (${t.model || "default"})`,
              t.content || "",
              t.ts || "",
              t.recalled_count || 0,
              t.stored_memories || []
            );
          }
        });
      } catch (e) { console.error(e); }
    }

    async function clearTerminalSession() {
      await fetch(`api/terminal/session/${encodeURIComponent(termSessionId)}`, { method: "DELETE" });
      await loadTerminalSession();
      showToast("Το terminal καθαρίστηκε");
    }

    async function abortTerminalTurn() {
      await fetch("api/terminal/abort", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: termSessionId })
      });
      showToast("Στάλθηκε σήμα διακοπής στο CLI");
    }

    async function sendTerminalMessage() {
      if (termBusy) return;
      const inp = document.getElementById("term-input");
      const msg = (inp ? inp.value : "").trim();
      if (!msg) return;

      if (msg === "/clear") {
        inp.value = "";
        await clearTerminalSession();
        return;
      }

      const cli = document.getElementById("term-cli").value;
      const model = document.getElementById("term-model").value;
      const effort = document.getElementById("term-effort").value;
      const useMem = document.getElementById("term-use-memory").checked;

      termHistory.push(msg);
      if (termHistory.length > 50) termHistory.shift();
      termHistoryIdx = termHistory.length;
      inp.value = "";

      appendTerminalEntry("user", `nick@antigravity[${cli}]:~$`, msg, new Date().toLocaleTimeString());
      setTerminalBusy(true);

      const payload = {
        session_id: termSessionId,
        cli,
        model,
        effort,
        read_only: termReadOnly,
        use_memory: useMem,
        message: msg
      };

      try {
        const res = await fetch("api/terminal/chat/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        let finalData = null;
        const ctype = (res.headers.get("content-type") || "").toLowerCase();
        if (ctype.includes("text/event-stream") && res.body) {
          const reader = res.body.getReader();
          const dec = new TextDecoder();
          let buf = "";
          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += dec.decode(value, { stream: true });
            const frames = buf.split("\n\n");
            buf = frames.pop() || "";
            for (const frame of frames) {
              const lines = frame.split("\n");
              let evName = "message";
              let evData = "";
              for (const ln of lines) {
                if (ln.startsWith("event:")) evName = ln.slice(6).trim();
                if (ln.startsWith("data:")) evData += ln.slice(5).trim();
              }
              if (evName === "result" && evData) {
                try { finalData = JSON.parse(evData); } catch (e) {}
              }
            }
          }
        } else {
          finalData = await res.json();
        }

        if (!finalData) {
          appendTerminalEntry("error", "terminal@error", "Κενή ή ημιτελής απάντηση από το stream.");
        } else if (!finalData.ok) {
          appendTerminalEntry("error", `${finalData.cli || cli} (error)`, finalData.error || finalData.stderr || "Αποτυχία εκτέλεσης CLI", `${finalData.duration_sec || 0}s`);
        } else {
          const rCount = (finalData.recalled_memories || []).length;
          const sList = finalData.stored_memories || [];
          appendTerminalEntry("assistant", `${finalData.cli || cli} (${finalData.model || model})`, finalData.output || "", `${finalData.duration_sec || 0}s`, rCount, sList);
        }
        fetchStatus();
      } catch (err) {
        appendTerminalEntry("error", "terminal@network", String(err));
      } finally {
        setTerminalBusy(false);
        if (inp) inp.focus();
      }
    }

    async function testMemoryMcp() {
      const res = await fetch("api/memory/status");
      const data = await res.json();
      renderMemoryMcpBadge(data);
      showToast(data.ok ? `MCP OK (${data.memory_count || 0} μνήμες)` : `MCP Σφάλμα: ${data.error || "offline"}`);
    }

    async function saveMemorySettings() {
      const payload = {
        memory_mcp_url: document.getElementById("mem-url").value.trim(),
        memory_project: document.getElementById("mem-project").value.trim() || "kopanos-home"
      };
      const tokEl = document.getElementById("mem-token");
      if (tokEl && tokEl.value.trim()) payload.memory_mcp_token = tokEl.value.trim();

      const res = await fetch("api/settings/memory", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (tokEl) tokEl.value = "";
      if (data.memory_mcp) renderMemoryMcpBadge(data.memory_mcp);
      const msg = document.getElementById("mem-save-msg");
      if (msg) {
        msg.style.display = "inline";
        setTimeout(() => { msg.style.display = "none"; }, 3500);
      }
      showToast("MCP Memory ρυθμίστηκε & συγχρονίστηκαν τα CLIs!");
    }

    const termInpEl = document.getElementById("term-input");
    if (termInpEl) {
      termInpEl.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          sendTerminalMessage();
        } else if (e.key === "ArrowUp" && !e.shiftKey && termInpEl.selectionStart === 0) {
          if (termHistory.length && termHistoryIdx > 0) {
            e.preventDefault();
            termHistoryIdx--;
            termInpEl.value = termHistory[termHistoryIdx];
          }
        } else if (e.key === "ArrowDown" && !e.shiftKey) {
          if (termHistoryIdx < termHistory.length - 1) {
            e.preventDefault();
            termHistoryIdx++;
            termInpEl.value = termHistory[termHistoryIdx];
          } else if (termHistoryIdx === termHistory.length - 1) {
            termHistoryIdx = termHistory.length;
            termInpEl.value = "";
          }
        } else if (e.ctrlKey && e.key.toLowerCase() === "l") {
          e.preventDefault();
          clearTerminalSession();
        }
      });
    }

    initProviderSelects();
    fetchModels().then(() => { populateTermModels(); return fetchStatus(); });
    loadTerminalSession();
    setInterval(fetchStatus, 4000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) fetchStatus(); });
  </script>
</body>
</html>
"""
