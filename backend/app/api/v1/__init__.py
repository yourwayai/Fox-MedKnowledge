"""API v1 router registration."""

from fastapi import APIRouter

from app.api.v1 import system

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(system.router)
