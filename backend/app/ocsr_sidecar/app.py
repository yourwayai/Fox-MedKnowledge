"""Optional OCSR sidecar service (DECIMER 3.0.0) for the ``ocsr-decimer`` profile.

The sidecar keeps the model loaded between requests so the worker never blocks
on model loading and never installs ML dependencies itself. It is built from
``backend/Dockerfile.ocsr`` (``pip install ".[ocsr-decimer]"``) and started by
``docker compose --profile ocsr-decimer up -d``; the default api/worker images
stay unchanged. Run manually with the optional extra installed:

    uvicorn app.ocsr_sidecar.app:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import base64
import binascii
import os

from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from app.adapters.ocsr.base import OCSRProvider, OCSRUnavailableError
from app.adapters.ocsr.optional import DecimerOCSRProvider

MAX_IMAGE_BYTES = 8 * 1024 * 1024


class RecognizeRequest(BaseModel):
    image_base64: str = Field(min_length=1)


class RecognizeResponse(BaseModel):
    raw_smiles: str | None = None
    engine: str
    engine_version: str | None = None
    score: float | None = None
    warnings: list[str] = Field(default_factory=list)


def create_app(provider: OCSRProvider | None = None, *, token: str | None = None) -> FastAPI:
    """Build the sidecar app; ``provider``/``token`` are injectable for tests."""
    app = FastAPI(
        title="Fox-MedKnowledge OCSR sidecar",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    ocsr_provider = provider or DecimerOCSRProvider()
    expected_token = (
        token if token is not None else os.environ.get("OCSR_SIDECAR_TOKEN", "")
    ).strip()

    def _check_token(header_token: str | None) -> None:
        if expected_token and (header_token or "").strip() != expected_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid OCSR sidecar token.",
            )

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "engine": ocsr_provider.name,
            "available": ocsr_provider.is_available(),
        }

    @app.post("/recognize", response_model=RecognizeResponse)
    def recognize(
        payload: RecognizeRequest, x_ocsr_token: str | None = Header(default=None)
    ) -> RecognizeResponse:
        _check_token(x_ocsr_token)
        try:
            image = base64.b64decode(payload.image_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="image_base64 is not valid base64.",
            ) from None
        if not image:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty image.")
        if len(image) > MAX_IMAGE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Image is too large for the OCSR sidecar.",
            )
        try:
            result = ocsr_provider.recognize(image)
        except OCSRUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message
            ) from None
        except Exception:  # noqa: BLE001 - one bad crop must not leak engine tracebacks
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="OCSR engine failed on this image.",
            ) from None
        return RecognizeResponse(
            raw_smiles=result.raw_smiles,
            engine=result.engine,
            engine_version=result.engine_version,
            score=result.score,
            warnings=list(result.warnings),
        )

    return app


app = create_app()
