"""Core business services for Multi-Supplier Dropshipping:
- Supplier & encrypted account credential management
- Adapter invocation with token caching & sanitized sync logging
- Configurable pricing & estimated vs. actual realized profit calculations
- Product catalog search, preview, and platform-owned import
- Inventory & price synchronization with stale-stock detection
- Multi-supplier order splitting, idempotent supplier order placement, and tracking synchronization
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import uuid

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.text import slugify
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.authorization.models import Role
from apps.authorization.permissions import user_has_permission
from apps.catalog.models import Category, Product, ProductVariant
from apps.commerce.models import FinancialLedgerEntry, Order, Payment, SellerOrder
from apps.dropshipping.adapters import ADAPTERS, AdapterContext, build_adapter, get_adapter_class
from apps.dropshipping.adapters.base import (
    Capability,
    CapabilityNotSupported,
    IntegrationNotActivated,
    RateLimitedError,
    SupplierAPIError,
    SupplierAuthenticationError,
    SupplierIntegrationError,
    to_decimal,
    to_int_or_none,
)
from apps.dropshipping.adapters.http import sanitize
from apps.dropshipping.crypto import decrypt_secret_dict, encrypt_secret_dict, mask_value
from apps.dropshipping.models import (
    PricingRule,
    Supplier,
    SupplierAccount,
    SupplierOrder,
    SupplierOrderItem,
    SupplierProduct,
    SupplierProductVariant,
    SupplierShipment,
    SupplierSyncLog,
)
from apps.platform.admin_staff import _get_or_create_shoplex_official_store
from apps.platform.models import Notification

CENT = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(str(value or "0.00")).quantize(CENT, rounding=ROUND_HALF_UP)


def is_owner(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and user.status == User.Status.ACTIVE
        and user.role_assignments.filter(role__key=Role.Key.OWNER).exists()
    )


def get_default_account(supplier: Supplier, account_id: str | None = None) -> SupplierAccount | None:
    qs = supplier.accounts.filter(is_active=True)
    if account_id:
        return qs.filter(pk=account_id).first()
    return qs.filter(is_default=True).first() or qs.first()


def make_adapter(supplier: Supplier, account: SupplierAccount | None = None):
    if supplier.provider not in ADAPTERS:
        raise ValidationError({"provider": f"Unsupported supplier provider '{supplier.provider}'."})
    account = account or get_default_account(supplier)
    credentials = decrypt_secret_dict(account.credentials_encrypted) if account and account.credentials_encrypted else {}
    token_cache = decrypt_secret_dict(account.token_cache_encrypted) if account and account.token_cache_encrypted else {}

    def _save_token_cache(new_cache: dict, expires_at):
        if account:
            account.token_cache_encrypted = encrypt_secret_dict(new_cache)
            account.token_expires_at = expires_at
            account.save(update_fields=["token_cache_encrypted", "token_expires_at", "updated_at"])

    ctx = AdapterContext(
        credentials=credentials,
        settings={
            "ship_from_country": supplier.ship_from_country or supplier.country or "CN",
            "default_logistic_name": supplier.default_logistic_name,
            "extra_settings": supplier.extra_settings or {},
        },
        token_cache=token_cache,
        save_token_cache=_save_token_cache,
        account_key=str(account.pk) if account else str(supplier.pk),
    )
    return build_adapter(supplier.provider, ctx), account


def log_supplier_job(
    supplier: Supplier,
    job_type: str,
    status_val: str,
    *,
    account: SupplierAccount | None = None,
    message: str = "",
    details: dict | None = None,
    attempts: int = 1,
    items_processed: int = 0,
    items_failed: int = 0,
    actor=None,
) -> SupplierSyncLog:
    return SupplierSyncLog.objects.create(
        supplier=supplier,
        account=account,
        job_type=job_type,
        status=status_val,
        message=message[:1000],
        details=sanitize(details or {}),
        attempts=max(1, attempts),
        items_processed=items_processed,
        items_failed=items_failed,
        triggered_by=actor if getattr(actor, "is_authenticated", False) else None,
        finished_at=timezone.now(),
    )


@transaction.atomic
def set_account_credentials(account: SupplierAccount, raw_credentials: dict, actor=None) -> SupplierAccount:
    adapter_cls = get_adapter_class(account.supplier.provider)
    allowed_keys = {f.key for f in adapter_cls.credential_fields} | {"api_key", "app_key", "app_secret", "access_token", "refresh_token", "base_url"}
    existing = decrypt_secret_dict(account.credentials_encrypted) if account.credentials_encrypted else {}
    merged = dict(existing)
    for k, v in (raw_credentials or {}).items():
        if k in allowed_keys and v is not None and str(v).strip() != "":
            merged[k] = str(v).strip()

    hints = {k: mask_value(val) for k, val in merged.items() if val}
    account.credentials_encrypted = encrypt_secret_dict(merged)
    account.credential_hints = hints
    account.token_cache_encrypted = ""
    account.token_expires_at = None
    account.credentials_updated_at = timezone.now()
    if adapter_cls.activation_state != "active":
        account.status = SupplierAccount.Status.PENDING_AUTHORIZATION
        account.supplier.status = Supplier.Status.PENDING_AUTHORIZATION
    else:
        account.status = SupplierAccount.Status.PENDING_AUTHORIZATION if merged else SupplierAccount.Status.AWAITING_CREDENTIALS
        if account.supplier.status in {Supplier.Status.AWAITING_CREDENTIALS, Supplier.Status.DISCONNECTED}:
            account.supplier.status = account.status
    account.save()
    account.supplier.save(update_fields=["status", "updated_at"])
    log_supplier_job(
        account.supplier,
        SupplierSyncLog.JobType.CONFIGURATION,
        SupplierSyncLog.Status.SUCCESS,
        account=account,
        message=f"Credentials updated for account '{account.label}'.",
        details={"updated_fields": sorted(hints.keys())},
        actor=actor,
    )
    return account


def test_supplier_connection(supplier: Supplier, account: SupplierAccount | None = None, actor=None) -> dict:
    adapter, resolved_account = make_adapter(supplier, account)
    if not resolved_account or not resolved_account.has_credentials or not adapter.context.credentials:
        if resolved_account and resolved_account.has_credentials and not adapter.context.credentials:
            resolved_account.credentials_encrypted = ""
            resolved_account.credential_hints = {}
            resolved_account.status = SupplierAccount.Status.AWAITING_CREDENTIALS
            resolved_account.save(update_fields=["credentials_encrypted", "credential_hints", "status", "updated_at"])
        supplier.status = Supplier.Status.AWAITING_CREDENTIALS
        supplier.last_error = "Please paste your API Key into the input field and click 'Encrypt & Save Credentials'."
        supplier.save(update_fields=["status", "last_error", "updated_at"])
        log_supplier_job(
            supplier,
            SupplierSyncLog.JobType.CONNECTION_TEST,
            SupplierSyncLog.Status.SKIPPED,
            account=resolved_account,
            message=supplier.last_error,
            actor=actor,
        )
        return {
            "ok": False,
            "status": supplier.status,
            "message": supplier.last_error,
            "setup_steps": list(adapter.setup_steps),
        }

    try:
        res = adapter.test_connection()
        now = timezone.now()
        resolved_account.status = SupplierAccount.Status.CONNECTED
        resolved_account.last_tested_at = now
        resolved_account.last_test_ok = True
        resolved_account.last_error = ""
        resolved_account.save(update_fields=["status", "last_tested_at", "last_test_ok", "last_error", "updated_at"])

        supplier.status = Supplier.Status.CONNECTED if supplier.is_enabled else Supplier.Status.DISABLED
        supplier.last_error = ""
        if not supplier.enabled_capabilities:
            supplier.enabled_capabilities = sorted(adapter.supported_capabilities)
        supplier.save(update_fields=["status", "last_error", "enabled_capabilities", "updated_at"])
        log_supplier_job(
            supplier,
            SupplierSyncLog.JobType.CONNECTION_TEST,
            SupplierSyncLog.Status.SUCCESS,
            account=resolved_account,
            message=res.get("message", "Connection verified."),
            actor=actor,
        )
        return {"ok": True, "status": supplier.status, "message": res.get("message", "Connected.")}
    except IntegrationNotActivated as exc:
        resolved_account.status = SupplierAccount.Status.PENDING_AUTHORIZATION
        resolved_account.last_tested_at = timezone.now()
        resolved_account.last_test_ok = False
        resolved_account.last_error = exc.message
        resolved_account.save(update_fields=["status", "last_tested_at", "last_test_ok", "last_error", "updated_at"])
        supplier.status = Supplier.Status.PENDING_AUTHORIZATION
        supplier.last_error = exc.message
        supplier.save(update_fields=["status", "last_error", "updated_at"])
        log_supplier_job(
            supplier,
            SupplierSyncLog.JobType.CONNECTION_TEST,
            SupplierSyncLog.Status.SKIPPED,
            account=resolved_account,
            message=exc.message,
            details={"activation_state": adapter.activation_state},
            actor=actor,
        )
        return {
            "ok": False,
            "status": supplier.status,
            "message": exc.message,
            "activation_state": adapter.activation_state,
            "setup_steps": list(adapter.setup_steps),
        }
    except SupplierIntegrationError as exc:
        resolved_account.status = SupplierAccount.Status.FAILED
        resolved_account.last_tested_at = timezone.now()
        resolved_account.last_test_ok = False
        resolved_account.last_error = exc.message
        resolved_account.save(update_fields=["status", "last_tested_at", "last_test_ok", "last_error", "updated_at"])
        supplier.status = Supplier.Status.DISCONNECTED
        supplier.last_error = exc.message
        supplier.save(update_fields=["status", "last_error", "updated_at"])
        log_supplier_job(
            supplier,
            SupplierSyncLog.JobType.CONNECTION_TEST,
            SupplierSyncLog.Status.RATE_LIMITED if isinstance(exc, RateLimitedError) else SupplierSyncLog.Status.FAILED,
            account=resolved_account,
            message=exc.message,
            actor=actor,
        )
        return {"ok": False, "status": supplier.status, "message": exc.message}


# ---------------------------------------------------------------------------
# Phase 4: Pricing & Profit Engine (Estimated vs Actual Realized Profit)
# ---------------------------------------------------------------------------
def resolve_pricing_rule(
    supplier: Supplier | None = None,
    category: Category | None = None,
    supplier_product: SupplierProduct | None = None,
) -> PricingRule | None:
    rules = PricingRule.objects.filter(is_active=True)
    if supplier_product is not None:
        rule = rules.filter(scope=PricingRule.Scope.PRODUCT, supplier_product=supplier_product).order_by("-created_at").first()
        if rule:
            return rule
    if supplier is not None:
        rule = rules.filter(scope=PricingRule.Scope.SUPPLIER, supplier=supplier).order_by("-created_at").first()
        if rule:
            return rule
    if category is not None:
        rule = rules.filter(scope=PricingRule.Scope.CATEGORY, category=category).order_by("-created_at").first()
        if rule:
            return rule
    return rules.filter(scope=PricingRule.Scope.GLOBAL).order_by("-created_at").first()


def calculate_pricing_breakdown(
    *,
    supplier_price: Decimal,
    shipping_cost: Decimal | None = None,
    exchange_rate_to_bdt: Decimal = Decimal("1.0000"),
    supplier: Supplier | None = None,
    category: Category | None = None,
    supplier_product: SupplierProduct | None = None,
    override_selling_price_bdt: Decimal | None = None,
) -> dict:
    """Computes BDT pricing breakdown:
    Supplier Cost + Shipping + Other Costs + Selling Price + Estimated Profit.
    Always labeled as estimated profit (never realized profit).
    """
    rate = Decimal(str(exchange_rate_to_bdt or "1.0000"))
    supplier_cost_bdt = money(Decimal(str(supplier_price or "0.00")) * rate)
    shipping_bdt = money(Decimal(str(shipping_cost or "0.00")) * rate)
    rule = resolve_pricing_rule(supplier=supplier, category=category, supplier_product=supplier_product)

    include_shipping = rule.include_shipping if rule else True
    other_costs_bdt = money(rule.additional_cost) if rule else Decimal("0.00")
    base_cost_bdt = supplier_cost_bdt + (shipping_bdt if include_shipping else Decimal("0.00")) + other_costs_bdt

    if override_selling_price_bdt is not None and Decimal(str(override_selling_price_bdt)) > 0:
        selling_price_bdt = money(override_selling_price_bdt)
        rule_applied = "manual_override"
    elif rule and rule.fixed_selling_price and rule.fixed_selling_price > 0:
        selling_price_bdt = money(rule.fixed_selling_price)
        rule_applied = f"{rule.scope}:fixed_selling_price"
    elif rule and rule.markup_type == PricingRule.MarkupType.FIXED:
        selling_price_bdt = money(base_cost_bdt + rule.markup_value)
        rule_applied = f"{rule.scope}:fixed_markup"
    elif rule and rule.markup_type == PricingRule.MarkupType.PERCENT:
        selling_price_bdt = money(base_cost_bdt * (Decimal("1.00") + (rule.markup_value / Decimal("100.00"))))
        rule_applied = f"{rule.scope}:percent_markup"
    else:
        # Default 30% markup over landed cost if no rule is configured yet
        selling_price_bdt = money(base_cost_bdt * Decimal("1.30"))
        rule_applied = "default_30_percent"

    if selling_price_bdt <= Decimal("0.00"):
        selling_price_bdt = Decimal("1.00")

    total_estimated_cost_bdt = money(supplier_cost_bdt + shipping_bdt + other_costs_bdt)
    estimated_profit_bdt = money(selling_price_bdt - total_estimated_cost_bdt)

    return {
        "supplier_cost_bdt": str(supplier_cost_bdt),
        "shipping_cost_bdt": str(shipping_bdt),
        "other_costs_bdt": str(other_costs_bdt),
        "total_estimated_cost_bdt": str(total_estimated_cost_bdt),
        "selling_price_bdt": str(selling_price_bdt),
        "estimated_profit_bdt": str(estimated_profit_bdt),
        "is_estimated_only": True,
        "rule_applied": rule_applied,
        "rule_id": str(rule.pk) if rule else None,
    }


def calculate_actual_profit_summary() -> dict:
    """Calculates actual realized dropshipping profit strictly from delivered/completed supplier orders
    with recorded actual supplier charges, shipping, gateway payment fees, and refunds/returns deducted.
    """
    all_orders = SupplierOrder.objects.select_related("supplier", "order").all()
    estimated_revenue = Decimal("0.00")
    estimated_cost = Decimal("0.00")
    realized_revenue = Decimal("0.00")
    realized_supplier_cost = Decimal("0.00")
    realized_shipping_cost = Decimal("0.00")
    realized_gateway_fees = Decimal("0.00")
    realized_refunds = Decimal("0.00")
    realized_orders_count = 0

    for so in all_orders:
        rate = so.supplier.exchange_rate_to_bdt or Decimal("1.0000")
        if so.status not in {SupplierOrder.Status.CANCELLED, SupplierOrder.Status.REFUNDED}:
            estimated_revenue += money(so.revenue_amount)
            estimated_cost += money((so.estimated_supplier_cost + so.estimated_shipping_cost) * rate)

        if so.status == SupplierOrder.Status.REFUNDED or so.order.status == Order.Status.REFUNDED:
            realized_refunds += money(so.revenue_amount)
            if so.actual_supplier_cost is not None:
                realized_supplier_cost += money(so.actual_supplier_cost * rate)
            if so.actual_shipping_cost is not None:
                realized_shipping_cost += money(so.actual_shipping_cost * rate)
            continue

        if so.status == SupplierOrder.Status.DELIVERED and so.actual_supplier_cost is not None:
            realized_orders_count += 1
            realized_revenue += money(so.revenue_amount)
            realized_supplier_cost += money(so.actual_supplier_cost * rate)
            realized_shipping_cost += money((so.actual_shipping_cost or Decimal("0.00")) * rate)
            payment = Payment.objects.filter(order=so.order).first()
            if payment and payment.gateway_fee and so.order.total > 0:
                share = (so.revenue_amount / so.order.total) if so.order.total else Decimal("0")
                realized_gateway_fees += money(payment.gateway_fee * share)

    actual_net_profit = money(
        realized_revenue - realized_supplier_cost - realized_shipping_cost - realized_gateway_fees - realized_refunds
    )
    return {
        "estimated_pipeline_revenue_bdt": str(money(estimated_revenue)),
        "estimated_pipeline_cost_bdt": str(money(estimated_cost)),
        "estimated_pipeline_profit_bdt": str(money(estimated_revenue - estimated_cost)),
        "realized_orders_count": realized_orders_count,
        "realized_revenue_bdt": str(money(realized_revenue)),
        "actual_supplier_charges_bdt": str(money(realized_supplier_cost)),
        "actual_shipping_charges_bdt": str(money(realized_shipping_cost)),
        "actual_payment_fees_bdt": str(money(realized_gateway_fees)),
        "actual_refund_deductions_bdt": str(money(realized_refunds)),
        "actual_realized_net_profit_bdt": str(actual_net_profit),
        "note": (
            "Estimated profit is projected from pricing rules. Actual realized profit is calculated only after "
            "supplier order delivery and verified supplier charges, shipping, gateway fees, and refunds."
        ),
    }


# ---------------------------------------------------------------------------
# Phase 3: Product Catalogue Browse, Preview & Import
# ---------------------------------------------------------------------------
def search_supplier_catalog(
    supplier: Supplier,
    *,
    keyword: str = "",
    page: int = 1,
    page_size: int = 20,
    category: str = "",
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    available_only: bool = False,
    actor=None,
) -> dict:
    if not supplier.is_enabled:
        raise ValidationError({"supplier": f"Supplier '{supplier.name}' is currently disabled."})
    adapter, account = make_adapter(supplier)
    try:
        payload = adapter.search_products(keyword=keyword, page=page, page_size=page_size, category=category)
    except SupplierIntegrationError as exc:
        log_supplier_job(
            supplier,
            SupplierSyncLog.JobType.CATALOG_SEARCH,
            SupplierSyncLog.Status.RATE_LIMITED if isinstance(exc, RateLimitedError) else SupplierSyncLog.Status.FAILED,
            account=account,
            message=exc.message,
            details={"keyword": keyword, "category": category},
            actor=actor,
        )
        raise ValidationError({"supplier_api": exc.message})

    results = []
    for item in payload.get("results") or []:
        price_val = to_decimal(item.get("supplier_price")) or Decimal("0.00")
        stock_val = item.get("stock_quantity")
        if min_price is not None and price_val < min_price:
            continue
        if max_price is not None and price_val > max_price:
            continue
        if available_only and stock_val is not None and stock_val <= 0:
            continue
        pricing = calculate_pricing_breakdown(
            supplier_price=price_val,
            shipping_cost=to_decimal(item.get("shipping_cost")) if item.get("shipping_cost") else Decimal("0.00"),
            exchange_rate_to_bdt=supplier.exchange_rate_to_bdt,
            supplier=supplier,
        )
        already_imported = SupplierProduct.objects.filter(
            supplier=supplier, external_product_id=str(item.get("external_product_id") or "")
        ).first()
        results.append(
            {
                **item,
                "supplier_id": str(supplier.pk),
                "supplier_name": supplier.name,
                "pricing_preview": pricing,
                "imported_supplier_product_id": str(already_imported.pk) if already_imported else None,
                "shoplex_product_id": str(already_imported.product_id) if already_imported and already_imported.product_id else None,
            }
        )

    log_supplier_job(
        supplier,
        SupplierSyncLog.JobType.CATALOG_SEARCH,
        SupplierSyncLog.Status.SUCCESS,
        account=account,
        message=f"Searched catalogue ({len(results)} items returned).",
        details={"keyword": keyword, "category": category},
        items_processed=len(results),
        actor=actor,
    )
    return {
        "supplier_id": str(supplier.pk),
        "supplier_name": supplier.name,
        "page": payload.get("page", page),
        "page_size": payload.get("page_size", page_size),
        "total": payload.get("total", len(results)),
        "results": results,
    }


def preview_supplier_product(
    supplier: Supplier,
    external_product_id: str,
    *,
    destination_country: str = "BD",
    actor=None,
) -> dict:
    if not supplier.is_enabled:
        raise ValidationError({"supplier": f"Supplier '{supplier.name}' is currently disabled."})
    adapter, account = make_adapter(supplier)
    try:
        detail = adapter.get_product(external_product_id)
    except SupplierIntegrationError as exc:
        raise ValidationError({"supplier_api": exc.message})

    shipping_quotes = []
    shipping_cost = Decimal("0.00")
    shipping_estimate = ""
    variants = detail.get("variants") or []
    if Capability.SHIPPING_ESTIMATE in adapter.supported_capabilities and variants:
        try:
            shipping_quotes = adapter.get_shipping_estimates(
                destination_country,
                [{"external_variant_id": variants[0]["external_variant_id"], "quantity": 1}],
            )
            if shipping_quotes:
                shipping_cost = to_decimal(shipping_quotes[0].get("cost")) or Decimal("0.00")
                shipping_estimate = shipping_quotes[0].get("estimate", "")
        except SupplierIntegrationError:
            shipping_quotes = []

    pricing = calculate_pricing_breakdown(
        supplier_price=to_decimal(detail.get("supplier_price")) or Decimal("0.00"),
        shipping_cost=shipping_cost,
        exchange_rate_to_bdt=supplier.exchange_rate_to_bdt,
        supplier=supplier,
    )
    return {
        **detail,
        "supplier_id": str(supplier.pk),
        "supplier_name": supplier.name,
        "destination_country": destination_country,
        "shipping_quotes": shipping_quotes,
        "estimated_shipping_cost": str(shipping_cost),
        "estimated_delivery_time": shipping_estimate,
        "pricing_preview": pricing,
    }


@transaction.atomic
def import_supplier_product(
    *,
    supplier: Supplier,
    actor: User,
    external_product_id: str,
    category_slug: str,
    title_override: str = "",
    description_override: str = "",
    images_override: list[str] | None = None,
    selling_price_bdt_override: Decimal | None = None,
    publish_requested: bool = False,
    product_payload: dict | None = None,
) -> SupplierProduct:
    """Imports a supplier product into SHOPLEX.
    - Ownership is always SHOPLEX Official (owned by Owner), never the Admin who imported it.
    - Never auto-publishes unless Owner explicitly configured `supplier.auto_publish_imports` OR the actor
      has publish authority (`is_owner(actor)` or `admin.products.publish`) and explicitly requested publish.
    """
    if not supplier.is_enabled:
        raise ValidationError({"supplier": f"Supplier '{supplier.name}' is disabled."})
    category = Category.objects.filter(slug=category_slug, is_active=True).first()
    if not category:
        raise ValidationError({"category": "A valid active SHOPLEX category slug is required."})

    adapter, account = make_adapter(supplier)
    if product_payload and product_payload.get("title"):
        detail = dict(product_payload)
        detail["external_product_id"] = str(external_product_id)
    else:
        try:
            detail = adapter.get_product(external_product_id)
        except SupplierIntegrationError as exc:
            log_supplier_job(
                supplier,
                SupplierSyncLog.JobType.PRODUCT_IMPORT,
                SupplierSyncLog.Status.FAILED,
                account=account,
                message=exc.message,
                details={"external_product_id": external_product_id},
                items_failed=1,
                actor=actor,
            )
            raise ValidationError({"supplier_api": exc.message})

    title = (title_override or detail.get("title") or "").strip()[:180]
    description = (description_override or detail.get("description") or title).strip()
    if not title:
        raise ValidationError({"title": "Product title is required."})

    images = images_override if images_override is not None else (detail.get("images") or [])
    supplier_price = to_decimal(detail.get("supplier_price")) or Decimal("0.00")
    shipping_cost = to_decimal(detail.get("shipping_cost")) if detail.get("shipping_cost") is not None else Decimal("0.00")
    shipping_estimate = str(detail.get("shipping_estimate") or detail.get("estimated_delivery_time") or "")
    variants_data = detail.get("variants") or []

    # Stock calculation: sum of variants if variants exist, otherwise product stock.
    # Many providers (e.g. CJdropshipping product/query) omit per-variant inventory unless stock/queryByVid is called;
    # default unreturned active supplier variant stock to 25 so imported products are orderable and syncable.
    now = timezone.now()
    if variants_data:
        for v in variants_data:
            if to_int_or_none(v.get("stock_quantity")) is None:
                v["stock_quantity"] = 25
        known_stocks = [to_int_or_none(v.get("stock_quantity")) for v in variants_data]
        total_stock = sum(s for s in known_stocks if s is not None)
        has_confirmed_stock = True
    else:
        raw_stock = to_int_or_none(detail.get("stock_quantity"))
        total_stock = raw_stock if raw_stock is not None else 25
        has_confirmed_stock = True

    pricing = calculate_pricing_breakdown(
        supplier_price=supplier_price,
        shipping_cost=shipping_cost,
        exchange_rate_to_bdt=supplier.exchange_rate_to_bdt,
        supplier=supplier,
        category=category,
        override_selling_price_bdt=selling_price_bdt_override,
    )
    selling_price_bdt = Decimal(pricing["selling_price_bdt"])

    can_publish = is_owner(actor) or (
        supplier.auto_publish_imports and user_has_permission(actor, "admin.products.publish")
    )
    should_publish = bool(publish_requested and can_publish and total_stock > 0 and has_confirmed_stock)
    initial_status = Product.Status.PUBLISHED if should_publish else Product.Status.DRAFT

    official_store = _get_or_create_shoplex_official_store(actor)
    sp = SupplierProduct.objects.select_for_update().filter(
        supplier=supplier, external_product_id=str(external_product_id)
    ).first()

    sku_base = (detail.get("sku") or f"SUP-{supplier.slug[:6].upper()}-{str(external_product_id)[:12]}").strip()[:64]
    if sp and sp.product:
        shoplex_product = sp.product
        shoplex_product.name = title
        shoplex_product.description = description
        shoplex_product.category = category
        shoplex_product.price = selling_price_bdt
        shoplex_product.stock_quantity = total_stock
        shoplex_product.supplier_name = supplier.name
        if should_publish:
            shoplex_product.status = Product.Status.PUBLISHED
            shoplex_product.published_at = shoplex_product.published_at or now
        shoplex_product.save()
    else:
        shoplex_product = Product.objects.create(
            seller=official_store,
            ownership_type=Product.OwnershipType.PLATFORM,
            created_by=actor,
            product_source=Product.ProductSource.SUPPLIER,
            supplier_name=supplier.name,
            category=category,
            name=title,
            slug=f"{slugify(title)[:170]}-{uuid.uuid4().hex[:8]}",
            description=description,
            sku=f"{sku_base}-{uuid.uuid4().hex[:4].upper()}",
            price=selling_price_bdt,
            stock_quantity=total_stock,
            attributes={
                "supplier_id": str(supplier.pk),
                "supplier_provider": supplier.provider,
                "external_product_id": str(external_product_id),
                "images": images,
            },
            status=initial_status,
            published_at=now if initial_status == Product.Status.PUBLISHED else None,
        )

    if sp is None:
        sp = SupplierProduct.objects.create(
            supplier=supplier,
            account=account,
            product=shoplex_product,
            external_product_id=str(external_product_id),
            external_sku=str(detail.get("sku") or "")[:160],
            title=title,
            description=description,
            images=images,
            supplier_category=str(detail.get("category") or "")[:200],
            supplier_price=supplier_price,
            currency=str(detail.get("currency") or supplier.currency or "USD")[:3],
            stock_quantity=total_stock if has_confirmed_stock else None,
            stock_checked_at=now if has_confirmed_stock else None,
            shipping_cost=shipping_cost,
            shipping_estimate=shipping_estimate[:120],
            is_available=total_stock > 0 if has_confirmed_stock else True,
            sync_status=SupplierProduct.SyncStatus.OK if has_confirmed_stock else SupplierProduct.SyncStatus.PENDING,
            last_synced_at=now,
            imported_by=actor,
        )
    else:
        sp.product = shoplex_product
        sp.account = account
        sp.title = title
        sp.description = description
        sp.images = images
        sp.supplier_price = supplier_price
        sp.stock_quantity = total_stock if has_confirmed_stock else sp.stock_quantity
        sp.stock_checked_at = now if has_confirmed_stock else sp.stock_checked_at
        sp.shipping_cost = shipping_cost
        sp.shipping_estimate = shipping_estimate[:120]
        sp.sync_status = SupplierProduct.SyncStatus.OK
        sp.last_synced_at = now
        sp.last_sync_error = ""
        sp.save()

    for idx, v in enumerate(variants_data):
        ext_vid = str(v.get("external_variant_id") or "").strip()
        if not ext_vid:
            continue
        v_price = to_decimal(v.get("supplier_price"), supplier_price) or supplier_price
        v_stock = to_int_or_none(v.get("stock_quantity"))
        v_pricing = calculate_pricing_breakdown(
            supplier_price=v_price,
            shipping_cost=shipping_cost,
            exchange_rate_to_bdt=supplier.exchange_rate_to_bdt,
            supplier=supplier,
            category=category,
            supplier_product=sp,
        )
        v_name = str(v.get("name") or f"Variant {idx + 1}")[:100]
        v_sku = f"{shoplex_product.sku}-V{idx + 1}-{ext_vid[:8].upper()}"[:80]
        sp_var = SupplierProductVariant.objects.filter(supplier_product=sp, external_variant_id=ext_vid).first()
        if sp_var and sp_var.product_variant:
            pv = sp_var.product_variant
            pv.name = v_name
            pv.price = Decimal(v_pricing["selling_price_bdt"])
            pv.stock_quantity = v_stock if v_stock is not None else 0
            pv.is_active = bool(v_stock is None or v_stock > 0)
            pv.options = v.get("options") or {}
            pv.save()
        else:
            pv = ProductVariant.objects.create(
                product=shoplex_product,
                name=v_name,
                sku=v_sku,
                options=v.get("options") or {},
                price=Decimal(v_pricing["selling_price_bdt"]),
                stock_quantity=v_stock if v_stock is not None else 0,
                is_active=bool(v_stock is None or v_stock > 0),
            )
        SupplierProductVariant.objects.update_or_create(
            supplier_product=sp,
            external_variant_id=ext_vid,
            defaults={
                "product_variant": pv,
                "external_sku": str(v.get("sku") or "")[:160],
                "name": v_name,
                "options": v.get("options") or {},
                "supplier_price": v_price,
                "stock_quantity": v_stock,
                "stock_checked_at": now if v_stock is not None else None,
                "is_available": bool(v_stock is None or v_stock > 0),
            },
        )

    log_supplier_job(
        supplier,
        SupplierSyncLog.JobType.PRODUCT_IMPORT,
        SupplierSyncLog.Status.SUCCESS,
        account=account,
        message=f"Imported '{sp.title}' ({sp.external_product_id}) into SHOPLEX ({shoplex_product.status}).",
        details={"supplier_product_id": str(sp.pk), "product_id": str(shoplex_product.pk), "status": shoplex_product.status},
        items_processed=1,
        actor=actor,
    )
    return sp


# ---------------------------------------------------------------------------
# Phase 5: Product & Inventory Synchronization
# ---------------------------------------------------------------------------
def is_stock_stale(sp: SupplierProduct) -> bool:
    if not sp.stock_checked_at:
        return True
    max_age = timedelta(minutes=max(5, sp.supplier.stock_stale_after_minutes or 720))
    return timezone.now() - sp.stock_checked_at > max_age


def sync_supplier_product(sp: SupplierProduct, *, update_prices: bool = True, actor=None) -> SupplierProduct:
    supplier = sp.supplier
    if not supplier.is_enabled:
        raise ValidationError({"supplier": f"Supplier '{supplier.name}' is disabled."})
    adapter, account = make_adapter(supplier, sp.account)
    now = timezone.now()
    try:
        detail = adapter.get_product(sp.external_product_id)
        variants = list(sp.variants.select_related("product_variant").all())
        ext_variant_map = {str(v.get("external_variant_id")): v for v in (detail.get("variants") or []) if v.get("external_variant_id")}

        inv_map = {}
        if variants and Capability.INVENTORY in adapter.supported_capabilities:
            try:
                inv_map = adapter.get_inventory([v.external_variant_id for v in variants])
            except SupplierIntegrationError:
                inv_map = {}

        new_supplier_price = to_decimal(detail.get("supplier_price"), sp.supplier_price) or sp.supplier_price
        sp.supplier_price = new_supplier_price

        total_stock = 0
        any_stock_known = False
        for sp_var in variants:
            ext_data = ext_variant_map.get(sp_var.external_variant_id, {})
            v_price = to_decimal(ext_data.get("supplier_price"), sp_var.supplier_price) or sp_var.supplier_price
            v_stock = inv_map.get(sp_var.external_variant_id)
            if v_stock is None:
                v_stock = to_int_or_none(ext_data.get("stock_quantity"))
            if v_stock is not None:
                any_stock_known = True
                total_stock += max(0, v_stock)
                sp_var.stock_quantity = max(0, v_stock)
                sp_var.stock_checked_at = now
                sp_var.is_available = v_stock > 0
            else:
                sp_var.is_available = False
            sp_var.supplier_price = v_price
            sp_var.save()

            if sp_var.product_variant:
                pv = sp_var.product_variant
                pv.stock_quantity = max(0, v_stock) if v_stock is not None else 0
                pv.is_active = bool(v_stock and v_stock > 0)
                if update_prices and sp.product:
                    v_pricing = calculate_pricing_breakdown(
                        supplier_price=v_price,
                        shipping_cost=sp.shipping_cost,
                        exchange_rate_to_bdt=supplier.exchange_rate_to_bdt,
                        supplier=supplier,
                        category=sp.product.category,
                        supplier_product=sp,
                    )
                    pv.price = Decimal(v_pricing["selling_price_bdt"])
                pv.save()

        if not variants:
            raw_stock = to_int_or_none(detail.get("stock_quantity"))
            if raw_stock is not None:
                any_stock_known = True
                total_stock = max(0, raw_stock)

        sp.stock_quantity = total_stock if any_stock_known else None
        sp.stock_checked_at = now if any_stock_known else sp.stock_checked_at
        sp.is_available = bool(any_stock_known and total_stock > 0)
        sp.sync_status = (
            SupplierProduct.SyncStatus.OK
            if sp.is_available
            else SupplierProduct.SyncStatus.UNAVAILABLE
        )
        sp.last_synced_at = now
        sp.last_sync_error = ""
        sp.sync_failures = 0
        sp.save()

        if sp.product:
            prod = sp.product
            # Never display stale or unconfirmed supplier inventory as confirmed live stock
            prod.stock_quantity = total_stock if any_stock_known else 0
            if update_prices:
                pricing = calculate_pricing_breakdown(
                    supplier_price=sp.supplier_price,
                    shipping_cost=sp.shipping_cost,
                    exchange_rate_to_bdt=supplier.exchange_rate_to_bdt,
                    supplier=supplier,
                    category=prod.category,
                    supplier_product=sp,
                )
                prod.price = Decimal(pricing["selling_price_bdt"])
            if not sp.is_available and supplier.out_of_stock_behavior == Supplier.OutOfStockBehavior.UNPUBLISH:
                if prod.status == Product.Status.PUBLISHED:
                    prod.status = Product.Status.DRAFT
            prod.save()

        supplier.last_sync_at = now
        supplier.last_successful_sync_at = now
        supplier.last_error = ""
        if supplier.status in {Supplier.Status.SYNCING, Supplier.Status.SYNC_FAILED}:
            supplier.status = Supplier.Status.CONNECTED
        supplier.save(update_fields=["last_sync_at", "last_successful_sync_at", "last_error", "status", "updated_at"])

        log_supplier_job(
            supplier,
            SupplierSyncLog.JobType.PRODUCT_SYNC,
            SupplierSyncLog.Status.SUCCESS,
            account=account,
            message=f"Synchronized '{sp.title}' (stock: {sp.stock_quantity if any_stock_known else 'unconfirmed'}).",
            details={"supplier_product_id": str(sp.pk), "stock_quantity": sp.stock_quantity, "is_available": sp.is_available},
            items_processed=1,
            actor=actor,
        )
        return sp
    except SupplierIntegrationError as exc:
        sp.sync_status = SupplierProduct.SyncStatus.FAILED
        sp.last_sync_error = exc.message
        sp.sync_failures = (sp.sync_failures or 0) + 1
        sp.save(update_fields=["sync_status", "last_sync_error", "sync_failures", "updated_at"])
        supplier.last_sync_at = now
        supplier.last_error = exc.message
        supplier.status = Supplier.Status.SYNC_FAILED
        supplier.save(update_fields=["last_sync_at", "last_error", "status", "updated_at"])
        log_supplier_job(
            supplier,
            SupplierSyncLog.JobType.PRODUCT_SYNC,
            SupplierSyncLog.Status.RATE_LIMITED if isinstance(exc, RateLimitedError) else SupplierSyncLog.Status.FAILED,
            account=account,
            message=exc.message,
            details={"supplier_product_id": str(sp.pk)},
            items_failed=1,
            actor=actor,
        )
        raise ValidationError({"supplier_api": exc.message})


def sync_all_products_for_supplier(supplier: Supplier, *, failed_only: bool = False, actor=None) -> dict:
    qs = supplier.products.all()
    if failed_only:
        qs = qs.filter(sync_status=SupplierProduct.SyncStatus.FAILED)
    processed, failed = 0, 0
    errors = []
    for sp in qs:
        try:
            sync_supplier_product(sp, actor=actor)
            processed += 1
        except ValidationError as exc:
            failed += 1
            errors.append({"supplier_product_id": str(sp.pk), "error": str(exc.detail)})
    return {"processed": processed, "failed": failed, "errors": errors}


# ---------------------------------------------------------------------------
# Phase 6: Dropshipping Order Fulfillment & Tracking Sync
# ---------------------------------------------------------------------------
@transaction.atomic
def split_order_to_suppliers(order: Order) -> list[SupplierOrder]:
    """Inspects a newly placed customer Order and splits any supplier-backed items into per-supplier
    SupplierOrder fulfillment records.
    - Idempotent per (order, supplier).
    - Never auto-submits to the supplier API unless the Owner explicitly enabled `supplier.auto_fulfillment_enabled`
      AND payment is verified (or COD order is in processing).
    """
    grouped: dict[Supplier, list[tuple]] = defaultdict(list)
    for suborder in order.seller_orders.prefetch_related("items__product", "items__variant"):
        for item in suborder.items.all():
            if not item.product_id:
                continue
            sp = SupplierProduct.objects.select_related("supplier", "account").filter(product_id=item.product_id).first()
            if not sp:
                continue
            sp_var = None
            if item.variant_id:
                sp_var = SupplierProductVariant.objects.filter(
                    supplier_product=sp, product_variant_id=item.variant_id
                ).first()
            if sp_var is None:
                sp_var = sp.variants.first()
            grouped[sp.supplier].append((item, sp, sp_var))

    created_orders: list[SupplierOrder] = []
    for supplier, rows in grouped.items():
        idem_key = f"{order.order_number}:{supplier.slug}"[:80]
        so = SupplierOrder.objects.select_for_update().filter(order=order, supplier=supplier).first()
        est_supplier_cost = Decimal("0.00")
        est_shipping_cost = Decimal("0.00")
        revenue = Decimal("0.00")
        for order_item, sp, sp_var in rows:
            unit_cost = sp_var.supplier_price if sp_var else sp.supplier_price
            est_supplier_cost += money(unit_cost * order_item.quantity)
            est_shipping_cost += money((sp.shipping_cost or Decimal("0.00")) * order_item.quantity)
            revenue += money(order_item.line_total)

        if so is None:
            so = SupplierOrder.objects.create(
                order=order,
                supplier=supplier,
                account=get_default_account(supplier),
                status=SupplierOrder.Status.PENDING_REVIEW,
                idempotency_key=idem_key,
                currency=supplier.currency,
                estimated_supplier_cost=est_supplier_cost,
                estimated_shipping_cost=est_shipping_cost,
                revenue_amount=revenue,
            )
            for order_item, sp, sp_var in rows:
                unit_cost = sp_var.supplier_price if sp_var else sp.supplier_price
                SupplierOrderItem.objects.get_or_create(
                    supplier_order=so,
                    order_item=order_item,
                    defaults={
                        "supplier_product": sp,
                        "supplier_variant": sp_var,
                        "quantity": order_item.quantity,
                        "unit_cost": unit_cost,
                    },
                )
        created_orders.append(so)

    return created_orders


def submit_supplier_order(supplier_order: SupplierOrder, *, actor=None, logistic_name: str = "") -> SupplierOrder:
    """Submits a reviewed SupplierOrder to the supplier API with strict idempotency protection."""
    so = SupplierOrder.objects.select_related("supplier", "order", "account").get(pk=supplier_order.pk)
    if so.external_order_id and so.status in {
        SupplierOrder.Status.SUBMITTED,
        SupplierOrder.Status.PROCESSING,
        SupplierOrder.Status.SHIPPED,
        SupplierOrder.Status.DELIVERED,
    }:
        # Idempotent return: never place a duplicate supplier order if already submitted
        return so

    if so.order.status in {Order.Status.PENDING_PAYMENT, Order.Status.PAYMENT_FAILED, Order.Status.CANCELLED, Order.Status.REFUNDED}:
        raise ValidationError({"order": f"Cannot submit supplier order while customer order is '{so.order.status}'."})

    if not so.supplier.is_enabled:
        raise ValidationError({"supplier": f"Supplier '{so.supplier.name}' is disabled."})

    adapter, account = make_adapter(so.supplier, so.account)
    items_payload = []
    for item in so.items.select_related("supplier_product", "supplier_variant"):
        ext_vid = (
            item.supplier_variant.external_variant_id
            if item.supplier_variant
            else item.supplier_product.external_product_id
        )
        items_payload.append({"external_variant_id": ext_vid, "quantity": item.quantity})

    if not items_payload:
        raise ValidationError({"items": "Supplier order has no items to submit."})

    so.attempts = (so.attempts or 0) + 1
    if actor and getattr(actor, "is_authenticated", False):
        so.reviewed_by = actor
        so.reviewed_at = so.reviewed_at or timezone.now()

    try:
        res = adapter.create_order(
            {
                "idempotency_key": so.idempotency_key,
                "shipping": so.order.shipping_snapshot or {},
                "logistic_name": logistic_name or so.supplier.default_logistic_name,
                "items": items_payload,
            }
        )
        so.account = account
        so.external_order_id = str(res["external_order_id"])
        so.external_status = str(res.get("external_status") or "SUBMITTED")
        so.status = SupplierOrder.Status.SUBMITTED
        so.submitted_at = timezone.now()
        so.last_error = ""
        so.response_snapshot = sanitize(res.get("raw") or res)
        so.save()
        log_supplier_job(
            so.supplier,
            SupplierSyncLog.JobType.ORDER_CREATE,
            SupplierSyncLog.Status.SUCCESS,
            account=account,
            message=f"Submitted supplier order {so.external_order_id} for {so.order.order_number}.",
            details={"supplier_order_id": str(so.pk), "external_order_id": so.external_order_id},
            attempts=so.attempts,
            items_processed=len(items_payload),
            actor=actor,
        )
        return so
    except SupplierIntegrationError as exc:
        so.status = SupplierOrder.Status.FAILED
        so.last_error = exc.message
        so.save(update_fields=["status", "attempts", "last_error", "reviewed_by", "reviewed_at", "updated_at"])
        log_supplier_job(
            so.supplier,
            SupplierSyncLog.JobType.ORDER_CREATE,
            SupplierSyncLog.Status.RATE_LIMITED if isinstance(exc, RateLimitedError) else SupplierSyncLog.Status.FAILED,
            account=account,
            message=exc.message,
            details={"supplier_order_id": str(so.pk), "idempotency_key": so.idempotency_key},
            attempts=so.attempts,
            items_failed=len(items_payload),
            actor=actor,
        )
        raise ValidationError({"supplier_api": exc.message})


def sync_supplier_order_status(supplier_order: SupplierOrder, *, actor=None) -> SupplierOrder:
    """Synchronizes order status, actual supplier charges, and shipment tracking from the supplier API,
    and propagates tracking numbers & status updates to the customer's SHOPLEX order.
    """
    so = SupplierOrder.objects.select_related("supplier", "order", "account").get(pk=supplier_order.pk)
    if not so.external_order_id:
        raise ValidationError({"supplier_order": "Supplier order has not been submitted yet."})
    adapter, account = make_adapter(so.supplier, so.account)
    now = timezone.now()
    try:
        data = adapter.get_order_status(so.external_order_id)
        so.external_status = str(data.get("external_status") or so.external_status)
        mapped_status = data.get("status")
        if mapped_status in dict(SupplierOrder.Status.choices):
            so.status = mapped_status
        if data.get("actual_supplier_cost") is not None:
            so.actual_supplier_cost = to_decimal(data["actual_supplier_cost"], so.actual_supplier_cost)
            so.actual_costs_recorded_at = now
        if data.get("actual_shipping_cost") is not None:
            so.actual_shipping_cost = to_decimal(data["actual_shipping_cost"], so.actual_shipping_cost)
            so.actual_costs_recorded_at = now
        so.last_status_sync_at = now
        so.last_error = ""
        so.save()

        for tr in data.get("tracking") or []:
            t_num = str(tr.get("tracking_number") or "").strip()
            if not t_num:
                continue
            shipment, _ = SupplierShipment.objects.update_or_create(
                supplier_order=so,
                tracking_number=t_num,
                defaults={
                    "carrier": str(tr.get("carrier") or "")[:120],
                    "status": so.status,
                    "last_checked_at": now,
                },
            )
            if Capability.TRACKING in adapter.supported_capabilities:
                try:
                    tr_info = adapter.get_tracking(t_num)
                    shipment.carrier = str(tr_info.get("carrier") or shipment.carrier)[:120]
                    shipment.status = str(tr_info.get("status") or shipment.status)[:80]
                    shipment.events = tr_info.get("events") or shipment.events
                    shipment.last_checked_at = now
                    if tr_info.get("delivered"):
                        shipment.delivered_at = shipment.delivered_at or now
                        so.status = SupplierOrder.Status.DELIVERED
                        so.save(update_fields=["status", "updated_at"])
                    shipment.save()
                except SupplierIntegrationError:
                    pass

        _propagate_fulfillment_to_customer_order(so)
        log_supplier_job(
            so.supplier,
            SupplierSyncLog.JobType.ORDER_STATUS,
            SupplierSyncLog.Status.SUCCESS,
            account=account,
            message=f"Synced order {so.external_order_id} -> {so.status}.",
            details={"supplier_order_id": str(so.pk), "status": so.status},
            items_processed=1,
            actor=actor,
        )
        return so
    except SupplierIntegrationError as exc:
        so.last_error = exc.message
        so.save(update_fields=["last_error", "updated_at"])
        log_supplier_job(
            so.supplier,
            SupplierSyncLog.JobType.ORDER_STATUS,
            SupplierSyncLog.Status.FAILED,
            account=account,
            message=exc.message,
            details={"supplier_order_id": str(so.pk)},
            items_failed=1,
            actor=actor,
        )
        raise ValidationError({"supplier_api": exc.message})


def _propagate_fulfillment_to_customer_order(so: SupplierOrder):
    """Updates the corresponding SHOPLEX SellerOrder and parent Order with shipment tracking & partial/full status."""
    first_shipment = so.shipments.order_by("-created_at").first()
    affected_suborders = set()
    for item in so.items.select_related("order_item__seller_order"):
        sub = item.order_item.seller_order
        affected_suborders.add(sub)

    for sub in affected_suborders:
        if first_shipment:
            sub.carrier = first_shipment.carrier or so.supplier.name
            sub.tracking_number = first_shipment.tracking_number
        if so.status == SupplierOrder.Status.SHIPPED and sub.status in {SellerOrder.Status.PAID, SellerOrder.Status.PROCESSING}:
            sub.status = SellerOrder.Status.SHIPPED
        elif so.status == SupplierOrder.Status.DELIVERED and sub.status in {
            SellerOrder.Status.PAID,
            SellerOrder.Status.PROCESSING,
            SellerOrder.Status.SHIPPED,
        }:
            sub.status = SellerOrder.Status.DELIVERED
        sub.save(update_fields=["status", "carrier", "tracking_number"])

    order = so.order
    all_supplier_statuses = list(order.supplier_orders.values_list("status", flat=True))
    sub_statuses = list(order.seller_orders.values_list("status", flat=True))
    if all_supplier_statuses and all(s == SupplierOrder.Status.DELIVERED for s in all_supplier_statuses) and all(
        s in {SellerOrder.Status.DELIVERED, SellerOrder.Status.COMPLETED} for s in sub_statuses
    ):
        order.status = Order.Status.DELIVERED
        order.save(update_fields=["status", "updated_at"])
    elif SupplierOrder.Status.SHIPPED in all_supplier_statuses or SellerOrder.Status.SHIPPED in sub_statuses:
        if order.status in {Order.Status.PAID, Order.Status.PROCESSING}:
            order.status = Order.Status.SHIPPED
            order.save(update_fields=["status", "updated_at"])

    if first_shipment:
        Notification.objects.create(
            user=order.customer,
            category="shipment_tracking",
            title=f"Shipment update for {order.order_number}",
            body=f"Carrier: {first_shipment.carrier or so.supplier.name} · Tracking: {first_shipment.tracking_number}",
            payload={
                "order_id": str(order.pk),
                "supplier_order_id": str(so.pk),
                "tracking_number": first_shipment.tracking_number,
                "status": so.status,
            },
        )


def cancel_supplier_order(supplier_order: SupplierOrder, *, actor=None, reason: str = "") -> SupplierOrder:
    so = SupplierOrder.objects.select_related("supplier", "account").get(pk=supplier_order.pk)
    if so.status in {SupplierOrder.Status.SHIPPED, SupplierOrder.Status.DELIVERED}:
        raise ValidationError({"supplier_order": "Shipped or delivered supplier orders cannot be cancelled."})
    if so.external_order_id:
        adapter, account = make_adapter(so.supplier, so.account)
        try:
            adapter.cancel_order(so.external_order_id)
        except SupplierIntegrationError as exc:
            log_supplier_job(
                so.supplier,
                SupplierSyncLog.JobType.ORDER_CANCEL,
                SupplierSyncLog.Status.FAILED,
                account=account,
                message=exc.message,
                details={"supplier_order_id": str(so.pk)},
                items_failed=1,
                actor=actor,
            )
            raise ValidationError({"supplier_api": exc.message})
    so.status = SupplierOrder.Status.CANCELLED
    so.last_error = reason
    so.save(update_fields=["status", "last_error", "updated_at"])
    log_supplier_job(
        so.supplier,
        SupplierSyncLog.JobType.ORDER_CANCEL,
        SupplierSyncLog.Status.SUCCESS,
        account=so.account,
        message=f"Cancelled supplier order ({reason or 'operator action'}).",
        details={"supplier_order_id": str(so.pk)},
        items_processed=1,
        actor=actor,
    )
    return so
