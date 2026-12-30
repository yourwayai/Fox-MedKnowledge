"""OCSR adapters: disabled by default, optional DECIMER / MolScribe wrappers."""

from app.adapters.ocsr.base import (
    ChemistryValidator,
    OCSRProvider,
    OCSRResult,
    OCSRUnavailableError,
)
from app.adapters.ocsr.disabled import DisabledOCSRProvider
from app.adapters.ocsr.factory import build_ocsr_provider, get_ocsr_provider
from app.adapters.ocsr.http import HttpOCSRProvider
from app.adapters.ocsr.optional import DecimerOCSRProvider, MolScribeOCSRProvider

__all__ = [
    "ChemistryValidator",
    "DecimerOCSRProvider",
    "DisabledOCSRProvider",
    "HttpOCSRProvider",
    "MolScribeOCSRProvider",
    "OCSRProvider",
    "OCSRResult",
    "OCSRUnavailableError",
    "build_ocsr_provider",
    "get_ocsr_provider",
]
