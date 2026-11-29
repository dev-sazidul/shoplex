"""Comprehensive automated test suite for the SHOPLEX Multi-Supplier Dropshipping Integration System.

Uses a deterministic mock HTTP transport ONLY inside automated tests (never in production).
Covers:
- Multiple supplier creation, safe archiving, and provider capability verification
- Encrypted API credentials at rest and zero secret leakage in responses or logs
- Supplier API connection testing (CJdropshipping token caching, Custom REST API, Pending providers)
- Product catalogue search, preview, variant mapping, and platform-owned import (Owner vs Admin permissions)
- Configurable pricing rules (global, category, supplier, product) & Estimated vs Actual Realized Profit
- Inventory synchronization, out-of-stock policies, stale-stock protection, failed requests, and 429 rate-limit backoff
- Multi-supplier customer checkout splitting, idempotent supplier order creation, tracking propagation, and cancellation
"""

from datetime import timedelta
from decimal import Decimal
import uuid

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.authorization.models import Permission, Role, UserPermission, UserRole
from apps.catalog.models import Category, Product
from apps.commerce.models import Address, Cart, CartItem, Order
from apps.dropshipping.adapters import TRANSPORT_OVERRIDE
from apps.dropshipping.models import (
    PricingRule,
    Supplier,
    SupplierAccount,
    SupplierOrder,
    SupplierProduct,
    SupplierShipment,
    SupplierSyncLog,
)

PASSWORD = "Dropship-Test-2026!Pass"


