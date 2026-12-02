"""Encryption of camera credentials at rest (Milestone 12).

Fernet (AES-128-CBC + HMAC-SHA256) with a key derived from `SECRET_KEY`. When no key is configured a random one is created once and kept in
`data/.secret_key` (mode 0600), so a development install works without set-up while the key still never lives in the database it protects.
Stored values carry the prefix `enc:v1:`; a value without it is legacy plaintext (written before Milestone 12) and is read as is, then
encrypted by `encrypt_legacy_credentials` at start-up.

Losing or changing the key makes stored credentials unreadable (they decrypt to None and the camera cannot authenticate until the
credentials are entered again); there is no key-rotation tool in this prototype.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import String
from sqlalchemy.types import TypeDecorator

from app.core.config import get_settings

logger = logging.getLogger("app.crypto")
PREFIX = "enc:v1:"
_lock = threading.Lock()
_cache: dict[str, Fernet] = {}


def key_file() -> Path:
    return get_settings().resolve_path("data") / ".secret_key"


def _secret_material() -> str:
    configured = get_settings().secret_key
    if configured:
        return configured
    path = key_file()
    with _lock:
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        path.parent.mkdir(parents=True, exist_ok=True)
        material = secrets.token_urlsafe(48)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(material)
        logger.warning("No SECRET_KEY configured: generated a key file at %s", path)
        return material


def cipher() -> Fernet:
    material = _secret_material()
    f = _cache.get(material)
    if f is None:
        key = base64.urlsafe_b64encode(hashlib.sha256(b"bordervision-credentials:" + material.encode()).digest())
        f = _cache[material] = Fernet(key)
        if len(_cache) > 4:                      # tests switch keys; never grow without bound
            _cache.pop(next(iter(_cache)))
    return f


def encrypt(value: str | None) -> str | None:
    if value is None or value.startswith(PREFIX):
        return value
    return PREFIX + cipher().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(value: str | None) -> str | None:
    if value is None or not value.startswith(PREFIX):
        return value                              # legacy plaintext
    try:
        return cipher().decrypt(value[len(PREFIX):].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        logger.error("A stored credential could not be decrypted (SECRET_KEY changed or lost); it must be entered again")
        return None


class EncryptedString(TypeDecorator):
    """A string column stored encrypted; the Python attribute is always plaintext."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt(value)

    def process_result_value(self, value, dialect):
        return decrypt(value)


def encrypt_legacy_credentials(bind) -> int:
    """Encrypt credentials stored as plaintext by Milestone 10. Idempotent; returns the number of rows changed."""
    from sqlalchemy import text
    changed = 0
    with bind.begin() as conn:
        rows = conn.execute(text(
            "SELECT id, auth_user, auth_password FROM cameras "
            "WHERE (auth_user IS NOT NULL AND auth_user NOT LIKE 'enc:v1:%') OR (auth_password IS NOT NULL AND auth_password NOT LIKE 'enc:v1:%')")).all()
        for cid, user, pw in rows:
            conn.execute(text("UPDATE cameras SET auth_user=:u, auth_password=:p WHERE id=:i"),
                         {"u": encrypt(user), "p": encrypt(pw), "i": cid})
            changed += 1
    return changed
