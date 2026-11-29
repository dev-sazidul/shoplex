"""REST API views for Multi-Supplier Dropshipping with backend-enforced Owner/Admin/Manager RBAC and audit logs."""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.authorization.models import Role
from apps.authorization.permissions import user_has_permission
from apps.catalog.models import Category
from apps.commerce.models import Order
from apps.dropshipping.adapters import ADAPTERS, get_adapter_class
from apps.dropshipping.models import (
    PricingRule,
    Supplier,
    SupplierAccount,
    SupplierOrder,
    SupplierProduct,
    SupplierShipment,
    SupplierSyncLog,
)
from apps.dropshipping.services import (
    calculate_actual_profit_summary,
    calculate_pricing_breakdown,
    cancel_supplier_order,
    import_supplier_product,
    is_owner,
    is_stock_stale,
    preview_supplier_product,
    search_supplier_catalog,
    set_account_credentials,
    split_order_to_suppliers,
    submit_supplier_order,
    sync_all_products_for_supplier,
    sync_supplier_order_status,
    sync_supplier_product,
    test_supplier_connection,
)
from apps.platform.audit import record_audit


def _require_owner(user):
    if not is_owner(user):
        raise PermissionDenied("Only the SHOPLEX Owner has authority to perform this supplier action.")


def _require_supplier_permission(user, *permission_keys: str):
    if not (user and user.is_authenticated and user.is_active and user.status == User.Status.ACTIVE):
        raise PermissionDenied("Active authentication is required.")
    if is_owner(user):
        return
    if any(user_has_permission(user, key) for key in permission_keys):
        return
    raise PermissionDenied(f"Missing Owner-delegated permission ({', '.join(permission_keys)}).")


def _serialize_account(account: SupplierAccount, *, include_hints: bool = False) -> dict:
    # Credentials are encrypted at rest and NEVER returned in API responses.
    return {
        "id": str(account.pk),
        "label": account.label,
        "account_identifier": account.account_identifier,
        "is_active": account.is_active,
        "is_default": account.is_default,
        "status": account.status,
        "has_credentials": account.has_credentials,
        "credential_hints": account.credential_hints if include_hints else {},
        "credentials_updated_at": account.credentials_updated_at,
        "last_tested_at": account.last_tested_at,
        "last_test_ok": account.last_test_ok,
        "last_error": account.last_error,
    }


def _serialize_supplier(supplier: Supplier, *, viewer_is_owner: bool = False) -> dict:
    adapter_meta = get_adapter_class(supplier.provider).describe() if supplier.provider in ADAPTERS else {}
    return {
        "id": str(supplier.pk),
        "name": supplier.name,
        "slug": supplier.slug,
        "provider": supplier.provider,
        "provider_display": supplier.get_provider_display(),
        "website": supplier.website,
        "country": supplier.country,
        "currency": supplier.currency,
        "exchange_rate_to_bdt": str(supplier.exchange_rate_to_bdt),
        "contact_name": supplier.contact_name,
        "contact_email": supplier.contact_email,
        "contact_phone": supplier.contact_phone,
        "notes": supplier.notes,
        "status": supplier.status,
        "is_enabled": supplier.is_enabled,
        "enabled_capabilities": supplier.enabled_capabilities,
        "auto_publish_imports": supplier.auto_publish_imports,
        "auto_fulfillment_enabled": supplier.auto_fulfillment_enabled,
        "out_of_stock_behavior": supplier.out_of_stock_behavior,
        "sync_interval_minutes": supplier.sync_interval_minutes,
        "stock_stale_after_minutes": supplier.stock_stale_after_minutes,
        "ship_from_country": supplier.ship_from_country,
        "default_logistic_name": supplier.default_logistic_name,
        "extra_settings": supplier.extra_settings if viewer_is_owner else {},
        "last_sync_at": supplier.last_sync_at,
        "last_successful_sync_at": supplier.last_successful_sync_at,
        "last_error": supplier.last_error,
        "adapter": adapter_meta,
        "accounts": [_serialize_account(a, include_hints=viewer_is_owner) for a in supplier.accounts.all()],
        "imported_products_count": supplier.products.count(),
        "supplier_orders_count": supplier.orders.count(),
        "created_at": supplier.created_at,
    }


