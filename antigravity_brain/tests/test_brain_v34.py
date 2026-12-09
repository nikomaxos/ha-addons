"""Comprehensive unit tests for Antigravity Brain v3.4.0 (Pure CLI Host & Low-Token AI Gateway)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

BRAIN_DIR = Path(__file__).resolve().parents[1]
if str(BRAIN_DIR) not in sys.path:
    sys.path.insert(0, str(BRAIN_DIR))


def test_cli_manager_discovery_versions_and_upgrade(monkeypatch, tmp_path):
    import cli_manager

    data_bin = tmp_path / "data_cli" / "bin"
    opt_bin = tmp_path / "opt_cli" / "bin"
    data_bin.mkdir(parents=True)
    opt_bin.mkdir(parents=True)

    monkeypatch.setattr(cli_manager, "DATA_CLI_DIR", str(tmp_path / "data_cli"))
    monkeypatch.setattr(cli_manager, "OPT_CLI_DIR", str(tmp_path / "opt_cli"))
    monkeypatch.setitem(
        cli_manager.CLI_PACKAGES["codex"],
        "candidates",
        [str(data_bin / "codex"), str(opt_bin / "codex")],
    )
    monkeypatch.setitem(
        cli_manager.CLI_PACKAGES["claude"],
        "candidates",
        [str(data_bin / "claude"), str(opt_bin / "claude")],
    )
    monkeypatch.setitem(
        cli_manager.CLI_PACKAGES["gemini"],
        "candidates",
        [str(data_bin / "gemini"), str(opt_bin / "gemini")],
    )

    fake_codex = data_bin / "codex"
    fake_codex.write_text("#!/bin/sh\nexit 0\n")
    fake_codex.chmod(0o755)
    fake_claude = opt_bin / "claude"
    fake_claude.write_text("#!/bin/sh\nexit 0\n")
    fake_claude.chmod(0o755)

    def fake_run(cmd, **kwargs):
        res = MagicMock()
        res.returncode = 0
        res.stderr = ""
        if "--version" in cmd:
            if "codex" in cmd[0]:
                res.stdout = "codex-cli 0.174.0"
            elif "claude" in cmd[0]:
                res.stdout = "2.1.337 (Claude Code)"
            else:
                res.stdout = "0.72.1"
        else:
            res.stdout = "added 3 packages"
        return res

    monkeypatch.setattr(cli_manager.subprocess, "run", fake_run)

    mgr = cli_manager.CLIManager()
    vers = mgr.get_all_versions()
    assert vers["codex"]["installed"] is True
    assert vers["codex"]["version"] == "0.174.0"
    assert vers["codex"]["source"] == "data"
    assert vers["claude"]["installed"] is True
    assert vers["claude"]["version"] == "2.1.337"
    assert vers["claude"]["source"] == "image"
    assert vers["gemini"]["installed"] is False

    seen_cmds = []

    def spy_run(cmd, **kwargs):
        seen_cmds.append(cmd)
        return fake_run(cmd, **kwargs)

    monkeypatch.setattr(cli_manager.subprocess, "run", spy_run)
    up = mgr.upgrade_clis(["codex", "claude", "gemini"])
    assert up["status"] == "ok"
    npm_cmds = [c for c in seen_cmds if c and c[0] == "npm"]
    assert len(npm_cmds) == 1
    assert "--prefix" in npm_cmds[0]
    assert str(tmp_path / "data_cli") in npm_cmds[0]
    assert "@openai/codex@latest" in npm_cmds[0]
    assert "@anthropic-ai/claude-code@latest" in npm_cmds[0]
    assert "@google/gemini-cli@latest" in npm_cmds[0]


def test_cli_manager_headless_args(monkeypatch, tmp_path):
    import cli_manager

    mgr = cli_manager.CLIManager()
    fake_bin = tmp_path / "fakecli"
    fake_bin.write_text("#!/bin/sh\nexit 0\n")
    fake_bin.chmod(0o755)
    monkeypatch.setattr(mgr, "find_binary", lambda name: str(fake_bin))

    captured = []

    def fake_run(cmd, **kwargs):
        captured.append(cmd)
        # If codex -o out_file, write output
        if "-o" in cmd:
            out_path = cmd[cmd.index("-o") + 1]
            Path(out_path).write_text("CODEX_OK")
        r = MagicMock()
        r.returncode = 0
        r.stdout = '{"result":"CLAUDE_OK"}' if "--output-format" in cmd else "GEMINI_OK"
        r.stderr = ""
        return r

    monkeypatch.setattr(cli_manager.subprocess, "run", fake_run)

    r_codex = mgr.run_cli_headless("codex", "hello", model="gpt-6-luna", effort="low", read_only=True)
    assert r_codex["ok"] is True
    assert r_codex["output"] == "CODEX_OK"
    assert "-s" in captured[0] and "read-only" in captured[0]

    r_claude = mgr.run_cli_headless("claude", "hello", model="claude-haiku-5-5", read_only=True, json_output=True)
    assert r_claude["ok"] is True
    assert r_claude["output"] == "CLAUDE_OK"
    assert "--permission-mode" in captured[1] and "plan" in captured[1]

    r_gemini = mgr.run_cli_headless("gemini", "hello", model="gemini-4-hydrogen")
    assert r_gemini["ok"] is True
    assert r_gemini["output"] == "GEMINI_OK"


def test_auth_manager_missing_binary_and_parsing(monkeypatch, tmp_path):
    import auth_manager
    import cli_manager

    monkeypatch.setattr(auth_manager, "DATA_AUTH_ENV_PATH", str(tmp_path / "tokens.json"))

    mgr = cli_manager.CLIManager()
    monkeypatch.setattr(mgr, "find_binary", lambda _name: None)

    for cls in (auth_manager.CodexAuthManager, auth_manager.GoogleGeminiAuthManager, auth_manager.ClaudeAuthManager):
        auth = cls(mgr)
        res = auth.start_auth_flow(force=True)
        assert res["status"] == "error"
        assert res["auth_state"] == "error"
        assert "not installed" in res["message"]
        assert auth.get_status_dict()["last_error"] != ""

    assert auth_manager._extract_code_from_input("http://localhost:8085/?code=4%2F0AanTestCode&scope=email") == "4/0AanTestCode"
    assert auth_manager._extract_code_from_input("  ABC-123  ") == "ABC-123"
    assert auth_manager._DEVICE_CODE_RE.search("Enter code WDXX-ABCD on screen").group(1) == "WDXX-ABCD"


def test_model_registry_curated_and_mocked_refresh(monkeypatch, tmp_path):
    import model_registry

    cache = tmp_path / "models_cache.json"
    reg = model_registry.ModelRegistry(cache_path=str(cache))
    cat = reg.get_catalog()
    gem_ids = [m["id"] for m in cat["providers"]["gemini_api"]]
    oai_ids = [m["id"] for m in cat["providers"]["openai_api"]]
    ant_ids = [m["id"] for m in cat["providers"]["anthropic_api"]]
    assert "gemini-4-hydrogen" in gem_ids
    assert "gpt-6.1-sol" in oai_ids
    assert "claude-sonnet-5-5" in ant_ids

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def fake_get(url, **kwargs):
        if "generativelanguage.googleapis.com" in url:
            return FakeResp({
                "models": [{
                    "name": "models/gemini-4-live-test",
                    "displayName": "Gemini 4 Live Test",
                    "supportedGenerationMethods": ["generateContent"],
                }]
            })
        if "api.openai.com" in url:
            return FakeResp({"data": [{"id": "gpt-6.2-preview"}]})
        if "api.anthropic.com" in url:
            return FakeResp({"data": [{"id": "claude-opus-5-6", "display_name": "Claude Opus 5.6"}]})
        raise AssertionError(f"Unexpected URL {url}")

    monkeypatch.setattr(model_registry.requests, "get", fake_get)
    refreshed = reg.refresh_models("AIzaTest", "sk-test", "sk-ant-test")
    assert "gemini-4-live-test" in [m["id"] for m in refreshed["providers"]["gemini_api"]]
    assert "gpt-6.2-preview" in [m["id"] for m in refreshed["providers"]["openai_api"]]
    assert "claude-opus-5-6" in [m["id"] for m in refreshed["providers"]["anthropic_api"]]
    assert cache.exists()

    oai_list = reg.list_openai_compatible()
    assert any(m["id"] == "gemini-4-hydrogen" and m["owned_by"] == "google" for m in oai_list)


def test_server_endpoints_budget_and_no_voice_or_secrets(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import auth_manager
    import model_registry
    import server

    opts_file = tmp_path / "options.json"
    usage_file = tmp_path / "usage_stats.json"
    opts_file.write_text('{"daily_token_budget": 1000, "default_provider": "gemini_api", "default_model": "gemini-4-hydrogen"}')

    monkeypatch.setattr(server, "OPTIONS_PATH", str(opts_file))
    monkeypatch.setattr(server, "USAGE_PATH", str(usage_file))
    monkeypatch.setattr(auth_manager, "DATA_AUTH_ENV_PATH", str(tmp_path / "tokens.json"))
    monkeypatch.setattr(server, "model_reg", model_registry.ModelRegistry(cache_path=str(tmp_path / "models.json")))

    # Avoid real subprocess calls during /api/status
    monkeypatch.setattr(server.cli_mgr, "find_binary", lambda _n: None)

    client = TestClient(server.app)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["version"] == server.APP_VERSION
    assert r_health.json()["role"] == "cli_host_and_ai_gateway"

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    assert set(r_status.json()["clis"].keys()) == {"codex", "gemini", "claude"}

    r_models = client.get("/v1/models")
    assert r_models.status_code == 200
    assert r_models.json()["object"] == "list"

    # Mock LLM dispatch for decide/review/chat
    def fake_dispatch(messages, provider, model, effort="low", max_tokens=800, temperature=0.2, json_mode=False):
        if "tactic reviewer" in messages[0]["content"]:
            return ('{"verdict":"keep","score":88,"changes":{},"tactic_notes":"Καλή απόδοση","next_review_hours":6}', 320, 45)
        if "optimizer decider" in messages[0]["content"]:
            return ('{"action":"noop","changes":{},"znx_hint":"Ηλιακός ok","confidence":0.92,"reason":"Σταθερή λειτουργία","ttl_min":60}', 260, 40)
        return ("OK_CHAT", 50, 10)

    monkeypatch.setattr(server, "_dispatch_text_completion", fake_dispatch)

    r_dec = client.post("/api/v1/optimize/decide", json={"ev": {"type": "znx_shift", "sev": "med"}, "hp": {}, "znx": {}})
    assert r_dec.status_code == 200
    assert r_dec.json()["action"] == "noop"
    assert r_dec.json()["fallback"] is False

    r_rev = client.post("/api/v1/optimize/review", json={"win_h": 6, "hp": {}, "znx": {}})
    assert r_rev.status_code == 200
    assert r_rev.json()["verdict"] == "keep"
    assert r_rev.json()["score"] == 88

    r_chat = client.post("/v1/chat/completions", json={"model": "gemini-4-hydrogen", "messages": [{"role": "user", "content": "hi"}]})
    assert r_chat.status_code == 200
    assert r_chat.json()["choices"][0]["message"]["content"] == "OK_CHAT"

    monkeypatch.setattr(
        server.cli_mgr,
        "run_cli_headless",
        lambda *args, **kwargs: {"ok": True, "cli": "claude", "model": "claude-haiku-5-5", "duration_sec": 0.4, "output": "DIAG_OK"},
    )
    r_cli = client.post("/api/v1/cli/run", json={"cli": "claude", "prompt": "check sensors"})
    assert r_cli.status_code == 200
    assert r_cli.json()["output"] == "DIAG_OK"

    # Budget guard (>95% of 1000) -> fallback noop with 0 tokens
    usage_file.write_text(f'{{"date": "{server._today_key()}", "prompt_tokens": 960, "completion_tokens": 0, "total_tokens": 960}}')
    r_guard = client.post("/api/v1/optimize/decide", json={"ev": {"type": "test"}})
    assert r_guard.status_code == 200
    assert r_guard.json()["fallback"] is True
    assert r_guard.json()["action"] == "noop"
    assert r_guard.json()["usage"]["total_tokens"] == 0

    # Zero voice/TTS routes
    route_paths = {getattr(r, "path", "") for r in server.app.routes}
    assert "/api/settings/tts" not in route_paths
    assert not any("music" in p or "tts" in p for p in route_paths)

    # Zero hardcoded passwords in tool_broker/server/config
    for fname in ("tool_broker.py", "server.py", "config.yaml", "DOCS.md", "README.md"):
        content = (BRAIN_DIR / fname).read_text(encoding="utf-8")
        assert "192.168." not in content
        assert "060409" not in content


def test_claude_and_gemini_oauth_parsing_regressions(monkeypatch, tmp_path):
    import auth_manager
    import cli_manager

    monkeypatch.setattr(auth_manager, "DATA_AUTH_ENV_PATH", str(tmp_path / "tokens.json"))
    monkeypatch.setattr(auth_manager, "GEMINI_SETTINGS_PATH", str(tmp_path / "gemini_settings.json"))

    # 1. Claude JSON status with consoleProfileSignInOffered=true and loggedIn=false must NOT be treated as logged in
    mgr = cli_manager.CLIManager()
    fake_bin = tmp_path / "claude"
    fake_bin.write_text("#!/bin/sh\nexit 0\n")
    fake_bin.chmod(0o755)
    monkeypatch.setattr(mgr, "find_binary", lambda _n: str(fake_bin))

    def fake_status_run(cmd, **kwargs):
        r = MagicMock()
        r.returncode = 0
        r.stderr = ""
        r.stdout = '{"loggedIn": false, "authMethod": "none", "consoleProfileSignInOffered": true}'
        return r

    monkeypatch.setattr(auth_manager.subprocess, "run", fake_status_run)
    claude_mgr = auth_manager.ClaudeAuthManager(mgr)
    assert claude_mgr.check_status() is False
    assert claude_mgr.is_authenticated is False

    # 2. OSC-8 hyperlink + cursor positioning escapes must NOT glue "Paste code here if prompted" onto URL
    raw_pty = (
        "\x1b]8;id=1ypr6tu;https://claude.ai/oauth/authorize?I4rZLKjT8jDGeRCAtzDR\x07"
        "\x1b[38;5;246mhttps://claude.ai/oauth/authorize?I4rZLKjT8jDGeRCAtzDR\x1b[39m\x1b]8;;\x07\r\r\n"
        "\x1b[2GPaste\x1b[8Gcode\x1b[13Ghere\x1b[18Gif\x1b[21Gprompted\r\r\n"
    )
    extracted_claude = auth_manager._extract_oauth_url(raw_pty, ("claude.ai", "anthropic.com"))
    assert extracted_claude == "https://claude.ai/oauth/authorize?I4rZLKjT8jDGeRCAtzDR"

    # 3. Google OAuth URL extraction & settings.json writer
    raw_google = (
        "\x1b[?1049hPlease visit the following URL to authorize the application:\r\n\r\n"
        "https://accounts.google.com/o/oauth2/v2/auth?redirect_uri=https%3A%2F%2Fcodeassist.google.com%2Fauthcode\r\n\r\n"
        "\x1b[1GEnter the authorization code: "
    )
    extracted_google = auth_manager._extract_oauth_url(raw_google, ("accounts.google.com", "googleapis.com"))
    assert extracted_google == "https://accounts.google.com/o/oauth2/v2/auth?redirect_uri=https%3A%2F%2Fcodeassist.google.com%2Fauthcode"

    auth_manager._set_gemini_auth_type("oauth-personal")
    assert '"selectedType": "oauth-personal"' in (tmp_path / "gemini_settings.json").read_text(encoding="utf-8")


def test_gemini_fallback_and_claude_token_validation(monkeypatch, tmp_path):
    import auth_manager
    import cli_manager

    # 1. GEMINI_CLI_TRUST_WORKSPACE=true is always set and Code Assist deprecation falls back cleanly to API key
    mgr = cli_manager.CLIManager(env_provider=lambda: {"GEMINI_API_KEY": "AIzaFakeKeyForTest1234567890"})
    assert mgr.build_env()["GEMINI_CLI_TRUST_WORKSPACE"] == "true"

    fake_gem = tmp_path / "gemini"
    fake_gem.write_text("#!/bin/sh\nexit 0\n")
    fake_gem.chmod(0o755)
    monkeypatch.setattr(mgr, "find_binary", lambda _n: str(fake_gem))

    seen_envs = []

    def fake_gem_run(cmd, **kwargs):
        env = kwargs.get("env") or {}
        seen_envs.append(env)
        r = MagicMock()
        home_dir = Path(env["HOME"])
        settings_path = home_dir / ".gemini" / "settings.json"
        if len(seen_envs) == 1:
            r.returncode = 1
            r.stdout = ""
            r.stderr = "This client is no longer supported for Gemini Code Assist for individual"
            return r
        assert settings_path.is_file()
        assert '"selectedType": "gemini-api-key"' in settings_path.read_text(encoding="utf-8")
        r.returncode = 0
        r.stdout = "OK"
        r.stderr = ""
        return r

    monkeypatch.setattr(cli_manager.subprocess, "run", fake_gem_run)
    res = mgr.run_cli_headless("gemini", "Reply with exactly: OK", timeout_sec=30)
    assert res["ok"] is True
    assert res["output"] == "OK"
    assert mgr._gemini_oauth_fallback is True
    assert len(seen_envs) == 2

    # 2. Claude submit_token rejects OAuth code#state and check_status ignores corrupted tokens
    monkeypatch.setattr(auth_manager, "DATA_AUTH_ENV_PATH", str(tmp_path / "tokens.json"))
    monkeypatch.setattr(mgr, "find_binary", lambda _n: str(fake_gem))
    monkeypatch.setattr(
        auth_manager.subprocess,
        "run",
        lambda *a, **kw: MagicMock(returncode=0, stdout='{"loggedIn": false}', stderr=""),
    )
    claude_mgr = auth_manager.ClaudeAuthManager(mgr)
    bad = claude_mgr.submit_token("K52CXrZZfRRZHi_test_code#abc123state456")
    assert bad["status"] == "error"
    assert claude_mgr.check_status() is False

    # Simulate legacy saved code#state directly in tokens.json
    auth_manager.save_token_entry("CLAUDE_CODE_OAUTH_TOKEN", "K52CXrZZfRRZHi_legacy_corrupted#state999")
    assert claude_mgr.check_status() is False

    valid_tok = "sk-ant-oat01-" + ("A" * 48)
    ok_res = claude_mgr.submit_token(valid_tok)
    assert ok_res["status"] == "success"
    assert claude_mgr.check_status() is True

    valid_api = "sk-ant-api03-" + ("B" * 48)
    assert auth_manager._is_valid_claude_token(valid_api) is True


def test_version_and_status_caching(monkeypatch, tmp_path):
    import cli_manager

    data_bin = tmp_path / "data_cli" / "bin"
    data_bin.mkdir(parents=True)
    monkeypatch.setattr(cli_manager, "DATA_CLI_DIR", str(tmp_path / "data_cli"))
    monkeypatch.setitem(cli_manager.CLI_PACKAGES["codex"], "candidates", [str(data_bin / "codex")])
    fake_codex = data_bin / "codex"
    fake_codex.write_text("#!/bin/sh\nexit 0\n")
    fake_codex.chmod(0o755)

    calls = []

    def count_run(cmd, **kwargs):
        calls.append(cmd)
        r = MagicMock()
        r.returncode = 0
        r.stdout = "codex-cli 0.174.0"
        r.stderr = ""
        return r

    monkeypatch.setattr(cli_manager.subprocess, "run", count_run)
    mgr = cli_manager.CLIManager()
    v1 = mgr.get_version("codex")
    v2 = mgr.get_version("codex")
    assert v1["version"] == "0.174.0"
    assert v2["version"] == "0.174.0"
    assert len(calls) == 1
    mgr.get_version("codex", force_refresh=True)
    assert len(calls) == 2
