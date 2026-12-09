"""Unit tests for Antigravity Brain v3.5.0 (Web CLI Terminal + Shared MCP Long-Term Memory)."""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

BRAIN_DIR = Path(__file__).resolve().parents[1]
if str(BRAIN_DIR) not in sys.path:
    sys.path.insert(0, str(BRAIN_DIR))

import mcp_memory_client  # noqa: E402
import server  # noqa: E402


def test_mcp_memory_client_sync_cli_configs(tmp_path, monkeypatch):
    gem_path = tmp_path / ".gemini" / "settings.json"
    gem_path.parent.mkdir(parents=True, exist_ok=True)
    gem_path.write_text(json.dumps({"security": {"auth": {"selectedType": "oauth-personal"}}}), encoding="utf-8")

    claude_path = tmp_path / "mcp_servers.json"
    codex_path = tmp_path / ".codex" / "config.toml"
    codex_path.parent.mkdir(parents=True, exist_ok=True)
    codex_path.write_text('model = "gpt-6.2-sol"\n', encoding="utf-8")

    client = mcp_memory_client.MCPMemoryClient(
        url_provider=lambda: "http://local-jarvis-hub:8098/mcp",
        token_provider=lambda: "dummy-test-token-value",
        project_provider=lambda: "kopanos-home",
        gemini_settings_path=str(gem_path),
        claude_mcp_path=str(claude_path),
        codex_config_path=str(codex_path),
    )

    res = client.sync_cli_mcp_configs()
    assert res["configured"] is True
    assert res["targets"] == {"gemini": "synced", "claude": "synced", "codex": "synced"}

    # Gemini preserves existing auth + adds jarvis_memory
    gem_data = json.loads(gem_path.read_text(encoding="utf-8"))
    assert gem_data["security"]["auth"]["selectedType"] == "oauth-personal"
    assert gem_data["mcpServers"]["jarvis_memory"]["httpUrl"] == "http://local-jarvis-hub:8098/mcp"
    assert gem_data["mcpServers"]["jarvis_memory"]["trust"] is True

    # Claude mcp_servers.json written with http transport
    claude_data = json.loads(claude_path.read_text(encoding="utf-8"))
    assert claude_data["mcpServers"]["jarvis_memory"]["type"] == "http"
    assert claude_data["mcpServers"]["jarvis_memory"]["url"] == "http://local-jarvis-hub:8098/mcp"

    # Codex TOML preserves existing lines and uses env var (no plaintext token!)
    codex_txt = codex_path.read_text(encoding="utf-8")
    assert 'model = "gpt-6.2-sol"' in codex_txt
    assert "[mcp_servers.jarvis_memory]" in codex_txt
    assert 'bearer_token_env_var = "JARVIS_MCP_TOKEN"' in codex_txt
    assert "dummy-test-token-value" not in codex_txt

    # File permissions 0600
    for fpath in (gem_path, claude_path, codex_path):
        assert stat.S_IMODE(os.stat(fpath).st_mode) == 0o600


def test_mcp_memory_client_recall_store_list_forget(monkeypatch):
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append((url, json, headers))
        method = json.get("method")
        if method == "tools/list":
            rpc = {"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": "memory_store"}, {"name": "memory_recall"}]}}
        else:
            tname = json["params"]["name"]
            if tname == "memory_store":
                rpc = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "Memory stored successfully."}]}}
            elif tname == "memory_recall":
                payload = {"query": "pump", "results": [{"id": 1, "fact": "Η αντλία δουλεύει άψογα", "category": "home_fact", "project": "kopanos-home"}]}
                rpc = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json_dumps(payload)}]}}
            elif tname == "memory_list":
                payload = {"projects": [{"project": "kopanos-home", "count": 1}], "memories": [{"id": 1, "fact": "Η αντλία δουλεύει άψογα", "project": "kopanos-home", "category": "home_fact"}]}
                rpc = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json_dumps(payload)}]}}
            else:
                rpc = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "Deleted 1 memory."}]}}
        return SimpleNamespace(status_code=200, headers={"content-type": "application/json"}, text="", json=lambda: rpc)

    import json as _json
    json_dumps = _json.dumps
    monkeypatch.setattr(mcp_memory_client.http_requests, "post", fake_post)

    client = mcp_memory_client.MCPMemoryClient(
        url_provider=lambda: "http://127.0.0.1:8098/mcp",
        token_provider=lambda: "tok-123",
    )
    h = client.check_health(force=True)
    assert h["ok"] is True
    assert h["memory_count"] == 1

    st = client.store("Test fact")
    assert st["ok"] is True

    rc = client.recall("pump")
    assert rc["ok"] is True
    assert len(rc["memories"]) == 1

    fg = client.forget("1")
    assert fg["ok"] is True
    assert "Origin" not in (calls[0][2] or {})