def _serialize_supplier_product(sp: SupplierProduct) -> dict:
    pricing = calculate_pricing_breakdown(
        supplier_price=sp.supplier_price,
        shipping_cost=sp.shipping_cost,
        exchange_rate_to_bdt=sp.supplier.exchange_rate_to_bdt,
        supplier=sp.supplier,
        category=sp.product.category if sp.product else None,
        supplier_product=sp,
    )
    stale = is_stock_stale(sp)
    return {
        "id": str(sp.pk),
        "supplier_id": str(sp.supplier_id),
        "supplier_name": sp.supplier.name,
        "supplier_provider": sp.supplier.provider,
        "external_product_id": sp.external_product_id,
        "external_sku": sp.external_sku,
        "title": sp.title,
        "description": sp.description,
        "images": sp.images,
        "supplier_category": sp.supplier_category,
        "supplier_price": str(sp.supplier_price),
        "currency": sp.currency,
        "shipping_cost": str(sp.shipping_cost) if sp.shipping_cost is not None else None,
        "shipping_estimate": sp.shipping_estimate,
        "stock_quantity": sp.stock_quantity if not stale else None,
        "raw_stock_quantity": sp.stock_quantity,
        "is_stock_stale": stale,
        "stock_checked_at": sp.stock_checked_at,
        "is_available": sp.is_available and not stale,
        "sync_status": sp.sync_status,
        "last_synced_at": sp.last_synced_at,
        "last_sync_error": sp.last_sync_error,
        "sync_failures": sp.sync_failures,
        "shoplex_product_id": str(sp.product_id) if sp.product_id else None,
        "shoplex_product_slug": sp.product.slug if sp.product else None,
        "shoplex_product_status": sp.product.status if sp.product else None,
        "shoplex_selling_price_bdt": str(sp.product.price) if sp.product else pricing["selling_price_bdt"],
        "product_owner": sp.product.seller.business_name if sp.product else "SHOPLEX Official",
        "imported_by_email": sp.imported_by.email if sp.imported_by else None,
        "pricing_breakdown": pricing,
        "variants": [
            {
                "id": str(v.pk),
                "external_variant_id": v.external_variant_id,
                "external_sku": v.external_sku,
                "name": v.name,
                "options": v.options,
                "supplier_price": str(v.supplier_price),
                "stock_quantity": v.stock_quantity if not stale else None,
                "is_available": v.is_available and not stale,
                "product_variant_id": str(v.product_variant_id) if v.product_variant_id else None,
            }
            for v in sp.variants.all()
        ],
    }


def _serialize_supplier_order(so: SupplierOrder, *, include_financials: bool = False) -> dict:
    payload = {
        "id": str(so.pk),
        "order_id": str(so.order_id),
        "order_number": so.order.order_number,
        "customer_email": so.order.customer.email,
        "order_status": so.order.status,
        "supplier_id": str(so.supplier_id),
        "supplier_name": so.supplier.name,
        "supplier_provider": so.supplier.provider,
        "status": so.status,
        "idempotency_key": so.idempotency_key,
        "external_order_id": so.external_order_id,
        "external_status": so.external_status,
        "currency": so.currency,
        "attempts": so.attempts,
        "last_error": so.last_error,
        "submitted_at": so.submitted_at,
        "last_status_sync_at": so.last_status_sync_at,
        "created_at": so.created_at,
        "items": [
            {
                "product_name": item.order_item.product_name,
                "external_product_id": item.supplier_product.external_product_id,
                "external_variant_id": item.supplier_variant.external_variant_id if item.supplier_variant else "",
                "quantity": item.quantity,
                "unit_cost": str(item.unit_cost) if include_financials else None,
            }
            for item in so.items.select_related("order_item", "supplier_product", "supplier_variant")
        ],
        "shipments": [
            {
                "id": str(s.pk),
                "carrier": s.carrier,
                "tracking_number": s.tracking_number,
                "status": s.status,
                "events": s.events,
                "last_checked_at": s.last_checked_at,
                "delivered_at": s.delivered_at,
            }
            for s in so.shipments.all()
        ],
    }
    if include_financials:
        payload.update(
            {
                "estimated_supplier_cost": str(so.estimated_supplier_cost),
                "estimated_shipping_cost": str(so.estimated_shipping_cost),
                "actual_supplier_cost": str(so.actual_supplier_cost) if so.actual_supplier_cost is not None else None,
                "actual_shipping_cost": str(so.actual_shipping_cost) if so.actual_shipping_cost is not None else None,
                "revenue_amount_bdt": str(so.revenue_amount),
            }
        )
    return payload


