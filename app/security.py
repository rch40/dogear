"""Credential hashing.

KOReader never sends the real password: it sends md5(password) as the "key".
The official server stores that key as-is. Here it is stored salted and
stretched (PBKDF2-SHA256), so a leaked database does not hand out working keys.
A short in-memory cache keeps per-request auth cheap.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time

ITERATIONS = 120_000
_CACHE_TTL = 600  # seconds
_cache: dict[tuple[str, str], float] = {}
_lock = threading.Lock()


def md5_hex(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def hash_key(key: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", key.encode("utf-8"), salt, ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode(),
    )


def _fingerprint(stored: str, key: str) -> tuple[str, str]:
    return (stored, hashlib.sha256(key.encode("utf-8")).hexdigest())


def verify_key(key: str, stored: str) -> bool:
    fp = _fingerprint(stored, key)
    t = time.monotonic()
    with _lock:
        exp = _cache.get(fp)
        if exp and exp > t:
            return True
    try:
        algo, iters, salt_b64, dk_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", key.encode("utf-8"), base64.b64decode(salt_b64), int(iters)
        )
        ok = hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except (ValueError, TypeError):
        return False
    if ok:
        with _lock:
            if len(_cache) > 10_000:
                _cache.clear()
            _cache[fp] = t + _CACHE_TTL
    return ok


def forget(stored: str) -> None:
    """Drop cached verifications for a stored hash (after password change/delete)."""
    with _lock:
        for fp in [fp for fp in _cache if fp[0] == stored]:
            _cache.pop(fp, None)
