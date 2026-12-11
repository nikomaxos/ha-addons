"""Antigravity Brain v3.5.1 — Pure Multi-CLI Host, Web Terminal & Low-Token AI Gateway."""
from __future__ import annotations

import asyncio
import datetime
import html as html_lib
import json
import logging
import os
import re
import threading
import time
import uuid
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

import requests as http_requests
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from auth_manager import (
    ClaudeAuthManager,
    CodexAuthManager,
    GoogleGeminiAuthManager,
    ensure_persistent_cli_dirs,
    load_saved_tokens,
    save_token_entry,
)
from cli_manager import CLIManager
from dashboard_html import get_dashboard_html
from mcp_memory_client import MCPMemoryClient
from model_registry import ModelRegistry
from tool_broker import install_cli_helpers, tool_broker

APP_VERSION = "3.5.1"
OPTIONS_PATH = "/data/options.json"
USAGE_PATH = "/data/usage_stats.json"
TERMINAL_SESSIONS_PATH = "/data/terminal_sessions.json"
_REMEMBER_MARKER_RE = re.compile(r"\[\[REMEMBER:\s*(.+?)\]\]", re.IGNORECASE | re.DOTALL)


class EndpointFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "/api/status" not in msg and "/health" not in msg


logging.getLogger("uvicorn.access").addFilter(EndpointFilter())


