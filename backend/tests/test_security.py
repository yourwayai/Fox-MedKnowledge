from cryptography.fernet import Fernet

from app.core.security import decrypt_secret, encrypt_secret, redact_sensitive_text


def test_redact_sensitive_text():
    raw = "Authorization: Bearer abc.def.ghi and key sk-1234567890abcdef"
    redacted = redact_sensitive_text(raw)
    assert "abc.def.ghi" not in redacted
    assert "sk-1234567890abcdef" not in redacted
    assert "[REDACTED]" in redacted


def test_encrypt_decrypt_round_trip():
    key = Fernet.generate_key().decode("utf-8")
    secret = "sk-example-secret-value"
    ciphertext = encrypt_secret(secret, key)
    assert ciphertext != secret.encode("utf-8")
    assert decrypt_secret(ciphertext, key) == secret
