"""HTTP OCSR provider that calls the optional ocsr-decimer sidecar.

The worker image stays free of TensorFlow/ONNX/model weights: when
``OCSR_ENGINE=http`` it sends candidate crops to a long-lived sidecar
(``POST /recognize``) instead of loading a model in-process. The sidecar keeps
the model resident between requests (see ``app/ocsr_sidecar/app.py`` and the
``ocsr-decimer`` Compose profile / ADR-0004).
"""

from __future__ import annotations

import base64
from typing import Any

import httpx

from app.adapters.ocsr.base import OCSRResult, OCSRUnavailableError

DEFAULT_TIMEOUT_SECONDS = 30.0


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class HttpOCSRProvider:
    """Calls a long-lived OCSR sidecar over internal HTTP."""

    name = "ocsr-sidecar"

    def __init__(
        self,
        base_url: str = "",
        *,
        token: str = "",
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.token = token.strip()
        self.timeout_seconds = max(1.0, float(timeout_seconds))

    def is_available(self) -> bool:
        # Configured URL only; /system must not block on a network round-trip.
        return bool(self.base_url)

    def recognize(self, image_bytes: bytes) -> OCSRResult:
        if not self.base_url:
            raise OCSRUnavailableError(
                self.name,
                "OCSR_SIDECAR_URL is not configured for the HTTP OCSR provider.",
            )
        headers = {"Accept": "application/json"}
        if self.token:
            headers["X-OCSR-Token"] = self.token
        payload = {"image_base64": base64.b64encode(image_bytes).decode("ascii")}
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(f"{self.base_url}/recognize", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise OCSRUnavailableError(
                self.name,
                "OCSR sidecar request failed or timed out "
                f"({type(exc).__name__}); the structure stays needs_review and SMILES "
                "can be entered manually.",
            ) from exc
        if response.status_code != 200:
            raise OCSRUnavailableError(
                self.name, f"OCSR sidecar returned HTTP {response.status_code}."
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise OCSRUnavailableError(
                self.name, "OCSR sidecar returned an invalid JSON response."
            ) from exc
        if not isinstance(data, dict):
            raise OCSRUnavailableError(self.name, "OCSR sidecar returned an unexpected response.")
        raw_smiles = data.get("raw_smiles")
        engine_version = data.get("engine_version")
        warnings = data.get("warnings")
        return OCSRResult(
            raw_smiles=raw_smiles if isinstance(raw_smiles, str) else None,
            engine=str(data.get("engine") or self.name),
            engine_version=engine_version if isinstance(engine_version, str) else None,
            score=_as_float(data.get("score")),
            warnings=[str(item) for item in warnings] if isinstance(warnings, list) else [],
        )
