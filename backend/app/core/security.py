"""Secret encryption and redaction helpers."""

from __future__ import annotations

import re

from cryptography.fernet import Fernet, InvalidToken

_SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]+|api[_-]?key[\"']?\s*[:=]\s*[\"']?[^\s\"',}]+)",
    re.IGNORECASE,
)


def redact_sensitive_text(text: str) -> str:
    """Redact common API key and authorization header patterns from logs."""
    return _SECRET_PATTERN.sub("[REDACTED]", text)


def encrypt_secret(plaintext: str, fernet_key: str) -> bytes:
    """Encrypt an API key using a deployment-provided Fernet key."""
    if not fernet_key:
        raise ValueError("APP_ENCRYPTION_KEY is required to encrypt provider secrets.")
    cipher = Fernet(fernet_key.encode("utf-8"))
    return cipher.encrypt(plaintext.encode("utf-8"))


def decrypt_secret(ciphertext: bytes, fernet_key: str) -> str:
    """Decrypt a previously encrypted API key."""
    if not fernet_key:
        raise ValueError("APP_ENCRYPTION_KEY is required to decrypt provider secrets.")
    cipher = Fernet(fernet_key.encode("utf-8"))
    try:
        return cipher.decrypt(ciphertext).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt provider secret with configured key.") from exc
