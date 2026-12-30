"""OCSR provider factory selected by ``OCSR_ENGINE``."""

from __future__ import annotations

from functools import lru_cache

from app.adapters.ocsr.base import OCSRProvider
from app.adapters.ocsr.disabled import DisabledOCSRProvider
from app.adapters.ocsr.http import HttpOCSRProvider
from app.adapters.ocsr.optional import DecimerOCSRProvider, MolScribeOCSRProvider
from app.core.config import Settings, get_settings


def build_ocsr_provider(settings: Settings | None = None) -> OCSRProvider:
    settings = settings or get_settings()
    engine = settings.ocsr_engine
    if engine == "decimer":
        return DecimerOCSRProvider()
    if engine == "molscribe":
        return MolScribeOCSRProvider(
            model_path=settings.ocsr_model_path,
            device=settings.ocsr_device,
        )
    if engine == "http":
        return HttpOCSRProvider(
            base_url=settings.ocsr_sidecar_url,
            token=settings.ocsr_sidecar_token,
            timeout_seconds=settings.ocsr_sidecar_timeout_seconds,
        )
    return DisabledOCSRProvider()


@lru_cache
def get_ocsr_provider() -> OCSRProvider:
    return build_ocsr_provider(get_settings())
