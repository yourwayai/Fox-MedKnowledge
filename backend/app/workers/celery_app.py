"""Celery application for asynchronous PDF parsing, OCR, OCSR, and indexing jobs."""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()
settings.validate_startup_security()

celery_app = Celery(
    "fox_medknowledge",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=settings.parse_timeout_seconds,
    task_time_limit=settings.parse_timeout_seconds + 30,
)


@celery_app.task(name="fox_medknowledge.ping")
def ping() -> str:
    return "pong"
