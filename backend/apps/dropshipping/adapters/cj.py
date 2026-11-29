"""CJdropshipping API 2.0 adapter.

Official documentation: https://developers.cjdropshipping.com/  (API 2.0, base https://developers.cjdropshipping.com/api2.0/v1)
Endpoints used (all documented in the CJ developer portal):
  POST authentication/getAccessToken        {apiKey}                      -> accessToken (≈180 days), refreshToken
  POST authentication/refreshAccessToken    {refreshToken}
  GET  product/list                         productNameEn, pageNum, pageSize, categoryId
  GET  product/query                        pid                           -> product + variants
  GET  product/stock/queryByVid             vid                           -> warehouse inventory
  POST logistic/freightCalculate            startCountryCode, endCountryCode, products[{vid, quantity}]
  POST shopping/order/createOrderV2         orderNumber (our idempotency key), shipping fields, products[{vid, quantity}]
  GET  shopping/order/getOrderDetail        orderId
  GET  logistic/trackInfo                   trackNumber
  DELETE shopping/order/deleteOrder         orderId (unpaid orders only)
QPS: account-level (1 req/s on base accounts). HTTP 429 / code 1600200 = rate limited.
"""

from __future__ import annotations

import html
import json
import re
from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.dropshipping.adapters.base import (
    Capability,
    CredentialField,
    RateLimitedError,
    SupplierAdapter,
    SupplierAPIError,
    SupplierAuthenticationError,
    to_decimal,
    to_int_or_none,
)
from apps.dropshipping.adapters.http import call_with_backoff, throttle

CJ_BASE_URL = "https://developers.cjdropshipping.com/api2.0/v1"
CJ_AUTH_ERROR_CODES = {1600001, 1600002, 1600003}
CJ_RATE_LIMIT_CODE = 1600200

CJ_STATUS_MAP = {
    "CREATED": "submitted",
    "IN_CART": "submitted",
    "UNPAID": "submitted",
    "UNSHIPPED": "processing",
    "SHIPPED": "shipped",
    "DELIVERED": "delivered",
    "CANCELLED": "cancelled",
}


