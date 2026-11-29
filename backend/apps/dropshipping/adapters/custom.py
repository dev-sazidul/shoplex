"""Custom Supplier API adapter.

Lets the Owner connect any supplier that exposes (or can expose) a REST API following the documented SHOPLEX supplier
contract. Endpoint paths are configured per supplier in ``extra_settings``; only configured paths become capabilities.

Contract (all JSON, authenticated with the configured header):
  GET  {products_path}?q=&page=&page_size=&category=  -> {"results":[{id,title,sku,price,currency,image,images,category,stock}], "total"}
  GET  {product_path with {id}}                         -> {id,title,description,images,price,currency,category,
                                                            variants:[{id,sku,name,options,price,stock}]}
  GET  {inventory_path}?ids=a,b                         -> {"inventory":{"<variant_id>": <int|null>}}
  POST {orders_path}  {reference, shipping{...}, items[{variant_id, quantity}]} -> {"id", "status"}
  GET  {order_path with {id}}                           -> {"status", "tracking":[{carrier, tracking_number}], "product_cost", "shipping_cost"}
  GET  {tracking_path with {tracking}}                  -> {"status", "delivered", "carrier", "events":[{time, description, location}]}
  POST {cancel_path with {id}}                          -> {"cancelled": true}
  GET  {ping_path}                                      -> 2xx
"""

from __future__ import annotations

import urllib.parse

from django.conf import settings

from apps.dropshipping.adapters.base import (
    Capability,
    CredentialField,
    RateLimitedError,
    SupplierAdapter,
    SupplierAPIError,
    SupplierAuthenticationError,
    IntegrationNotActivated,
    to_decimal,
    to_int_or_none,
)
from apps.dropshipping.adapters.http import call_with_backoff, throttle

PATH_CAPABILITIES = {
    "products_path": (Capability.CATALOG, Capability.IMAGES, Capability.PRICING),
    "product_path": (Capability.PRODUCT_DETAILS, Capability.VARIANTS),
    "inventory_path": (Capability.INVENTORY,),
    "orders_path": (Capability.ORDER_CREATE,),
    "order_path": (Capability.ORDER_STATUS,),
    "tracking_path": (Capability.TRACKING,),
    "cancel_path": (Capability.CANCEL,),
}


def validate_base_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme != "https" and not (settings.DEBUG and parsed.hostname in {"localhost", "127.0.0.1"}):
        raise IntegrationNotActivated("Custom supplier API base URL must use HTTPS.")
    if not parsed.hostname:
        raise IntegrationNotActivated("Custom supplier API base URL is invalid.")
    return url.rstrip("/")


