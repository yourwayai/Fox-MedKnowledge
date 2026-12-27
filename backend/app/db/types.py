"""Portable column types: native PostgreSQL types with JSON fallback for SQLite tests."""

from sqlalchemy import JSON, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.types import TypeEngine


def json_type() -> TypeEngine:
    """JSONB on PostgreSQL (with JSONB path operators), JSON on SQLite."""
    return JSONB().with_variant(JSON(), "sqlite")


def text_array_type() -> TypeEngine:
    """TEXT[] on PostgreSQL, JSON array on SQLite."""
    return ARRAY(Text()).with_variant(JSON(), "sqlite")
