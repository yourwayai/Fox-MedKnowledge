from __future__ import annotations

import contextlib
import io
import uuid
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from tests.test_models import EXPECTED_TABLES

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


def test_upgrade_head_creates_twelve_tables_and_seeds_local_user(tmp_path, monkeypatch):
    db_path = tmp_path / "migration.sqlite"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", f"sqlite:///{db_path}")

    command.upgrade(_alembic_config(), "head")

    engine = create_engine(f"sqlite:///{db_path}")
    try:
        assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT id, display_name FROM users")
            ).fetchall()
        assert len(rows) == 1
        assert rows[0][1] == "Local User"
        assert uuid.UUID(str(rows[0][0])) == uuid.UUID("00000000-0000-0000-0000-000000000001")
    finally:
        engine.dispose()


def test_downgrade_base_drops_all_tables(tmp_path, monkeypatch):
    db_path = tmp_path / "downgrade.sqlite"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", f"sqlite:///{db_path}")

    config = _alembic_config()
    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = create_engine(f"sqlite:///{db_path}")
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        engine.dispose()


def test_offline_sql_uses_postgres_types(monkeypatch):
    monkeypatch.setenv(
        "ALEMBIC_DATABASE_URL",
        "postgresql+psycopg://medknowledge:secret@localhost:5432/medknowledge",
    )
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        command.upgrade(_alembic_config(), "head", sql=True)
    sql = buffer.getvalue()

    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table}" in sql
    assert "JSONB" in sql
    assert "TEXT[]" in sql
    assert "CREATE INDEX ix_documents_user_id_created_at" in sql
    assert "INSERT INTO users" in sql


def test_rag_migration_adds_and_removes_provider_and_citation_columns(tmp_path, monkeypatch):
    db_path = tmp_path / "rag_columns.sqlite"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", f"sqlite:///{db_path}")
    config = _alembic_config()
    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        provider_columns = {col["name"] for col in inspector.get_columns("provider_configs")}
        citation_columns = {col["name"] for col in inspector.get_columns("message_citations")}
        assert "is_default_embedding" in provider_columns
        assert "position" in citation_columns
    finally:
        engine.dispose()

    # Downgrading one revision removes the added columns but keeps the 12 tables.
    command.downgrade(config, "0001_initial_schema")
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        provider_columns = {col["name"] for col in inspector.get_columns("provider_configs")}
        citation_columns = {col["name"] for col in inspector.get_columns("message_citations")}
        assert "is_default_embedding" not in provider_columns
        assert "position" not in citation_columns
        assert set(inspector.get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
    finally:
        engine.dispose()


def test_structure_correction_migration_adds_and_removes_corrected_smiles(tmp_path, monkeypatch):
    db_path = tmp_path / "structure_corrections.sqlite"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", f"sqlite:///{db_path}")
    config = _alembic_config()
    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        columns = {col["name"] for col in inspector.get_columns("chemical_structures")}
        assert "corrected_smiles" in columns
        assert set(inspector.get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
    finally:
        engine.dispose()

    command.downgrade(config, "0002_rag_provider_fields")
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        columns = {col["name"] for col in inspector.get_columns("chemical_structures")}
        assert "corrected_smiles" not in columns
        assert "is_default_embedding" in {
            col["name"] for col in inspector.get_columns("provider_configs")
        }
        assert set(inspector.get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
    finally:
        engine.dispose()