class CustomSupplierAdapter(SupplierAdapter):
    provider_key = "custom"
    display_name = "Custom Supplier API"
    docs_url = ""
    activation_state = "active"
    supported_capabilities = frozenset(c for caps in PATH_CAPABILITIES.values() for c in caps)
    documented_capabilities = tuple(sorted(supported_capabilities))
    credential_fields = (
        CredentialField("api_key", "API Key / Token"),
    )
    setup_steps = (
        "Obtain an official API key and endpoint documentation from the supplier.",
        "Set the HTTPS base URL, auth header and endpoint paths in the supplier's advanced settings (extra_settings).",
        "Only endpoints you configure are enabled as capabilities. Responses must follow the SHOPLEX supplier contract.",
        "Store the API key in the account credentials form, then click 'Test connection'.",
    )
    verification_notes = ("Capabilities are derived from configured endpoint paths; nothing is assumed.",)
    min_request_interval_seconds = 0.2

    def __init__(self, context, transport=None):
        super().__init__(context, transport)
        self.config = dict(self.context.settings.get("extra_settings") or {})
        self.supported_capabilities = frozenset(
            cap for key, caps in PATH_CAPABILITIES.items() if self.config.get(key) for cap in caps
        )

    def _url(self, key, **fmt):
        base = validate_base_url(self.config.get("base_url", ""))
        path = self.config.get(key) or ""
        for k, v in fmt.items():
            path = path.replace("{" + k + "}", urllib.parse.quote(str(v), safe=""))
        return f"{base}/{path.lstrip('/')}"

    def _call(self, method, key, *, params=None, json_body=None, **fmt):
        api_key = (self.context.credentials or {}).get("api_key", "")
        if not api_key:
            raise SupplierAuthenticationError("Custom supplier API key is not configured.")
        header = self.config.get("auth_header") or "Authorization"
        scheme = self.config.get("auth_scheme", "Bearer")
        headers = {header: f"{scheme} {api_key}".strip() if scheme else api_key}

        def go():
            throttle(self.context.account_key, self.min_request_interval_seconds)
            status, payload, resp_headers = self.transport.request(method, self._url(key, **fmt), headers=headers, params=params, json_body=json_body)
            if status == 429:
                ra = (resp_headers or {}).get("Retry-After")
                raise RateLimitedError(retry_after=float(ra) if ra else None)
            if status >= 500:
                raise SupplierAPIError(f"Supplier API server error ({status}).", retryable=True, status_code=status)
            if status in (401, 403):
                raise SupplierAuthenticationError("Supplier API rejected the credentials.")
            if status >= 400:
                raise SupplierAPIError(f"Supplier API error ({status}): {payload.get('detail') or payload.get('message') or ''}".strip(), status_code=status)
            return payload or {}

        return call_with_backoff(go)

    @staticmethod
    def _summary(row):
        images = row.get("images") or ([row["image"]] if row.get("image") else [])
        return {
            "external_product_id": str(row.get("id", "")),
            "title": row.get("title", ""),
            "sku": row.get("sku", ""),
            "image": images[0] if images else "",
            "images": images[:12],
            "supplier_price": str(to_decimal(row.get("price"))),
            "currency": row.get("currency", "USD"),
            "category": row.get("category", ""),
            "stock_quantity": to_int_or_none(row.get("stock")),
        }

    def test_connection(self):
        if self.config.get("ping_path"):
            self._call("GET", "ping_path")
        elif self.config.get("products_path"):
            self._call("GET", "products_path", params={"page": 1, "page_size": 1})
        else:
            raise IntegrationNotActivated("Configure at least 'ping_path' or 'products_path' for the custom supplier API.")
        return {"ok": True, "message": "Custom supplier API responded successfully."}

    def search_products(self, keyword="", page=1, page_size=20, category=""):
        self.require(Capability.CATALOG)
        data = self._call("GET", "products_path", params={"q": keyword, "page": page, "page_size": page_size, "category": category})
        rows = data.get("results") or []
        return {"page": page, "page_size": page_size, "total": data.get("total", len(rows)), "results": [self._summary(r) for r in rows]}

    def get_product(self, external_product_id):
        self.require(Capability.PRODUCT_DETAILS)
        row = self._call("GET", "product_path", id=external_product_id)
        summary = self._summary(row)
        summary["description"] = row.get("description", "")
        summary["variants"] = [
            {
                "external_variant_id": str(v.get("id", "")),
                "sku": v.get("sku", ""),
                "name": v.get("name") or v.get("sku") or "Default",
                "options": v.get("options") or {},
                "supplier_price": str(to_decimal(v.get("price"), to_decimal(row.get("price")))),
                "stock_quantity": to_int_or_none(v.get("stock")),
            }
            for v in row.get("variants") or []
            if v.get("id")
        ]
        return summary

    def get_inventory(self, external_variant_ids):
        self.require(Capability.INVENTORY)
        data = self._call("GET", "inventory_path", params={"ids": ",".join(external_variant_ids)})
        inv = data.get("inventory") or {}
        return {vid: to_int_or_none(inv.get(vid)) for vid in external_variant_ids}

    def create_order(self, payload):
        self.require(Capability.ORDER_CREATE)
        data = self._call(
            "POST",
            "orders_path",
            json_body={
                "reference": payload["idempotency_key"],
                "shipping": payload["shipping"],
                "items": [{"variant_id": i["external_variant_id"], "quantity": i["quantity"]} for i in payload["items"]],
            },
        )
        if not data.get("id"):
            raise SupplierAPIError("Supplier API did not return an order id.")
        return {"external_order_id": str(data["id"]), "external_status": data.get("status", "submitted"), "raw": data}

    def get_order_status(self, external_order_id):
        self.require(Capability.ORDER_STATUS)
        data = self._call("GET", "order_path", id=external_order_id)
        status = str(data.get("status") or "").lower()
        return {
            "external_status": status,
            "status": status if status in {"submitted", "processing", "shipped", "delivered", "cancelled", "refunded"} else "",
            "tracking": data.get("tracking") or [],
            "actual_supplier_cost": data.get("product_cost"),
            "actual_shipping_cost": data.get("shipping_cost"),
        }

    def get_tracking(self, tracking_number):
        self.require(Capability.TRACKING)
        data = self._call("GET", "tracking_path", tracking=tracking_number)
        return {
            "tracking_number": tracking_number,
            "carrier": data.get("carrier", ""),
            "status": data.get("status", ""),
            "delivered": bool(data.get("delivered")),
            "events": (data.get("events") or [])[:50],
        }

    def cancel_order(self, external_order_id):
        self.require(Capability.CANCEL)
        self._call("POST", "cancel_path", id=external_order_id)
        return {"cancelled": True}
