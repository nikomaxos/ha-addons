"""Dynamic Model Registry & Auto-Update Engine for Gemini, OpenAI/Codex & Anthropic/Claude."""
from __future__ import annotations

import datetime
import json
import os
import threading
from typing import Any, Dict, List, Optional
import requests

MODELS_CACHE_PATH = "/data/models_cache.json"

CURATED_CATALOG: Dict[str, List[Dict[str, str]]] = {
    "gemini_api": [
        {"id": "gemini-4-hydrogen", "name": "Gemini 4 Hydrogen (Fast Frontier Default)", "tier": "T1-T3"},
        {"id": "gemini-4-neon", "name": "Gemini 4 Neon (Analytical & Planning)", "tier": "T2-T4"},
        {"id": "gemini-4-carbon", "name": "Gemini 4 Carbon (Deep Architecture / RCA)", "tier": "T4"},
        {"id": "gemini-4-argon", "name": "Gemini 4 Argon (Compliance / Reasoning)", "tier": "T4"},
        {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash (Ultra-Low Latency)", "tier": "T1"},
        {"id": "gemini-3.1-pro-preview", "name": "Gemini 3.1 Pro Preview (Legacy Fallback)", "tier": "T3"},
        {"id": "gemini-2.5-flash", "name": "Gemini 2.5 Flash (Stable GA Fallback)", "tier": "T1"},
    ],
    "openai_api": [
        {"id": "gpt-6-luna", "name": "GPT-6 Luna (Ultra-Fast Low Cost)", "tier": "T1"},
        {"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra (Balanced UI & Ops)", "tier": "T2"},
        {"id": "gpt-6.1-sol", "name": "GPT-6.1 Sol (High Reasoning & Tools)", "tier": "T3"},
        {"id": "gpt-6-astra", "name": "GPT-6 Astra (Flagship Deep Reasoning)", "tier": "T4"},
        {"id": "gpt-5.4", "name": "GPT-5.4 (General Purpose)", "tier": "T3"},
        {"id": "o3", "name": "o3 (Deep Reasoning)", "tier": "T4"},
    ],
    "anthropic_api": [
        {"id": "claude-haiku-5-5", "name": "Claude Haiku 5.5 (Fast Low-Token)", "tier": "T1"},
        {"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5 (Primary Balanced)", "tier": "T2-T3"},
        {"id": "claude-opus-5-5", "name": "Claude Opus 5.5 (Deep Strategic / R3)", "tier": "T4"},
        {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6 (Stable Fallback)", "tier": "T2-T3"},
        {"id": "claude-opus-4-6", "name": "Claude Opus 4.6 (Legacy Flagship)", "tier": "T4"},
    ],
    "codex_cli": [
        {"id": "auto", "name": "Auto (Codex Default Model)", "tier": "auto"},
        {"id": "gpt-6-luna", "name": "gpt-6-luna (Fast Read-Only)", "tier": "T1"},
        {"id": "gpt-6.1-terra", "name": "gpt-6.1-terra (Medium Tasks)", "tier": "T2"},
        {"id": "gpt-6.1-sol", "name": "gpt-6.1-sol (High Backend / Telemetry)", "tier": "T3"},
        {"id": "gpt-6-astra", "name": "gpt-6-astra (XHigh RCA / Deep)", "tier": "T4"},
    ],
    "claude_cli": [
        {"id": "auto", "name": "Auto (Claude CLI Default)", "tier": "auto"},
        {"id": "claude-haiku-5-5", "name": "claude-haiku-5-5 (Fast)", "tier": "T1"},
        {"id": "claude-sonnet-5-5", "name": "claude-sonnet-5-5 (Primary)", "tier": "T2-T3"},
        {"id": "claude-opus-5-5", "name": "claude-opus-5-5 (Deep Reasoning)", "tier": "T4"},
        {"id": "claude-sonnet-4-6", "name": "claude-sonnet-4-6 (Fallback)", "tier": "T2"},
    ],
    "gemini_cli": [
        {"id": "auto", "name": "Auto (Gemini CLI Default)", "tier": "auto"},
        {"id": "gemini-4-hydrogen", "name": "gemini-4-hydrogen (Primary Fast)", "tier": "T1-T3"},
        {"id": "gemini-4-neon", "name": "gemini-4-neon (Analytical)", "tier": "T2-T4"},
        {"id": "gemini-4-carbon", "name": "gemini-4-carbon (Deep)", "tier": "T4"},
        {"id": "gemini-3.8-flash", "name": "gemini-3.8-flash (Instant)", "tier": "T1"},
        {"id": "gemini-2.5-flash", "name": "gemini-2.5-flash (Stable GA)", "tier": "T1"},
    ],
}

LEGACY_MODEL_ALIASES = {
    "3.8 flash high": "gemini-3.8-flash",
    "3.8 flash": "gemini-3.8-flash",
    "3.1 pro high": "gemini-3.1-pro-preview",
    "3.1 pro": "gemini-3.1-pro-preview",
    "gemini-3.1-pro": "gemini-3.1-pro-preview",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
    "haiku": "claude-haiku-5-5",
}


class ModelRegistry:
    """Fetches, merges, caches, and serves modern models across all providers."""

    def __init__(self, cache_path: str = MODELS_CACHE_PATH) -> None:
        self.cache_path = cache_path
        self._lock = threading.RLock()
        self._state: Dict[str, Any] = self._load_cache()

    def _default_state(self) -> Dict[str, Any]:
        return {
            "updated_at": None,
            "sources": {},
            "providers": {k: [dict(m) for m in v] for k, v in CURATED_CATALOG.items()},
        }

    def _load_cache(self) -> Dict[str, Any]:
        state = self._default_state()
        if os.path.exists(self.cache_path):
            try:
                with open(self.cache_path, "r", encoding="utf-8") as fh:
                    cached = json.load(fh)
                if isinstance(cached, dict) and isinstance(cached.get("providers"), dict):
                    for k, items in cached["providers"].items():
                        if k in state["providers"] and isinstance(items, list) and items:
                            state["providers"][k] = items
                    state["updated_at"] = cached.get("updated_at")
                    state["sources"] = cached.get("sources", {})
            except Exception:
                pass
        return state

    def _save_cache(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.cache_path) or ".", exist_ok=True)
            with open(self.cache_path, "w", encoding="utf-8") as fh:
                json.dump(self._state, fh, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @staticmethod
    def _merge_models(curated: List[Dict[str, str]], discovered: List[Dict[str, str]]) -> List[Dict[str, str]]:
        by_id: Dict[str, Dict[str, str]] = {}
        order: List[str] = []
        # Curated frontier order stays at the top; newly discovered models get prepended if newer/unknown
        for item in discovered:
            mid = item["id"]
            if mid not in by_id:
                by_id[mid] = item
                order.append(mid)
        curated_ordered: List[Dict[str, str]] = []
        seen = set()
        for item in curated:
            mid = item["id"]
            curated_ordered.append(item)
            seen.add(mid)
        for mid in order:
            if mid not in seen:
                curated_ordered.append(by_id[mid])
        return curated_ordered

    def _fetch_gemini_api(self, api_key: str) -> List[Dict[str, str]]:
        if not api_key or "YOUR_API_KEY" in api_key:
            return []
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}&pageSize=100"
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        rows = resp.json().get("models", [])
        out: List[Dict[str, str]] = []
        for row in rows:
            methods = row.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            mid = str(row.get("name") or "").replace("models/", "").strip()
            if not mid or "embedding" in mid or "imagen" in mid or "veo" in mid or "aqa" in mid:
                continue
            display = str(row.get("displayName") or mid)
            out.append({"id": mid, "name": f"{display} ({mid})", "tier": "live"})
        out.sort(key=lambda x: x["id"], reverse=True)
        return out

    def _fetch_openai_api(self, api_key: str) -> List[Dict[str, str]]:
        if not api_key or "YOUR_API_KEY" in api_key:
            return []
        resp = requests.get(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10,
        )
        resp.raise_for_status()
        rows = resp.json().get("data", [])
        out: List[Dict[str, str]] = []
        for row in rows:
            mid = str(row.get("id") or "").strip()
            low = mid.lower()
            if not mid:
                continue
            if not any(low.startswith(p) for p in ("gpt-", "o1", "o3", "o4", "codex")):
                continue
            if any(x in low for x in ("realtime", "audio", "transcribe", "tts", "image", "moderation", "instruct")):
                continue
            out.append({"id": mid, "name": mid, "tier": "live"})
        out.sort(key=lambda x: x["id"], reverse=True)
        return out

    def _fetch_anthropic_api(self, api_key: str) -> List[Dict[str, str]]:
        if not api_key or "YOUR_API_KEY" in api_key:
            return []
        resp = requests.get(
            "https://api.anthropic.com/v1/models",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            timeout=10,
        )
        resp.raise_for_status()
        rows = resp.json().get("data", [])
        out: List[Dict[str, str]] = []
        for row in rows:
            mid = str(row.get("id") or "").strip()
            if not mid:
                continue
            display = str(row.get("display_name") or mid)
            out.append({"id": mid, "name": f"{display} ({mid})", "tier": "live"})
        return out

    def refresh_models(
        self,
        gemini_api_key: str = "",
        openai_api_key: str = "",
        anthropic_api_key: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            sources: Dict[str, str] = {}
            providers = {k: [dict(m) for m in v] for k, v in CURATED_CATALOG.items()}

            # 1. Gemini API
            try:
                gem = self._fetch_gemini_api(gemini_api_key)
                if gem:
                    providers["gemini_api"] = self._merge_models(CURATED_CATALOG["gemini_api"], gem)
                    providers["gemini_cli"] = self._merge_models(CURATED_CATALOG["gemini_cli"], gem)
                    sources["gemini"] = f"live_api ({len(gem)})"
                else:
                    sources["gemini"] = "curated_catalog"
            except Exception as exc:
                sources["gemini"] = f"curated_fallback ({type(exc).__name__})"

            # 2. OpenAI API
            try:
                oai = self._fetch_openai_api(openai_api_key)
                if oai:
                    providers["openai_api"] = self._merge_models(CURATED_CATALOG["openai_api"], oai)
                    providers["codex_cli"] = self._merge_models(CURATED_CATALOG["codex_cli"], oai)
                    sources["openai"] = f"live_api ({len(oai)})"
                else:
                    sources["openai"] = "curated_catalog"
            except Exception as exc:
                sources["openai"] = f"curated_fallback ({type(exc).__name__})"

            # 3. Anthropic API
            try:
                ant = self._fetch_anthropic_api(anthropic_api_key)
                if ant:
                    providers["anthropic_api"] = self._merge_models(CURATED_CATALOG["anthropic_api"], ant)
                    providers["claude_cli"] = self._merge_models(CURATED_CATALOG["claude_cli"], ant)
                    sources["anthropic"] = f"live_api ({len(ant)})"
                else:
                    sources["anthropic"] = "curated_catalog"
            except Exception as exc:
                sources["anthropic"] = f"curated_fallback ({type(exc).__name__})"

            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            self._state = {
                "updated_at": now_iso,
                "sources": sources,
                "providers": providers,
            }
            self._save_cache()
            return self.get_catalog()

    def get_catalog(self) -> Dict[str, Any]:
        with self._lock:
            counts = {k: len(v) for k, v in self._state["providers"].items()}
            return {
                "updated_at": self._state.get("updated_at"),
                "sources": dict(self._state.get("sources") or {}),
                "counts": counts,
                "providers": self._state["providers"],
            }

    def list_openai_compatible(self) -> List[Dict[str, Any]]:
        """Flat OpenAI /v1/models list across all active providers."""
        seen = set()
        items: List[Dict[str, Any]] = []
        owner_map = {
            "gemini_api": "google",
            "openai_api": "openai",
            "anthropic_api": "anthropic",
        }
        with self._lock:
            for prov, owner in owner_map.items():
                for m in self._state["providers"].get(prov, []):
                    mid = m["id"]
                    if mid in seen:
                        continue
                    seen.add(mid)
                    items.append({
                        "id": mid,
                        "object": "model",
                        "created": 1765000000,
                        "owned_by": owner,
                    })
        return items

    @staticmethod
    def resolve_model_alias(model_id: str, default: str) -> str:
        if not isinstance(model_id, str) or not model_id.strip():
            return default
        clean = model_id.strip()
        return LEGACY_MODEL_ALIASES.get(clean.lower(), clean)
