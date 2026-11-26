"""Password hashing (Argon2id) and IP hashing helpers."""

import hashlib
import hmac
from functools import lru_cache

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

_password_hasher = PasswordHash((Argon2Hasher(),))


@lru_cache(maxsize=1)
def get_dummy_password_hash() -> str:
    """Return a cached Argon2id hash used to equalize login latency for unknown emails."""
    return _password_hasher.hash("ecolens-dummy-timing-equalization-password")


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    return _password_hasher.verify(plain_password, hashed_password)


def hash_ip(ip_address: str, salt: str) -> str:
    """Compute a keyed SHA-256 digest of a client IP address for audit logs."""
    return hmac.new(
        salt.encode("utf-8"),
        ip_address.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
