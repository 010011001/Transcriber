"""Symmetric encryption for stored third-party credentials.

Used for user_connections.secret_ciphertext: webhook URLs and their signing
secrets today, API keys and OAuth refresh tokens next.

Fernet (AES-128-CBC + HMAC-SHA256, from `cryptography`, already present in the
tree via python-jose) — authenticated, so a tampered ciphertext fails loudly
rather than decrypting to garbage.

Fails CLOSED without a key. A missing CONNECTION_SECRET_KEY must never mean
"store it in plaintext instead"; that turns a config mistake into a credential
leak nobody notices.
"""
import json
import logging
from typing import Any, Dict, Optional

from app.config import settings

logger = logging.getLogger(__name__)

_fernet = None


class SecretBoxError(Exception):
    """Encryption is unavailable or the ciphertext is unusable."""


def _box():
    global _fernet
    if _fernet is not None:
        return _fernet

    key = (getattr(settings, "CONNECTION_SECRET_KEY", "") or "").strip()
    if not key:
        raise SecretBoxError(
            "CONNECTION_SECRET_KEY is not set — refusing to store integration "
            "credentials unencrypted."
        )
    try:
        from cryptography.fernet import Fernet
        _fernet = Fernet(key.encode() if isinstance(key, str) else key)
    except Exception as e:
        raise SecretBoxError(f"CONNECTION_SECRET_KEY is not a valid Fernet key: {e}")
    return _fernet


def encrypt_dict(payload: Dict[str, Any]) -> str:
    """Encrypt a JSON-serialisable mapping to a storable string."""
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return _box().encrypt(raw).decode()


def decrypt_dict(ciphertext: str) -> Optional[Dict[str, Any]]:
    """Decrypt back to a mapping. None if it cannot be read.

    Returns None rather than raising so a single corrupt or key-rotated row
    degrades that one connection instead of breaking every conversation.
    """
    if not ciphertext:
        return None
    try:
        return json.loads(_box().decrypt(ciphertext.encode()).decode())
    except Exception as e:
        logger.error(f"[SecretBox] could not decrypt a stored secret: {e}")
        return None


def is_configured() -> bool:
    """Whether encryption is usable — for health checks and setup screens."""
    try:
        _box()
        return True
    except SecretBoxError:
        return False


def generate_key() -> str:
    """A fresh Fernet key, for provisioning CONNECTION_SECRET_KEY."""
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()