class DropshippingOverviewView(APIView):
    """Centralized Dropshipping Dashboard summary, provider catalog, and status counts."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: dict})
    def get(self, request):
        _require_supplier_permission(
            request.user,
            "admin.suppliers.manage",
            "admin.suppliers.import",
            "admin.orders.manage",
            "manager.analytics.business",
            "manager.reports.products",
        )
        viewer_is_owner = is_owner(request.user)
        can_view_finance = viewer_is_owner or user_has_permission(request.user, "admin.finance.reports")
        suppliers = Supplier.objects.exclude(status=Supplier.Status.ARCHIVED).prefetch_related("accounts")

        status_counts = {}
        for key, _ in Supplier.Status.choices:
            status_counts[key] = suppliers.filter(status=key).count()

        response = {
            "providers": [cls.describe() for cls in ADAPTERS.values()],
            "summary": {
                "total_suppliers": suppliers.count(),
                "connected_suppliers": suppliers.filter(status=Supplier.Status.CONNECTED, is_enabled=True).count(),
                "status_counts": status_counts,
                "imported_products_count": SupplierProduct.objects.count(),
                "published_imported_products_count": SupplierProduct.objects.filter(
                    product__status="published"
                ).count(),
                "pending_fulfillment_orders": SupplierOrder.objects.filter(
                    status__in=[SupplierOrder.Status.PENDING_REVIEW, SupplierOrder.Status.FAILED]
                ).count(),
                "active_shipments_count": SupplierShipment.objects.count(),
            },
            "suppliers": [_serialize_supplier(s, viewer_is_owner=viewer_is_owner) for s in suppliers],
        }
        if can_view_finance:
            response["profit_summary"] = calculate_actual_profit_summary()
        return Response(response)


class SupplierListCreateView(APIView):
    """List connected/configured suppliers or add a new supplier with default account."""

    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="v1_dropshipping_suppliers_list", responses={200: dict})
    def get(self, request):
        _require_supplier_permission(request.user, "admin.suppliers.manage", "admin.suppliers.import")
        viewer_is_owner = is_owner(request.user)
        include_archived = request.query_params.get("include_archived") == "1" and viewer_is_owner
        qs = Supplier.objects.prefetch_related("accounts").all()
        if not include_archived:
            qs = qs.exclude(status=Supplier.Status.ARCHIVED)
        return Response(
            {
                "suppliers": [_serialize_supplier(s, viewer_is_owner=viewer_is_owner) for s in qs],
                "providers": [cls.describe() for cls in ADAPTERS.values()],
            }
        )

    @extend_schema(request=dict, responses={201: dict})
    @transaction.atomic
    def post(self, request):
        _require_owner(request.user)
        name = str(request.data.get("name", "")).strip()
        provider = str(request.data.get("provider", "")).strip().lower()
        if not name:
            raise ValidationError({"name": "Supplier name is required."})
        if provider not in ADAPTERS:
            raise ValidationError({"provider": f"Provider must be one of: {', '.join(ADAPTERS)}."})

        base_slug = slugify(request.data.get("slug") or name)[:160] or provider
        slug = base_slug
        idx = 2
        while Supplier.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{idx}"
            idx += 1

        try:
            rate = Decimal(str(request.data.get("exchange_rate_to_bdt", "120.00")))
        except InvalidOperation:
            raise ValidationError({"exchange_rate_to_bdt": "Enter a valid exchange rate to BDT."})

        adapter_cls = get_adapter_class(provider)
        initial_status = (
            Supplier.Status.AWAITING_CREDENTIALS
            if adapter_cls.activation_state == "active"
            else Supplier.Status.PENDING_AUTHORIZATION
        )
        supplier = Supplier.objects.create(
            name=name[:160],
            slug=slug,
            provider=provider,
            website=str(request.data.get("website", "")).strip(),
            country=str(request.data.get("country", "")).strip().upper()[:2],
            currency=str(request.data.get("currency", "USD")).strip().upper()[:3] or "USD",
            exchange_rate_to_bdt=rate,
            contact_name=str(request.data.get("contact_name", "")).strip()[:120],
            contact_email=str(request.data.get("contact_email", "")).strip(),
            contact_phone=str(request.data.get("contact_phone", "")).strip()[:40],
            notes=str(request.data.get("notes", "")).strip(),
            status=initial_status,
            is_enabled=bool(request.data.get("is_enabled", True)),
            enabled_capabilities=sorted(adapter_cls.supported_capabilities),
            auto_publish_imports=bool(request.data.get("auto_publish_imports", False)),
            auto_fulfillment_enabled=bool(request.data.get("auto_fulfillment_enabled", False)),
            out_of_stock_behavior=str(
                request.data.get("out_of_stock_behavior", Supplier.OutOfStockBehavior.MARK_OUT_OF_STOCK)
            ),
            ship_from_country=str(request.data.get("ship_from_country", "")).strip().upper()[:2],
            default_logistic_name=str(request.data.get("default_logistic_name", "")).strip()[:120],
            extra_settings=request.data.get("extra_settings") if isinstance(request.data.get("extra_settings"), dict) else {},
            created_by=request.user,
        )
        account = SupplierAccount.objects.create(
            supplier=supplier,
            label=str(request.data.get("account_label", "Primary account")).strip()[:120] or "Primary account",
            account_identifier=str(request.data.get("account_identifier", "")).strip()[:160],
            is_default=True,
            status=SupplierAccount.Status.AWAITING_CREDENTIALS,
        )
        if isinstance(request.data.get("credentials"), dict) and request.data["credentials"]:
            set_account_credentials(account, request.data["credentials"], actor=request.user)

        record_audit(
            request,
            "dropshipping.supplier_created",
            resource_type="supplier",
            resource_id=supplier.pk,
            metadata={"name": supplier.name, "provider": supplier.provider},
        )
        return Response(_serialize_supplier(supplier, viewer_is_owner=True), status=status.HTTP_201_CREATED)


class SupplierDetailView(APIView):
    """Edit supplier settings, enable/disable, or safely archive/delete a supplier."""

    permission_classes = [IsAuthenticated]

    def _get(self, supplier_id) -> Supplier:
        try:
            return Supplier.objects.prefetch_related("accounts").get(pk=supplier_id)
        except (Supplier.DoesNotExist, ValueError):
            raise NotFound("Supplier not found.")

    @extend_schema(responses={200: dict})
    def get(self, request, supplier_id):
        _require_supplier_permission(request.user, "admin.suppliers.manage", "admin.suppliers.import")
        supplier = self._get(supplier_id)
        return Response(_serialize_supplier(supplier, viewer_is_owner=is_owner(request.user)))

    @extend_schema(request=dict, responses={200: dict})
    @transaction.atomic
    def patch(self, request, supplier_id):
        _require_supplier_permission(request.user, "admin.suppliers.manage")
        supplier = self._get(supplier_id)
        viewer_is_owner = is_owner(request.user)

        for field in (
            "name",
            "website",
            "country",
            "currency",
            "contact_name",
            "contact_email",
            "contact_phone",
            "notes",
            "out_of_stock_behavior",
            "ship_from_country",
            "default_logistic_name",
        ):
            if field in request.data:
                val = str(request.data[field] or "").strip()
                if field in {"country", "currency", "ship_from_country"}:
                    val = val.upper()
                setattr(supplier, field, val)

        if "exchange_rate_to_bdt" in request.data:
            supplier.exchange_rate_to_bdt = Decimal(str(request.data["exchange_rate_to_bdt"]))
        if "sync_interval_minutes" in request.data:
            supplier.sync_interval_minutes = max(15, int(request.data["sync_interval_minutes"]))
        if "stock_stale_after_minutes" in request.data:
            supplier.stock_stale_after_minutes = max(15, int(request.data["stock_stale_after_minutes"]))

        if "is_enabled" in request.data:
            supplier.is_enabled = bool(request.data["is_enabled"])
            if not supplier.is_enabled:
                supplier.status = Supplier.Status.DISABLED
            elif supplier.status == Supplier.Status.DISABLED:
                default_acc = supplier.accounts.filter(is_default=True).first()
                supplier.status = (
                    Supplier.Status.CONNECTED
                    if default_acc and default_acc.last_test_ok
                    else Supplier.Status.AWAITING_CREDENTIALS
                )

        if "enabled_capabilities" in request.data and isinstance(request.data["enabled_capabilities"], list):
            adapter_cls = get_adapter_class(supplier.provider)
            supplier.enabled_capabilities = [
                c for c in request.data["enabled_capabilities"] if c in adapter_cls.supported_capabilities
            ]

        # Owner-only governance flags
        if viewer_is_owner:
            if "auto_publish_imports" in request.data:
                supplier.auto_publish_imports = bool(request.data["auto_publish_imports"])
            if "auto_fulfillment_enabled" in request.data:
                supplier.auto_fulfillment_enabled = bool(request.data["auto_fulfillment_enabled"])
            if "extra_settings" in request.data and isinstance(request.data["extra_settings"], dict):
                supplier.extra_settings = request.data["extra_settings"]

        supplier.save()
        record_audit(
            request,
            "dropshipping.supplier_updated",
            resource_type="supplier",
            resource_id=supplier.pk,
            metadata={"name": supplier.name, "is_enabled": supplier.is_enabled, "status": supplier.status},
        )
        return Response(_serialize_supplier(supplier, viewer_is_owner=viewer_is_owner))

    @extend_schema(responses={200: dict})
    @transaction.atomic
    def delete(self, request, supplier_id):
        _require_owner(request.user)
        supplier = self._get(supplier_id)
        if supplier.products.exists() or supplier.orders.exists():
            supplier.is_enabled = False
            supplier.status = Supplier.Status.ARCHIVED
            supplier.archived_at = timezone.now()
            supplier.save(update_fields=["is_enabled", "status", "archived_at", "updated_at"])
            record_audit(
                request,
                "dropshipping.supplier_archived",
                resource_type="supplier",
                resource_id=supplier.pk,
                metadata={"name": supplier.name},
            )
            return Response({"archived": True, "deleted": False, "supplier": _serialize_supplier(supplier, viewer_is_owner=True)})
        supplier_name = supplier.name
        supplier_pk = str(supplier.pk)
        supplier.delete()
        record_audit(
            request,
            "dropshipping.supplier_deleted",
            resource_type="supplier",
            resource_id=supplier_pk,
            metadata={"name": supplier_name},
        )
        return Response({"archived": False, "deleted": True})


class SupplierAccountCredentialsView(APIView):
    """Owner-only endpoint to add/update supplier accounts and encrypted API credentials."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=dict, responses={200: dict})
    @transaction.atomic
    def post(self, request, supplier_id):
        _require_owner(request.user)
        try:
            supplier = Supplier.objects.get(pk=supplier_id)
        except (Supplier.DoesNotExist, ValueError):
            raise NotFound("Supplier not found.")

        account_id = request.data.get("account_id")
        if account_id:
            account = supplier.accounts.filter(pk=account_id).first()
            if not account:
                raise NotFound("Supplier account not found.")
        else:
            label = str(request.data.get("label", "")).strip() or "Primary account"
            is_default = bool(request.data.get("is_default", not supplier.accounts.filter(is_default=True).exists()))
            if is_default:
                supplier.accounts.filter(is_default=True).update(is_default=False)
            account = SupplierAccount.objects.create(
                supplier=supplier,
                label=label[:120],
                account_identifier=str(request.data.get("account_identifier", "")).strip()[:160],
                is_default=is_default,
            )

        if "label" in request.data and str(request.data["label"]).strip():
            account.label = str(request.data["label"]).strip()[:120]
        if "account_identifier" in request.data:
            account.account_identifier = str(request.data["account_identifier"]).strip()[:160]
        if request.data.get("is_default") is True and not account.is_default:
            supplier.accounts.filter(is_default=True).update(is_default=False)
            account.is_default = True
        account.save()

        credentials = request.data.get("credentials")
        if isinstance(credentials, dict) and credentials:
            set_account_credentials(account, credentials, actor=request.user)
            adapter_cls = get_adapter_class(supplier.provider)
            if adapter_cls.activation_state == "active":
                test_supplier_connection(supplier, account=account, actor=request.user)

        record_audit(
            request,
            "dropshipping.credentials_updated",
            resource_type="supplier_account",
            resource_id=account.pk,
            metadata={"supplier": supplier.name, "account_label": account.label},
        )
        return Response(_serialize_supplier(supplier, viewer_is_owner=True))


