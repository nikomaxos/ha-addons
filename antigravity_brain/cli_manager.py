"""CLI Binary Discovery, Version Reporting, Self-Upgrade & Headless Execution."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

DATA_CLI_DIR = "/data/cli"
OPT_CLI_DIR = "/opt/cli"

CLI_PACKAGES: Dict[str, Dict[str, Any]] = {
    "codex": {
        "display_name": "OpenAI Codex CLI",
        "npm_package": "@openai/codex",
        "candidates": [
            "/data/cli/bin/codex",
            "/opt/cli/bin/codex",
            "/data/codex",
            "/usr/local/bin/codex",
            "codex",
        ],
    },
    "claude": {
        "display_name": "Anthropic Claude Code CLI",
        "npm_package": "@anthropic-ai/claude-code",
        "candidates": [
            "/data/cli/bin/claude",
            "/opt/cli/bin/claude",
            "/data/claude",
            "/usr/local/bin/claude",
            "claude",
        ],
    },
    "gemini": {
        "display_name": "Google Gemini CLI",
        "npm_package": "@google/gemini-cli",
        "candidates": [
            "/data/cli/bin/gemini",
            "/opt/cli/bin/gemini",
            "/data/gemini",
            "/data/agy",
            "/usr/local/bin/gemini",
            "/usr/local/bin/agy",
            "gemini",
            "agy",
        ],
    },
}

_VERSION_RE = re.compile(r"\b(\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.]+)?)\b")


class CLIManager:
    """Manages codex, claude, and gemini CLI binaries in /data/cli + /opt/cli."""

    def __init__(self, env_provider=None) -> None:
        self._lock = threading.Lock()
        self._upgrade_running = False
        self._last_upgrade: Dict[str, Any] = {}
        self._env_provider = env_provider
        self._gemini_oauth_fallback = False
        self._version_cache: Dict[str, tuple[float, Dict[str, Any]]] = {}
        self._proc_lock = threading.Lock()
        self._active_procs: Dict[str, subprocess.Popen] = {}

    def build_env(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        env = os.environ.copy()
        cur_path = env.get("PATH", "")
        prefix_parts = [f"{DATA_CLI_DIR}/bin", f"{OPT_CLI_DIR}/bin", "/usr/local/bin", "/usr/bin", "/bin"]
        for p in cur_path.split(":"):
            if p and p not in prefix_parts:
                prefix_parts.append(p)
        env["PATH"] = ":".join(prefix_parts)
        env.setdefault("HOME", "/root")
        env.setdefault("NO_COLOR", "1")
        env.setdefault("GEMINI_CLI_TRUST_WORKSPACE", "true")
        if callable(self._env_provider):
            try:
                provided = self._env_provider() or {}
                for k, v in provided.items():
                    if v:
                        env[str(k)] = str(v)
            except Exception:
                pass
        if extra:
            for k, v in extra.items():
                if v is not None:
                    env[str(k)] = str(v)
        return env

    def find_binary(self, cli_name: str) -> Optional[str]:
        spec = CLI_PACKAGES.get(cli_name)
        if not spec:
            return None
        path_env = self.build_env().get("PATH", "")
        for cand in spec["candidates"]:
            if os.path.sep in cand:
                if os.path.isfile(cand) and os.access(cand, os.X_OK):
                    return cand
            else:
                resolved = shutil.which(cand, path=path_env)
                if resolved:
                    return resolved
        return None

    def get_version(self, cli_name: str, force_refresh: bool = False) -> Dict[str, Any]:
        spec = CLI_PACKAGES.get(cli_name, {})
        now = time.time()
        if not force_refresh and cli_name in self._version_cache:
            cached_ts, cached_val = self._version_cache[cli_name]
            if (now - cached_ts) < 300.0:
                return dict(cached_val)
        bin_path = self.find_binary(cli_name)
        if not bin_path:
            res_dict = {
                "name": cli_name,
                "display_name": spec.get("display_name", cli_name),
                "npm_package": spec.get("npm_package", ""),
                "installed": False,
                "path": None,
                "version": None,
                "raw_version": "",
                "source": None,
            }
            self._version_cache[cli_name] = (time.time(), res_dict)
            return dict(res_dict)

        source = "data" if bin_path.startswith(DATA_CLI_DIR) else ("image" if bin_path.startswith(OPT_CLI_DIR) else "system")
        raw_ver = ""
        parsed_ver = None
        try:
            res = subprocess.run(
                [bin_path, "--version"],
                capture_output=True,
                text=True,
                timeout=6,
                env=self.build_env(),
            )
            raw_ver = ((res.stdout or "") + " " + (res.stderr or "")).strip()
            m = _VERSION_RE.search(raw_ver)
            if m:
                parsed_ver = m.group(1)
            elif raw_ver:
                parsed_ver = raw_ver.splitlines()[0][:60]
        except Exception as exc:
            raw_ver = f"error: {exc}"

        res_dict = {
            "name": cli_name,
            "display_name": spec.get("display_name", cli_name),
            "npm_package": spec.get("npm_package", ""),
            "installed": True,
            "path": bin_path,
            "version": parsed_ver,
            "raw_version": raw_ver[:160],
            "source": source,
        }
        self._version_cache[cli_name] = (time.time(), res_dict)
        return dict(res_dict)

    def get_all_versions(self, force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
        return {name: self.get_version(name, force_refresh=force_refresh) for name in CLI_PACKAGES}

    def upgrade_clis(self, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        selected = [t for t in (targets or list(CLI_PACKAGES.keys())) if t in CLI_PACKAGES]
        if not selected:
            return {"status": "error", "message": "No valid CLI targets specified"}

        if not self._lock.acquire(blocking=False):
            return {"status": "busy", "message": "CLI upgrade already in progress", "last_upgrade": self._last_upgrade}

        try:
            self._upgrade_running = True
            self._version_cache.clear()
            before = self.get_all_versions(force_refresh=True)
            os.makedirs(DATA_CLI_DIR, exist_ok=True)
            pkgs = [f"{CLI_PACKAGES[t]['npm_package']}@latest" for t in selected]
            cmd = ["npm", "install", "-g", "--prefix", DATA_CLI_DIR, "--no-audit", "--no-fund", *pkgs]
            started = time.time()
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=240,
                env=self.build_env(),
            )
            self._version_cache.clear()
            after = self.get_all_versions(force_refresh=True)
            output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            summary = {
                "status": "ok" if proc.returncode == 0 else "error",
                "returncode": proc.returncode,
                "duration_sec": round(time.time() - started, 1),
                "packages": pkgs,
                "before": {k: before[k].get("version") for k in selected},
                "after": {k: after[k].get("version") for k in selected},
                "versions": after,
                "log_tail": output[-1800:],
            }
            if proc.returncode == 0:
                self._gemini_oauth_fallback = False
            self._last_upgrade = summary
            return summary
        except Exception as exc:
            summary = {"status": "error", "message": str(exc)}
            self._last_upgrade = summary
            return summary
        finally:
            self._upgrade_running = False
            self._lock.release()

    def abort_session(self, session_id: str) -> bool:
        """Terminate an active CLI subprocess associated with a terminal session."""
        sid = (session_id or "").strip()
        if not sid:
            return False
        with self._proc_lock:
            proc = self._active_procs.get(sid)
        if not proc or proc.poll() is not None:
            return False
        try:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
            return True
        except Exception:
            return False

    def _run_subprocess(
        self,
        cmd: List[str],
        env: Dict[str, str],
        timeout_sec: int,
        session_id: str = "",
    ) -> subprocess.CompletedProcess:
        sid = (session_id or "").strip()
        if not sid:
            return subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                env=env,
            )
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        with self._proc_lock:
            self._active_procs[sid] = proc
        try:
            stdout, stderr = proc.communicate(timeout=timeout_sec)
            return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.communicate(timeout=2)
            except Exception:
                pass
            raise
        finally:
            with self._proc_lock:
                if self._active_procs.get(sid) is proc:
                    self._active_procs.pop(sid, None)

    def _run_gemini_with_api_key_fallback(
        self,
        cmd: List[str],
        env: Dict[str, str],
        timeout_sec: int,
        session_id: str = "",
    ) -> subprocess.CompletedProcess:
        """Run gemini CLI with an isolated temporary HOME using gemini-api-key auth."""
        with tempfile.TemporaryDirectory(prefix="brain_gemini_") as tmp_home:
            gem_dir = os.path.join(tmp_home, ".gemini")
            os.makedirs(gem_dir, exist_ok=True)
            cfg: Dict[str, Any] = {"security": {"auth": {"selectedType": "gemini-api-key"}}}
            persisted_gem = "/data/.gemini/settings.json"
            if os.path.isfile(persisted_gem):
                try:
                    loaded = json.loads(open(persisted_gem, "r", encoding="utf-8").read())
                    if isinstance(loaded, dict) and isinstance(loaded.get("mcpServers"), dict):
                        cfg["mcpServers"] = loaded["mcpServers"]
                except Exception:
                    pass
            settings_file = os.path.join(gem_dir, "settings.json")
            fd = os.open(settings_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh)
            fb_env = dict(env)
            fb_env["HOME"] = tmp_home
            fb_env.setdefault("GEMINI_CLI_TRUST_WORKSPACE", "true")
            return self._run_subprocess(cmd, fb_env, timeout_sec, session_id=session_id)

    def run_cli_headless(
        self,
        cli_name: str,
        prompt: str,
        model: str = "",
        effort: str = "low",
        read_only: bool = True,
        timeout_sec: int = 120,
        json_output: bool = False,
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Execute a headless single-shot prompt against codex, claude, or gemini CLI."""
        bin_path = self.find_binary(cli_name)
        if not bin_path:
            return {"ok": False, "cli": cli_name, "error": f"{cli_name} binary not installed", "output": ""}

        env = self.build_env()
        started = time.time()
        out_file = f"/tmp/brain_cli_{cli_name}_{os.getpid()}_{uuid.uuid4().hex[:8]}.txt"

        if cli_name == "codex":
            cmd = [bin_path, "exec", "--skip-git-repo-check"]
            if read_only:
                cmd.extend(["-s", "read-only", "-c", 'approval_policy="never"'])
            else:
                cmd.append("--dangerously-bypass-approvals-and-sandbox")
            if model and model != "auto":
                cmd.extend(["-m", model])
            if effort in ("low", "medium", "high", "xhigh"):
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            cmd.extend(["-o", out_file, prompt])
        elif cli_name == "claude":
            cmd = [bin_path, "-p", prompt]
            if read_only:
                cmd.extend(["--permission-mode", "plan"])
            else:
                cmd.append("--dangerously-skip-permissions")
            claude_mcp = "/data/mcp_servers.json"
            if os.path.isfile(claude_mcp):
                try:
                    mc = json.loads(open(claude_mcp, "r", encoding="utf-8").read())
                    if isinstance(mc, dict) and isinstance(mc.get("mcpServers"), dict) and mc["mcpServers"]:
                        cmd.extend(["--mcp-config", claude_mcp])
                        if read_only:
                            cmd.extend([
                                "--allowedTools",
                                "mcp__jarvis_memory__memory_recall,mcp__jarvis_memory__memory_store,mcp__jarvis_memory__memory_list,mcp__jarvis_memory__memory_forget",
                            ])
                except Exception:
                    pass
            if model and model != "auto":
                cmd.extend(["--model", model])
            if effort in ("low", "medium", "high", "max"):
                cmd.extend(["--effort", effort])
            if json_output:
                cmd.extend(["--output-format", "json"])
        elif cli_name == "gemini":
            cmd = [bin_path, "-p", prompt]
            if model and model != "auto":
                cmd.extend(["-m", model])
            if json_output:
                cmd.extend(["--output-format", "json"])
        else:
            return {"ok": False, "cli": cli_name, "error": f"Unsupported CLI: {cli_name}", "output": ""}

        eff_timeout = max(10, min(300, int(timeout_sec or 120)))
        try:
            if cli_name == "gemini" and self._gemini_oauth_fallback and env.get("GEMINI_API_KEY"):
                proc = self._run_gemini_with_api_key_fallback(cmd, env, eff_timeout, session_id=session_id)
            else:
                proc = self._run_subprocess(cmd, env, eff_timeout, session_id=session_id)
                if cli_name == "gemini" and proc.returncode != 0 and env.get("GEMINI_API_KEY"):
                    err_low = ((proc.stderr or "") + "\n" + (proc.stdout or "")).lower()
                    if any(k in err_low for k in ("no longer supported", "code assist", "authentication")):
                        self._gemini_oauth_fallback = True
                        proc = self._run_gemini_with_api_key_fallback(cmd, env, eff_timeout, session_id=session_id)
            text_out = ""
            if cli_name == "codex" and os.path.exists(out_file):
                try:
                    with open(out_file, "r", encoding="utf-8", errors="replace") as fh:
                        text_out = fh.read().strip()
                    os.remove(out_file)
                except Exception:
                    pass
            if not text_out:
                text_out = (proc.stdout or "").strip()

            err_out = (proc.stderr or "").strip()
            if cli_name == "claude" and json_output and text_out:
                try:
                    parsed = json.loads(text_out)
                    if isinstance(parsed, dict) and "result" in parsed:
                        text_out = str(parsed["result"])
                except Exception:
                    pass

            ok = proc.returncode == 0 and bool(text_out)
            return {
                "ok": ok,
                "cli": cli_name,
                "model": model or "default",
                "returncode": proc.returncode,
                "duration_sec": round(time.time() - started, 2),
                "output": text_out,
                "stderr": err_out[-600:] if err_out else "",
                "error": "" if ok else (err_out or f"CLI exited with code {proc.returncode}"),
            }
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "cli": cli_name,
                "returncode": -1,
                "duration_sec": round(time.time() - started, 2),
                "output": "",
                "error": f"{cli_name} timed out after {timeout_sec}s",
            }
        except Exception as exc:
            return {
                "ok": False,
                "cli": cli_name,
                "returncode": -1,
                "duration_sec": round(time.time() - started, 2),
                "output": "",
                "error": str(exc),
            }
