"""Secure Read-Only Home Assistant & Optional MariaDB Tool Broker (No Hardcoded Secrets)."""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import requests as http_requests

SUPERVISOR_URL = "http://supervisor/core/api"
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")


def get_supervisor_headers(token: str = None) -> dict:
    t = token or SUPERVISOR_TOKEN or os.environ.get("SUPERVISOR_TOKEN", "")
    return {
        "Authorization": f"Bearer {t}",
        "Content-Type": "application/json",
    }


class SecureToolBroker:
    """Unified, read-safe tool broker for Home Assistant Core API and optional MariaDB."""

    def __init__(
        self,
        token: str = None,
        mariadb_host: str = "",
        mariadb_user: str = "",
        mariadb_password: str = "",
        mariadb_database: str = "homeassistant",
    ):
        self.token = token or SUPERVISOR_TOKEN
        self.mariadb_host = mariadb_host or os.environ.get("MARIADB_HOST", "")
        self.mariadb_user = mariadb_user or os.environ.get("MARIADB_USER", "")
        self.mariadb_password = mariadb_password or os.environ.get("MARIADB_PASSWORD", "")
        self.mariadb_database = mariadb_database or os.environ.get("MARIADB_DATABASE", "homeassistant")

    def configure_mariadb(self, host: str = "", user: str = "", password: str = "", database: str = "homeassistant") -> None:
        self.mariadb_host = (host or "").strip()
        self.mariadb_user = (user or "").strip()
        self.mariadb_password = password or ""
        self.mariadb_database = (database or "homeassistant").strip()

    def _headers(self) -> dict:
        return get_supervisor_headers(self.token)

    def get_ha_states(self, entity_id: str = "") -> str:
        url = f"{SUPERVISOR_URL}/states"
        if entity_id:
            url = f"{SUPERVISOR_URL}/states/{entity_id.strip()}"
        try:
            resp = http_requests.get(url, headers=self._headers(), timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    return "\n".join(f"{s['entity_id']}: {s['state']}" for s in data)
                if isinstance(data, dict):
                    return json.dumps({
                        "entity_id": data.get("entity_id"),
                        "state": data.get("state"),
                        "attributes": data.get("attributes", {}),
                        "last_changed": data.get("last_changed"),
                    }, ensure_ascii=False, indent=2)
            return f"Error: HTTP {resp.status_code} - {resp.text[:300]}"
        except Exception as exc:
            return f"Error getting HA states: {exc}"

    def get_ha_history(self, entity_id: str, hours: int = 24) -> str:
        if not entity_id:
            return "Error: entity_id is required for history lookup."
        try:
            past_dt = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
            iso_time = past_dt.isoformat()
            url = f"{SUPERVISOR_URL}/history/period/{iso_time}?filter_entity_id={entity_id.strip()}&significant_changes_only=0"
            resp = http_requests.get(url, headers=self._headers(), timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                if not data or not data[0]:
                    return f"No history records found for {entity_id} in the last {hours} hours."
                entries = data[0][-25:]
                lines = [f"{entry.get('last_changed')}: {entry.get('state')}" for entry in entries]
                return f"History for {entity_id} (last {hours}h, showing {len(lines)}):\n" + "\n".join(lines)
            return f"Error: HTTP {resp.status_code} - {resp.text[:300]}"
        except Exception as exc:
            return f"Error fetching history: {exc}"

    def render_template(self, template_str: str) -> str:
        if not template_str:
            return "Error: template_str cannot be empty."
        try:
            resp = http_requests.post(
                f"{SUPERVISOR_URL}/template",
                headers=self._headers(),
                json={"template": template_str},
                timeout=10,
            )
            if resp.status_code == 200:
                return resp.text.strip()
            return f"Template error: HTTP {resp.status_code} - {resp.text[:300]}"
        except Exception as exc:
            return f"Error rendering template: {exc}"

    def query_database_readonly(self, query: str, max_rows: int = 50) -> str:
        """Execute a strictly read-only SQL SELECT query if MariaDB options are configured."""
        if not (self.mariadb_host and self.mariadb_user and self.mariadb_password):
            return "MariaDB credentials are not configured in add-on options."

        clean_q = query.strip()
        lower_q = clean_q.lower()
        if not lower_q.startswith("select"):
            return "Security Error: Only SELECT queries are permitted."

        forbidden = [
            "insert", "update", "delete", "drop", "alter", "truncate",
            "create", "grant", "revoke", "replace", "into outfile", "into dumpfile",
        ]
        for f in forbidden:
            if re.search(r"\b" + re.escape(f) + r"\b", lower_q):
                return f"Security Error: Keyword '{f}' is forbidden in read-only queries."

        if "limit" not in lower_q:
            clean_q += f" LIMIT {max_rows}"

        try:
            env = os.environ.copy()
            env["MYSQL_PWD"] = self.mariadb_password
            cmd = [
                "mysql",
                "-h", self.mariadb_host,
                "-u", self.mariadb_user,
                self.mariadb_database,
                "-e", clean_q,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=15, env=env)
            if result.returncode != 0:
                return f"Database error: {result.stderr.strip()}"
            return result.stdout.strip() or "(Empty result set)"
        except Exception as exc:
            return f"Database execution error: {exc}"


tool_broker = SecureToolBroker()


def install_cli_helpers() -> None:
    """Install lightweight read-only HA CLI helpers in /usr/local/bin for hosted CLIs."""
    helpers = {
        "/usr/local/bin/ha-query": """#!/bin/sh
if [ -z "$1" ]; then
    curl -s -H "Authorization: Bearer $SUPERVISOR_TOKEN" http://supervisor/core/api/states
else
    curl -s -H "Authorization: Bearer $SUPERVISOR_TOKEN" "http://supervisor/core/api/states/$1"
fi
""",
        "/usr/local/bin/ha-template": """#!/bin/sh
if [ -z "$1" ]; then
    echo "Usage: ha-template '<jinja_expression>'"
    exit 1
fi
python3 -c "import sys, os, requests; t=sys.argv[1]; token=os.environ.get('SUPERVISOR_TOKEN',''); print(requests.post('http://supervisor/core/api/template', headers={'Authorization': f'Bearer {token}'}, json={'template': t}).text)" "$1"
""",
        "/usr/local/bin/ha-history": """#!/bin/sh
if [ -z "$1" ]; then
    echo "Usage: ha-history <entity_id> [hours]"
    exit 1
fi
python3 -c "import sys, os, datetime, requests; ent=sys.argv[1]; h=int(sys.argv[2]) if len(sys.argv)>2 else 24; past=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(hours=h)).isoformat(); token=os.environ.get('SUPERVISOR_TOKEN',''); r=requests.get(f'http://supervisor/core/api/history/period/{past}?filter_entity_id={ent}', headers={'Authorization': f'Bearer {token}'}); print(r.text[:3000])" "$@"
""",
        "/usr/local/bin/jarvis-memory": """#!/usr/bin/env python3
import json
import os
import sys
import requests

def main():
    if len(sys.argv) < 2:
        print("Usage: jarvis-memory <recall|store|list|forget> [args...]")
        sys.exit(1)
    url = (os.environ.get("JARVIS_MCP_URL") or "").strip()
    tok = (os.environ.get("JARVIS_MCP_TOKEN") or "").strip()
    if not url or not tok:
        print(json.dumps({"ok": False, "error": "JARVIS_MCP_URL or JARVIS_MCP_TOKEN not set"}))
        sys.exit(1)
    cmd = sys.argv[1].lower()
    if cmd == "recall":
        args = {"query": " ".join(sys.argv[2:]).strip(), "project": os.environ.get("JARVIS_MEMORY_PROJECT", "kopanos-home"), "limit": 8}
        tool = "memory_recall"
    elif cmd == "store":
        if len(sys.argv) < 3:
            print("Usage: jarvis-memory store <fact> [category] [project]")
            sys.exit(1)
        args = {
            "fact": sys.argv[2],
            "category": sys.argv[3] if len(sys.argv) > 3 else "general",
            "project": sys.argv[4] if len(sys.argv) > 4 else os.environ.get("JARVIS_MEMORY_PROJECT", "kopanos-home"),
        }
        tool = "memory_store"
    elif cmd == "list":
        args = {"project": sys.argv[2] if len(sys.argv) > 2 else "all", "limit": 30}
        tool = "memory_list"
    elif cmd == "forget":
        args = {"target": " ".join(sys.argv[2:]).strip()}
        tool = "memory_forget"
    else:
        print(f"Unknown subcommand: {cmd}")
        sys.exit(1)
    r = requests.post(
        url,
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}},
        timeout=5,
    )
    print(r.text[:4000])

if __name__ == "__main__":
    main()
""",
    }
    for path, script in helpers.items():
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(script)
            os.chmod(path, 0o755)
        except Exception:
            pass