class SupplierConnectionTestView(APIView):
    """Test supplier API connectivity and record connection status and integration logs."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=dict, responses={200: dict})
    def post(self, request, supplier_id):
        _require_supplier_permission(request.user, "admin.suppliers.manage")
        try:
            supplier = Supplier.objects.prefetch_related("accounts").get(pk=supplier_id)
        except (Supplier.DoesNotExist, ValueError):
            raise NotFound("Supplier not found.")
        account_id = request.data.get("account_id") if isinstance(request.data, dict) else None
        account = supplier.accounts.filter(pk=account_id).first() if account_id else None
        result = test_supplier_connection(supplier, account=account, actor=request.user)
        record_audit(
            request,
            "dropshipping.connection_tested",
            resource_type="supplier",
            resource_id=supplier.pk,
            metadata={"ok": result.get("ok"), "status": result.get("status")},
        )
        return Response({**result, "supplier": _serialize_supplier(supplier, viewer_is_owner=is_owner(request.user))})


class SupplierCatalogSearchView(APIView):
    """Browse/search an authorized supplier's product catalogue."""

    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="v1_dropshipping_suppliers_catalog_search", responses={200: dict})
    def get(self, request, supplier_id):
        _require_supplier_permission(request.user, "admin.suppliers.import", "admin.suppliers.manage")
        try:
            supplier = Supplier.objects.get(pk=supplier_id)
        except (Supplier.DoesNotExist, ValueError):
            raise NotFound("Supplier not found.")
        keyword = str(request.query_params.get("q", "")).strip()
        category = str(request.query_params.get("category", "")).strip()
        page = int(request.query_params.get("page", 1) or 1)
        page_size = int(request.query_params.get("page_size", 20) or 20)
        min_p = Decimal(request.query_params["min_price"]) if request.query_params.get("min_price") else None
        max_p = Decimal(request.query_params["max_price"]) if request.query_params.get("max_price") else None
        avail = request.query_params.get("available_only") in {"1", "true", "yes"}
        return Response(
            search_supplier_catalog(
                supplier,
                keyword=keyword,
                page=page,
                page_size=page_size,
                category=category,
                min_price=min_p,
                max_price=max_p,
                available_only=avail,
                actor=request.user,
            )
        )