def _load_options() -> Dict[str, Any]:
    if os.path.exists(OPTIONS_PATH):
        try:
            with open(OPTIONS_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save_options(opts: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(OPTIONS_PATH) or ".", exist_ok=True)
    with open(OPTIONS_PATH, "w", encoding="utf-8") as fh:
        json.dump(opts, fh, indent=2, ensure_ascii=False)


ensure_persistent_cli_dirs()
install_cli_helpers()

_init_opts = _load_options()
PORT = int(_init_opts.get("api_port", 8000) or 8000)


def _get_keys() -> Dict[str, str]:
    opts = _load_options()
    saved = load_saved_tokens()
    legacy_key = str(
        opts.get("fast_agent_api_key")
        or opts.get("fast_agent_token")
        or ""
    ).strip()

    gemini_key = str(opts.get("gemini_api_key") or saved.get("GEMINI_API_KEY") or "").strip()
    openai_key = str(opts.get("openai_api_key") or saved.get("OPENAI_API_KEY") or "").strip()
    anthropic_key = str(opts.get("anthropic_api_key") or saved.get("ANTHROPIC_API_KEY") or "").strip()
    claude_oauth = str(saved.get("CLAUDE_CODE_OAUTH_TOKEN") or "").strip()

    if not gemini_key and legacy_key.startswith("AIza"):
        gemini_key = legacy_key
    if not openai_key and legacy_key.startswith("sk-") and not legacy_key.startswith("sk-ant-"):
        openai_key = legacy_key
    if not anthropic_key and legacy_key.startswith("sk-ant-"):
        anthropic_key = legacy_key
    if not gemini_key and not openai_key and not anthropic_key and legacy_key and "YOUR_API_KEY" not in legacy_key:
        gemini_key = legacy_key

    mem_url = str(opts.get("memory_mcp_url") or saved.get("JARVIS_MCP_URL") or "http://local-jarvis-hub:8098/mcp").strip()
    mem_tok = str(opts.get("memory_mcp_token") or saved.get("JARVIS_MCP_TOKEN") or "").strip()
    mem_proj = str(opts.get("memory_project") or "kopanos-home").strip() or "kopanos-home"

    return {
        "GEMINI_API_KEY": gemini_key,
        "OPENAI_API_KEY": openai_key,
        "ANTHROPIC_API_KEY": anthropic_key,
        "CLAUDE_CODE_OAUTH_TOKEN": claude_oauth,
        "JARVIS_MCP_URL": mem_url,
        "JARVIS_MCP_TOKEN": mem_tok,
        "JARVIS_MEMORY_PROJECT": mem_proj,
    }


cli_mgr = CLIManager(env_provider=_get_keys)
codex_mgr = CodexAuthManager(cli_mgr)
gemini_mgr = GoogleGeminiAuthManager(cli_mgr)
claude_mgr = ClaudeAuthManager(cli_mgr)
model_reg = ModelRegistry()
mcp_mem = MCPMemoryClient(
    url_provider=lambda: _get_keys().get("JARVIS_MCP_URL", ""),
    token_provider=lambda: _get_keys().get("JARVIS_MCP_TOKEN", ""),
    project_provider=lambda: _get_keys().get("JARVIS_MEMORY_PROJECT", "kopanos-home"),
)

_CLI_AUTH_MANAGERS = {
    "codex": codex_mgr,
    "gemini": gemini_mgr,
    "antigravity": gemini_mgr,
    "claude": claude_mgr,
}

recent_requests: deque = deque(maxlen=30)
_usage_lock = threading.Lock()
_term_lock = threading.Lock()


def _configure_broker_from_opts() -> None:
    opts = _load_options()
    tool_broker.configure_mariadb(
        host=str(opts.get("mariadb_host") or ""),
        user=str(opts.get("mariadb_user") or ""),
        password=str(opts.get("mariadb_password") or ""),
        database=str(opts.get("mariadb_database") or "homeassistant"),
    )


_configure_broker_from_opts()


def _today_key() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def _load_usage() -> Dict[str, Any]:
    day = _today_key()
    base = {"date": day, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "optimize_calls": 0, "cli_calls": 0, "chat_calls": 0}
    if os.path.exists(USAGE_PATH):
        try:
            with open(USAGE_PATH, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            if isinstance(d, dict) and d.get("date") == day:
                base.update(d)
        except Exception:
            pass
    return base


def _record_usage(kind: str, prompt_tok: int = 0, completion_tok: int = 0) -> Dict[str, Any]:
    with _usage_lock:
        u = _load_usage()
        u["prompt_tokens"] = int(u.get("prompt_tokens", 0)) + max(0, int(prompt_tok))
        u["completion_tokens"] = int(u.get("completion_tokens", 0)) + max(0, int(completion_tok))
        u["total_tokens"] = u["prompt_tokens"] + u["completion_tokens"]
        if kind == "optimize":
            u["optimize_calls"] = int(u.get("optimize_calls", 0)) + 1
        elif kind == "cli":
            u["cli_calls"] = int(u.get("cli_calls", 0)) + 1
        else:
            u["chat_calls"] = int(u.get("chat_calls", 0)) + 1
        try:
            os.makedirs(os.path.dirname(USAGE_PATH) or ".", exist_ok=True)
            with open(USAGE_PATH, "w", encoding="utf-8") as fh:
                json.dump(u, fh, indent=2)
        except Exception:
            pass
        return u


def _gateway_config() -> Dict[str, Any]:
    opts = _load_options()
    default_provider = str(opts.get("default_provider") or opts.get("fast_agent_engine") or "gemini_api")
    if default_provider not in ("gemini_api", "openai_api", "anthropic_api", "codex_cli", "claude_cli", "gemini_cli"):
        default_provider = "gemini_api"
    default_model = model_reg.resolve_model_alias(
        str(opts.get("default_model") or opts.get("fast_agent_model") or "gemini-4-hydrogen"),
        "gemini-4-hydrogen",
    )
    default_thinking = str(opts.get("default_thinking") or opts.get("fast_agent_thinking") or "low")
    opt_provider = str(opts.get("optimizer_provider") or "auto")
    opt_model = str(opts.get("optimizer_model") or "auto")
    opt_thinking = str(opts.get("optimizer_thinking") or "low")
    budget = int(opts.get("daily_token_budget") or 250000)
    return {
        "default_provider": default_provider,
        "default_model": default_model,
        "default_thinking": default_thinking,
        "optimizer_provider": opt_provider,
        "optimizer_model": opt_model,
        "optimizer_thinking": opt_thinking,
        "daily_token_budget": budget,
        "auto_refresh_models_on_boot": bool(opts.get("auto_refresh_models_on_boot", True)),
    }


def _strip_json_fences(raw: str) -> str:
    txt = (raw or "").strip()
    if txt.startswith("```json"):
        txt = txt[7:]
    elif txt.startswith("```"):
        txt = txt[3:]
    if txt.endswith("```"):
        txt = txt[:-3]
    return txt.strip()


def _parse_json_object(raw: str) -> Optional[Dict[str, Any]]:
    cleaned = _strip_json_fences(raw)
    try:
        val = json.loads(cleaned)
        return val if isinstance(val, dict) else None
    except Exception:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if m:
            try:
                val = json.loads(m.group(0))
                return val if isinstance(val, dict) else None
            except Exception:
                return None
    return None


def _resolve_provider_and_model(
    req_provider: str = "auto",
    req_model: str = "auto",
    for_optimizer: bool = False,
) -> Tuple[str, str]:
    keys = _get_keys()
    cfg = _gateway_config()
    prov = req_provider or "auto"
    model = model_reg.resolve_model_alias(req_model or "auto", "auto")

    if prov == "auto":
        # Infer from explicit model prefix if caller passed a concrete model name
        low_m = model.lower()
        if model != "auto":
            if low_m.startswith("claude-"):
                prov = "anthropic_api" if keys["ANTHROPIC_API_KEY"] else "claude_cli"
            elif any(low_m.startswith(p) for p in ("gpt-", "o1", "o3", "o4", "codex")):
                prov = "openai_api" if keys["OPENAI_API_KEY"] else "codex_cli"
            elif low_m.startswith("gemini-"):
                prov = "gemini_api" if keys["GEMINI_API_KEY"] else "gemini_cli"

    if prov == "auto":
        if for_optimizer:
            if keys["GEMINI_API_KEY"]:
                prov = "gemini_api"
            elif keys["ANTHROPIC_API_KEY"]:
                prov = "anthropic_api"
            elif keys["OPENAI_API_KEY"]:
                prov = "openai_api"
            elif claude_mgr.check_status():
                prov = "claude_cli"
            elif codex_mgr.check_status():
                prov = "codex_cli"
            elif gemini_mgr.check_status():
                prov = "gemini_cli"
            else:
                prov = cfg["default_provider"]
        else:
            prov = cfg["default_provider"]

    if model == "auto":
        if for_optimizer:
            defaults = {
                "gemini_api": "gemini-3.8-flash",
                "openai_api": "gpt-6-luna",
                "anthropic_api": "claude-haiku-5-5",
                "codex_cli": "gpt-6-luna",
                "claude_cli": "claude-haiku-5-5",
                "gemini_cli": "gemini-3.8-flash",
            }
            model = defaults.get(prov, cfg["default_model"])
        else:
            model = cfg["default_model"]

    return prov, model


def _thinking_budget_for(effort: str, json_mode: bool = False) -> int:
    eff = str(effort or "low").strip().lower()
    mapping = {
        "none": 0,
        "low": 0 if json_mode else 128,
        "medium": 256,
        "high": 512,
        "xhigh": 1024,
    }
    return mapping.get(eff, 256)


def _call_gemini_api(
    messages: List[Dict[str, str]],
    model: str,
    api_key: str,
    max_tokens: int = 800,
    temperature: float = 0.2,
    json_mode: bool = False,
    effort: str = "low",
) -> Tuple[str, int, int]:
    from google import genai

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    client = genai.Client(api_key=api_key)
    sys_parts = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
    contents = []
    for m in messages:
        role = m.get("role", "user")
        if role == "system":
            continue
        gem_role = "model" if role == "assistant" else "user"
        txt = str(m.get("content") or "")
        if contents and contents[-1]["role"] == gem_role:
            contents[-1]["parts"][0]["text"] += "\n" + txt
        else:
            contents.append({"role": gem_role, "parts": [{"text": txt}]})
    if not contents:
        contents = [{"role": "user", "parts": [{"text": "OK"}]}]

    budget = _thinking_budget_for(effort, json_mode=json_mode)
    effective_max_tokens = max(int(max_tokens), int(budget) + 512)
    cfg: Dict[str, Any] = {
        "temperature": temperature,
        "max_output_tokens": effective_max_tokens,
        "thinking_config": {"thinking_budget": budget},
    }
    if sys_parts:
        cfg["system_instruction"] = "\n".join(sys_parts)
    if json_mode:
        cfg["response_mime_type"] = "application/json"

    try:
        resp = client.models.generate_content(model=model, contents=contents, config=cfg)
    except Exception as exc:
        err_up = str(exc).upper()
        if "INVALID_ARGUMENT" in err_up or "THINKING" in err_up or "400" in err_up:
            cfg_no_think = {k: v for k, v in cfg.items() if k != "thinking_config"}
            resp = client.models.generate_content(model=model, contents=contents, config=cfg_no_think)
        else:
            raise
    text = (getattr(resp, "text", None) or "").strip()
    usage = getattr(resp, "usage_metadata", None)
    p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
    c_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
    if p_tok == 0:
        p_tok = max(1, sum(len(str(m.get("content", ""))) for m in messages) // 4)
    if c_tok == 0 and text:
        c_tok = max(1, len(text) // 4)
    return text, p_tok, c_tok


def _call_openai_api(
    messages: List[Dict[str, str]],
    model: str,
    api_key: str,
    max_tokens: int = 800,
    temperature: float = 0.2,
    json_mode: bool = False,
) -> Tuple[str, int, int]:
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    resp = http_requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API HTTP {resp.status_code}: {resp.text[:240]}")
    data = resp.json()
    text = (data["choices"][0]["message"].get("content") or "").strip()
    u = data.get("usage") or {}
    return text, int(u.get("prompt_tokens", 0) or 0), int(u.get("completion_tokens", 0) or 0)


def _call_anthropic_api(
    messages: List[Dict[str, str]],
    model: str,
    api_key: str,
    max_tokens: int = 800,
    temperature: float = 0.2,
) -> Tuple[str, int, int]:
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured")
    sys_parts = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
    anth_msgs = [
        {"role": ("assistant" if m.get("role") == "assistant" else "user"), "content": str(m.get("content") or "")}
        for m in messages if m.get("role") != "system"
    ]
    if not anth_msgs:
        anth_msgs = [{"role": "user", "content": "OK"}]
    payload: Dict[str, Any] = {
        "model": model,
        "messages": anth_msgs,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if sys_parts:
        payload["system"] = "\n".join(sys_parts)
    resp = http_requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Anthropic API HTTP {resp.status_code}: {resp.text[:240]}")
    data = resp.json()
    parts = [b.get("text", "") for b in (data.get("content") or []) if isinstance(b, dict) and b.get("type") == "text"]
    text = "\n".join(parts).strip()
    u = data.get("usage") or {}
    return text, int(u.get("input_tokens", 0) or 0), int(u.get("output_tokens", 0) or 0)


def _dispatch_text_completion(
    messages: List[Dict[str, str]],
    provider: str,
    model: str,
    effort: str = "low",
    max_tokens: int = 800,
    temperature: float = 0.2,
    json_mode: bool = False,
) -> Tuple[str, int, int]:
    keys = _get_keys()
    if provider == "gemini_api":
        return _call_gemini_api(messages, model, keys["GEMINI_API_KEY"], max_tokens, temperature, json_mode, effort=effort)
    if provider == "openai_api":
        return _call_openai_api(messages, model, keys["OPENAI_API_KEY"], max_tokens, temperature, json_mode)
    if provider == "anthropic_api":
        return _call_anthropic_api(messages, model, keys["ANTHROPIC_API_KEY"], max_tokens, temperature)
    if provider in ("codex_cli", "claude_cli", "gemini_cli"):
        cli_name = provider.split("_", 1)[0]
        joined = "\n\n".join(f"[{m.get('role','user').upper()}]\n{m.get('content','')}" for m in messages)
        res = cli_mgr.run_cli_headless(cli_name, joined, model=model, effort=effort, read_only=True, timeout_sec=120)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or f"{cli_name} CLI failed")
        out = res.get("output", "")
        return out, max(1, len(joined) // 4), max(1, len(out) // 4)
    raise RuntimeError(f"Unsupported provider: {provider}")


def _record_request(kind: str, provider: str, model: str, tokens: int, duration_sec: float, summary: str) -> None:
    recent_requests.appendleft({
        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "kind": kind,
        "provider": provider,
        "model": model,
        "tokens": tokens,
        "duration_sec": round(duration_sec, 2),
        "summary": html_lib.escape(str(summary or "")[:180]),
    })


def _startup_tasks() -> None:
    time.sleep(1.5)
    try:
        mcp_mem.sync_cli_mcp_configs()
    except Exception:
        pass
    codex_mgr.check_status()
    gemini_mgr.check_status()
    claude_mgr.check_status()
    try:
        mcp_mem.check_health(force=True)
    except Exception:
        pass
    cfg = _gateway_config()
    if cfg.get("auto_refresh_models_on_boot", True):
        keys = _get_keys()
        model_reg.refresh_models(
            gemini_api_key=keys["GEMINI_API_KEY"],
            openai_api_key=keys["OPENAI_API_KEY"],
            anthropic_api_key=keys["ANTHROPIC_API_KEY"],
        )


threading.Thread(target=_startup_tasks, daemon=True).start()

# ---------------------------------------------------------------------------
# FastAPI App & Routes
# ---------------------------------------------------------------------------
app = FastAPI(title="Antigravity Brain", version=APP_VERSION)


@app.get("/", response_class=HTMLResponse)
async def get_dashboard():
    return HTMLResponse(content=get_dashboard_html(), status_code=200)


@app.get("/health")
def health_check():
    cfg = _gateway_config()
    keys = _get_keys()
    return {
        "status": "ok",
        "version": APP_VERSION,
        "role": "cli_host_and_ai_gateway",
        "clis": cli_mgr.get_all_versions(),
        "keys_configured": {
            "gemini": bool(keys["GEMINI_API_KEY"]),
            "openai": bool(keys["OPENAI_API_KEY"]),
            "anthropic": bool(keys["ANTHROPIC_API_KEY"] or keys["CLAUDE_CODE_OAUTH_TOKEN"]),
        },
        "gateway": cfg,
        "usage_today": _load_usage(),
        "memory_mcp": mcp_mem.check_health(force=False),
    }


def _collect_status_snapshot() -> Dict[str, Any]:
    codex_mgr.check_status()
    gemini_mgr.check_status()
    claude_mgr.check_status()
    return {
        "status": "ok",
        "version": APP_VERSION,
        "clis": {
            "codex": codex_mgr.get_status_dict(),
            "gemini": gemini_mgr.get_status_dict(),
            "claude": claude_mgr.get_status_dict(),
        },
        "gateway": _gateway_config(),
        "usage_today": _load_usage(),
        "memory_mcp": mcp_mem.check_health(force=False),
        "models_updated_at": model_reg.get_catalog().get("updated_at"),
        "recent_requests": list(recent_requests),
    }


@app.get("/api/status")
async def get_api_status():
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _collect_status_snapshot)


# --- CLI Versions & Upgrade ---
@app.get("/api/cli/versions")
async def get_cli_versions():
    return {"status": "ok", "clis": cli_mgr.get_all_versions()}


@app.post("/api/cli/upgrade")
async def post_cli_upgrade(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    targets = body.get("targets") if isinstance(body, dict) else None
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, cli_mgr.upgrade_clis, targets)


@app.post("/api/cli/test")
async def post_cli_test(request: Request):
    data = await request.json()
    cli_name = str(data.get("cli") or "codex").strip().lower()
    if cli_name not in ("codex", "claude", "gemini"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Unsupported CLI"})
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(
        None,
        cli_mgr.run_cli_headless,
        cli_name,
        "Reply with exactly: OK",
        "auto",
        "low",
        True,
        35,
        False,
    )
    _record_request("cli_test", cli_name, res.get("model", "default"), 0, res.get("duration_sec", 0), res.get("output") or res.get("error", ""))
    return res


@app.post("/api/v1/cli/run")
async def post_cli_run(request: Request):
    """Execute a headless CLI task on behalf of JARVIS Hub or Home Assistant."""
    data = await request.json()
    cli_name = str(data.get("cli") or "auto").strip().lower()
    prompt = str(data.get("prompt") or "").strip()
    if not prompt:
        return JSONResponse(status_code=400, content={"ok": False, "error": "prompt is required"})
    if cli_name == "auto":
        for cand, mgr in (("claude", claude_mgr), ("codex", codex_mgr), ("gemini", gemini_mgr)):
            if mgr.check_status():
                cli_name = cand
                break
        if cli_name == "auto":
            cli_name = "claude" if cli_mgr.find_binary("claude") else ("codex" if cli_mgr.find_binary("codex") else "gemini")

    model = str(data.get("model") or "auto").strip()
    effort = str(data.get("effort") or "low").strip().lower()
    read_only = bool(data.get("read_only", True))
    timeout_sec = int(data.get("timeout_sec") or 120)
    json_output = bool(data.get("json_output", False))

    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(
        None,
        cli_mgr.run_cli_headless,
        cli_name,
        prompt,
        model,
        effort,
        read_only,
        timeout_sec,
        json_output,
    )
    tok = max(1, (len(prompt) + len(res.get("output", ""))) // 4)
    _record_usage("cli", len(prompt) // 4, len(res.get("output", "")) // 4)
    _record_request("cli_run", cli_name, res.get("model", "default"), tok, res.get("duration_sec", 0), prompt[:100])
    return res


# --- Model Registry & Auto-Update ---
@app.get("/api/models")
async def get_models_catalog():
    return model_reg.get_catalog()


@app.post("/api/models/refresh")
async def post_models_refresh():
    keys = _get_keys()
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        model_reg.refresh_models,
        keys["GEMINI_API_KEY"],
        keys["OPENAI_API_KEY"],
        keys["ANTHROPIC_API_KEY"],
    )


@app.get("/v1/models")
async def list_models_openai():
    return {"object": "list", "data": model_reg.list_openai_compatible()}


# --- Auth Endpoints (Ingress-Safe) ---
@app.post("/api/auth/{cli_name}/start")
async def post_auth_start(cli_name: str):
    mgr = _CLI_AUTH_MANAGERS.get(cli_name.lower())
    if not mgr:
        return JSONResponse(status_code=404, content={"status": "error", "message": "Unknown CLI"})
    return mgr.start_auth_flow(force=True)


@app.post("/api/auth/{cli_name}/check")
async def post_auth_check(cli_name: str):
    mgr = _CLI_AUTH_MANAGERS.get(cli_name.lower())
    if not mgr:
        return JSONResponse(status_code=404, content={"status": "error", "message": "Unknown CLI"})
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, mgr.check_status, True)
    return await loop.run_in_executor(None, mgr.get_status_dict)


@app.post("/api/auth/{cli_name}/submit-code")
async def post_auth_submit_code(cli_name: str, request: Request):
    mgr = _CLI_AUTH_MANAGERS.get(cli_name.lower())
    if not mgr:
        return JSONResponse(status_code=404, content={"status": "error", "message": "Unknown CLI"})
    data = await request.json()
    return mgr.submit_auth_code(str(data.get("code") or ""))


@app.post("/api/auth/{cli_name}/set-token")
async def post_auth_set_token(cli_name: str, request: Request):
    mgr = _CLI_AUTH_MANAGERS.get(cli_name.lower())
    if not mgr:
        return JSONResponse(status_code=404, content={"status": "error", "message": "Unknown CLI"})
    data = await request.json()
    return mgr.submit_token(str(data.get("token") or ""))


@app.post("/api/auth/{cli_name}/logout")
async def post_auth_logout(cli_name: str):
    mgr = _CLI_AUTH_MANAGERS.get(cli_name.lower())
    if not mgr:
        return JSONResponse(status_code=404, content={"status": "error", "message": "Unknown CLI"})
    return mgr.logout()


# --- Gateway Settings ---
@app.post("/api/settings/gateway")
async def post_gateway_settings(request: Request):
    data = await request.json()
    opts = _load_options()
    for field in (
        "default_provider", "default_model", "default_thinking",
        "optimizer_provider", "optimizer_model", "optimizer_thinking",
        "daily_token_budget",
    ):
        if field in data and data[field] is not None:
            opts[field] = data[field]
    _save_options(opts)
    return {"status": "ok", "gateway": _gateway_config()}


# --- OpenAI-Compatible Chat Completions Gateway (Pure Gateway, Zero Voice Side-Effects) ---
@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    started = time.time()
    data = await request.json()
    messages = data.get("messages", [])
    req_model = str(data.get("model") or "auto")
    req_provider = str(data.get("provider") or "auto")
    max_tokens = int(data.get("max_tokens") or 800)
    temperature = float(data.get("temperature") if data.get("temperature") is not None else 0.2)
    json_mode = isinstance(data.get("response_format"), dict) and data["response_format"].get("type") == "json_object"

    prov, model = _resolve_provider_and_model(req_provider=req_provider, req_model=req_model, for_optimizer=False)
    cfg = _gateway_config()
    usage_now = _load_usage()
    if usage_now["total_tokens"] >= cfg["daily_token_budget"]:
        return JSONResponse(status_code=429, content={"error": {"message": "Daily token budget reached", "type": "budget_guard"}})

    try:
        loop = asyncio.get_running_loop()
        content, p_tok, c_tok = await loop.run_in_executor(
            None,
            _dispatch_text_completion,
            messages,
            prov,
            model,
            cfg["default_thinking"],
            max_tokens,
            temperature,
            json_mode,
        )
        _record_usage("chat", p_tok, c_tok)
        _record_request("chat", prov, model, p_tok + c_tok, time.time() - started, content[:120])
        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "provider": prov,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }],
            "usage": {
                "prompt_tokens": p_tok,
                "completion_tokens": c_tok,
                "total_tokens": p_tok + c_tok,
            },
        }
    except Exception as exc:
        _record_request("chat_error", prov, model, 0, time.time() - started, str(exc))
        return JSONResponse(status_code=502, content={"error": {"message": str(exc), "type": "gateway_error"}})


# --- Minimal-Token HP & ZNX Optimization Endpoints ---
_OPT_DECIDE_SYS = (
    "HP+DHW optimizer decider. Hierarchy STRICT: 1.SAFETY 2.COMFORT 3.ECONOMY. "
    "Input JSON: ev(event), hp(compress/temp/flow/eeprom/cfg), znx(solar/boiler/cfg), hist, optional logos(cal_w/alarm/diag/mode/days/masked) & mcp. "
    "Physics & Locks: At t_out<=4.0C Panasonic T-CAP floors compressor at 34Hz regardless of hp_ultra_low_max_hz/hp_ramp_multiplier/hp_space_heat_pump_duty — "
    "NEVER propose changes to those 3 helpers when t_out<=4.0C (prefer noop). "
    "Quiet Mode (level=3) is manually locked & Boiler is excluded from DHW (Solar-only DHW) — NEVER override Quiet Mode or Boiler DHW. "
    "logos telemetry is read-only diagnostic context; IGNORE logos.alarm when logos.masked=true (defrost or freq<15Hz). "
    "Never propose changes when eeprom near limit or legionella active. Only tune allowed helpers "
    "(input_number.hp_ramp_multiplier, input_number.hp_ultra_low_max_hz, input_number.hp_ramp_step_interval_min, "
    "input_number.hp_quiet3_threshold, input_number.hp_space_heat_pump_duty, input_number.solar_min_usable_temp, "
    "input_number.solar_switchover_hysteresis, input_number.boiler_target_temp, input_number.boiler_hp_boost_shift, "
    "input_number.boiler_hp_charge_duration_min). Prefer noop if stable. "
    "Return STRICT JSON only: "
    "{\"action\":\"noop|adjust|pause|alert\",\"changes\":{},\"znx_hint\":\"\",\"confidence\":0.0,\"reason\":\"<=140 chars Greek\",\"ttl_min\":60}"
)

_OPT_REVIEW_SYS = (
    "HP+DHW periodic tactic reviewer. Hierarchy STRICT: 1.SAFETY 2.COMFORT 3.ECONOMY. "
    "Evaluate window metrics, decisions, COP/kWh_HDD, comfort, EEPROM ratio, solar-only DHW (boiler locked off), Quiet Mode locked manual. "
    "Physics: At t_out<=4.0C compressor minimum is 34Hz — NEVER propose tuning max_hz/ramp_multiplier/pump_duty in t_out<=4.0C. "
    "Read-only logos telemetry (ignore alarm if logos.masked=true during defrost or freq<15Hz). "
    "Return STRICT JSON only: "
    "{\"verdict\":\"keep|tune|rollback_last|pause\",\"score\":0,\"changes\":{},\"tactic_notes\":\"<=240 chars Greek\",\"next_review_hours\":6}"
)


@app.post("/api/v1/optimize/decide")
async def post_optimize_decide(request: Request):
    started = time.time()
    packet = await request.json()
    cfg = _gateway_config()
    usage_now = _load_usage()

    # Budget guard (>95% of daily cap -> deterministic safe noop at 0 tokens)
    if usage_now["total_tokens"] >= int(cfg["daily_token_budget"] * 0.95):
        return {
            "action": "noop",
            "changes": {},
            "znx_hint": "",
            "confidence": 1.0,
            "reason": "Εφεδρεία token budget — διατήρηση τρέχουσας ρύθμισης.",
            "ttl_min": 60,
            "fallback": True,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }

    compact_payload = json.dumps(packet, ensure_ascii=False, separators=(",", ":"))
    if len(compact_payload) > 3400:
        compact_payload = compact_payload[:3400]

    # Fail-open long-term memory recall (<260 chars) for HP/ZNX context
    if mcp_mem.is_configured():
        try:
            ev_name = str(((packet.get("ev") or {}) if isinstance(packet, dict) else {}).get("entity") or "HP ZNX optimization")
            rec = mcp_mem.recall(f"HP ZNX {ev_name}", limit=2, timeout_sec=1.5)
            mems = rec.get("memories") or []
            if mems and isinstance(packet, dict):
                snippets = [str((m or {}).get("fact") or m)[:90] for m in mems[:2]]
                packet_with_mem = dict(packet)
                packet_with_mem["mem"] = " | ".join(snippets)[:260]
                compact_payload = json.dumps(packet_with_mem, ensure_ascii=False, separators=(",", ":"))[:3600]
        except Exception:
            pass

    prov, model = _resolve_provider_and_model(
        req_provider=cfg["optimizer_provider"],
        req_model=cfg["optimizer_model"],
        for_optimizer=True,
    )
    sev = str(((packet.get("ev") or {}) if isinstance(packet, dict) else {}).get("sev") or "low").lower()
    effort = "medium" if sev == "high" else cfg["optimizer_thinking"]
    messages = [
        {"role": "system", "content": _OPT_DECIDE_SYS},
        {"role": "user", "content": compact_payload},
    ]

    try:
        loop = asyncio.get_running_loop()
        raw, p_tok, c_tok = await loop.run_in_executor(
            None,
            _dispatch_text_completion,
            messages,
            prov,
            model,
            effort,
            1024,
            0.1,
            True,
        )
        parsed = _parse_json_object(raw)
        if not isinstance(parsed, dict):
            _record_usage("optimize", p_tok, c_tok)
            _record_request("opt_decide_parse_err", prov, model, p_tok + c_tok, time.time() - started, f"Invalid JSON: {(raw or '')[:120]}")
            return {
                "action": "noop",
                "changes": {},
                "znx_hint": "",
                "confidence": 0.0,
                "reason": "Fallback ασφαλείας (invalid/truncated JSON)",
                "ttl_min": 60,
                "provider": prov,
                "model": model,
                "fallback": True,
                "parse_error": "invalid_or_truncated_json",
                "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok, "total_tokens": p_tok + c_tok},
            }
        action = str(parsed.get("action") or "noop").lower()
        if action not in ("noop", "adjust", "pause", "alert"):
            action = "noop"
        out = {
            "action": action,
            "changes": parsed.get("changes") if isinstance(parsed.get("changes"), dict) else {},
            "znx_hint": str(parsed.get("znx_hint") or "")[:120],
            "confidence": float(parsed.get("confidence") or 0.5),
            "reason": str(parsed.get("reason") or "Αξιολόγηση συμβάντος.")[:180],
            "ttl_min": max(15, min(720, int(parsed.get("ttl_min") or 60))),
            "provider": prov,
            "model": model,
            "fallback": False,
            "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok, "total_tokens": p_tok + c_tok},
        }
        _record_usage("optimize", p_tok, c_tok)
        _record_request("opt_decide", prov, model, p_tok + c_tok, time.time() - started, f"{action}: {out['reason']}")
        if action in ("adjust", "pause", "alert") and mcp_mem.is_configured():
            fact = f"HP Optimizer decide ({action}): {out['reason']} changes={json.dumps(out['changes'], ensure_ascii=False)}"[:260]
            threading.Thread(
                target=mcp_mem.store,
                args=(fact,),
                kwargs={"category": "home_fact", "subject": "hp_optimizer", "timeout_sec": 3.0},
                daemon=True,
            ).start()
        return out
    except Exception as exc:
        _record_request("opt_decide_err", prov, model, 0, time.time() - started, str(exc))
        return {
            "action": "noop",
            "changes": {},
            "znx_hint": "",
            "confidence": 0.0,
            "reason": f"Fallback ασφαλείας ({type(exc).__name__})",
            "ttl_min": 60,
            "fallback": True,
            "error": str(exc),
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }


@app.post("/api/v1/optimize/review")
async def post_optimize_review(request: Request):
    started = time.time()
    scorecard = await request.json()
    cfg = _gateway_config()
    usage_now = _load_usage()

    if usage_now["total_tokens"] >= int(cfg["daily_token_budget"] * 0.95):
        return {
            "verdict": "keep",
            "score": 80,
            "changes": {},
            "tactic_notes": "Εφεδρεία token budget — διατήρηση τακτικής.",
            "next_review_hours": 6,
            "fallback": True,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }

    compact_payload = json.dumps(scorecard, ensure_ascii=False, separators=(",", ":"))
    if len(compact_payload) > 4200:
        compact_payload = compact_payload[:4200]

    if mcp_mem.is_configured():
        try:
            rec = mcp_mem.recall("HP ZNX tactic review optimization", limit=2, timeout_sec=1.5)
            mems = rec.get("memories") or []
            if mems and isinstance(scorecard, dict):
                snippets = [str((m or {}).get("fact") or m)[:90] for m in mems[:2]]
                sc_mem = dict(scorecard)
                sc_mem["mem"] = " | ".join(snippets)[:260]
                compact_payload = json.dumps(sc_mem, ensure_ascii=False, separators=(",", ":"))[:4500]
        except Exception:
            pass

    prov, model = _resolve_provider_and_model(
        req_provider=cfg["optimizer_provider"],
        req_model=cfg["optimizer_model"],
        for_optimizer=True,
    )
    messages = [
        {"role": "system", "content": _OPT_REVIEW_SYS},
        {"role": "user", "content": compact_payload},
    ]

    try:
        loop = asyncio.get_running_loop()
        raw, p_tok, c_tok = await loop.run_in_executor(
            None,
            _dispatch_text_completion,
            messages,
            prov,
            model,
            "medium",
            1536,
            0.1,
            True,
        )
        parsed = _parse_json_object(raw)
        if not isinstance(parsed, dict):
            _record_usage("optimize", p_tok, c_tok)
            _record_request("opt_review_parse_err", prov, model, p_tok + c_tok, time.time() - started, f"Invalid JSON: {(raw or '')[:120]}")
            return {
                "verdict": "keep",
                "score": 75,
                "changes": {},
                "tactic_notes": "Fallback διατήρησης τακτικής (invalid/truncated JSON)",
                "next_review_hours": 6,
                "provider": prov,
                "model": model,
                "fallback": True,
                "parse_error": "invalid_or_truncated_json",
                "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok, "total_tokens": p_tok + c_tok},
            }
        verdict = str(parsed.get("verdict") or "keep").lower()
        if verdict not in ("keep", "tune", "rollback_last", "pause"):
            verdict = "keep"
        score = max(0, min(100, int(parsed.get("score") if parsed.get("score") is not None else 75)))
        out = {
            "verdict": verdict,
            "score": score,
            "changes": parsed.get("changes") if isinstance(parsed.get("changes"), dict) else {},
            "tactic_notes": str(parsed.get("tactic_notes") or "Σταθερή απόδοση.")[:260],
            "next_review_hours": max(3, min(24, int(parsed.get("next_review_hours") or 6))),
            "provider": prov,
            "model": model,
            "fallback": False,
            "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok, "total_tokens": p_tok + c_tok},
        }
        _record_usage("optimize", p_tok, c_tok)
        _record_request("opt_review", prov, model, p_tok + c_tok, time.time() - started, f"{verdict} ({score}/100): {out['tactic_notes']}")
        if verdict in ("tune", "pause", "rollback_last") and mcp_mem.is_configured():
            fact = f"HP Tactic Review ({verdict}, {score}/100): {out['tactic_notes']}"[:260]
            threading.Thread(
                target=mcp_mem.store,
                args=(fact,),
                kwargs={"category": "home_fact", "subject": "hp_optimizer", "timeout_sec": 3.0},
                daemon=True,
            ).start()
        return out
    except Exception as exc:
        _record_request("opt_review_err", prov, model, 0, time.time() - started, str(exc))
        return {
            "verdict": "keep",
            "score": 75,
            "changes": {},
            "tactic_notes": f"Fallback διατήρησης τακτικής ({type(exc).__name__})",
            "next_review_hours": 6,
            "fallback": True,
            "error": str(exc),
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }


# --- Shared Long-Term Memory MCP Proxy & Settings ---
@app.get("/api/memory/status")
async def get_memory_status():
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, mcp_mem.check_health, True)


@app.get("/api/memory/list")
async def get_memory_list(project: str = "all", category: str = "", limit: int = 30):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        lambda: mcp_mem.list_memories(project=project, category=category or None, limit=limit),
    )


