"""Multi-supplier dropshipping data model.

Relationship chain:
    catalog.Product -> Supplier -> SupplierProduct -> SupplierProductVariant -> SupplierOrder(Item) -> SupplierShipment
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.catalog.models import Category, Product, ProductVariant
from apps.commerce.models import Order, OrderItem


class Supplier(models.Model):
    class Provider(models.TextChoices):
        CJDROPSHIPPING = "cjdropshipping", "CJdropshipping"
        ALIBABA_ICBU = "alibaba_icbu", "Alibaba ICBU Dropshipping"
        ALIEXPRESS = "aliexpress", "AliExpress Dropshipping"
        FAHADZ_MART = "fahadz_mart", "Fahadz Mart"
        RESELLAPI = "resellapi", "ResellAPI"
        CUSTOM = "custom", "Custom Supplier API"

    class Status(models.TextChoices):
        AWAITING_CREDENTIALS = "awaiting_credentials", "Awaiting credentials"
        PENDING_AUTHORIZATION = "pending_authorization", "Pending authorization"
        CONNECTED = "connected", "Connected"
        DISCONNECTED = "disconnected", "Disconnected"
        SYNCING = "syncing", "Syncing"
        SYNC_FAILED = "sync_failed", "Sync failed"
        DISABLED = "disabled", "Disabled"
        ARCHIVED = "archived", "Archived"

    class OutOfStockBehavior(models.TextChoices):
        MARK_OUT_OF_STOCK = "mark_out_of_stock", "Set stock to zero (keep listing visible)"
        UNPUBLISH = "unpublish", "Move listing back to draft"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=160)
    slug = models.SlugField(max_length=180, unique=True)
    provider = models.CharField(max_length=24, choices=Provider.choices, db_index=True)
    website = models.URLField(blank=True)
    country = models.CharField(max_length=2, blank=True, help_text="ISO-3166 alpha-2 country code")
    currency = models.CharField(max_length=3, default="USD")
    exchange_rate_to_bdt = models.DecimalField(
        max_digits=12, decimal_places=4, default=Decimal("1.0000"), validators=[MinValueValidator(Decimal("0.0001"))]
    )
    contact_name = models.CharField(max_length=120, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=40, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.AWAITING_CREDENTIALS, db_index=True)
    is_enabled = models.BooleanField(default=True, db_index=True)
    enabled_capabilities = models.JSONField(default=list, blank=True)
    # Owner-controlled behavior. Nothing is auto-published or auto-ordered unless explicitly enabled.
    auto_publish_imports = models.BooleanField(default=False)
    auto_fulfillment_enabled = models.BooleanField(default=False)
    out_of_stock_behavior = models.CharField(
        max_length=20, choices=OutOfStockBehavior.choices, default=OutOfStockBehavior.MARK_OUT_OF_STOCK
    )
    sync_interval_minutes = models.PositiveIntegerField(default=360)
    stock_stale_after_minutes = models.PositiveIntegerField(default=720)
    ship_from_country = models.CharField(max_length=2, blank=True)
    default_logistic_name = models.CharField(max_length=120, blank=True)
    extra_settings = models.JSONField(default=dict, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_successful_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="suppliers_created"
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["provider", "status"]), models.Index(fields=["is_enabled", "status"])]

    def __str__(self):
        return self.name


class SupplierAccount(models.Model):
    """One authorized account/connection for a supplier. Credentials are encrypted and never serialized."""

    class Status(models.TextChoices):
        AWAITING_CREDENTIALS = "awaiting_credentials", "Awaiting credentials"
        PENDING_AUTHORIZATION = "pending_authorization", "Pending authorization"
        CONNECTED = "connected", "Connected"
        DISCONNECTED = "disconnected", "Disconnected"
        FAILED = "failed", "Connection failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name="accounts")
    label = models.CharField(max_length=120, default="Primary account")
    account_identifier = models.CharField(max_length=160, blank=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.AWAITING_CREDENTIALS)
    credentials_encrypted = models.TextField(blank=True)
    credential_hints = models.JSONField(default=dict, blank=True)
    token_cache_encrypted = models.TextField(blank=True)
    token_expires_at = models.DateTimeField(null=True, blank=True)
    credentials_updated_at = models.DateTimeField(null=True, blank=True)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(default=False)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "label"]
        constraints = [
            models.UniqueConstraint(fields=["supplier"], condition=Q(is_default=True), name="uniq_default_supplier_account")
        ]

    @property
    def has_credentials(self):
        return bool(self.credentials_encrypted)


class SupplierProduct(models.Model):
    class SyncStatus(models.TextChoices):
        OK = "ok", "Synchronized"
        PENDING = "pending", "Pending"
        FAILED = "failed", "Sync failed"
        UNAVAILABLE = "unavailable", "Unavailable at supplier"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="products")
    account = models.ForeignKey(SupplierAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="products")
    product = models.OneToOneField(
        Product, null=True, blank=True, on_delete=models.SET_NULL, related_name="supplier_link"
    )
    external_product_id = models.CharField(max_length=160)
    external_sku = models.CharField(max_length=160, blank=True)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    images = models.JSONField(default=list, blank=True)
    supplier_category = models.CharField(max_length=200, blank=True)
    supplier_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    currency = models.CharField(max_length=3, default="USD")
    stock_quantity = models.PositiveIntegerField(null=True, blank=True)
    stock_checked_at = models.DateTimeField(null=True, blank=True)
    shipping_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    shipping_estimate = models.CharField(max_length=120, blank=True)
    is_available = models.BooleanField(default=True)
    sync_status = models.CharField(max_length=16, choices=SyncStatus.choices, default=SyncStatus.PENDING)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_sync_error = models.TextField(blank=True)
    sync_failures = models.PositiveIntegerField(default=0)
    imported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="supplier_imports"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["supplier", "external_product_id"], name="uniq_supplier_external_product")
        ]
        indexes = [models.Index(fields=["supplier", "sync_status"]), models.Index(fields=["last_synced_at"])]


class SupplierProductVariant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier_product = models.ForeignKey(SupplierProduct, on_delete=models.CASCADE, related_name="variants")
    product_variant = models.OneToOneField(
        ProductVariant, null=True, blank=True, on_delete=models.SET_NULL, related_name="supplier_variant_link"
    )
    external_variant_id = models.CharField(max_length=160)
    external_sku = models.CharField(max_length=160, blank=True)
    name = models.CharField(max_length=200)
    options = models.JSONField(default=dict, blank=True)
    supplier_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    stock_quantity = models.PositiveIntegerField(null=True, blank=True)
    stock_checked_at = models.DateTimeField(null=True, blank=True)
    is_available = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["supplier_product", "external_variant_id"], name="uniq_supplier_product_external_variant"
            )
        ]


class PricingRule(models.Model):
    class Scope(models.TextChoices):
        GLOBAL = "global", "Global default"
        SUPPLIER = "supplier", "Supplier-specific"
        CATEGORY = "category", "Category-specific"
        PRODUCT = "product", "Product-specific"

    class MarkupType(models.TextChoices):
        PERCENT = "percent", "Percentage markup"
        FIXED = "fixed", "Fixed profit amount"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120, blank=True)
    scope = models.CharField(max_length=10, choices=Scope.choices, db_index=True)
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.CASCADE, related_name="pricing_rules")
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.CASCADE, related_name="dropship_pricing_rules")
    supplier_product = models.ForeignKey(
        SupplierProduct, null=True, blank=True, on_delete=models.CASCADE, related_name="pricing_rules"
    )
    markup_type = models.CharField(max_length=8, choices=MarkupType.choices, default=MarkupType.PERCENT)
    markup_value = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    fixed_selling_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    include_shipping = models.BooleanField(default=True)
    additional_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    is_active = models.BooleanField(default=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["scope", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(markup_value__gte=0), name="pricing_markup_non_negative"),
            models.CheckConstraint(condition=Q(additional_cost__gte=0), name="pricing_additional_cost_non_negative"),
            models.CheckConstraint(
                condition=Q(fixed_selling_price__isnull=True) | Q(fixed_selling_price__gt=0),
                name="pricing_fixed_price_positive",
            ),
        ]


class SupplierSyncLog(models.Model):
    class JobType(models.TextChoices):
        CONNECTION_TEST = "connection_test", "Connection test"
        CATALOG_SEARCH = "catalog_search", "Catalogue search"
        PRODUCT_IMPORT = "product_import", "Product import"
        PRODUCT_SYNC = "product_sync", "Product & inventory sync"
        ORDER_CREATE = "order_create", "Supplier order creation"
        ORDER_STATUS = "order_status", "Order status sync"
        TRACKING = "tracking", "Shipment tracking sync"
        ORDER_CANCEL = "order_cancel", "Supplier order cancellation"
        CONFIGURATION = "configuration", "Configuration change"

    class Status(models.TextChoices):
        SUCCESS = "success", "Success"
        PARTIAL = "partial", "Partial success"
        FAILED = "failed", "Failed"
        RATE_LIMITED = "rate_limited", "Rate limited"
        SKIPPED = "skipped", "Skipped"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name="sync_logs")
    account = models.ForeignKey(SupplierAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="sync_logs")
    job_type = models.CharField(max_length=20, choices=JobType.choices, db_index=True)
    status = models.CharField(max_length=14, choices=Status.choices, db_index=True)
    message = models.TextField(blank=True)
    details = models.JSONField(default=dict, blank=True)
    attempts = models.PositiveIntegerField(default=1)
    items_processed = models.PositiveIntegerField(default=0)
    items_failed = models.PositiveIntegerField(default=0)
    triggered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    started_at = models.DateTimeField(auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["supplier", "job_type", "started_at"])]


class SupplierOrder(models.Model):
    """Fulfillment order sent (or to be sent) to one supplier for part of a SHOPLEX customer order."""

    class Status(models.TextChoices):
        PENDING_REVIEW = "pending_review", "Pending review"
        APPROVED = "approved", "Approved for submission"
        SUBMITTING = "submitting", "Submitting"
        SUBMITTED = "submitted", "Submitted to supplier"
        FAILED = "failed", "Submission failed"
        PROCESSING = "processing", "Processing at supplier"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"
        REFUNDED = "refunded", "Refunded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="supplier_orders")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    account = models.ForeignKey(SupplierAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING_REVIEW, db_index=True)
    idempotency_key = models.CharField(max_length=80, unique=True)
    external_order_id = models.CharField(max_length=160, blank=True, db_index=True)
    external_status = models.CharField(max_length=80, blank=True)
    currency = models.CharField(max_length=3, default="USD")
    estimated_supplier_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    estimated_shipping_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    actual_supplier_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    actual_shipping_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    actual_costs_recorded_at = models.DateTimeField(null=True, blank=True)
    revenue_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    last_status_sync_at = models.DateTimeField(null=True, blank=True)
    response_snapshot = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["order", "supplier"], name="uniq_order_supplier_fulfillment")]
        indexes = [models.Index(fields=["supplier", "status"])]


class SupplierOrderItem(models.Model):
    supplier_order = models.ForeignKey(SupplierOrder, on_delete=models.CASCADE, related_name="items")
    order_item = models.OneToOneField(OrderItem, on_delete=models.PROTECT, related_name="supplier_fulfillment_item")
    supplier_product = models.ForeignKey(SupplierProduct, on_delete=models.PROTECT, related_name="order_items")
    supplier_variant = models.ForeignKey(
        SupplierProductVariant, null=True, blank=True, on_delete=models.PROTECT, related_name="order_items"
    )
    quantity = models.PositiveIntegerField()
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="supplier_order_item_qty_positive")]


class SupplierShipment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier_order = models.ForeignKey(SupplierOrder, on_delete=models.CASCADE, related_name="shipments")
    carrier = models.CharField(max_length=120, blank=True)
    tracking_number = models.CharField(max_length=160)
    status = models.CharField(max_length=80, blank=True)
    events = models.JSONField(default=list, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["supplier_order", "tracking_number"], name="uniq_supplier_order_tracking")
        ]
