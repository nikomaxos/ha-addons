"""Autonomous, Ingress-Safe CLI Authentication Managers for Codex, Google Gemini & Claude Code."""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import struct
import subprocess
import termios
import threading
import time
import urllib.parse
from typing import Any, Dict, Optional

DATA_AUTH_ENV_PATH = "/data/cli_auth_tokens.json"
GEMINI_SETTINGS_PATH = "/data/.gemini/settings.json"

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[78c>=<]")
_CURSOR_SPACE_RE = re.compile(r"\x1b\[[0-9;?]*[CG]")
_OSC8_URL_RE = re.compile(r"\x1b\]8;[^;\x07]*;(https://[^\x07\s]+)\x07")
_OAUTH_URL_RE = re.compile(r"(https://[^\s\"'<>]+)")
_DEVICE_CODE_RE = re.compile(r"\b([A-Z0-9]{4,5}-[A-Z0-9]{4,5})\b")


def _set_pty_winsize(fd: int, rows: int = 50, cols: int = 500) -> None:
    """Resize PTY window cleanly to prevent line wrapping on OAuth URLs/tokens."""
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except Exception:
        pass


def _is_valid_claude_token(token: str) -> bool:
    """Accept only real Claude OAuth/API tokens, rejecting OAuth code#state strings."""
    clean = (token or "").strip()
    if len(clean) < 30 or "#" in clean or any(c.isspace() for c in clean):
        return False
    return clean.startswith(("sk-ant-oat", "sk-ant-api"))


def _strip_ansi(text: str) -> str:
    spaced = _CURSOR_SPACE_RE.sub(" ", text or "")
    return _ANSI_RE.sub("", spaced)


def _extract_oauth_url(raw_text: str, domains: tuple[str, ...]) -> str:
    """Extract clean OAuth URL preferring OSC-8 hyperlinks and preserving line breaks."""
    for url in _OSC8_URL_RE.findall(raw_text or ""):
        clean = url.strip().rstrip(".,);")
        if any(d in clean for d in domains):
            return clean
    cleaned = _strip_ansi(raw_text or "")
    for line in cleaned.splitlines():
        for m in _OAUTH_URL_RE.finditer(line):
            cand = m.group(1).strip().rstrip(".,);")
            if any(d in cand for d in domains):
                return cand
    return ""