def test_terminal_chat_slash_and_remember_marker(tmp_path, monkeypatch):
    sess_file = tmp_path / "terminal_sessions.json"
    usage_file = tmp_path / "usage_stats.json"
    monkeypatch.setattr(server, "TERMINAL_SESSIONS_PATH", str(sess_file))
    monkeypatch.setattr(server, "USAGE_PATH", str(usage_file))

    stored_calls = []

    class FakeMcp:
        def is_configured(self):
            return True

        def check_health(self, force=False):
            return {"ok": True, "configured": True, "url": "http://local-jarvis-hub:8098/mcp", "project": "kopanos-home", "memory_count": len(stored_calls) + 4, "error": ""}

        def recall(self, query, project=None, limit=6, timeout_sec=4.0):
            return {"ok": True, "memories": [{"id": 7, "fact": "Ο ηλιακός έχει 49°C", "category": "home_fact", "project": "kopanos-home"}], "error": ""}

        def store(self, fact, project=None, category="general", subject="", timeout_sec=4.0):
            stored_calls.append(fact)
            return {"ok": True, "message": "Memory stored successfully.", "error": ""}

        def list_memories(self, project="all", category=None, limit=30):
            return {"ok": True, "memories": [{"id": 7, "fact": "Ο ηλιακός έχει 49°C", "project": "kopanos-home", "category": "home_fact"}], "projects": [{"project": "kopanos-home", "count": 1}], "count": 1, "error": ""}

        def forget(self, target, project=None):
            return {"ok": True, "message": f"Deleted {target}", "error": ""}

    monkeypatch.setattr(server, "mcp_mem", FakeMcp())

    captured_prompts = []

    def fake_run_cli(cli_name, prompt, model="auto", effort="low", read_only=True, timeout_sec=120, json_output=False, session_id=""):
        captured_prompts.append((cli_name, prompt, session_id))
        return {
            "ok": True,
            "cli": cli_name,
            "model": model or "default",
            "returncode": 0,
            "duration_sec": 0.42,
            "output": "Εντάξει, το κατέγραψα.\n[[REMEMBER: Στόχος θέρμανσης 21.5°C]]",
            "stderr": "",
            "error": "",
        }

    monkeypatch.setattr(server.cli_mgr, "run_cli_headless", fake_run_cli)

    client = TestClient(server.app)

    # 1. /help slash command (0 CLI calls)
    r_help = client.post("/api/terminal/chat", json={"session_id": "s1", "message": "/help"})
    assert r_help.status_code == 200
    assert "/remember" in r_help.json()["output"]
    assert len(captured_prompts) == 0

    # 2. /remember slash command
    r_rem = client.post("/api/terminal/chat", json={"session_id": "s1", "message": "/remember Το νερό είναι 50°C"})
    assert r_rem.status_code == 200
    assert r_rem.json()["ok"] is True
    assert stored_calls[-1] == "Το νερό είναι 50°C"

    # 3. Chat with MCP memory recall + [[REMEMBER: ...]] extraction + SSE streaming
    r_stream = client.post("/api/terminal/chat/stream", json={"session_id": "s1", "cli": "gemini", "message": "Πόσο είναι ο ηλιακός; Θυμήσου στόχο 21.5"})
    assert r_stream.status_code == 200
    assert "event: result" in r_stream.text
    # Parse result frame
    result_line = [ln for ln in r_stream.text.splitlines() if ln.startswith("data:")][-1]
    res_obj = json.loads(result_line[5:].strip())
    assert res_obj["ok"] is True
    assert "[[REMEMBER:" not in res_obj["output"]
    assert res_obj["stored_memories"] == ["Στόχος θέρμανσης 21.5°C"]
    assert len(res_obj["recalled_memories"]) == 1
    assert "Ο ηλιακός έχει 49°C" in captured_prompts[0][1]

    # 4. Session persisted across turns
    r_sess = client.get("/api/terminal/session/s1")
    assert r_sess.status_code == 200
    assert len(r_sess.json()["turns"]) >= 4


def test_dashboard_html_has_terminal_and_relative_urls():
    client = TestClient(server.app)
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert "v3.5.0" in html
    assert 'id="term-output"' in html
    assert 'id="term-input"' in html
    assert 'id="term-mcp-badge"' in html
    assert "api/terminal/chat/stream" in html
    assert "api/settings/memory" in html
    # Never hardcode root-relative /api/... in JS fetch calls (breaks HA Ingress)
    assert 'fetch("/api/' not in html
    assert "fetch('/api/" not in html
