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
import io
import os
import threading
import time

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


class HealthResponse(BaseModel):
    status: str
    engine: str
    available: bool
    model_loaded: bool


class WarmupResponse(BaseModel):
    status: str
    model_loaded: bool
    engine: str
    engine_version: str | None = None
    elapsed_seconds: float
    raw_smiles: str | None = None


def _warmup_image() -> bytes:
    """Small RDKit-rendered aspirin PNG used to force model download + load."""
    from rdkit import Chem, rdBase
    from rdkit.Chem import Draw

    mol = Chem.MolFromSmiles("CC(=O)Oc1ccccc1C(=O)O")
    if mol is None:  # pragma: no cover - constant SMILES always parses
        raise RuntimeError("Failed to build the warmup molecule.")
    with rdBase.BlockLogs():
        image = Draw.MolToImage(mol, size=(300, 240))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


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
    # ``model_loaded`` becomes True after the first successful engine call
    # (``/recognize`` or ``/warmup``); the lock serialises the cold-start call
    # so concurrent requests do not trigger two model loads.
    state = {"model_loaded": False}
    state_lock = threading.Lock()
    load_lock = threading.Lock()

    def _run_provider(image: bytes):
        if state["model_loaded"]:
            return ocsr_provider.recognize(image)
        with load_lock:
            result = ocsr_provider.recognize(image)
            with state_lock:
                state["model_loaded"] = True
            return result

    def _check_token(header_token: str | None) -> None:
        if expected_token and (header_token or "").strip() != expected_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid OCSR sidecar token.",
            )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        with state_lock:
            loaded = state["model_loaded"]
        return HealthResponse(
            status="ok",
            engine=ocsr_provider.name,
            available=ocsr_provider.is_available(),
            model_loaded=loaded,
        )

    @app.post("/warmup", response_model=WarmupResponse)
    def warmup(x_ocsr_token: str | None = Header(default=None)) -> WarmupResponse:
        """Pre-download weights and load the model (first call can take ~3 min)."""
        _check_token(x_ocsr_token)
        started = time.perf_counter()
        try:
            result = _run_provider(_warmup_image())
        except OCSRUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message
            ) from None
        except Exception:  # noqa: BLE001 - one bad crop must not leak engine tracebacks
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="OCSR engine failed during warmup.",
            ) from None
        return WarmupResponse(
            status="ok",
            model_loaded=True,
            engine=result.engine,
            engine_version=result.engine_version,
            elapsed_seconds=round(time.perf_counter() - started, 3),
            raw_smiles=result.raw_smiles,
        )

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
            result = _run_provider(image)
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
