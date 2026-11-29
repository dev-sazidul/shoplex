"""Supplier adapter contract shared by every provider integration."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable


class Capability:
    CATALOG = "catalog"
    PRODUCT_DETAILS = "product_details"
    VARIANTS = "variants"
    IMAGES = "images"
    INVENTORY = "inventory"
    PRICING = "pricing"
    SHIPPING_ESTIMATE = "shipping_estimate"
    ORDER_CREATE = "order_create"
    ORDER_STATUS = "order_status"
    TRACKING = "tracking"
    CANCEL = "cancel"
    REFUND = "refund"

    ALL = (
        CATALOG,
        PRODUCT_DETAILS,
        VARIANTS,
        IMAGES,
        INVENTORY,
        PRICING,
        SHIPPING_ESTIMATE,
        ORDER_CREATE,
        ORDER_STATUS,
        TRACKING,
        CANCEL,
        REFUND,
    )


class SupplierIntegrationError(Exception):
    retryable = False

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class SupplierAPIError(SupplierIntegrationError):
    def __init__(self, message: str, *, retryable: bool = False, status_code: int | None = None, details: dict | None = None):
        super().__init__(message, details=details)
        self.retryable = retryable
        self.status_code = status_code


class RateLimitedError(SupplierAPIError):
    def __init__(self, message: str = "Supplier API rate limit reached.", *, retry_after: float | None = None):
        super().__init__(message, retryable=True, status_code=429)
        self.retry_after = retry_after


class SupplierAuthenticationError(SupplierIntegrationError):
    pass


class CapabilityNotSupported(SupplierIntegrationError):
    pass


class IntegrationNotActivated(SupplierIntegrationError):
    pass


@dataclass
class CredentialField:
    key: str
    label: str
    secret: bool = True
    required: bool = True
    help_text: str = ""

    def as_dict(self):
        return {
            "key": self.key,
            "label": self.label,
            "secret": self.secret,
            "required": self.required,
            "help_text": self.help_text,
        }


@dataclass
class AdapterContext:
    """Everything an adapter needs at call time. Secrets live only in memory for the duration of the call."""

    credentials: dict
    settings: dict = field(default_factory=dict)
    token_cache: dict = field(default_factory=dict)
    save_token_cache: Callable[[dict, Any], None] | None = None
    account_key: str = ""


def to_decimal(value, default: Decimal | None = Decimal("0.00")) -> Decimal | None:
    """Parse supplier price strings, including ranges such as '3.10-4.25' (takes the lowest value)."""
    if value is None or value == "":
        return default
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value)).quantize(Decimal("0.01"))
        except InvalidOperation:
            return default
    match = re.search(r"\d+(?:\.\d+)?", str(value).replace(",", ""))
    if not match:
        return default
    return Decimal(match.group(0)).quantize(Decimal("0.01"))


def to_int_or_none(value):
    try:
        return max(0, int(value)) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


class SupplierAdapter:
    provider_key: str = ""
    display_name: str = ""
    docs_url: str = ""
    # "active" = officially documented & implemented; "pending_approval" = provider requires app approval / OAuth before
    # any call can be made; "awaiting_official_docs" = no verified public API documentation is available yet.
    activation_state: str = "active"
    supported_capabilities: frozenset[str] = frozenset()
    documented_capabilities: tuple[str, ...] = ()
    credential_fields: tuple[CredentialField, ...] = ()
    setup_steps: tuple[str, ...] = ()
    verification_notes: tuple[str, ...] = ()
    min_request_interval_seconds: float = 0.0

    def __init__(self, context: AdapterContext, transport=None):
        from apps.dropshipping.adapters.http import HttpTransport

        self.context = context
        self.transport = transport or HttpTransport()

    # ----- registry metadata -------------------------------------------------------------------------------------
    @classmethod
    def describe(cls) -> dict:
        return {
            "provider": cls.provider_key,
            "display_name": cls.display_name,
            "docs_url": cls.docs_url,
            "activation_state": cls.activation_state,
            "supported_capabilities": sorted(cls.supported_capabilities),
            "documented_capabilities": list(cls.documented_capabilities),
            "credential_fields": [f.as_dict() for f in cls.credential_fields],
            "setup_steps": list(cls.setup_steps),
            "verification_notes": list(cls.verification_notes),
        }

    def require(self, capability: str):
        if self.activation_state != "active":
            raise IntegrationNotActivated(
                f"{self.display_name} integration is not activated ({self.activation_state.replace('_', ' ')})."
            )
        if capability not in self.supported_capabilities:
            raise CapabilityNotSupported(f"{self.display_name} does not support '{capability}' through its official API.")

    # ----- capability methods (override only what the provider officially supports) --------------------------------
    def test_connection(self) -> dict:
        raise IntegrationNotActivated(f"{self.display_name} connection testing is not available.")

    def search_products(self, keyword: str = "", page: int = 1, page_size: int = 20, category: str = "") -> dict:
        self.require(Capability.CATALOG)
        raise NotImplementedError

    def get_product(self, external_product_id: str) -> dict:
        self.require(Capability.PRODUCT_DETAILS)
        raise NotImplementedError

    def get_inventory(self, external_variant_ids: list[str]) -> dict[str, int | None]:
        self.require(Capability.INVENTORY)
        raise NotImplementedError

    def get_shipping_estimates(self, destination_country: str, items: list[dict]) -> list[dict]:
        self.require(Capability.SHIPPING_ESTIMATE)
        raise NotImplementedError

    def create_order(self, payload: dict) -> dict:
        self.require(Capability.ORDER_CREATE)
        raise NotImplementedError

    def get_order_status(self, external_order_id: str) -> dict:
        self.require(Capability.ORDER_STATUS)
        raise NotImplementedError

    def get_tracking(self, tracking_number: str) -> dict:
        self.require(Capability.TRACKING)
        raise NotImplementedError

    def cancel_order(self, external_order_id: str) -> dict:
        self.require(Capability.CANCEL)
        raise NotImplementedError
