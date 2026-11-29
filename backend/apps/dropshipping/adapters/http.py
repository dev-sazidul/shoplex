"""Minimal JSON HTTP transport with throttling, rate-limit detection and exponential backoff (stdlib only)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

from apps.dropshipping.adapters.base import RateLimitedError, SupplierAPIError

SENSITIVE_KEYS = {
    "apikey",
    "api_key",
    "app_secret",
    "secret",
    "client_secret",
    "password",
    "token",
    "access_token",
    "accesstoken",
    "refresh_token",
    "refreshtoken",
    "authorization",
    "cj-access-token",
}


def sanitize(value):
    """Recursively redact secret-looking keys before anything is logged or stored."""
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if str(k).lower().replace(" ", "") in SENSITIVE_KEYS else sanitize(v)) for k, v in value.items()
        }
    if isinstance(value, list):
        return [sanitize(v) for v in value[:50]]
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000] + "…"
    return value


class HttpTransport:
    timeout_seconds = 25

    def request(self, method: str, url: str, *, headers=None, params=None, json_body=None):
        if params:
            query = urllib.parse.urlencode(params, doseq=True)
            url = f"{url}{'&' if '?' in url else '?'}{query}"
        data = json.dumps(json_body).encode() if json_body is not None else None
        req = urllib.request.Request(url, data=data, method=method.upper())
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:  # noqa: S310 - https enforced by adapters
                body = resp.read().decode() or "{}"
                return resp.status, json.loads(body), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode(errors="replace") if exc.fp else ""
            try:
                payload = json.loads(raw) if raw else {}
            except ValueError:
                payload = {"raw": raw[:500]}
            return exc.code, payload, dict(exc.headers or {})
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise SupplierAPIError(f"Supplier API is unreachable: {getattr(exc, 'reason', exc)}", retryable=True) from exc
        except ValueError as exc:
            raise SupplierAPIError("Supplier API returned a non-JSON response.", retryable=False) from exc


def throttle(account_key: str, min_interval: float):
    """Spaces requests per supplier account to respect provider QPS limits."""
    if not account_key or min_interval <= 0 or getattr(settings, "DROPSHIPPING_DISABLE_THROTTLE", False):
        return
    cache_key = f"dropship:throttle:{account_key}"
    last = cache.get(cache_key)
    now = time.monotonic()
    if last is not None and now - last < min_interval:
        time.sleep(min_interval - (now - last))
    cache.set(cache_key, time.monotonic(), timeout=60)


def call_with_backoff(fn, *, max_attempts: int | None = None, sleep=time.sleep):
    """Retries retryable supplier errors (429/5xx/network) with exponential backoff: base, 2x, 4x …"""
    attempts = max_attempts or getattr(settings, "DROPSHIPPING_HTTP_MAX_ATTEMPTS", 3)
    base = float(getattr(settings, "DROPSHIPPING_HTTP_BACKOFF_BASE_SECONDS", 1.0))
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except SupplierAPIError as exc:
            last_exc = exc
            if not exc.retryable or attempt == attempts:
                raise
            delay = base * (2 ** (attempt - 1))
            if isinstance(exc, RateLimitedError) and exc.retry_after:
                delay = max(delay, float(exc.retry_after))
            sleep(min(delay, 60))
    raise last_exc  # pragma: no cover