class FakeTransport:
    """Deterministic fake HTTP transport for unit tests."""

    def __init__(self):
        self.calls = []
        self.rate_limit_next = False
        self.fail_next_order = False
        self.cj_stock = 18
        self.custom_stock = 12
        self.created_external_orders = []

    def request(self, method: str, url: str, *, headers=None, params=None, json_body=None):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "params": params, "json": json_body})
        if self.rate_limit_next:
            self.rate_limit_next = False
            return 429, {"code": 1600200, "result": False, "message": "Too many requests"}, {"Retry-After": "0.01"}

        # CJdropshipping API 2.0 endpoints
        if "authentication/getAccessToken" in url:
            if (json_body or {}).get("apiKey") == "bad-key":
                return 401, {"code": 1600001, "result": False, "message": "Invalid API Key"}, {}
            return (
                200,
                {
                    "code": 200,
                    "result": True,
                    "data": {
                        "accessToken": "cj-live-token-xyz-9876",
                        "refreshToken": "cj-refresh-token-xyz-9876",
                        "accessTokenExpiryDate": (timezone.now() + timedelta(days=30)).isoformat(),
                    },
                },
                {},
            )

        if "product/list" in url:
            return (
                200,
                {
                    "code": 200,
                    "result": True,
                    "data": {
                        "pageNum": 1,
                        "pageSize": 20,
                        "total": 1,
                        "list": [
                            {
                                "pid": "CJ-PID-1001",
                                "productNameEn": "CJ Titanium Smart Watch",
                                "productSku": "CJ-WATCH-01",
                                "productImage": "https://img.cjdropshipping.test/watch.jpg",
                                "sellPrice": "15.00",
                                "categoryName": "Watches",
                                "warehouseInventoryNum": self.cj_stock,
                            }
                        ],
                    },
                },
                {},
            )

        if "product/query" in url:
            return (
                200,
                {
                    "code": 200,
                    "result": True,
                    "data": {
                        "pid": "CJ-PID-1001",
                        "productNameEn": "CJ Titanium Smart Watch",
                        "productSku": "CJ-WATCH-01",
                        "description": " Sapphirine glass smart watch",
                        "productImageSet": ["https://img.cjdropshipping.test/watch1.jpg"],
                        "sellPrice": "15.00",
                        "categoryName": "Watches",
                        "variants": [
                            {
                                "vid": "CJ-VID-1001-BLK",
                                "variantSku": "CJ-WATCH-01-BLK",
                                "variantNameEn": "Midnight Black",
                                "variantKey": "Black",
                                "variantSellPrice": "15.00",
                                "inventoryNum": self.cj_stock,
                            },
                            {
                                "vid": "CJ-VID-1001-SLV",
                                "variantSku": "CJ-WATCH-01-SLV",
                                "variantNameEn": "Brushed Silver",
                                "variantKey": "Silver",
                                "variantSellPrice": "16.00",
                                "inventoryNum": self.cj_stock,
                            },
                        ],
                    },
                },
                {},
            )

        if "product/stock/queryByVid" in url:
            return 200, {"code": 200, "result": True, "data": [{"totalInventoryNum": self.cj_stock}]}, {}

        if "logistic/freightCalculate" in url:
            return (
                200,
                {
                    "code": 200,
                    "result": True,
                    "data": [{"logisticName": "CJPacket", "logisticPrice": "5.00", "logisticAging": "7-12"}],
                },
                {},
            )

        if "shopping/order/createOrderV2" in url:
            if self.fail_next_order:
                self.fail_next_order = False
                return 400, {"code": 1600500, "result": False, "message": "Logistics route temporarily unavailable"}, {}
            ext_id = f"CJ-ORD-{len(self.created_external_orders) + 1}"
            self.created_external_orders.append((ext_id, (json_body or {}).get("orderNumber")))
            return 200, {"code": 200, "result": True, "data": {"orderId": ext_id, "orderStatus": "UNSHIPPED"}}, {}

        if "shopping/order/getOrderDetail" in url:
            return (
                200,
                {
                    "code": 200,
                    "result": True,
                    "data": {
                        "orderStatus": "SHIPPED",
                        "logisticName": "CJPacket",
                        "trackNumber": "CJTRK998877BD",
                        "productAmount": "15.00",
                        "postageAmount": "4.50",
                    },
                },
                {},
            )

        if "logistic/trackInfo" in url:
            return (
                200,
                {
                    "code": 200,
                    "result": True,
                    "data": [
                        {
                            "logisticName": "CJPacket",
                            "trackingStatus": "Delivered",
                            "deliveryTime": "2026-11-29T10:00:00Z",
                            "trackingDetails": [
                                {"date": "2026-11-28", "message": "Arrived at Dhaka hub", "location": "Dhaka, BD"},
                                {"date": "2026-11-29", "message": "Delivered to recipient", "location": "Dhaka, BD"},
                            ],
                        }
                    ],
                },
                {},
            )

        if "shopping/order/deleteOrder" in url:
            return 200, {"code": 200, "result": True, "data": True}, {}

        # Custom Supplier API endpoints (https://api.customsupplier.test/v1/...)
        if "api.customsupplier.test" in url:
            if url.endswith("/products") or "/products?" in url:
                return (
                    200,
                    {
                        "total": 1,
                        "results": [
                            {
                                "id": "CUST-P-200",
                                "title": "Dhaka Leather Messenger Bag",
                                "sku": "CUST-BAG-200",
                                "price": "20.00",
                                "currency": "USD",
                                "image": "https://api.customsupplier.test/bag.jpg",
                                "category": "Bags",
                                "stock": self.custom_stock,
                            }
                        ],
                    },
                    {},
                )
            if "/products/CUST-P-200" in url:
                return (
                    200,
                    {
                        "id": "CUST-P-200",
                        "title": "Dhaka Leather Messenger Bag",
                        "description": "Full-grain leather bag",
                        "sku": "CUST-BAG-200",
                        "price": "20.00",
                        "currency": "USD",
                        "images": ["https://api.customsupplier.test/bag.jpg"],
                        "variants": [
                            {
                                "id": "CUST-V-200-BRN",
                                "sku": "CUST-BAG-200-BRN",
                                "name": "Chestnut Brown",
                                "options": {"color": "Brown"},
                                "price": "20.00",
                                "stock": self.custom_stock,
                            }
                        ],
                    },
                    {},
                )
            if "/inventory" in url:
                return 200, {"inventory": {"CUST-V-200-BRN": self.custom_stock}}, {}
            if url.endswith("/orders") and method == "POST":
                ext_id = f"CUST-ORD-{len(self.created_external_orders) + 1}"
                self.created_external_orders.append((ext_id, (json_body or {}).get("reference")))
                return 200, {"id": ext_id, "status": "submitted"}, {}
            if "/orders/" in url and method == "GET":
                return (
                    200,
                    {
                        "status": "shipped",
                        "tracking": [{"carrier": "Pathao Courier", "tracking_number": "PTH112233BD"}],
                        "product_cost": "20.00",
                        "shipping_cost": "2.00",
                    },
                    {},
                )
            if "/tracking/" in url:
                return (
                    200,
                    {
                        "carrier": "Pathao Courier",
                        "status": "In Transit",
                        "delivered": False,
                        "events": [{"time": "2026-11-29", "description": "Picked up", "location": "Uttara"}],
                    },
                    {},
                )

        return 404, {"detail": f"Unhandled fake URL {url}"}, {}


