"""Local single-user bootstrap and ownership helper.

`AUTH_MODE=local_single_user` (default) maps every request to a deterministic,
installation-level user row. The fixed UUID keeps future multi-user migration
straightforward: every user-owned table still carries `user_id`.
"""

from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import User

LOCAL_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
LOCAL_USER_DISPLAY_NAME = "Local User"
LOCAL_USER_LOCALE = "en"


def ensure_local_user(session: Session) -> User:
    """Return the local default user, creating it idempotently if missing."""
    user = session.get(User, LOCAL_USER_ID)
    if user is not None:
        return user

    user = User(
        id=LOCAL_USER_ID,
        email=None,
        password_hash=None,
        display_name=LOCAL_USER_DISPLAY_NAME,
        locale=LOCAL_USER_LOCALE,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        # Another process created the row concurrently; re-read it.
        session.rollback()
        user = session.get(User, LOCAL_USER_ID)
        if user is None:
            raise
    return user