class SupplierProductPreviewView(APIView):
    """Preview full supplier product details, variants, shipping cost/delivery estimate, and BDT pricing breakdown."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: dict})
    def get(self, request, supplier_id, external_product_id):
        _require_supplier_permission(request.user, "admin.suppliers.import", "admin.suppliers.manage")
        try:
            supplier = Supplier.objects.get(pk=supplier_id)
        except (Supplier.DoesNotExist, ValueError):
            raise NotFound("Supplier not found.")
        dest = str(request.query_params.get("country", "BD")).strip().upper() or "BD"
        return Response(
            preview_supplier_product(supplier, external_product_id, destination_country=dest, actor=request.user)
        )


class SupplierProductImportView(APIView):
    """Import one or multiple supplier products into SHOPLEX as platform-owned products."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=dict, responses={201: dict})
    def post(self, request, supplier_id):
        _require_supplier_permission(request.user, "admin.suppliers.import")
        try:
            supplier = Supplier.objects.get(pk=supplier_id)
        except (Supplier.DoesNotExist, ValueError):
            raise NotFound("Supplier not found.")

        items = request.data.get("items")
        if not isinstance(items, list) or not items:
            items = [request.data]

        imported = []
        for entry in items:
            ext_id = str(entry.get("external_product_id", "")).strip()
            cat_slug = str(entry.get("category") or request.data.get("category") or "").strip()
            if not ext_id or not cat_slug:
                raise ValidationError({"external_product_id": "external_product_id and category slug are required."})
            override_price = (
                Decimal(str(entry["selling_price_bdt"]))
                if entry.get("selling_price_bdt") not in (None, "")
                else None
            )
            sp = import_supplier_product(
                supplier=supplier,
                actor=request.user,
                external_product_id=ext_id,
                category_slug=cat_slug,
                title_override=str(entry.get("title", "")).strip(),
                description_override=str(entry.get("description", "")).strip(),
                images_override=entry.get("images") if isinstance(entry.get("images"), list) else None,
                selling_price_bdt_override=override_price,
                publish_requested=bool(entry.get("publish", False)),
                product_payload=entry.get("product_payload") if isinstance(entry.get("product_payload"), dict) else None,
            )
            imported.append(_serialize_supplier_product(sp))
            record_audit(
                request,
                "dropshipping.product_imported",
                resource_type="supplier_product",
                resource_id=sp.pk,
                metadata={
                    "supplier": supplier.name,
                    "external_product_id": sp.external_product_id,
                    "shoplex_product_id": str(sp.product_id),
                    "status": sp.product.status if sp.product else "draft",
                },
            )
        return Response({"imported": imported, "count": len(imported)}, status=status.HTTP_201_CREATED)