@app.post("/api/memory/recall")
async def post_memory_recall(request: Request):
    data = await request.json()
    q = str(data.get("query") or "").strip()
    proj = data.get("project")
    limit = int(data.get("limit") or 6)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: mcp_mem.recall(q, project=proj, limit=limit))


@app.post("/api/memory/store")
async def post_memory_store(request: Request):
    data = await request.json()
    fact = str(data.get("fact") or "").strip()
    proj = data.get("project")
    cat = str(data.get("category") or "general")
    subj = str(data.get("subject") or "")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        lambda: mcp_mem.store(fact, project=proj, category=cat, subject=subj),
    )


@app.post("/api/memory/forget")
async def post_memory_forget(request: Request):
    data = await request.json()
    target = str(data.get("target") or "").strip()
    proj = data.get("project")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: mcp_mem.forget(target, project=proj))


@app.post("/api/settings/memory")
async def post_memory_settings(request: Request):
    data = await request.json()
    opts = _load_options()
    if "memory_mcp_url" in data and data["memory_mcp_url"] is not None:
        url_val = str(data["memory_mcp_url"]).strip()
        if url_val:
            opts["memory_mcp_url"] = url_val
            save_token_entry("JARVIS_MCP_URL", url_val)
    if "memory_project" in data and data["memory_project"] is not None:
        proj_val = str(data["memory_project"]).strip() or "kopanos-home"
        opts["memory_project"] = proj_val
    if "memory_mcp_token" in data and data["memory_mcp_token"] is not None:
        tok_val = str(data["memory_mcp_token"]).strip()
        if tok_val:
            opts["memory_mcp_token"] = tok_val
            save_token_entry("JARVIS_MCP_TOKEN", tok_val)
    _save_options(opts)
    loop = asyncio.get_running_loop()
    sync_res = await loop.run_in_executor(None, mcp_mem.sync_cli_mcp_configs)
    health = await loop.run_in_executor(None, mcp_mem.check_health, True)
    return {"status": "ok", "sync": sync_res, "memory_mcp": health}


