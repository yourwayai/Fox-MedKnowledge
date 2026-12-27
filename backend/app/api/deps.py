"""Shared FastAPI dependencies."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.services.users import LOCAL_USER_ID, ensure_local_user


def get_current_user_id(db: Annotated[Session, Depends(get_db)]) -> uuid.UUID:
    """Resolve the acting user for the configured auth mode.

    Only `local_single_user` is supported in v0.1.0; `accounts` is reserved and
    explicitly rejected until implemented.
    """
    settings = get_settings()
    if settings.auth_mode == "local_single_user":
        ensure_local_user(db)
        return LOCAL_USER_ID
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="AUTH_MODE=accounts is not implemented yet.",
    )
