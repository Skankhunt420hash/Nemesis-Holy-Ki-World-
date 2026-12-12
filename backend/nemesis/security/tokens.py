"""Opaque bearer tokens. The database stores only HMAC-SHA256(secret, token)."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from nemesis.core.config import get_settings


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    key = get_settings().secret_key.get_secret_value().encode()
    return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()
