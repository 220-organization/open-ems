"""Encrypt / decrypt short secrets stored in Postgres (Fernet).

Key resolution:
  1. OPEN_EMS_SECRET_KEY when set (url-safe base64 Fernet key, or any string → hashed).
  2. Otherwise HMAC-SHA256 of OPEN_EMS_ADMIN_TOKEN (no new production secret required).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app import settings


def _fernet_key_from_material(material: bytes) -> bytes:
    digest = hashlib.sha256(material).digest()
    return base64.urlsafe_b64encode(digest)


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    explicit = (settings.OPEN_EMS_SECRET_KEY or "").strip()
    if explicit:
        # Accept a ready Fernet key, or derive from arbitrary secret material.
        try:
            return Fernet(explicit.encode("utf-8") if isinstance(explicit, str) else explicit)
        except (ValueError, TypeError):
            return Fernet(_fernet_key_from_material(explicit.encode("utf-8")))
    token = (settings.OPEN_EMS_ADMIN_TOKEN or "").encode("utf-8")
    derived = hmac.new(b"open-ems-secret-box-v1", token, hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt_secret(plain: str) -> str:
    text = str(plain or "")
    if not text:
        raise ValueError("empty secret")
    return _fernet().encrypt(text.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    raw = str(token or "").strip()
    if not raw:
        raise ValueError("empty ciphertext")
    try:
        return _fernet().decrypt(raw.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("invalid ciphertext") from exc


def clear_secret_box_cache() -> None:
    """Drop cached Fernet (tests that change OPEN_EMS_*)."""
    _fernet.cache_clear()
