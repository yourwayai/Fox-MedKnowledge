"""System info and provider capability endpoints."""

import importlib.util

from fastapi import APIRouter

from app import __version__
from app.adapters.ocsr.factory import build_ocsr_provider
from app.core.config import get_settings

router = APIRouter(prefix="/system", tags=["system"])

PDF_PARSING_AVAILABLE = all(
    importlib.util.find_spec(module) is not None for module in ("pdfplumber", "pypdfium2")
)
RAG_AVAILABLE = importlib.util.find_spec("qdrant_client") is not None
RDKIT_AVAILABLE = importlib.util.find_spec("rdkit") is not None

SUPPORTED_PROVIDERS = [
    {
        "id": "openai-compatible",
        "display_name": "OpenAI-Compatible API",
        "capabilities": ["chat", "vision", "embedding"],
        "requires_base_url": True,
        "implemented": True,
    },
    {
        "id": "anthropic",
        "display_name": "Anthropic (via adapter/gateway)",
        "capabilities": ["chat", "vision"],
        "requires_base_url": False,
        "implemented": False,
    },
    {
        "id": "gemini",
        "display_name": "Google Gemini (via adapter/gateway)",
        "capabilities": ["chat", "vision", "embedding"],
        "requires_base_url": False,
        "implemented": False,
    },
]


@router.get("/info")
def get_system_info() -> dict:
    settings = get_settings()
    ocsr_provider = build_ocsr_provider(settings)
    return {
        "name": settings.app_name,
        "version": __version__,
        "environment": settings.app_env,
        "auth_mode": settings.auth_mode,
        "educational_only": True,
        "clinical_decision_support": False,
        "capabilities": {
            "pdf_parsing": PDF_PARSING_AVAILABLE,
            "rag_chat": RAG_AVAILABLE,
            "chemistry": RDKIT_AVAILABLE,
            "ocr": settings.ocr_engine,
            "ocsr": settings.ocsr_engine,
            "ocsr_available": ocsr_provider.is_available(),
        },
        "limits": {
            "max_upload_size_mb": settings.max_upload_size_mb,
            "max_pdf_pages": settings.max_pdf_pages,
        },
    }


@router.get("/providers")
def list_supported_providers() -> dict:
    return {"providers": SUPPORTED_PROVIDERS}
