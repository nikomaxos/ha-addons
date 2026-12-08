"""HTTP Client for Antigravity Brain v3.4.0 minimal-token decide & review endpoints."""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import requests

log = logging.getLogger(__name__)


class BrainClient:
    """Fail-fast client calling /api/v1/optimize/decide & /api/v1/optimize/review."""

    def __init__(self, base_url: str, timeout: float = 18.0, session: Optional[requests.Session] = None):
        self.base_url = (base_url or "http://3210f28f-antigravity-brain:8000").strip().rstrip("/")
        self.timeout = timeout
        self.s = session or requests.Session()

    def decide(self, packet: Dict[str, Any]) -> Dict[str, Any]:
        try:
            r = self.s.post(f"{self.base_url}/api/v1/optimize/decide", json=packet, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
            if isinstance(data, dict):
                return data
        except Exception as exc:  # noqa: BLE001
            log.warning("BrainClient.decide fallback: %s", type(exc).__name__)
        return {
            "action": "noop",
            "changes": {},
            "znx_hint": "",
            "confidence": 0.0,
            "reason": "Αδυναμία επικοινωνίας με Antigravity Brain — ασφαλής αναμονή.",
            "ttl_min": 60,
            "fallback": True,
            "usage": {"total_tokens": 0},
        }

    def review(self, scorecard: Dict[str, Any]) -> Dict[str, Any]:
        try:
            r = self.s.post(f"{self.base_url}/api/v1/optimize/review", json=scorecard, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
            if isinstance(data, dict):
                return data
        except Exception as exc:  # noqa: BLE001
            log.warning("BrainClient.review fallback: %s", type(exc).__name__)
        return {
            "verdict": "keep",
            "score": 75,
            "changes": {},
            "tactic_notes": "Αδυναμία επικοινωνίας με Antigravity Brain — διατήρηση τακτικής.",
            "next_review_hours": 6,
            "fallback": True,
            "usage": {"total_tokens": 0},
        }
