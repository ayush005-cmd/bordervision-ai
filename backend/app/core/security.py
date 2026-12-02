"""Password hashing, session tokens and password policy (Milestone 12). Standard library only (hashlib.scrypt, secrets, hmac)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

_N, _R, _P = 2 ** 14, 8, 1                 # scrypt cost: ~16 MB and a few tens of ms per hash
_MAXMEM = 64 * 1024 * 1024
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
_COMMON = {"password", "password1", "password123", "passw0rd", "qwerty123", "1234567890", "123456789012", "letmein123", "welcome123",
           "admin12345", "administrator", "iloveyou123", "changeme123", "bordervision", "bordervision1", "bordervision123"}


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str, *, n: int = _N, r: int = _R, p: int = _P) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=32)
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time comparison; False for anything that is not a well-formed hash."""
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                maxmem=_MAXMEM, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


_dummy: str | None = None


def dummy_verify(password: str) -> None:
    """Spend the same time as a real check when the account does not exist, so response time does not reveal which usernames exist."""
    global _dummy
    if _dummy is None:
        _dummy = hash_password("not-a-real-password")
    verify_password(password, _dummy)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_password() -> str:
    """A random temporary password for admin-created accounts: 16 characters, shown once."""
    alphabet = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(16))


def password_problem(password: str, username: str = "", min_length: int = 10) -> str | None:
    """A human-readable reason the password is unacceptable, or None."""
    if len(password) < min_length:
        return f"Password must be at least {min_length} characters."
    if len(password) > 128:
        return "Password must be at most 128 characters."
    if password.lower() in _COMMON:
        return "That password is too common."
    if username and len(username) >= 3 and username.lower() in password.lower():
        return "Password must not contain the username."
    if len(set(password)) < 5:
        return "Password is too repetitive."
    if password.strip() != password:
        return "Password must not start or end with a space."
    return None
