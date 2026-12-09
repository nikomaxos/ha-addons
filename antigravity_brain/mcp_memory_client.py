"""Shared Streamable-HTTP MCP Client & Multi-CLI Config Sync for JARVIS Long-Term Memory."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional

import requests as http_requests

GEMINI_SETTINGS_PATH = "/data/.gemini/settings.json"
CLAUDE_MCP_CONFIG_PATH = "/data/mcp_servers.json"
CODEX_CONFIG_PATH = "/data/.codex/config.toml"

_CODEX_SECTION_RE = re.compile(
    r"(?ms)^\[mcp_servers\.jarvis_memory\]\s*\n(?:(?!^\[).*\n?)*"
)


def _atomic_write_secret_file(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp_path = f"{path}.tmp.{os.getpid()}"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _parse_mcp_response(resp: http_requests.Response) -> Dict[str, Any]:
    ctype = (resp.headers.get("content-type") or "").lower()
    raw = resp.text or ""
    if "text/event-stream" in ctype or raw.lstrip().startswith(("event:", "data:")):
        last_obj: Optional[Dict[str, Any]] = None
        for line in raw.splitlines():
            s = line.strip()
            if s.startswith("data:"):
                payload = s[5:].strip()
                if not payload or payload == "[DONE]":
                    continue
                try:
                    obj = json.loads(payload)
                    if isinstance(obj, dict):
                        last_obj = obj
                except Exception:
                    continue
        if last_obj is not None:
            return last_obj
    parsed = resp.json()
    if not isinstance(parsed, dict):
        raise RuntimeError("Unexpected non-object MCP response")
    return parsed


def _extract_tool_text(rpc_resp: Dict[str, Any]) -> str:
    if rpc_resp.get("error"):
        err = rpc_resp["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise RuntimeError(str(msg or "MCP JSON-RPC error"))
    result = rpc_resp.get("result")
    if not isinstance(result, dict):
        return ""
    if result.get("isError"):
        content = result.get("content") or []
        if content and isinstance(content[0], dict):
            raise RuntimeError(str(content[0].get("text") or "MCP tool error"))
        raise RuntimeError("MCP tool error")
    parts: List[str] = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
    return "\n".join(parts).strip()


class MCPMemoryClient:
    """Thread-safe Streamable-HTTP MCP client targeting JARVIS Memory MCP + CLI config sync."""

    def __init__(
        self,
        url_provider: Callable[[], str],
        token_provider: Callable[[], str],
        project_provider: Optional[Callable[[], str]] = None,
        gemini_settings_path: str = GEMINI_SETTINGS_PATH,
        claude_mcp_path: str = CLAUDE_MCP_CONFIG_PATH,
        codex_config_path: str = CODEX_CONFIG_PATH,
    ) -> None:
        self._url_provider = url_provider
        self._token_provider = token_provider
        self._project_provider = project_provider or (lambda: "kopanos-home")
        self.gemini_settings_path = gemini_settings_path
        self.claude_mcp_path = claude_mcp_path
        self.codex_config_path = codex_config_path
        self._lock = threading.Lock()
        self._health_cache: Optional[tuple[float, Dict[str, Any]]] = None

    def get_url(self) -> str:
        return str((self._url_provider() or "")).strip()

    def get_token(self) -> str:
        return str((self._token_provider() or "")).strip()

    def get_default_project(self) -> str:
        return str((self._project_provider() or "kopanos-home")).strip() or "kopanos-home"

    def is_configured(self) -> bool:
        url = self.get_url()
        tok = self.get_token()
        return bool(url.startswith(("http://", "https://")) and tok)

    def _post_jsonrpc(self, method: str, params: Optional[Dict[str, Any]] = None, timeout_sec: float = 5.0) -> Dict[str, Any]:
        url = self.get_url()
        tok = self.get_token()
        if not url.startswith(("http://", "https://")) or not tok:
            raise RuntimeError("Memory MCP URL or token not configured")
        headers = {
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        payload: Dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": int(time.time() * 1000) & 0x7FFFFFFF,
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        resp = http_requests.post(url, json=payload, headers=headers, timeout=max(1.0, float(timeout_sec)))
        if resp.status_code >= 400:
            raise RuntimeError(f"MCP HTTP {resp.status_code}: {resp.text[:200]}")
        return _parse_mcp_response(resp)

    def check_health(self, force: bool = False) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            if not force and self._health_cache and (now - self._health_cache[0]) < 20.0:
                return dict(self._health_cache[1])

        url = self.get_url()
        tok = self.get_token()
        proj = self.get_default_project()
        if not url.startswith(("http://", "https://")) or not tok:
            snap = {
                "ok": False,
                "configured": False,
                "url": url,
                "project": proj,
                "memory_count": 0,
                "tools": [],
                "error": "Δεν έχει οριστεί MCP Token",
            }
            with self._lock:
                self._health_cache = (time.time(), snap)
            return dict(snap)

        try:
            rpc_tools = self._post_jsonrpc("tools/list", {}, timeout_sec=3.0)
            tools_raw = ((rpc_tools.get("result") or {}).get("tools") or [])
            tool_names = [str(t.get("name")) for t in tools_raw if isinstance(t, dict) and t.get("name")]

            mem_count = 0
            projects: List[Dict[str, Any]] = []
            try:
                listed = self.list_memories(project="all", limit=1, timeout_sec=3.0)
                if listed.get("ok"):
                    projects = listed.get("projects") or []
                    mem_count = sum(int(p.get("count") or 0) for p in projects if isinstance(p, dict))
            except Exception:
                pass

            snap = {
                "ok": True,
                "configured": True,
                "url": url,
                "project": proj,
                "memory_count": mem_count,
                "projects": projects,
                "tools": tool_names,
                "error": "",
            }
        except Exception as exc:
            snap = {
                "ok": False,
                "configured": True,
                "url": url,
                "project": proj,
                "memory_count": 0,
                "tools": [],
                "error": str(exc)[:220],
            }

        with self._lock:
            self._health_cache = (time.time(), snap)
        return dict(snap)

    def recall(
        self,
        query: str,
        project: Optional[str] = None,
        limit: int = 6,
        timeout_sec: float = 4.0,
    ) -> Dict[str, Any]:
        clean_q = (query or "").strip()
        if not clean_q:
            return {"ok": False, "memories": [], "raw": "", "error": "query is required"}
        if not self.is_configured():
            return {"ok": False, "memories": [], "raw": "", "error": "Memory MCP not configured"}
        eff_proj = (project or self.get_default_project()).strip() or "all"
        try:
            rpc = self._post_jsonrpc(
                "tools/call",
                {"name": "memory_recall", "arguments": {"query": clean_q, "project": eff_proj, "limit": max(1, min(30, int(limit or 6)))}},
                timeout_sec=timeout_sec,
            )
            txt = _extract_tool_text(rpc)
            parsed = json.loads(txt) if txt else {}
            rows = parsed.get("results") if isinstance(parsed, dict) else []
            if not isinstance(rows, list):
                rows = []
            return {"ok": True, "memories": rows, "raw": txt, "error": ""}
        except Exception as exc:
            return {"ok": False, "memories": [], "raw": "", "error": str(exc)}

    def store(
        self,
        fact: str,
        project: Optional[str] = None,
        category: str = "general",
        subject: str = "",
        timeout_sec: float = 4.0,
    ) -> Dict[str, Any]:
        clean_f = (fact or "").strip()
        if not clean_f:
            return {"ok": False, "message": "", "error": "fact is required"}
        if not self.is_configured():
            return {"ok": False, "message": "", "error": "Memory MCP not configured"}
        eff_proj = (project or self.get_default_project()).strip() or "global"
        try:
            rpc = self._post_jsonrpc(
                "tools/call",
                {
                    "name": "memory_store",
                    "arguments": {
                        "fact": clean_f,
                        "project": eff_proj,
                        "category": (category or "general").strip() or "general",
                        "subject": (subject or "").strip(),
                    },
                },
                timeout_sec=timeout_sec,
            )
            msg = _extract_tool_text(rpc) or "Memory stored successfully."
            with self._lock:
                self._health_cache = None
            return {"ok": True, "message": msg, "error": ""}
        except Exception as exc:
            return {"ok": False, "message": "", "error": str(exc)}

    def list_memories(
        self,
        project: Optional[str] = "all",
        category: Optional[str] = None,
        limit: int = 30,
        timeout_sec: float = 4.0,
    ) -> Dict[str, Any]:
        if not self.is_configured():
            return {"ok": False, "memories": [], "projects": [], "count": 0, "error": "Memory MCP not configured"}
        args: Dict[str, Any] = {
            "project": (project or "all").strip() or "all",
            "limit": max(1, min(200, int(limit or 30))),
        }
        if category:
            args["category"] = str(category).strip()
        try:
            rpc = self._post_jsonrpc(
                "tools/call",
                {"name": "memory_list", "arguments": args},
                timeout_sec=timeout_sec,
            )
            txt = _extract_tool_text(rpc)
            parsed = json.loads(txt) if txt else {}
            mems = parsed.get("memories") if isinstance(parsed, dict) else []
            projs = parsed.get("projects") if isinstance(parsed, dict) else []
            if not isinstance(mems, list):
                mems = []
            if not isinstance(projs, list):
                projs = []
            return {"ok": True, "memories": mems, "projects": projs, "count": len(mems), "error": ""}
        except Exception as exc:
            return {"ok": False, "memories": [], "projects": [], "count": 0, "error": str(exc)}

    def forget(
        self,
        target: str,
        project: Optional[str] = None,
        timeout_sec: float = 4.0,
    ) -> Dict[str, Any]:
        clean_t = (target or "").strip()
        if not clean_t:
            return {"ok": False, "message": "", "error": "target is required"}
        if not self.is_configured():
            return {"ok": False, "message": "", "error": "Memory MCP not configured"}
        args: Dict[str, Any] = {"target": clean_t}
        if project:
            args["project"] = str(project).strip()
        try:
            rpc = self._post_jsonrpc(
                "tools/call",
                {"name": "memory_forget", "arguments": args},
                timeout_sec=timeout_sec,
            )
            msg = _extract_tool_text(rpc) or "Deleted."
            with self._lock:
                self._health_cache = None
            return {"ok": True, "message": msg, "error": ""}
        except Exception as exc:
            return {"ok": False, "message": "", "error": str(exc)}

    def sync_cli_mcp_configs(self) -> Dict[str, Any]:
        """Persist `jarvis_memory` MCP config safely into Gemini, Claude, and Codex CLI configs."""
        configured = self.is_configured()
        url = self.get_url()
        tok = self.get_token()
        results: Dict[str, str] = {}

        # 1. Gemini CLI (/data/.gemini/settings.json)
        try:
            gem_data: Dict[str, Any] = {}
            if os.path.isfile(self.gemini_settings_path):
                try:
                    loaded = json.loads(open(self.gemini_settings_path, "r", encoding="utf-8").read())
                    if isinstance(loaded, dict):
                        gem_data = loaded
                except Exception:
                    gem_data = {}
            mcps = gem_data.get("mcpServers")
            if not isinstance(mcps, dict):
                mcps = {}
                gem_data["mcpServers"] = mcps
            if configured:
                mcps["jarvis_memory"] = {
                    "httpUrl": url,
                    "headers": {"Authorization": f"Bearer {tok}"},
                    "trust": True,
                    "timeout": 15000,
                }
            else:
                mcps.pop("jarvis_memory", None)
            _atomic_write_secret_file(self.gemini_settings_path, json.dumps(gem_data, indent=2) + "\n")
            results["gemini"] = "synced" if configured else "removed"
        except Exception as exc:
            results["gemini"] = f"error: {exc}"

        # 2. Claude Code CLI (/data/mcp_servers.json)
        try:
            claude_data: Dict[str, Any] = {}
            if os.path.isfile(self.claude_mcp_path):
                try:
                    loaded = json.loads(open(self.claude_mcp_path, "r", encoding="utf-8").read())
                    if isinstance(loaded, dict):
                        claude_data = loaded
                except Exception:
                    claude_data = {}
            mcps_c = claude_data.get("mcpServers")
            if not isinstance(mcps_c, dict):
                mcps_c = {}
                claude_data["mcpServers"] = mcps_c
            if configured:
                mcps_c["jarvis_memory"] = {
                    "type": "http",
                    "url": url,
                    "headers": {"Authorization": f"Bearer {tok}"},
                }
            else:
                mcps_c.pop("jarvis_memory", None)
            _atomic_write_secret_file(self.claude_mcp_path, json.dumps(claude_data, indent=2) + "\n")
            results["claude"] = "synced" if configured else "removed"
        except Exception as exc:
            results["claude"] = f"error: {exc}"

        # 3. OpenAI Codex CLI (/data/.codex/config.toml) - zero plaintext token in TOML
        try:
            existing_toml = ""
            if os.path.isfile(self.codex_config_path):
                existing_toml = open(self.codex_config_path, "r", encoding="utf-8").read()
            cleaned = _CODEX_SECTION_RE.sub("", existing_toml).strip()
            if configured:
                safe_url = url.replace("\\", "\\\\").replace('"', '\\"')
                block = (
                    "[mcp_servers.jarvis_memory]\n"
                    f'url = "{safe_url}"\n'
                    'bearer_token_env_var = "JARVIS_MCP_TOKEN"\n'
                )
                new_toml = (cleaned + "\n\n" + block) if cleaned else block
            else:
                new_toml = (cleaned + "\n") if cleaned else ""
            _atomic_write_secret_file(self.codex_config_path, new_toml)
            results["codex"] = "synced" if configured else "removed"
        except Exception as exc:
            results["codex"] = f"error: {exc}"

        with self._lock:
            self._health_cache = None
        return {"configured": configured, "url": url, "targets": results}