def _set_gemini_auth_type(auth_type: str) -> None:
    """Persist selectedType in /data/.gemini/settings.json preserving existing keys."""
    os.makedirs(os.path.dirname(GEMINI_SETTINGS_PATH) or ".", exist_ok=True)
    data: Dict[str, Any] = {}
    if os.path.isfile(GEMINI_SETTINGS_PATH):
        try:
            with open(GEMINI_SETTINGS_PATH, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
    sec = data.setdefault("security", {})
    if not isinstance(sec, dict):
        sec = {}
        data["security"] = sec
    auth_cfg = sec.setdefault("auth", {})
    if not isinstance(auth_cfg, dict):
        auth_cfg = {}
        sec["auth"] = auth_cfg
    auth_cfg["selectedType"] = auth_type
    with open(GEMINI_SETTINGS_PATH, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def _extract_code_from_input(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if "code=" in val:
        try:
            parsed = urllib.parse.urlparse(val)
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("code"):
                return qs["code"][0].strip()
        except Exception:
            pass
        m = re.search(r"[?&]code=([^&\s]+)", val)
        if m:
            return urllib.parse.unquote(m.group(1)).strip()
    return val


def ensure_persistent_cli_dirs() -> None:
    """Symlink /root/.codex, /root/.gemini, /root/.claude into persistent /data storage."""
    mappings = [
        ("/data/.codex", "/root/.codex"),
        ("/data/.gemini", "/root/.gemini"),
        ("/data/.claude", "/root/.claude"),
    ]
    for target, link_path in mappings:
        try:
            os.makedirs(target, exist_ok=True)
            if os.path.islink(link_path):
                continue
            if os.path.exists(link_path):
                for item in os.listdir(link_path):
                    src = os.path.join(link_path, item)
                    dst = os.path.join(target, item)
                    if not os.path.exists(dst):
                        shutil.move(src, dst)
                shutil.rmtree(link_path)
            os.symlink(target, link_path)
        except Exception as exc:
            print(f"[AuthStorage] Symlink note for {link_path}: {exc}", flush=True)


def load_saved_tokens() -> Dict[str, str]:
    if not os.path.exists(DATA_AUTH_ENV_PATH):
        return {}
    try:
        with open(DATA_AUTH_ENV_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return {str(k): str(v) for k, v in data.items() if v} if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_token_entry(key: str, value: str) -> None:
    tokens = load_saved_tokens()
    if value:
        tokens[key] = value.strip()
    else:
        tokens.pop(key, None)
    os.makedirs(os.path.dirname(DATA_AUTH_ENV_PATH) or ".", exist_ok=True)
    with open(DATA_AUTH_ENV_PATH, "w", encoding="utf-8") as fh:
        json.dump(tokens, fh, indent=2)
    try:
        os.chmod(DATA_AUTH_ENV_PATH, 0o600)
    except Exception:
        pass


class _BaseCLIAuthManager:
    cli_name: str = ""
    default_timeout_sec: int = 300

    def __init__(self, cli_manager) -> None:
        self.cli_manager = cli_manager
        self.lock = threading.Lock()
        self.is_authenticated = False
        self.auth_pending = False
        self.auth_state = "idle"  # idle | pending | authenticated | expired | error
        self.auth_url = ""
        self.device_code = ""
        self.expires_at = 0.0
        self.last_error = ""
        self.last_output = ""
        self.proc = None
        self.worker_thread = None
        self.current_run_id = 0
        self.master_fd: Optional[int] = None
        self._last_check_ts: float = 0.0

    def _bin(self) -> Optional[str]:
        return self.cli_manager.find_binary(self.cli_name)

    def _terminate_proc(self) -> None:
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except Exception:
                pass
            self.master_fd = None
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None

    def get_status_dict(self) -> Dict[str, Any]:
        ver_info = self.cli_manager.get_version(self.cli_name)
        rem_sec = (
            max(0, int(self.expires_at - time.time()))
            if (self.auth_state == "pending" and self.expires_at > 0)
            else 0
        )
        return {
            "cli": self.cli_name,
            "available": bool(ver_info.get("installed")),
            "version": ver_info.get("version"),
            "path": ver_info.get("path"),
            "source": ver_info.get("source"),
            "authenticated": self.is_authenticated,
            "auth_pending": self.auth_pending,
            "auth_state": self.auth_state,
            "auth_url": self.auth_url,
            "device_code": self.device_code,
            "expires_at": self.expires_at,
            "remaining_seconds": rem_sec,
            "last_error": self.last_error,
        }

    def check_status(self, force: bool = False) -> bool:
        raise NotImplementedError

    def start_auth_flow(self, force: bool = False) -> Dict[str, Any]:
        bin_path = self._bin()
        if not bin_path:
            self.auth_pending = False
            self.auth_state = "error"
            self.last_error = f"{self.cli_name} CLI binary is not installed in /data/cli or /opt/cli"
            return {"status": "error", "auth_state": "error", "message": self.last_error}

        with self.lock:
            self._last_check_ts = 0.0
            if not force and self.check_status(force=True):
                return {"status": "already_authenticated", "auth_state": "authenticated", **self.get_status_dict()}

            if not force and self.auth_state == "pending" and self.proc and self.proc.poll() is None:
                if time.time() < self.expires_at:
                    return {"status": "pending", **self.get_status_dict()}

            self.current_run_id += 1
            run_id = self.current_run_id
            self._terminate_proc()

            self.auth_state = "pending"
            self.auth_pending = True
            self.auth_url = ""
            self.device_code = ""
            self.last_error = ""
            self.last_output = ""
            self.expires_at = time.time() + self.default_timeout_sec

            self.worker_thread = threading.Thread(target=self._auth_worker, args=(run_id, bin_path), daemon=True)
            self.worker_thread.start()
            return {"status": "starting", **self.get_status_dict()}

    def _auth_worker(self, run_id: int, bin_path: str) -> None:
        raise NotImplementedError

    def submit_auth_code(self, code: str) -> Dict[str, Any]:
        clean = _extract_code_from_input(code)
        if not clean:
            return {"status": "error", "message": "Empty authorization code"}
        if not self.proc or self.proc.poll() is not None:
            return {"status": "error", "message": "No active authentication session"}
        try:
            if self.master_fd is not None:
                os.write(self.master_fd, clean.encode("utf-8"))
                time.sleep(0.2)
                os.write(self.master_fd, b"\r")
            elif self.proc.stdin:
                self.proc.stdin.write(clean + "\n")
                self.proc.stdin.flush()
            for _ in range(10):
                time.sleep(0.8)
                self._last_check_ts = 0.0
                if self.check_status(force=True):
                    self.auth_pending = False
                    self.auth_state = "authenticated"
                    self.last_error = ""
                    return {"status": "success", "auth_state": "authenticated", "message": "Authenticated successfully"}
            return {"status": "pending", "message": "Code submitted, waiting for CLI confirmation..."}
        except Exception as exc:
            self.last_error = str(exc)
            return {"status": "error", "message": str(exc)}

    def submit_token(self, token: str) -> Dict[str, Any]:
        return {"status": "error", "message": f"Direct token submission not configured for {self.cli_name}"}

    def logout(self) -> Dict[str, Any]:
        self.current_run_id += 1
        self._terminate_proc()
        self._last_check_ts = 0.0
        self.is_authenticated = False
        self.auth_pending = False
        self.auth_state = "idle"
        self.auth_url = ""
        self.device_code = ""
        self.last_error = ""
        return {"status": "ok", "cli": self.cli_name}


class CodexAuthManager(_BaseCLIAuthManager):
    cli_name = "codex"
    default_timeout_sec = 900

    def check_status(self, force: bool = False) -> bool:
        bin_path = self._bin()
        if not bin_path:
            self.is_authenticated = False
            if self.auth_state == "authenticated":
                self.auth_state = "idle"
            return False
        now = time.time()
        if not force and not self.auth_pending and self._last_check_ts > 0 and (now - self._last_check_ts) < 20.0:
            return self.is_authenticated
        try:
            res = subprocess.run(
                [bin_path, "login", "status"],
                capture_output=True,
                text=True,
                timeout=8,
                env=self.cli_manager.build_env(),
            )
            self._last_check_ts = time.time()
            combined = ((res.stdout or "") + " " + (res.stderr or "")).lower()
            if "logged in" in combined and "not logged in" not in combined:
                self.is_authenticated = True
                self.auth_pending = False
                self.auth_state = "authenticated"
                self.last_error = ""
                return True
            self.is_authenticated = False
            if self.auth_state == "authenticated":
                self.auth_state = "idle"
            return False
        except Exception as exc:
            self.last_error = str(exc)
            return False

    def _auth_worker(self, run_id: int, bin_path: str) -> None:
        print(f"[CodexAuth] Starting device auth flow (run #{run_id})", flush=True)
        try:
            self.proc = subprocess.Popen(
                [bin_path, "login", "--device-auth"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=self.cli_manager.build_env({"NO_BROWSER": "true"}),
            )
            lines = []
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    break
                if self.current_run_id != run_id:
                    return
                clean = _strip_ansi(line).strip()
                if clean:
                    lines.append(clean)
                    self.last_output = "\n".join(lines[-8:])
                    print(f"[CodexAuth] {clean}", flush=True)
                url_m = _OAUTH_URL_RE.search(clean)
                if url_m and "openai.com" in url_m.group(1):
                    self.auth_url = url_m.group(1)
                code_m = _DEVICE_CODE_RE.search(clean)
                if code_m:
                    self.device_code = code_m.group(1)
                    if not self.auth_url:
                        self.auth_url = "https://auth.openai.com/codex/device"

            self.proc.wait()
            if self.current_run_id != run_id:
                return
            time.sleep(1.5)
            if self.check_status():
                return
            self.auth_pending = False
            self.auth_state = "expired" if self.device_code else "error"
            if self.auth_state == "error":
                self.last_error = self.last_output or f"codex login exited with code {self.proc.returncode}"
        except Exception as exc:
            if self.current_run_id == run_id:
                self.auth_pending = False
                self.auth_state = "error"
                self.last_error = str(exc)

    def submit_token(self, token: str) -> Dict[str, Any]:
        clean = (token or "").strip()
        bin_path = self._bin()
        if not clean or not bin_path:
            return {"status": "error", "message": "API key or Codex binary missing"}
        try:
            proc = subprocess.run(
                [bin_path, "login", "--with-api-key"],
                input=clean + "\n",
                capture_output=True,
                text=True,
                timeout=15,
                env=self.cli_manager.build_env(),
            )
            if proc.returncode == 0 and self.check_status():
                return {"status": "success", "auth_state": "authenticated", "message": "Codex API key saved"}
            save_token_entry("OPENAI_API_KEY", clean)
            self.check_status()
            return {"status": "error", "message": (proc.stderr or proc.stdout or "codex login failed")[:300]}
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

    def logout(self) -> Dict[str, Any]:
        res = super().logout()
        bin_path = self._bin()
        if bin_path:
            try:
                subprocess.run([bin_path, "logout"], capture_output=True, timeout=8, env=self.cli_manager.build_env())
            except Exception:
                pass
        for fname in ("/data/.codex/auth.json",):
            if os.path.exists(fname):
                try:
                    os.remove(fname)
                except Exception:
                    pass
        return res


class GoogleGeminiAuthManager(_BaseCLIAuthManager):
    cli_name = "gemini"
    default_timeout_sec = 300

    def check_status(self, force: bool = False) -> bool:
        bin_path = self._bin()
        if not bin_path:
            self.is_authenticated = False
            return False
        oauth_files = [
            "/data/.gemini/oauth_creds.json",
            "/data/.gemini/google_accounts.json",
            "/data/.gemini/antigravity/oauth_creds.json",
        ]
        for path in oauth_files:
            if os.path.isfile(path) and os.path.getsize(path) > 10:
                self.is_authenticated = True
                self.auth_pending = False
                self.auth_state = "authenticated"
                self.last_error = ""
                return True
        tokens = load_saved_tokens()
        if tokens.get("GEMINI_API_KEY"):
            self.is_authenticated = True
            self.auth_pending = False
            self.auth_state = "authenticated"
            self.last_error = ""
            return True
        self.is_authenticated = False
        if self.auth_state == "authenticated":
            self.auth_state = "idle"
        return False

    def _auth_worker(self, run_id: int, bin_path: str) -> None:
        import pty
        import select

        print(f"[GeminiAuth] Starting Google OAuth flow (run #{run_id})", flush=True)
        try:
            _set_gemini_auth_type("oauth-personal")
            master, slave = pty.openpty()
            _set_pty_winsize(master)
            self.master_fd = master
            env = self.cli_manager.build_env({
                "NO_BROWSER": "true",
                "BROWSER": "echo",
                "TERM": "xterm-256color",
            })
            # Run interactive gemini CLI without args or API key so authWithUserCode emits the Google OAuth URL
            env.pop("GEMINI_API_KEY", None)
            self.proc = subprocess.Popen(
                [bin_path],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                close_fds=True,
                env=env,
            )
            os.close(slave)

            raw_buffer = ""
            while True:
                rlist, _, _ = select.select([master], [], [], 0.5)
                if rlist:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    if self.current_run_id != run_id:
                        return
                    raw_chunk = chunk.decode("utf-8", errors="replace")
                    raw_buffer += raw_chunk
                    clean_text = _strip_ansi(raw_buffer)
                    self.last_output = clean_text[-1200:]
                    url = _extract_oauth_url(raw_buffer, ("accounts.google.com", "googleapis.com"))
                    if url:
                        self.auth_url = url
                    # Check if credentials file appeared mid-flow
                    if self.check_status():
                        self._terminate_proc()
                        return
                elif self.proc.poll() is not None:
                    break

            self.proc.wait()
            if self.current_run_id != run_id:
                return
            time.sleep(1.0)
            if self.check_status():
                return
            self.auth_pending = False
            self.auth_state = "expired" if self.auth_url else "error"
            if self.auth_state == "error":
                self.last_error = self.last_output[-400:] or f"gemini auth exited with code {self.proc.returncode}"
        except Exception as exc:
            if self.current_run_id == run_id:
                self.auth_pending = False
                self.auth_state = "error"
                self.last_error = str(exc)
        finally:
            if self.master_fd is not None:
                try:
                    os.close(self.master_fd)
                except Exception:
                    pass
                self.master_fd = None

    def submit_token(self, token: str) -> Dict[str, Any]:
        clean = (token or "").strip()
        if not clean:
            return {"status": "error", "message": "Empty Gemini API key"}
        save_token_entry("GEMINI_API_KEY", clean)
        _set_gemini_auth_type("gemini-api-key")
        self.check_status()
        return {"status": "success", "auth_state": "authenticated", "message": "Gemini API key saved"}

    def logout(self) -> Dict[str, Any]:
        res = super().logout()
        save_token_entry("GEMINI_API_KEY", "")
        for p in ("/data/.gemini/oauth_creds.json", "/data/.gemini/google_accounts.json"):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass
        return res


class ClaudeAuthManager(_BaseCLIAuthManager):
    cli_name = "claude"
    default_timeout_sec = 300

    def check_status(self, force: bool = False) -> bool:
        bin_path = self._bin()
        if not bin_path:
            self.is_authenticated = False
            return False

        tokens = load_saved_tokens()
        oauth_tok = tokens.get("CLAUDE_CODE_OAUTH_TOKEN", "")
        api_key = tokens.get("ANTHROPIC_API_KEY", "")
        if (_is_valid_claude_token(oauth_tok) and oauth_tok.strip().startswith("sk-ant-oat")) or (
            _is_valid_claude_token(api_key) and api_key.strip().startswith("sk-ant-api")
        ):
            self.is_authenticated = True
            self.auth_pending = False
            self.auth_state = "authenticated"
            self.last_error = ""
            self._last_check_ts = time.time()
            return True

        cred_file = "/data/.claude/.credentials.json"
        if os.path.isfile(cred_file) and os.path.getsize(cred_file) > 10:
            self.is_authenticated = True
            self.auth_pending = False
            self.auth_state = "authenticated"
            self.last_error = ""
            self._last_check_ts = time.time()
            return True

        now = time.time()
        if not force and not self.auth_pending and self._last_check_ts > 0 and (now - self._last_check_ts) < 20.0:
            return self.is_authenticated

        try:
            res = subprocess.run(
                [bin_path, "auth", "status"],
                capture_output=True,
                text=True,
                timeout=8,
                env=self.cli_manager.build_env(),
            )
            self._last_check_ts = time.time()
            out = ((res.stdout or "") + " " + (res.stderr or "")).strip()
            low = out.lower()
            logged_in = False
            try:
                parsed = json.loads((res.stdout or "").strip())
                if isinstance(parsed, dict) and "loggedIn" in parsed:
                    logged_in = parsed.get("loggedIn") is True
            except Exception:
                if res.returncode == 0:
                    if re.search(r'"loggedIn"\s*:\s*true', out, re.I):
                        logged_in = True
                    elif "logged in" in low and "not logged in" not in low:
                        logged_in = True
            if logged_in:
                self.is_authenticated = True
                self.auth_pending = False
                self.auth_state = "authenticated"
                self.last_error = ""
                return True
        except Exception as exc:
            self.last_error = str(exc)

        self.is_authenticated = False
        if self.auth_state == "authenticated":
            self.auth_state = "idle"
        return False

    def _auth_worker(self, run_id: int, bin_path: str) -> None:
        import pty
        import select

        print(f"[ClaudeAuth] Starting Claude OAuth setup-token flow (run #{run_id})", flush=True)
        try:
            master, slave = pty.openpty()
            _set_pty_winsize(master)
            self.master_fd = master
            env = self.cli_manager.build_env({
                "BROWSER": "echo",
                "NO_BROWSER": "true",
                "TERM": "xterm-256color",
            })
            # Prefer `claude setup-token` which generates a headless OAuth URL + accepts code paste
            self.proc = subprocess.Popen(
                [bin_path, "setup-token"],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                close_fds=True,
                env=env,
            )
            os.close(slave)

            raw_buffer = ""
            while True:
                rlist, _, _ = select.select([master], [], [], 0.5)
                if rlist:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    if self.current_run_id != run_id:
                        return
                    raw_chunk = chunk.decode("utf-8", errors="replace")
                    raw_buffer += raw_chunk
                    clean_text = _strip_ansi(raw_buffer)
                    self.last_output = clean_text[-1200:]
                    url = _extract_oauth_url(raw_buffer, ("claude.ai", "anthropic.com"))
                    if url:
                        self.auth_url = url
                    tok_m = re.search(r"(sk-ant-oat\d+-[A-Za-z0-9_-]{40,})(?=[\s\r\n])", clean_text)
                    if tok_m and _is_valid_claude_token(tok_m.group(1)):
                        save_token_entry("CLAUDE_CODE_OAUTH_TOKEN", tok_m.group(1))
                        self.check_status()
                        self._terminate_proc()
                        return
                elif self.proc.poll() is not None:
                    break

            self.proc.wait()
            if self.current_run_id != run_id:
                return
            end_clean = _strip_ansi(raw_buffer)
            tok_end = re.search(r"(sk-ant-oat\d+-[A-Za-z0-9_-]{40,})(?=[\s\r\n]|$)", end_clean)
            if tok_end and _is_valid_claude_token(tok_end.group(1)):
                save_token_entry("CLAUDE_CODE_OAUTH_TOKEN", tok_end.group(1))
            time.sleep(1.0)
            if self.check_status():
                return
            self.auth_pending = False
            self.auth_state = "expired" if self.auth_url else "error"
            if self.auth_state == "error":
                self.last_error = self.last_output[-400:] or f"claude setup-token exited with code {self.proc.returncode}"
        except Exception as exc:
            if self.current_run_id == run_id:
                self.auth_pending = False
                self.auth_state = "error"
                self.last_error = str(exc)
        finally:
            if self.master_fd is not None:
                try:
                    os.close(self.master_fd)
                except Exception:
                    pass
                self.master_fd = None

    def submit_token(self, token: str) -> Dict[str, Any]:
        clean = (token or "").strip()
        if not clean:
            return {"status": "error", "message": "Empty Claude token"}
        if not _is_valid_claude_token(clean):
            return {
                "status": "error",
                "message": "Μη έγκυρο Claude token (αν είναι OAuth code#state, βάλτε το στο 'Submit Code'· για Set Token δώστε sk-ant-oat... ή sk-ant-api...)",
            }
        if clean.startswith("sk-ant-api"):
            save_token_entry("ANTHROPIC_API_KEY", clean)
        else:
            save_token_entry("CLAUDE_CODE_OAUTH_TOKEN", clean)
        self._last_check_ts = 0.0
        self.check_status(force=True)
        return {"status": "success", "auth_state": "authenticated", "message": "Claude token saved"}

    def logout(self) -> Dict[str, Any]:
        res = super().logout()
        save_token_entry("CLAUDE_CODE_OAUTH_TOKEN", "")
        save_token_entry("ANTHROPIC_API_KEY", "")
        bin_path = self._bin()
        if bin_path:
            try:
                subprocess.run([bin_path, "auth", "logout"], capture_output=True, timeout=8, env=self.cli_manager.build_env())
            except Exception:
                pass
        cred_file = "/data/.claude/.credentials.json"
        if os.path.exists(cred_file):
            try:
                os.remove(cred_file)
            except Exception:
                pass
        return res