class ImportedProductListView(APIView):
    """List imported supplier products and trigger manual or retry synchronization."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: dict})
    def get(self, request):
        _require_supplier_permission(
            request.user, "admin.suppliers.manage", "admin.suppliers.import", "admin.products.edit"
        )
        qs = SupplierProduct.objects.select_related(
            "supplier", "product__seller", "product__category", "imported_by"
        ).prefetch_related("variants")
        supplier_id = request.query_params.get("supplier_id")
        if supplier_id:
            qs = qs.filter(supplier_id=supplier_id)
        sync_status = request.query_params.get("sync_status")
        if sync_status:
            qs = qs.filter(sync_status=sync_status)
        return Response({"products": [_serialize_supplier_product(sp) for sp in qs[:100]]})


class ImportedProductSyncView(APIView):
    """Manual product & inventory synchronization (single product or all products for a supplier)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=dict, responses={200: dict})
    def post(self, request):
        _require_supplier_permission(request.user, "admin.suppliers.manage", "admin.suppliers.import")
        sp_id = request.data.get("supplier_product_id")
        supplier_id = request.data.get("supplier_id")
        failed_only = bool(request.data.get("failed_only", False))

        if sp_id:
            try:
                sp = SupplierProduct.objects.select_related("supplier", "product__category").get(pk=sp_id)
            except (SupplierProduct.DoesNotExist, ValueError):
                raise NotFound("Imported supplier product not found.")
            sp = sync_supplier_product(sp, actor=request.user)
            record_audit(
                request,
                "dropshipping.product_synced",
                resource_type="supplier_product",
                resource_id=sp.pk,
                metadata={"stock_quantity": sp.stock_quantity, "sync_status": sp.sync_status},
            )
            return Response({"product": _serialize_supplier_product(sp)})

        if supplier_id:
            try:
                supplier = Supplier.objects.get(pk=supplier_id)
            except (Supplier.DoesNotExist, ValueError):
                raise NotFound("Supplier not found.")
            summary = sync_all_products_for_supplier(supplier, failed_only=failed_only, actor=request.user)
            record_audit(
                request,
                "dropshipping.supplier_batch_synced",
                resource_type="supplier",
                resource_id=supplier.pk,
                metadata=summary,
            )
            return Response(summary)

        raise ValidationError({"detail": "Provide either 'supplier_product_id' or 'supplier_id'."})