class CJDropshippingAdapter(SupplierAdapter):
    provider_key = "cjdropshipping"
    display_name = "CJdropshipping"
    docs_url = "https://developers.cjdropshipping.com/"
    activation_state = "active"
    supported_capabilities = frozenset(
        {
            Capability.CATALOG,
            Capability.PRODUCT_DETAILS,
            Capability.VARIANTS,
            Capability.IMAGES,
            Capability.INVENTORY,
            Capability.PRICING,
            Capability.SHIPPING_ESTIMATE,
            Capability.ORDER_CREATE,
            Capability.ORDER_STATUS,
            Capability.TRACKING,
            Capability.CANCEL,
        }
    )
    documented_capabilities = tuple(sorted(supported_capabilities))
    credential_fields = (
        CredentialField(
            "api_key",
            "CJ API Key",
            help_text="CJ dashboard → My CJ → Authorization → API → API Key (format CJUserNum@api@…).",
        ),
    )
    setup_steps = (
        "Create or sign in to a CJdropshipping account at https://cjdropshipping.com.",
        "Open My CJ → Authorization → API and generate an API Key.",
        "In SHOPLEX Dropshipping → Suppliers, add a CJdropshipping supplier and paste the API Key into the account credentials form (stored encrypted).",
        "Click 'Test connection'. SHOPLEX requests an access token from CJ; status becomes Connected on success.",
        "Confirm in the CJ dashboard that your account can ship to Bangladesh (BD) and choose a default logistics method (e.g. 'CJPacket').",
        "Supplier orders are only submitted after Owner review, or automatically when the Owner enables auto-fulfillment for this supplier. Fund/payment settings must be confirmed in the CJ dashboard.",
    )
    verification_notes = (
        "Official public REST API 2.0 with API-key → access-token authentication.",
        "Rate limit is account-level (≈1 request/second on base accounts); SHOPLEX throttles and retries with exponential backoff.",
        "Bangladesh delivery availability and freight are product/warehouse specific and are verified per product via freightCalculate (endCountryCode=BD) — never assumed.",
        "Cancellation via deleteOrder applies to unpaid CJ orders only; refunds/disputes are handled in the CJ dashboard (no refund API used).",
    )
    min_request_interval_seconds = 1.05

    # ----- low level ----------------------------------------------------------------------------------------------
    def _raw(self, method, path, *, params=None, json_body=None, token=None):
        throttle(self.context.account_key, self.min_request_interval_seconds)
        headers = {"CJ-Access-Token": token} if token else {}
        status, payload, resp_headers = self.transport.request(
            method, f"{CJ_BASE_URL}/{path}", headers=headers, params=params, json_body=json_body
        )
        code = payload.get("code") if isinstance(payload, dict) else None
        if status == 429 or code == CJ_RATE_LIMIT_CODE:
            retry_after = resp_headers.get("Retry-After") if resp_headers else None
            raise RateLimitedError(retry_after=float(retry_after) if retry_after else None)
        if status >= 500:
            raise SupplierAPIError(f"CJ API server error ({status}).", retryable=True, status_code=status)
        if status in (401, 403) or code in CJ_AUTH_ERROR_CODES:
            raise SupplierAuthenticationError(str(payload.get("message") or "CJ rejected the credentials or access token."))
        if not isinstance(payload, dict) or (payload.get("result") is False) or (code not in (None, 200)):
            message = payload.get("message") if isinstance(payload, dict) else None
            raise SupplierAPIError(f"CJ API error: {message or 'unexpected response'}", status_code=status)
        return payload.get("data")

    def _access_token(self, force_refresh=False):
        cache = self.context.token_cache or {}
        expires_at = parse_datetime(cache.get("access_expires_at", "")) if cache.get("access_expires_at") else None
        if not force_refresh and cache.get("access_token") and expires_at and expires_at > timezone.now() + timedelta(hours=1):
            return cache["access_token"]
        data = None
        if cache.get("refresh_token") and not force_refresh:
            try:
                data = call_with_backoff(
                    lambda: self._raw("POST", "authentication/refreshAccessToken", json_body={"refreshToken": cache["refresh_token"]})
                )
            except (SupplierAPIError, SupplierAuthenticationError):
                data = None
        if not data:
            api_key = (self.context.credentials or {}).get("api_key", "").strip()
            if not api_key:
                raise SupplierAuthenticationError("CJ API Key is not configured.")
            data = call_with_backoff(lambda: self._raw("POST", "authentication/getAccessToken", json_body={"apiKey": api_key}))
        if not data or not data.get("accessToken"):
            raise SupplierAuthenticationError("CJ did not return an access token.")
        expiry = parse_datetime(str(data.get("accessTokenExpiryDate") or "").replace(" ", "T")) if data.get("accessTokenExpiryDate") else None
        if expiry is None or timezone.is_naive(expiry):
            expiry = timezone.now() + timedelta(days=14)
        new_cache = {
            "access_token": data["accessToken"],
            "refresh_token": data.get("refreshToken", cache.get("refresh_token", "")),
            "access_expires_at": expiry.isoformat(),
        }
        self.context.token_cache = new_cache
        if self.context.save_token_cache:
            self.context.save_token_cache(new_cache, expiry)
        return new_cache["access_token"]

    def _call(self, method, path, *, params=None, json_body=None):
        token = self._access_token()
        try:
            return call_with_backoff(lambda: self._raw(method, path, params=params, json_body=json_body, token=token))
        except SupplierAuthenticationError:
            token = self._access_token(force_refresh=True)
            return call_with_backoff(lambda: self._raw(method, path, params=params, json_body=json_body, token=token))

    # ----- normalizers --------------------------------------------------------------------------------------------
    @staticmethod
    def _images(raw):
        collected: list[str] = []

        def _add(val):
            if not val:
                return
            if isinstance(val, list):
                for item in val:
                    _add(item)
                return
            if isinstance(val, str):
                s = val.strip()
                if s.startswith("["):
                    try:
                        parsed = json.loads(s)
                        if isinstance(parsed, list):
                            for item in parsed:
                                _add(item)
                            return
                    except ValueError:
                        pass
                for part in re.split(r"[,;]\s*(?=https?://)", s):
                    part = part.strip().strip('"').strip("'")
                    if part.startswith("http") and part not in collected:
                        collected.append(part)

        _add(raw.get("productImageSet"))
        _add(raw.get("productImage"))
        for v in raw.get("variants") or []:
            if isinstance(v, dict):
                _add(v.get("variantImage"))
        desc_html = str(raw.get("description") or "")
        for match in re.findall(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', desc_html, flags=re.IGNORECASE):
            _add(match)
        return collected[:16]

    @staticmethod
    def _clean_description_and_specs(raw) -> tuple[str, dict]:
        def _fmt_meta(val) -> str:
            if not val:
                return ""
            if isinstance(val, list):
                return ", ".join(str(x) for x in val if x)
            s = str(val).strip()
            if s.startswith("["):
                try:
                    parsed = json.loads(s)
                    if isinstance(parsed, list):
                        return ", ".join(str(x) for x in parsed if x)
                except ValueError:
                    pass
            return s

        specs = {
            "category": _fmt_meta(raw.get("categoryName")),
            "material": _fmt_meta(raw.get("materialNameEn")),
            "weight_grams": _fmt_meta(raw.get("productWeight")),
            "packing": _fmt_meta(raw.get("packingNameEn")),
            "product_unit": _fmt_meta(raw.get("productUnit")),
            "product_type": _fmt_meta(raw.get("productType")),
        }
        specs = {k: v for k, v in specs.items() if v}

        raw_desc = str(raw.get("description") or "")
        cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", raw_desc, flags=re.DOTALL | re.IGNORECASE)
        cleaned = re.sub(r"<(br|hr)\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"</(p|div|li|tr|h[1-6])>", "\n", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = html.unescape(cleaned)
        lines = [re.sub(r"\s+", " ", line).strip() for line in cleaned.splitlines()]
        lines = [line for line in lines if line]

        spec_lines = []
        if specs.get("category"):
            spec_lines.append(f"• Category: {specs['category']}")
        if specs.get("material"):
            spec_lines.append(f"• Material: {specs['material']}")
        if specs.get("weight_grams"):
            spec_lines.append(f"• Weight: {specs['weight_grams']} g")
        if specs.get("packing"):
            spec_lines.append(f"• Packaging: {specs['packing']}")

        body_text = "\n".join(lines)
        if spec_lines and body_text:
            final_desc = f"{body_text}\n\nSpecifications:\n" + "\n".join(spec_lines)
        elif spec_lines:
            final_desc = "Specifications:\n" + "\n".join(spec_lines)
        else:
            final_desc = body_text or str(raw.get("productNameEn") or raw.get("productName") or "")
        return final_desc.strip(), specs

    def _summary(self, raw):
        images = self._images(raw)
        return {
            "external_product_id": str(raw.get("pid") or ""),
            "title": raw.get("productNameEn") or raw.get("productName") or "",
            "sku": raw.get("productSku") or "",
            "image": images[0] if images else "",
            "images": images,
            "supplier_price": str(to_decimal(raw.get("sellPrice"))),
            "supplier_price_raw": str(raw.get("sellPrice") or ""),
            "currency": "USD",
            "category": raw.get("categoryName") or "",
            "stock_quantity": to_int_or_none(raw.get("warehouseInventoryNum") or raw.get("totalInventory")),
        }

    # ----- capabilities -------------------------------------------------------------------------------------------
    def test_connection(self):
        self._access_token(force_refresh=not self.context.token_cache)
        return {"ok": True, "message": "CJdropshipping access token issued successfully."}

    def search_products(self, keyword="", page=1, page_size=20, category=""):
        self.require(Capability.CATALOG)
        params = {"pageNum": max(1, int(page)), "pageSize": max(1, min(int(page_size), 50))}
        if keyword:
            params["productNameEn"] = keyword
        if category:
            params["categoryId"] = category
        data = self._call("GET", "product/list", params=params) or {}
        rows = data.get("list") or []
        return {
            "page": data.get("pageNum", params["pageNum"]),
            "page_size": data.get("pageSize", params["pageSize"]),
            "total": data.get("total", len(rows)),
            "results": [self._summary(r) for r in rows],
        }

    def get_product(self, external_product_id):
        self.require(Capability.PRODUCT_DETAILS)
        raw = self._call("GET", "product/query", params={"pid": external_product_id}) or {}
        summary = self._summary(raw)
        cleaned_description, specs = self._clean_description_and_specs(raw)
        variants = []
        for v in raw.get("variants") or []:
            variants.append(
                {
                    "external_variant_id": str(v.get("vid") or ""),
                    "sku": v.get("variantSku") or "",
                    "name": v.get("variantNameEn") or v.get("variantKey") or v.get("variantSku") or "Default",
                    "options": {"variant": v.get("variantKey")} if v.get("variantKey") else {},
                    "supplier_price": str(to_decimal(v.get("variantSellPrice"), to_decimal(raw.get("sellPrice")))),
                    "stock_quantity": to_int_or_none(v.get("inventoryNum")),
                    "image": v.get("variantImage") or (summary["images"][0] if summary["images"] else ""),
                }
            )
        summary.update(
            {
                "description": cleaned_description,
                "specifications": specs,
                "variants": [v for v in variants if v["external_variant_id"]],
            }
        )
        return summary

    def get_inventory(self, external_variant_ids):
        self.require(Capability.INVENTORY)
        result = {}
        for vid in external_variant_ids:
            rows = self._call("GET", "product/stock/queryByVid", params={"vid": vid}) or []
            if isinstance(rows, dict):
                rows = [rows]
            total, seen = 0, False
            for row in rows:
                qty = to_int_or_none(row.get("totalInventoryNum", row.get("storageNum")))
                if qty is not None:
                    total += qty
                    seen = True
            result[vid] = total if seen else None
        return result

    def get_shipping_estimates(self, destination_country, items):
        self.require(Capability.SHIPPING_ESTIMATE)
        body = {
            "startCountryCode": (self.context.settings.get("ship_from_country") or "CN").upper(),
            "endCountryCode": destination_country.upper(),
            "products": [{"vid": i["external_variant_id"], "quantity": int(i.get("quantity", 1))} for i in items],
        }
        rows = self._call("POST", "logistic/freightCalculate", json_body=body) or []
        return [
            {
                "method": r.get("logisticName", ""),
                "cost": str(to_decimal(r.get("logisticPrice"))),
                "currency": "USD",
                "estimate": f"{r.get('logisticAging')} days" if r.get("logisticAging") else "",
            }
            for r in rows
        ]

    def create_order(self, payload):
        self.require(Capability.ORDER_CREATE)
        ship = payload["shipping"]
        body = {
            "orderNumber": payload["idempotency_key"],
            "shippingCountryCode": ship.get("country_code", ""),
            "shippingCountry": ship.get("country_name") or ship.get("country_code", ""),
            "shippingProvince": ship.get("region", ""),
            "shippingCity": ship.get("city", ""),
            "shippingAddress": ship.get("address_line1", ""),
            "shippingAddress2": ship.get("address_line2", ""),
            "shippingCustomerName": ship.get("recipient_name", ""),
            "shippingPhone": ship.get("phone_number", ""),
            "shippingZip": ship.get("postal_code", ""),
            "fromCountryCode": (self.context.settings.get("ship_from_country") or "CN").upper(),
            "logisticName": payload.get("logistic_name") or self.context.settings.get("default_logistic_name") or "",
            "products": [{"vid": i["external_variant_id"], "quantity": int(i["quantity"])} for i in payload["items"]],
        }
        data = self._call("POST", "shopping/order/createOrderV2", json_body=body) or {}
        order_id = data.get("orderId") or data.get("orderNum") or ""
        if not order_id:
            raise SupplierAPIError("CJ did not return an order ID.")
        return {"external_order_id": str(order_id), "external_status": data.get("orderStatus", "CREATED"), "raw": data}

    def get_order_status(self, external_order_id):
        self.require(Capability.ORDER_STATUS)
        data = self._call("GET", "shopping/order/getOrderDetail", params={"orderId": external_order_id}) or {}
        ext_status = str(data.get("orderStatus") or "").upper()
        tracking = []
        if data.get("trackNumber"):
            tracking.append({"carrier": data.get("logisticName", ""), "tracking_number": str(data["trackNumber"])})
        return {
            "external_status": ext_status,
            "status": CJ_STATUS_MAP.get(ext_status, ""),
            "tracking": tracking,
            "actual_supplier_cost": str(to_decimal(data.get("productAmount"), None)) if data.get("productAmount") is not None else None,
            "actual_shipping_cost": str(to_decimal(data.get("postageAmount"), None)) if data.get("postageAmount") is not None else None,
        }

    def get_tracking(self, tracking_number):
        self.require(Capability.TRACKING)
        rows = self._call("GET", "logistic/trackInfo", params={"trackNumber": tracking_number}) or []
        row = rows[0] if isinstance(rows, list) and rows else (rows if isinstance(rows, dict) else {})
        status = str(row.get("trackingStatus") or row.get("status") or "")
        events = [
            {"time": e.get("date") or e.get("time"), "description": e.get("message") or e.get("description"), "location": e.get("location", "")}
            for e in (row.get("trackingDetails") or row.get("details") or [])
            if isinstance(e, dict)
        ]
        return {
            "tracking_number": tracking_number,
            "carrier": row.get("logisticName", ""),
            "status": status,
            "delivered": bool(row.get("deliveryTime")) or status.lower() in {"delivered", "signed"},
            "events": events[:50],
        }

    def cancel_order(self, external_order_id):
        self.require(Capability.CANCEL)
        self._call("DELETE", "shopping/order/deleteOrder", params={"orderId": external_order_id})
        return {"cancelled": True}
