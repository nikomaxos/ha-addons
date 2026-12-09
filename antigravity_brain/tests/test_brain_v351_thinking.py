"""Unit tests for Antigravity Brain v3.5.1 thinking budget, safe retry & JSON fallback."""
from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

BRAIN_DIR = Path(__file__).resolve().parents[1]
if str(BRAIN_DIR) not in sys.path:
    sys.path.insert(0, str(BRAIN_DIR))

import server  # noqa: E402


def test_thinking_budget_mapping():
    assert server._thinking_budget_for("none", json_mode=False) == 0
    assert server._thinking_budget_for("low", json_mode=True) == 0
    assert server._thinking_budget_for("low", json_mode=False) == 128
    assert server._thinking_budget_for("medium", json_mode=True) == 256
    assert server._thinking_budget_for("high", json_mode=True) == 512
    assert server._thinking_budget_for("xhigh", json_mode=False) == 1024
    assert server.APP_VERSION == "3.5.1"


def test_call_gemini_api_budget_and_invalid_argument_retry(monkeypatch):
    seen_configs = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            seen_configs.append(dict(config))
            if len(seen_configs) == 1 and "thinking_config" in config:
                raise RuntimeError("400 INVALID_ARGUMENT: thinking_config not supported")
            resp = MagicMock()
            resp.text = '{"action":"noop"}'
            resp.usage_metadata = types.SimpleNamespace(prompt_token_count=40, candidates_token_count=12)
            return resp

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = FakeClient
    fake_google = types.ModuleType("google")
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)

    text, p_tok, c_tok = server._call_gemini_api(
        messages=[{"role": "user", "content": "hi"}],
        model="gemini-4-hydrogen",
        api_key="test-key",
        max_tokens=200,
        json_mode=True,
        effort="medium",
    )
    assert text == '{"action":"noop"}'
    assert p_tok == 40 and c_tok == 12
    assert len(seen_configs) == 2
    assert seen_configs[0]["thinking_config"] == {"thinking_budget": 256}
    assert seen_configs[0]["max_output_tokens"] >= 256 + 512
    assert "thinking_config" not in seen_configs[1]


def test_optimize_decide_and_review_json_fallback_no_memory_store(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "USAGE_PATH", str(tmp_path / "usage.json"))
    monkeypatch.setattr(server, "_load_usage", lambda: {
        "date": "2026-12-09",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "optimize_calls": 0,
        "cli_calls": 0,
        "chat_calls": 0,
    })
    monkeypatch.setattr(server, "_gateway_config", lambda: {
        "daily_token_budget": 250000,
        "optimizer_provider": "gemini_api",
        "optimizer_model": "gemini-4-hydrogen",
        "optimizer_thinking": "low",
        "default_provider": "gemini_api",
        "default_model": "gemini-4-hydrogen",
        "default_thinking": "low",
    })
    monkeypatch.setattr(server.mcp_mem, "is_configured", lambda: True)
    store_calls = []
    monkeypatch.setattr(server.mcp_mem, "store", lambda *a, **kw: store_calls.append((a, kw)))
    monkeypatch.setattr(server.mcp_mem, "recall", lambda *a, **kw: {"memories": []})

    seen_max_tokens = []

    def fake_dispatch_truncated(messages, prov, model, effort="low", max_tokens=800, temperature=0.2, json_mode=False):
        seen_max_tokens.append(max_tokens)
        return '{"action":"adjust","reason":"truncated', 50, 10

    monkeypatch.setattr(server, "_dispatch_text_completion", fake_dispatch_truncated)
    client = TestClient(server.app)

    r_dec = client.post("/api/v1/optimize/decide", json={"ev": {"sev": "low"}})
    assert r_dec.status_code == 200
    d_json = r_dec.json()
    assert d_json["fallback"] is True
    assert d_json["parse_error"] == "invalid_or_truncated_json"
    assert d_json["action"] == "noop"

    r_rev = client.post("/api/v1/optimize/review", json={"win_h": 6})
    assert r_rev.status_code == 200
    rv_json = r_rev.json()
    assert rv_json["fallback"] is True
    assert rv_json["parse_error"] == "invalid_or_truncated_json"
    assert rv_json["verdict"] == "keep"
    assert seen_max_tokens == [1024, 1536]
    assert store_calls == []

    def fake_dispatch_ok(messages, prov, model, effort="low", max_tokens=800, temperature=0.2, json_mode=False):
        return '{"action":"noop","changes":{},"znx_hint":"","confidence":0.9,"reason":"Όλα σταθερά.","ttl_min":60}', 45, 25

    monkeypatch.setattr(server, "_dispatch_text_completion", fake_dispatch_ok)
    r_ok = client.post("/api/v1/optimize/decide", json={"ev": {"sev": "low"}})
    assert r_ok.status_code == 200
    assert r_ok.json()["fallback"] is False
    assert r_ok.json()["reason"] == "Όλα σταθερά."
