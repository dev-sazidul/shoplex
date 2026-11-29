"""Encryption at rest for supplier API credentials.

Keys come from ``SUPPLIER_CREDENTIALS_ENCRYPTION_KEYS`` (comma-separated Fernet keys; the first key encrypts,
all keys decrypt, enabling rotation). In DEBUG only, a key is derived from DJANGO_SECRET_KEY so local development
works; production refuses to encrypt/decrypt without an explicit key.
"""

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _fernet() -> MultiFernet:
    raw_keys = [k.strip() for k in getattr(settings, "SUPPLIER_CREDENTIALS_ENCRYPTION_KEYS", []) if k.strip()]
    if not raw_keys:
        if not settings.DEBUG:
            raise ImproperlyConfigured(
                "SUPPLIER_CREDENTIALS_ENCRYPTION_KEYS must be configured to store supplier API credentials."
            )
        derived = base64.urlsafe_b64encode(hashlib.sha256(f"shoplex-supplier-dev:{settings.SECRET_KEY}".encode()).digest())
        raw_keys = [derived.decode()]
    return MultiFernet([Fernet(k.encode() if isinstance(k, str) else k) for k in raw_keys])


def encrypt_secret_dict(data: dict) -> str:
    if not data:
        return ""
    return _fernet().encrypt(json.dumps(data, separators=(",", ":")).encode()).decode()


def decrypt_secret_dict(token: str) -> dict:
    if not token:
        return {}
    try:
        return json.loads(_fernet().decrypt(token.encode()).decode())
    except (InvalidToken, ValueError):
        return {}


def mask_value(value: str) -> str:
    value = str(value or "")
    if not value:
        return ""
    if len(value) <= 6:
        return "•" * len(value)
    return f"{'•' * 8}{value[-4:]}"
