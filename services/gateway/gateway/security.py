"""Passwords and login tokens (no third-party auth library: scrypt + HMAC, stdlib only)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time


def hash_password(pw: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def verify_password(pw: str, stored: str) -> bool:
    salt_b64, _ = stored.split("$")
    return hmac.compare_digest(hash_password(pw, base64.b64decode(salt_b64)), stored)


def make_token(secret: str, user_id: str, ttl: int = 3600 * 8) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"u": user_id, "exp": int(time.time()) + ttl}).encode()).decode()
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_token(secret: str, token: str) -> str | None:
    try:
        body, sig = token.split(".")
        good = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            return None
        data = json.loads(base64.urlsafe_b64decode(body))
        return data["u"] if data["exp"] > time.time() else None
    except Exception:
        return None
