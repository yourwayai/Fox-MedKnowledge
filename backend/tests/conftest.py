"""Shared pytest fixtures: in-memory SQLite database with PostgreSQL-like constraints."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (register tables)
from app.db.base import Base


@pytest.fixture
def sqlite_engine() -> Generator[Engine, None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        if isinstance(dbapi_connection, sqlite3.Connection):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session_factory(sqlite_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=sqlite_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def db_session(db_session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    session = db_session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def api_ctx(
    tmp_path, db_session_factory: sessionmaker[Session], monkeypatch
) -> Generator[SimpleNamespace, None, None]:
    """FastAPI TestClient wired to SQLite + local storage + a fake Celery broker."""
    from fastapi.testclient import TestClient

    from app.adapters.storage.local import LocalStorageProvider
    from app.api.v1 import documents as documents_module
    from app.db.session import get_db
    from app.main import app
    from app.workers.celery_app import celery_app

    storage = LocalStorageProvider(tmp_path / "storage")
    sent: list[dict] = []
    vector_cleanups: list[dict] = []

    def fake_send_task(name, args=None, task_id=None, **kwargs):
        sent.append({"name": name, "args": args, "task_id": task_id})
        return None

    def fake_vector_cleanup(*, user_id, document_id, collection_prefix):
        vector_cleanups.append(
            {
                "user_id": user_id,
                "document_id": document_id,
                "collection_prefix": collection_prefix,
            }
        )
        return []

    monkeypatch.setattr(celery_app, "send_task", fake_send_task)
    monkeypatch.setattr(documents_module, "get_storage_provider", lambda: storage)
    monkeypatch.setattr(documents_module, "cleanup_document_vectors", fake_vector_cleanup)

    def override_get_db():
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        yield SimpleNamespace(
            client=client,
            storage=storage,
            sent=sent,
            vector_cleanups=vector_cleanups,
            session_factory=db_session_factory,
            app=app,
            documents_module=documents_module,
        )
    finally:
        app.dependency_overrides.clear()
        client.close()