class PricingRuleListCreateView(APIView):
    """Owner-configured dropshipping pricing rules and live profit calculator."""

    permission_classes = [IsAuthenticated]

    def _serialize_rule(self, r: PricingRule) -> dict:
        return {
            "id": str(r.pk),
            "name": r.name,
            "scope": r.scope,
            "supplier_id": str(r.supplier_id) if r.supplier_id else None,
            "supplier_name": r.supplier.name if r.supplier else None,
            "category_slug": r.category.slug if r.category else None,
            "category_name": r.category.name if r.category else None,
            "supplier_product_id": str(r.supplier_product_id) if r.supplier_product_id else None,
            "supplier_product_title": r.supplier_product.title if r.supplier_product else None,
            "markup_type": r.markup_type,
            "markup_value": str(r.markup_value),
            "fixed_selling_price": str(r.fixed_selling_price) if r.fixed_selling_price is not None else None,
            "include_shipping": r.include_shipping,
            "additional_cost": str(r.additional_cost),
            "is_active": r.is_active,
            "created_at": r.created_at,
        }

    @extend_schema(responses={200: dict})
    def get(self, request):
        _require_supplier_permission(request.user, "admin.suppliers.manage", "admin.finance.reports")
        rules = PricingRule.objects.select_related("supplier", "category", "supplier_product").all()
        data = {"rules": [self._serialize_rule(r) for r in rules]}
        if is_owner(request.user) or user_has_permission(request.user, "admin.finance.reports"):
            data["profit_summary"] = calculate_actual_profit_summary()
        return Response(data)

    @extend_schema(request=dict, responses={201: dict})
    @transaction.atomic
    def post(self, request):
        _require_owner(request.user)
        scope = str(request.data.get("scope", PricingRule.Scope.GLOBAL)).strip().lower()
        if scope not in dict(PricingRule.Scope.choices):
            raise ValidationError({"scope": "Invalid pricing rule scope."})

        supplier = None
        category = None
        supplier_product = None
        if scope == PricingRule.Scope.SUPPLIER:
            supplier = Supplier.objects.filter(pk=request.data.get("supplier_id")).first()
            if not supplier:
                raise ValidationError({"supplier_id": "Supplier is required for supplier-scoped pricing rules."})
        elif scope == PricingRule.Scope.CATEGORY:
            category = Category.objects.filter(slug=request.data.get("category_slug")).first()
            if not category:
                raise ValidationError({"category_slug": "Category slug is required for category-scoped pricing rules."})
        elif scope == PricingRule.Scope.PRODUCT:
            supplier_product = SupplierProduct.objects.filter(pk=request.data.get("supplier_product_id")).first()
            if not supplier_product:
                raise ValidationError({"supplier_product_id": "Supplier product is required for product-scoped rules."})

        fixed_price_raw = request.data.get("fixed_selling_price")
        rule = PricingRule.objects.create(
            name=str(request.data.get("name", "")).strip()[:120] or f"{scope.title()} pricing rule",
            scope=scope,
            supplier=supplier,
            category=category,
            supplier_product=supplier_product,
            markup_type=str(request.data.get("markup_type", PricingRule.MarkupType.PERCENT)),
            markup_value=Decimal(str(request.data.get("markup_value", "30.00"))),
            fixed_selling_price=Decimal(str(fixed_price_raw)) if fixed_price_raw not in (None, "") else None,
            include_shipping=bool(request.data.get("include_shipping", True)),
            additional_cost=Decimal(str(request.data.get("additional_cost", "0.00"))),
            is_active=True,
            created_by=request.user,
        )
        record_audit(
            request,
            "dropshipping.pricing_rule_created",
            resource_type="pricing_rule",
            resource_id=rule.pk,
            metadata={"scope": rule.scope, "markup_type": rule.markup_type, "markup_value": str(rule.markup_value)},
        )
        return Response(self._serialize_rule(rule), status=status.HTTP_201_CREATED)