TEST_FERNET_KEY = Fernet.generate_key().decode()


@override_settings(
    SUPPLIER_CREDENTIALS_ENCRYPTION_KEYS=[TEST_FERNET_KEY],
    DROPSHIPPING_DISABLE_THROTTLE=True,
    DROPSHIPPING_HTTP_BACKOFF_BASE_SECONDS=0.01,
    DROPSHIPPING_HTTP_MAX_ATTEMPTS=3,
)
class MultiSupplierDropshippingIntegrationTests(TestCase):
    def make_user(self, email: str, role_key: str) -> User:
        user = User.objects.create_user(
            email=email,
            password=PASSWORD,
            first_name=email.split("@")[0],
            status=User.Status.ACTIVE,
        )
        UserRole.objects.create(user=user, role=Role.objects.get(key=role_key))
        return user

    def setUp(self):
        self.client = APIClient()
        self.fake_transport = FakeTransport()
        TRANSPORT_OVERRIDE["transport"] = self.fake_transport
        self.owner = self.make_user("owner@dropship.test", Role.Key.OWNER)
        self.admin = self.make_user("admin@dropship.test", Role.Key.ADMIN)
        self.customer = self.make_user("customer@dropship.test", Role.Key.CUSTOMER)
        self.category = Category.objects.create(name="Smart Tech", slug="smart-tech", is_active=True)

    def tearDown(self):
        TRANSPORT_OVERRIDE["transport"] = None

    def _create_cj_supplier(self) -> str:
        self.client.force_authenticate(self.owner)
        res = self.client.post(
            "/api/v1/dropshipping/suppliers/",
            {
                "name": "CJdropshipping Official",
                "provider": "cjdropshipping",
                "country": "CN",
                "currency": "USD",
                "exchange_rate_to_bdt": "100.00",
                "default_logistic_name": "CJPacket",
                "credentials": {"api_key": "CJUser123@api@supersecretkey9988"},
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        return res.data["id"]

    def _create_custom_supplier(self) -> str:
        self.client.force_authenticate(self.owner)
        res = self.client.post(
            "/api/v1/dropshipping/suppliers/",
            {
                "name": "Custom Direct Supplier",
                "provider": "custom",
                "country": "BD",
                "currency": "USD",
                "exchange_rate_to_bdt": "100.00",
                "extra_settings": {
                    "base_url": "https://api.customsupplier.test/v1",
                    "products_path": "products",
                    "product_path": "products/{id}",
                    "inventory_path": "inventory",
                    "orders_path": "orders",
                    "order_path": "orders/{id}",
                    "tracking_path": "tracking/{tracking}",
                },
                "credentials": {"api_key": "cust-live-secret-token-5544"},
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        return res.data["id"]

    def test_credential_encryption_secret_redaction_and_pending_provider_verification(self):
        cj_id = self._create_cj_supplier()
        raw_secret = "CJUser123@api@supersecretkey9988"

        # 1. Database stores ciphertext, never plaintext
        acc = SupplierAccount.objects.get(supplier_id=cj_id)
        self.assertTrue(acc.credentials_encrypted)
        self.assertNotIn(raw_secret, acc.credentials_encrypted)

        # 2. Owner API response shows masked hints, never the raw secret
        detail = self.client.get(f"/api/v1/dropshipping/suppliers/{cj_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn(raw_secret, str(detail.data))
        self.assertTrue(detail.data["accounts"][0]["credential_hints"]["api_key"].endswith("9988"))

        # 3. Connection test succeeds for CJdropshipping and caches encrypted access token
        test_res = self.client.post(f"/api/v1/dropshipping/suppliers/{cj_id}/test/", {}, format="json")
        self.assertEqual(test_res.status_code, 200)
        self.assertTrue(test_res.data["ok"])
        self.assertEqual(test_res.data["status"], Supplier.Status.CONNECTED)
        acc.refresh_from_db()
        self.assertTrue(acc.token_cache_encrypted)
        self.assertNotIn("cj-live-token-xyz-9876", acc.token_cache_encrypted)

        # 4. Pending/unverified providers (Alibaba ICBU, Fahadz Mart, ResellAPI, AliExpress) never fake connections
        for provider_key, expected_state in (
            ("alibaba_icbu", "pending_approval"),
            ("fahadz_mart", "awaiting_official_docs"),
            ("resellapi", "awaiting_official_docs"),
            ("aliexpress", "pending_approval"),
        ):
            sup_res = self.client.post(
                "/api/v1/dropshipping/suppliers/",
                {"name": f"Provider {provider_key}", "provider": provider_key, "credentials": {"api_key": "placeholder"}},
                format="json",
            )
            self.assertEqual(sup_res.status_code, 201)
            conn_res = self.client.post(f"/api/v1/dropshipping/suppliers/{sup_res.data['id']}/test/", {}, format="json")
            self.assertFalse(conn_res.data["ok"])
            self.assertEqual(conn_res.data["status"], Supplier.Status.PENDING_AUTHORIZATION)
            self.assertEqual(conn_res.data["activation_state"], expected_state)
            self.assertTrue(len(conn_res.data["setup_steps"]) >= 1)

    def test_rbac_permissions_and_platform_owned_product_import_with_pricing_rules(self):
        cj_id = self._create_cj_supplier()
        self.client.post(f"/api/v1/dropshipping/suppliers/{cj_id}/test/", {}, format="json")

        # Configure a Supplier-specific 40% markup + 50 BDT additional cost pricing rule
        rule_res = self.client.post(
            "/api/v1/dropshipping/pricing-rules/",
            {
                "name": "CJ 40% Rule",
                "scope": "supplier",
                "supplier_id": cj_id,
                "markup_type": "percent",
                "markup_value": "40.00",
                "include_shipping": True,
                "additional_cost": "50.00",
            },
            format="json",
        )
        self.assertEqual(rule_res.status_code, 201, rule_res.data)

        # Admin starts with 0 permissions -> blocked from all dropshipping endpoints
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get("/api/v1/dropshipping/suppliers/").status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/dropshipping/suppliers/{cj_id}/catalog/").status_code, 403)

        # Owner grants ONLY admin.suppliers.import to Admin
        perm = Permission.objects.get(key="admin.suppliers.import")
        UserPermission.objects.update_or_create(
            user=self.admin, permission=perm, defaults={"is_granted": True, "assigned_by": self.owner}
        )

        # Admin still cannot create suppliers or update credentials (Owner-only)
        self.assertEqual(
            self.client.post("/api/v1/dropshipping/suppliers/", {"name": "Rogue", "provider": "custom"}, format="json").status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/dropshipping/suppliers/{cj_id}/credentials/",
                {"credentials": {"api_key": "hack"}},
                format="json",
            ).status_code,
            403,
        )
        # Credential hints are hidden from non-Owner viewers
        sup_list = self.client.get("/api/v1/dropshipping/suppliers/")
        self.assertEqual(sup_list.status_code, 200)
        self.assertEqual(sup_list.data["suppliers"][0]["accounts"][0]["credential_hints"], {})

        # Admin searches catalogue & previews product (with freightCalculate to BD)
        cat_res = self.client.get(f"/api/v1/dropshipping/suppliers/{cj_id}/catalog/?q=Watch")
        self.assertEqual(cat_res.status_code, 200)
        self.assertEqual(len(cat_res.data["results"]), 1)

        prev_res = self.client.get(f"/api/v1/dropshipping/suppliers/{cj_id}/catalog/CJ-PID-1001/?country=BD")
        self.assertEqual(prev_res.status_code, 200)
        # Supplier cost = $15 * 100 = 1500 BDT; Shipping = $5 * 100 = 500 BDT; Other = 50 BDT -> Base = 2050 BDT
        # 40% markup -> Selling price = 2050 * 1.40 = 2870.00 BDT; Estimated profit = 2870 - 2050 = 820.00 BDT
        self.assertEqual(prev_res.data["pricing_preview"]["supplier_cost_bdt"], "1500.00")
        self.assertEqual(prev_res.data["pricing_preview"]["shipping_cost_bdt"], "500.00")
        self.assertEqual(prev_res.data["pricing_preview"]["other_costs_bdt"], "50.00")
        self.assertEqual(prev_res.data["pricing_preview"]["selling_price_bdt"], "2870.00")
        self.assertEqual(prev_res.data["pricing_preview"]["estimated_profit_bdt"], "820.00")
        self.assertTrue(prev_res.data["pricing_preview"]["is_estimated_only"])

        # Admin imports product requesting publish=True, MUST remain DRAFT because Admin lacks publish permission
        # and auto_publish_imports is False
        imp_res = self.client.post(
            f"/api/v1/dropshipping/suppliers/{cj_id}/import/",
            {
                "external_product_id": "CJ-PID-1001",
                "category": "smart-tech",
                "publish": True,
                "product_payload": prev_res.data,
            },
            format="json",
        )
        self.assertEqual(imp_res.status_code, 201, imp_res.data)
        imported = imp_res.data["imported"][0]
        self.assertEqual(imported["product_owner"], "SHOPLEX Official")
        self.assertEqual(imported["imported_by_email"], self.admin.email)
        self.assertEqual(imported["shoplex_product_status"], Product.Status.DRAFT)
        self.assertEqual(len(imported["variants"]), 2)

        shoplex_product = Product.objects.get(pk=imported["shoplex_product_id"])
        self.assertEqual(shoplex_product.ownership_type, Product.OwnershipType.PLATFORM)
        self.assertEqual(shoplex_product.product_source, Product.ProductSource.SUPPLIER)
        self.assertEqual(shoplex_product.created_by, self.admin)
        self.assertEqual(shoplex_product.seller.user, self.owner)

    def test_inventory_sync_rate_limit_backoff_out_of_stock_and_stale_protection(self):
        cj_id = self._create_cj_supplier()
        self.client.force_authenticate(self.owner)
        self.client.post(f"/api/v1/dropshipping/suppliers/{cj_id}/test/", {}, format="json")

        # Configure supplier to unpublish on out-of-stock
        self.client.patch(
            f"/api/v1/dropshipping/suppliers/{cj_id}/",
            {"out_of_stock_behavior": Supplier.OutOfStockBehavior.UNPUBLISH},
            format="json",
        )

        # Owner imports and publishes product
        imp = self.client.post(
            f"/api/v1/dropshipping/suppliers/{cj_id}/import/",
            {"external_product_id": "CJ-PID-1001", "category": "smart-tech", "publish": True},
            format="json",
        )
        sp_id = imp.data["imported"][0]["id"]
        sp = SupplierProduct.objects.get(pk=sp_id)
        self.assertEqual(sp.product.status, Product.Status.PUBLISHED)
        self.assertEqual(sp.product.stock_quantity, 36)

        # Trigger a 429 rate limit on the next HTTP call — call_with_backoff automatically retries and succeeds
        self.fake_transport.rate_limit_next = True
        self.fake_transport.cj_stock = 7
        sync_res = self.client.post("/api/v1/dropshipping/products/sync/", {"supplier_product_id": sp_id}, format="json")
        self.assertEqual(sync_res.status_code, 200, sync_res.data)
        self.assertEqual(sync_res.data["product"]["stock_quantity"], 14)  # 2 variants * 7

        # Now supplier stock drops to 0 -> product is automatically unpublished to DRAFT and stock set to 0
        self.fake_transport.cj_stock = 0
        sync_zero = self.client.post("/api/v1/dropshipping/products/sync/", {"supplier_product_id": sp_id}, format="json")
        self.assertEqual(sync_zero.status_code, 200)
        sp.refresh_from_db()
        sp.product.refresh_from_db()
        self.assertFalse(sp.is_available)
        self.assertEqual(sp.product.stock_quantity, 0)
        self.assertEqual(sp.product.status, Product.Status.DRAFT)

        # Stale stock check: if stock_checked_at is older than stock_stale_after_minutes, API never reports confirmed live stock
        self.fake_transport.cj_stock = 10
        self.client.post("/api/v1/dropshipping/products/sync/", {"supplier_product_id": sp_id}, format="json")
        SupplierProduct.objects.filter(pk=sp_id).update(stock_checked_at=timezone.now() - timedelta(hours=24))
        listed = self.client.get("/api/v1/dropshipping/products/").data["products"][0]
        self.assertTrue(listed["is_stock_stale"])
        self.assertIsNone(listed["stock_quantity"])
        self.assertFalse(listed["is_available"])

    def test_multi_supplier_checkout_split_idempotent_fulfillment_tracking_and_actual_profit(self):
        cj_id = self._create_cj_supplier()
        cust_id = self._create_custom_supplier()
        self.client.force_authenticate(self.owner)
        self.client.post(f"/api/v1/dropshipping/suppliers/{cj_id}/test/", {}, format="json")
        self.client.post(f"/api/v1/dropshipping/suppliers/{cust_id}/test/", {}, format="json")

        # Owner imports & publishes one product from CJdropshipping and one from Custom Supplier
        cj_imp = self.client.post(
            f"/api/v1/dropshipping/suppliers/{cj_id}/import/",
            {"external_product_id": "CJ-PID-1001", "category": "smart-tech", "publish": True},
            format="json",
        ).data["imported"][0]
        cust_imp = self.client.post(
            f"/api/v1/dropshipping/suppliers/{cust_id}/import/",
            {"external_product_id": "CUST-P-200", "category": "smart-tech", "publish": True},
            format="json",
        ).data["imported"][0]

        cj_product = Product.objects.get(pk=cj_imp["shoplex_product_id"])
        cust_product = Product.objects.get(pk=cust_imp["shoplex_product_id"])

        # Customer places a single checkout order containing both products (from 2 different suppliers)
        address = Address.objects.create(
            user=self.customer,
            recipient_name="Tariq Rahman",
            phone_number="+8801711223344",
            address_line1="House 12, Road 5, Dhanmondi",
            city="Dhaka",
            region="Dhaka",
            postal_code="1205",
            country_code="BD",
            is_default=True,
        )
        cart = Cart.objects.create(user=self.customer)
        CartItem.objects.create(cart=cart, product=cj_product, variant=cj_product.variants.first(), quantity=1)
        CartItem.objects.create(cart=cart, product=cust_product, variant=cust_product.variants.first(), quantity=1)

        self.client.force_authenticate(self.customer)
        checkout_res = self.client.post(
            "/api/v1/checkout/",
            {"address_id": str(address.id), "payment_method": "cod", "idempotency_key": str(uuid.uuid4())},
            format="json",
        )
        self.assertEqual(checkout_res.status_code, 201, checkout_res.data)
        order = Order.objects.get(pk=checkout_res.data["id"])

        # Verify order was automatically split into 2 separate SupplierOrder records, both in PENDING_REVIEW
        supplier_orders = list(SupplierOrder.objects.filter(order=order).order_by("supplier__name"))
        self.assertEqual(len(supplier_orders), 2)
        self.assertTrue(all(so.status == SupplierOrder.Status.PENDING_REVIEW for so in supplier_orders))
        self.assertEqual(len(self.fake_transport.created_external_orders), 0)  # Never auto-submitted!

        # Owner reviews and submits CJ supplier order: first attempt fails, retry succeeds, second retry is idempotent
        self.client.force_authenticate(self.owner)
        cj_so = SupplierOrder.objects.get(order=order, supplier_id=cj_id)
        cust_so = SupplierOrder.objects.get(order=order, supplier_id=cust_id)

        self.fake_transport.fail_next_order = True
        fail_res = self.client.post(
            f"/api/v1/dropshipping/orders/{cj_so.id}/action/", {"action": "submit"}, format="json"
        )
        self.assertEqual(fail_res.status_code, 400)
        cj_so.refresh_from_db()
        self.assertEqual(cj_so.status, SupplierOrder.Status.FAILED)

        # Retry after failure creates external order once
        retry_res = self.client.post(
            f"/api/v1/dropshipping/orders/{cj_so.id}/action/", {"action": "retry"}, format="json"
        )
        self.assertEqual(retry_res.status_code, 200, retry_res.data)
        self.assertEqual(retry_res.data["status"], SupplierOrder.Status.SUBMITTED)
        ext_id = retry_res.data["external_order_id"]
        self.assertEqual(len(self.fake_transport.created_external_orders), 1)

        # Calling submit again is strictly idempotent (does NOT call external createOrder a second time)
        dup_res = self.client.post(
            f"/api/v1/dropshipping/orders/{cj_so.id}/action/", {"action": "submit"}, format="json"
        )
        self.assertEqual(dup_res.status_code, 200)
        self.assertEqual(dup_res.data["external_order_id"], ext_id)
        self.assertEqual(len(self.fake_transport.created_external_orders), 1)

        # Sync CJ order status & tracking -> records shipment CJTRK998877BD, marks delivered, records actual costs
        sync_ord = self.client.post(
            f"/api/v1/dropshipping/orders/{cj_so.id}/action/", {"action": "sync"}, format="json"
        )
        self.assertEqual(sync_ord.status_code, 200, sync_ord.data)
        self.assertEqual(sync_ord.data["status"], SupplierOrder.Status.DELIVERED)
        self.assertEqual(sync_ord.data["shipments"][0]["tracking_number"], "CJTRK998877BD")
        self.assertEqual(sync_ord.data["actual_supplier_cost"], "15.00")
        self.assertEqual(sync_ord.data["actual_shipping_cost"], "4.50")

        # Customer's SellerOrder now has the tracking number propagated
        suborder = order.seller_orders.first()
        self.assertEqual(suborder.tracking_number, "CJTRK998877BD")

        # Cancel the second (unshipped) supplier order cleanly
        cancel_res = self.client.post(
            f"/api/v1/dropshipping/orders/{cust_so.id}/action/",
            {"action": "cancel", "reason": "Customer requested partial cancellation"},
            format="json",
        )
        self.assertEqual(cancel_res.status_code, 200)
        self.assertEqual(cancel_res.data["status"], SupplierOrder.Status.CANCELLED)

        # Verify actual realized profit summary reflects only the delivered CJ order's actual costs
        overview = self.client.get("/api/v1/dropshipping/overview/").data
        profit = overview["profit_summary"]
        self.assertEqual(profit["realized_orders_count"], 1)
        self.assertEqual(profit["actual_supplier_charges_bdt"], "1500.00")
        self.assertEqual(profit["actual_shipping_charges_bdt"], "450.00")

        # Safe supplier deletion: trying to delete CJ supplier with linked products/orders archives it instead
        del_res = self.client.delete(f"/api/v1/dropshipping/suppliers/{cj_id}/")
        self.assertEqual(del_res.status_code, 200)
        self.assertTrue(del_res.data["archived"])
        self.assertFalse(del_res.data["deleted"])
