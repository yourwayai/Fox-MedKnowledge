"""API v1 router registration."""

from fastapi import APIRouter

from app.api.v1 import chat, documents, jobs, notes, settings, structures, system

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(system.router)
api_v1_router.include_router(settings.router)
api_v1_router.include_router(documents.router)
api_v1_router.include_router(jobs.router)
api_v1_router.include_router(chat.router)
api_v1_router.include_router(notes.router)
api_v1_router.include_router(structures.router)