class SupplierOrderListView(APIView):
    """List dropshipping fulfillment orders across all suppliers."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: dict})
    def get(self, request):
        _require_supplier_permission(request.user, "admin.orders.manage", "admin.suppliers.manage")
        include_fin = is_owner(request.user) or user_has_permission(request.user, "admin.finance.reports")
        qs = SupplierOrder.objects.select_related("order__customer", "supplier").prefetch_related(
            "items__order_item", "items__supplier_product", "items__supplier_variant", "shipments"
        )
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        supplier_id = request.query_params.get("supplier_id")
        if supplier_id:
            qs = qs.filter(supplier_id=supplier_id)
        return Response({"supplier_orders": [_serialize_supplier_order(so, include_financials=include_fin) for so in qs[:100]]})


class SupplierOrderActionView(APIView):
    """Submit, retry, sync status/tracking, cancel, or record actual supplier costs for a SupplierOrder."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=dict, responses={200: dict})
    def post(self, request, supplier_order_id):
        _require_supplier_permission(request.user, "admin.orders.manage", "admin.suppliers.manage")
        try:
            so = SupplierOrder.objects.select_related("supplier", "order__customer").get(pk=supplier_order_id)
        except (SupplierOrder.DoesNotExist, ValueError):
            raise NotFound("Supplier fulfillment order not found.")

        action = str(request.data.get("action", "")).strip().lower()
        include_fin = is_owner(request.user) or user_has_permission(request.user, "admin.finance.reports")

        if action in {"submit", "retry"}:
            so = submit_supplier_order(
                so, actor=request.user, logistic_name=str(request.data.get("logistic_name", "")).strip()
            )
            record_audit(
                request,
                f"dropshipping.supplier_order_{action}",
                resource_type="supplier_order",
                resource_id=so.pk,
                metadata={"external_order_id": so.external_order_id, "status": so.status},
            )
        elif action == "sync":
            so = sync_supplier_order_status(so, actor=request.user)
            record_audit(
                request,
                "dropshipping.supplier_order_synced",
                resource_type="supplier_order",
                resource_id=so.pk,
                metadata={"status": so.status},
            )
        elif action == "cancel":
            so = cancel_supplier_order(
                so, actor=request.user, reason=str(request.data.get("reason", "Cancelled by operator")).strip()
            )
            record_audit(
                request,
                "dropshipping.supplier_order_cancelled",
                resource_type="supplier_order",
                resource_id=so.pk,
            )
        elif action == "record_actual_costs":
            _require_owner(request.user)
            if "actual_supplier_cost" in request.data and request.data["actual_supplier_cost"] not in (None, ""):
                so.actual_supplier_cost = Decimal(str(request.data["actual_supplier_cost"]))
            if "actual_shipping_cost" in request.data and request.data["actual_shipping_cost"] not in (None, ""):
                so.actual_shipping_cost = Decimal(str(request.data["actual_shipping_cost"]))
            so.actual_costs_recorded_at = timezone.now()
            so.save(update_fields=["actual_supplier_cost", "actual_shipping_cost", "actual_costs_recorded_at", "updated_at"])
            record_audit(
                request,
                "dropshipping.actual_costs_recorded",
                resource_type="supplier_order",
                resource_id=so.pk,
                metadata={
                    "actual_supplier_cost": str(so.actual_supplier_cost),
                    "actual_shipping_cost": str(so.actual_shipping_cost),
                },
            )
        else:
            raise ValidationError({"action": "Action must be 'submit', 'retry', 'sync', 'cancel', or 'record_actual_costs'."})

        return Response(_serialize_supplier_order(so, include_financials=include_fin))


class SupplierSyncLogListView(APIView):
    """Integration & synchronization logs across all suppliers (sanitized of all secrets)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: dict})
    def get(self, request):
        _require_supplier_permission(request.user, "admin.suppliers.manage", "admin.suppliers.import")
        qs = SupplierSyncLog.objects.select_related("supplier", "account", "triggered_by")
        supplier_id = request.query_params.get("supplier_id")
        if supplier_id:
            qs = qs.filter(supplier_id=supplier_id)
        job_type = request.query_params.get("job_type")
        if job_type:
            qs = qs.filter(job_type=job_type)
        return Response(
            {
                "logs": [
                    {
                        "id": str(log.pk),
                        "supplier_id": str(log.supplier_id),
                        "supplier_name": log.supplier.name,
                        "account_label": log.account.label if log.account else "",
                        "job_type": log.job_type,
                        "status": log.status,
                        "message": log.message,
                        "details": log.details,
                        "attempts": log.attempts,
                        "items_processed": log.items_processed,
                        "items_failed": log.items_failed,
                        "triggered_by_email": log.triggered_by.email if log.triggered_by else "system",
                        "started_at": log.started_at,
                        "finished_at": log.finished_at,
                    }
                    for log in qs[:100]
                ]
            }
        )
