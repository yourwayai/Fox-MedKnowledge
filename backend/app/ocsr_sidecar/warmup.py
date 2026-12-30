"""Warm up a running OCSR sidecar (download weights + load the model once).

The first ``/recognize`` call on a fresh ``ocsr-decimer`` sidecar downloads
~790 MB of weights and loads the model (~2–3 minutes on a typical connection),
which is longer than the worker's default ``OCSR_SIDECAR_TIMEOUT_SECONDS=30``.
Run this command (or let the Compose ``ocsr-decimer-warmup`` one-shot service
run it) before uploading the first PDF:

    docker compose exec ocsr-decimer python -m app.ocsr_sidecar.warmup
    # or from anywhere on the sidecar network:
    python -m app.ocsr_sidecar.warmup --url http://ocsr-decimer:8000

``GET /health`` reports ``model_loaded: true`` once warmup has succeeded.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import httpx

DEFAULT_URL = "http://127.0.0.1:8000"
DEFAULT_TIMEOUT_SECONDS = 600.0


def run_warmup(
    base_url: str, *, token: str = "", timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
) -> dict:
    """POST /warmup on the sidecar and return its JSON response."""
    headers = {"Accept": "application/json"}
    if token.strip():
        headers["X-OCSR-Token"] = token.strip()
    url = base_url.strip().rstrip("/")
    try:
        response = httpx.post(
            f"{url}/warmup",
            headers=headers,
            timeout=max(1.0, float(timeout_seconds)),
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(
            f"OCSR sidecar warmup request failed ({type(exc).__name__}): {exc}"
        ) from exc
    if response.status_code != 200:
        raise RuntimeError(
            f"OCSR sidecar warmup returned HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )
    payload = response.json()
    if not isinstance(payload, dict) or not payload.get("model_loaded"):
        raise RuntimeError("OCSR sidecar warmup returned an unexpected response.")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url",
        default=os.environ.get("OCSR_SIDECAR_URL") or DEFAULT_URL,
        help="Sidecar base URL (default: OCSR_SIDECAR_URL or http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("OCSR_SIDECAR_TOKEN", ""),
        help="Optional X-OCSR-Token value (default: OCSR_SIDECAR_TOKEN)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="HTTP timeout in seconds (default 600; the first weight download takes ~3 min)",
    )
    args = parser.parse_args(argv)
    try:
        result = run_warmup(args.url, token=args.token, timeout_seconds=args.timeout)
    except Exception as exc:  # noqa: BLE001 - CLI reports a concise error
        print(f"OCSR sidecar warmup failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