# --- Interactive Web CLI Chat Terminal & Persisted Sessions ---
def _load_terminal_sessions() -> Dict[str, Any]:
    if not os.path.exists(TERMINAL_SESSIONS_PATH):
        return {}
    try:
        with open(TERMINAL_SESSIONS_PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_terminal_sessions(data: Dict[str, Any]) -> None:
    try:
        # Keep max 10 most recent sessions
        if len(data) > 10:
            ordered = sorted(
                data.items(),
                key=lambda kv: str((kv[1] or {}).get("updated_at") or ""),
                reverse=True,
            )[:10]
            data = dict(ordered)
        os.makedirs(os.path.dirname(TERMINAL_SESSIONS_PATH) or ".", exist_ok=True)
        with open(TERMINAL_SESSIONS_PATH, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
    except Exception:
        pass


def _get_session_turns(session_id: str) -> List[Dict[str, Any]]:
    sid = (session_id or "default").strip() or "default"
    with _term_lock:
        sessions = _load_terminal_sessions()
        entry = sessions.get(sid) or {}
        turns = entry.get("turns") or []
        return list(turns) if isinstance(turns, list) else []


def _append_session_turns(session_id: str, new_turns: List[Dict[str, Any]]) -> None:
    sid = (session_id or "default").strip() or "default"
    with _term_lock:
        sessions = _load_terminal_sessions()
        entry = sessions.get(sid) or {"turns": []}
        turns = list(entry.get("turns") or [])
        turns.extend(new_turns)
        if len(turns) > 24:
            turns = turns[-24:]
        sessions[sid] = {
            "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "turns": turns,
        }
        _save_terminal_sessions(sessions)


def _clear_session_turns(session_id: str) -> None:
    sid = (session_id or "default").strip() or "default"
    with _term_lock:
        sessions = _load_terminal_sessions()
        if sid in sessions:
            sessions.pop(sid, None)
            _save_terminal_sessions(sessions)


def _select_terminal_cli(requested_cli: str) -> str:
    cli_name = (requested_cli or "auto").strip().lower()
    if cli_name in ("codex", "claude", "gemini"):
        return cli_name
    for cand, mgr in (("gemini", gemini_mgr), ("codex", codex_mgr), ("claude", claude_mgr)):
        if mgr.check_status():
            return cand
    for cand in ("gemini", "codex", "claude"):
        if cli_mgr.find_binary(cand):
            return cand
    return "gemini"


def _build_terminal_prompt(
    user_message: str,
    recalled_memories: List[Any],
    history_turns: List[Dict[str, Any]],
    use_memory: bool,
    project: str,
) -> str:
    parts: List[str] = []
    if use_memory:
        parts.append(
            "[SYSTEM CONTEXT]\n"
            f"Είσαι AI CLI agent μέσα στο Antigravity Brain Web Terminal (project='{project}'). "
            "Έχεις πρόσβαση στο MCP server `jarvis_memory` (tools: memory_recall, memory_store, memory_list, memory_forget) "
            "και στο shell helper `jarvis-memory` αν το υποστηρίζει το περιβάλλον σου. "
            "Αν ο χρήστης σου ζητήσει να θυμάσαι ένα νέο μόνιμο γεγονός ή προτίμηση και δεν μπορείς να καλέσεις απευθείας το MCP tool memory_store, "
            "συμπερίλαβε στο τέλος της απάντησής σου τη γραμμή: [[REMEMBER: <σύντομο αυτοτελές γεγονός>]].\n"
            "Απάντα συνοπτικά και καθαρά στη γλώσσα του χρήστη."
        )
    if recalled_memories:
        mem_lines: List[str] = []
        for item in recalled_memories[:4]:
            if isinstance(item, dict):
                f = str(item.get("fact") or "").strip()
                cat = str(item.get("category") or "").strip()
                if f:
                    mem_lines.append(f"- [{cat}] {f}" if cat else f"- {f}")
            elif isinstance(item, str) and item.strip():
                mem_lines.append(f"- {item.strip()}")
        if mem_lines:
            parts.append("[LONG-TERM MEMORY (JARVIS MCP)]\n" + "\n".join(mem_lines))

    recent = history_turns[-8:]
    if recent:
        hist_lines: List[str] = []
        for t in recent:
            role = str(t.get("role") or "user").upper()
            txt = str(t.get("content") or "").strip()
            if txt:
                hist_lines.append(f"{role}: {txt[:420]}")
        if hist_lines:
            parts.append("[RECENT CONVERSATION]\n" + "\n".join(hist_lines))

    parts.append("[USER MESSAGE]\n" + user_message)
    return "\n\n".join(parts)


def _execute_terminal_turn(payload: Dict[str, Any]) -> Dict[str, Any]:
    started = time.time()
    session_id = str(payload.get("session_id") or "default").strip() or "default"
    raw_msg = str(payload.get("message") or payload.get("prompt") or "").strip()
    if not raw_msg:
        return {"ok": False, "error": "Το μήνυμα είναι κενό.", "output": ""}

    project = str(payload.get("project") or _get_keys().get("JARVIS_MEMORY_PROJECT") or "kopanos-home").strip() or "kopanos-home"
    use_memory = bool(payload.get("use_memory", True))
    cli_name = _select_terminal_cli(str(payload.get("cli") or "auto"))
    model = str(payload.get("model") or "auto").strip() or "auto"
    effort = str(payload.get("effort") or "low").strip().lower() or "low"
    read_only = bool(payload.get("read_only", True))
    timeout_sec = max(10, min(300, int(payload.get("timeout_sec") or 120)))

    ts_now = datetime.datetime.now().strftime("%H:%M:%S")

    # 1. Zero-token instant slash commands
    if raw_msg.startswith("/"):
        parts = raw_msg.split(None, 1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/help":
            out_txt = (
                "Διαθέσιμες εντολές Terminal (0 LLM tokens):\n"
                "  /remember <γεγονός>  -> Αποθήκευση στο JARVIS MCP Long-Term Memory\n"
                "  /recall <αναζήτηση>  -> Αναζήτηση στη μακροπρόθεσμη μνήμη MCP\n"
                "  /memories            -> Λίστα αποθηκευμένων μνημών MCP\n"
                "  /forget <id|κείμενο> -> Διαγραφή μνήμης από MCP\n"
                "  /status              -> Κατάσταση CLIs & JARVIS MCP Memory\n"
                "  /clear               -> Καθαρισμός ιστορικού terminal\n"
                "  /help                -> Εμφάνιση αυτής της βοήθειας"
            )
            return {"ok": True, "cli": "system", "model": "slash", "output": out_txt, "duration_sec": 0.0, "slash_command": cmd, "recalled_memories": [], "stored_memories": []}

        if cmd == "/clear":
            _clear_session_turns(session_id)
            return {"ok": True, "cli": "system", "model": "slash", "output": "Το ιστορικό της συνεδρίας καθαρίστηκε.", "duration_sec": 0.0, "slash_command": cmd, "cleared": True, "recalled_memories": [], "stored_memories": []}

        if cmd == "/status":
            snap = _collect_status_snapshot()
            cli_lines = [f"  - {k}: auth={v.get('authenticated')} ver={v.get('version')}" for k, v in snap["clis"].items()]
            mm = snap["memory_mcp"]
            out_txt = (
                f"Antigravity Brain v{APP_VERSION}\n"
                + "\n".join(cli_lines)
                + f"\n  - jarvis_memory MCP: ok={mm.get('ok')} configured={mm.get('configured')} memories={mm.get('memory_count')} url={mm.get('url')}"
            )
            return {"ok": True, "cli": "system", "model": "slash", "output": out_txt, "duration_sec": round(time.time() - started, 2), "slash_command": cmd, "recalled_memories": [], "stored_memories": []}

        if cmd == "/remember":
            if not arg:
                return {"ok": False, "cli": "mcp", "model": "slash", "output": "", "error": "Χρήση: /remember <γεγονός προς αποθήκευση>", "slash_command": cmd}
            res = mcp_mem.store(arg, project=project, category="general", subject="web_terminal")
            if not res.get("ok"):
                return {"ok": False, "cli": "mcp", "model": "slash", "output": "", "error": res.get("error") or "Αποτυχία MCP store", "slash_command": cmd}
            out_txt = f"🧠 Αποθηκεύτηκε στη μνήμη MCP ({project}): {arg}"
            _append_session_turns(session_id, [
                {"role": "user", "content": raw_msg, "ts": ts_now, "cli": "mcp"},
                {"role": "assistant", "content": out_txt, "ts": ts_now, "cli": "mcp"},
            ])
            return {"ok": True, "cli": "mcp", "model": "memory_store", "output": out_txt, "duration_sec": round(time.time() - started, 2), "slash_command": cmd, "recalled_memories": [], "stored_memories": [arg]}

        if cmd == "/recall":
            if not arg:
                return {"ok": False, "cli": "mcp", "model": "slash", "output": "", "error": "Χρήση: /recall <λέξεις αναζήτησης>", "slash_command": cmd}
            res = mcp_mem.recall(arg, project="all", limit=8)
            if not res.get("ok"):
                return {"ok": False, "cli": "mcp", "model": "slash", "output": "", "error": res.get("error") or "Αποτυχία MCP recall", "slash_command": cmd}
            mems = res.get("memories") or []
            if not mems:
                out_txt = f"🔍 Δεν βρέθηκαν μνήμες για: '{arg}'."
            else:
                lines = [f"🔍 Βρέθηκαν {len(mems)} μνήμες για '{arg}':"]
                for m in mems:
                    if isinstance(m, dict):
                        lines.append(f"  #{m.get('id', '?')} [{m.get('project', 'global')}/{m.get('category', 'general')}] {m.get('fact', '')}")
                    else:
                        lines.append(f"  - {m}")
                out_txt = "\n".join(lines)
            return {"ok": True, "cli": "mcp", "model": "memory_recall", "output": out_txt, "duration_sec": round(time.time() - started, 2), "slash_command": cmd, "recalled_memories": mems, "stored_memories": []}

        if cmd == "/memories":
            res = mcp_mem.list_memories(project=arg or "all", limit=25)
            if not res.get("ok"):
                return {"ok": False, "cli": "mcp", "model": "slash", "output": "", "error": res.get("error") or "Αποτυχία MCP list", "slash_command": cmd}
            mems = res.get("memories") or []
            projs = res.get("projects") or []
            proj_summary = ", ".join(f"{p.get('project')}:{p.get('count')}" for p in projs if isinstance(p, dict))
            lines = [f"🧠 Μακροπρόθεσμη Μνήμη MCP ({len(mems)} εγγραφές | {proj_summary or 'none'}):"]
            for m in mems:
                lines.append(f"  #{m.get('id', '?')} [{m.get('project', 'global')}/{m.get('category', 'general')}] {m.get('fact', '')}")
            if not mems:
                lines.append("  (Καμία αποθηκευμένη μνήμη ακόμη)")
            return {"ok": True, "cli": "mcp", "model": "memory_list", "output": "\n".join(lines), "duration_sec": round(time.time() - started, 2), "slash_command": cmd, "recalled_memories": mems, "stored_memories": []}

        if cmd == "/forget":
            if not arg:
                return {"ok": False, "cli": "mcp", "model": "slash", "output": "", "error": "Χρήση: /forget <ID ή κείμενο>", "slash_command": cmd}
            res = mcp_mem.forget(arg)
            if not res.get("ok"):
                return {"ok": False, "cli": "mcp", "model": "slash", "output": "", "error": res.get("error") or "Αποτυχία MCP forget", "slash_command": cmd}
            return {"ok": True, "cli": "mcp", "model": "memory_forget", "output": f"🗑️ {res.get('message')}", "duration_sec": round(time.time() - started, 2), "slash_command": cmd, "recalled_memories": [], "stored_memories": []}

    # 2. Normal CLI Chat Turn (with optional MCP Memory Recall + Multi-Turn Context)
    recalled: List[Any] = []
    if use_memory and mcp_mem.is_configured():
        rec = mcp_mem.recall(raw_msg, project="all", limit=4, timeout_sec=3.0)
        if rec.get("ok"):
            recalled = rec.get("memories") or []

    history_turns = _get_session_turns(session_id)
    full_prompt = _build_terminal_prompt(
        user_message=raw_msg,
        recalled_memories=recalled,
        history_turns=history_turns,
        use_memory=use_memory,
        project=project,
    )

    res = cli_mgr.run_cli_headless(
        cli_name=cli_name,
        prompt=full_prompt,
        model=model,
        effort=effort,
        read_only=read_only,
        timeout_sec=timeout_sec,
        json_output=False,
        session_id=session_id,
    )

    out_text = str(res.get("output") or "")
    stored_facts: List[str] = []
    if use_memory and out_text:
        matches = _REMEMBER_MARKER_RE.findall(out_text)
        if matches:
            for fact_cand in matches:
                clean_fact = fact_cand.strip()
                if clean_fact and mcp_mem.is_configured():
                    s_res = mcp_mem.store(clean_fact, project=project, category="general", subject="cli_terminal")
                    if s_res.get("ok"):
                        stored_facts.append(clean_fact)
            out_text = _REMEMBER_MARKER_RE.sub("", out_text).strip()

    tok_est = max(1, (len(full_prompt) + len(out_text)) // 4) if res.get("ok") else 0
    if res.get("ok"):
        _record_usage("cli", len(full_prompt) // 4, len(out_text) // 4)
        _append_session_turns(session_id, [
            {"role": "user", "content": raw_msg, "ts": ts_now, "cli": cli_name},
            {
                "role": "assistant",
                "content": out_text,
                "ts": datetime.datetime.now().strftime("%H:%M:%S"),
                "cli": cli_name,
                "model": res.get("model", model),
                "recalled_count": len(recalled),
                "stored_memories": stored_facts,
            },
        ])
    _record_request("terminal_chat", cli_name, res.get("model", model), tok_est, res.get("duration_sec", 0), raw_msg[:100])

    return {
        "ok": bool(res.get("ok")),
        "cli": cli_name,
        "model": res.get("model", model),
        "returncode": res.get("returncode", 0),
        "duration_sec": res.get("duration_sec", round(time.time() - started, 2)),
        "output": out_text,
        "stderr": res.get("stderr", ""),
        "error": res.get("error", ""),
        "recalled_memories": recalled,
        "stored_memories": stored_facts,
        "slash_command": None,
    }


@app.get("/api/terminal/session/{session_id}")
async def get_terminal_session(session_id: str):
    turns = _get_session_turns(session_id)
    return {"ok": True, "session_id": session_id, "turns": turns}


@app.delete("/api/terminal/session/{session_id}")
async def delete_terminal_session(session_id: str):
    _clear_session_turns(session_id)
    return {"ok": True, "session_id": session_id, "cleared": True}


@app.post("/api/terminal/abort")
async def post_terminal_abort(request: Request):
    data = await request.json()
    sid = str(data.get("session_id") or "").strip()
    stopped = cli_mgr.abort_session(sid)
    return {"ok": True, "session_id": sid, "aborted": stopped}


@app.post("/api/terminal/chat")
async def post_terminal_chat(request: Request):
    data = await request.json()
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _execute_terminal_turn, data if isinstance(data, dict) else {})


@app.post("/api/terminal/chat/stream")
async def post_terminal_chat_stream(request: Request):
    data = await request.json()
    payload = data if isinstance(data, dict) else {}

    async def event_gen():
        cli_hint = str(payload.get("cli") or "auto")
        yield f"event: start\ndata: {json.dumps({'cli': cli_hint, 'ts': time.time()})}\n\n"
        loop = asyncio.get_running_loop()
        task = loop.run_in_executor(None, _execute_terminal_turn, payload)
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=3.0)
            if not done:
                yield f"event: ping\ndata: {json.dumps({'ts': time.time()})}\n\n"
        try:
            res = await task
        except Exception as exc:
            res = {"ok": False, "cli": cli_hint, "output": "", "error": str(exc)}
        yield f"event: result\ndata: {json.dumps(res, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    print(f"Starting Antigravity Brain v{APP_VERSION} (Pure CLI Host & AI Gateway)", flush=True)
    print(f"  Port: {PORT}", flush=True)
    uvicorn.run(app, host="0.0.0.0", port=PORT)
