from __future__ import annotations

import pytest

from app.adapters.ocsr import (
    DecimerOCSRProvider,
    DisabledOCSRProvider,
    MolScribeOCSRProvider,
    OCSRUnavailableError,
    build_ocsr_provider,
)
from app.adapters.ocsr.disabled import DISABLED_MESSAGE
from app.core.config import Settings


def test_disabled_provider_is_default_and_never_raises():
    provider = build_ocsr_provider(Settings(ocsr_engine="disabled"))
    assert isinstance(provider, DisabledOCSRProvider)
    assert provider.is_available() is False
    result = provider.recognize(b"image-bytes")
    assert result.raw_smiles is None
    assert result.engine == "disabled"
    assert result.warnings == [DISABLED_MESSAGE]


def test_optional_engines_report_unavailable_without_heavy_dependencies():
    decimer = DecimerOCSRProvider()
    assert decimer.is_available() is False
    with pytest.raises(OCSRUnavailableError) as exc_info:
        decimer.recognize(b"image-bytes")
    assert exc_info.value.engine == "decimer"
    assert "not available" in exc_info.value.message

    molscribe = MolScribeOCSRProvider(model_path="", device="cpu")
    assert molscribe.is_available() is False
    with pytest.raises(OCSRUnavailableError):
        molscribe.recognize(b"image-bytes")

    # Even when the package exists, MolScribe needs explicit local weights.
    assert build_ocsr_provider(Settings(ocsr_engine="molscribe")).is_available() is False


def test_factory_selects_configured_engine():
    assert isinstance(
        build_ocsr_provider(Settings(ocsr_engine="decimer")), DecimerOCSRProvider
    )
    assert isinstance(
        build_ocsr_provider(Settings(ocsr_engine="molscribe")), MolScribeOCSRProvider
    )
