"""Fox-MedKnowledge FastAPI application entrypoint."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1 import api_v1_router
from app.core.config import get_settings
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    settings.validate_startup_security()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Fox-MedKnowledge API",
        description=(
            "Open-source, self-hosted AI learning workspace API for pharmacy, medicine, "
            "chemistry, and life sciences. For educational use only; "
            "not a clinical decision system."
        ),
        version=__version__,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    app.include_router(api_v1_router)
    return app


app = create_app()
