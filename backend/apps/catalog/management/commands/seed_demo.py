"""Ensures the 5 core portal accounts and supplier adapter definitions exist without any dummy products, brands, sellers, or orders."""

import os
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.models import User
from apps.authorization.models import Role, UserRole
from apps.catalog.models import Category
from apps.commerce.models import ShippingRule
from apps.platform.models import ManagerProfile

DEMO_DOMAIN = "shoplex.local"
DEFAULT_CATEGORIES = [
    ("Electronics", "Phones, audio, computing and smart devices."),
    ("Fashion", "Apparel, footwear and everyday essentials."),
    ("Home & Living", "Furniture, decor and kitchenware."),
    ("Beauty & Care", "Skincare, fragrance and grooming."),
    ("Sports & Outdoors", "Fitness gear and outdoor equipment."),
    ("Watches & Accessories", "Timepieces, bags and leather goods."),
    ("Books & Stationery", "Reading, writing and workspace tools."),
    ("Groceries", "Pantry staples and specialty foods."),
]


class Command(BaseCommand):
    help = "Ensure the 5 core portal login accounts and supplier provider rows exist (with zero dummy products, orders, or sellers)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Allow running when DEBUG is false.")

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("seed_demo is development-only. Set DJANGO_DEBUG=true or pass --force.")
        password = os.getenv("DEMO_PASSWORD", "Shoplex-Demo-2026!")
        with transaction.atomic():
            users = self._ensure_users(password)
            self._ensure_categories()
            ShippingRule.objects.get_or_create(country_code="BD", defaults={"amount": Decimal("60.00"), "is_active": True})
            self._ensure_suppliers(users["owner"])
        self.stdout.write(self.style.SUCCESS("SHOPLEX accounts and supplier definitions verified (0 dummy products/orders)."))
        self._print_accounts(password)

    def _ensure_user(self, local, first, last, password, roles):
        email = f"{local}@{DEMO_DOMAIN}"
        user = User.objects.filter(email=email).first()
        if user is None:
            user = User.objects.create_user(
                email=email,
                password=password,
                first_name=first,
                last_name=last,
                status=User.Status.ACTIVE,
            )
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
        for key in roles:
            UserRole.objects.get_or_create(user=user, role=Role.objects.get(key=key))
        return user

    def _ensure_users(self, password):
        users = {
            "owner": self._ensure_user("owner", "Ariana", "Rahman", password, [Role.Key.OWNER]),
            "admin": self._ensure_user("admin", "Imran", "Hossain", password, [Role.Key.ADMIN]),
            "manager": self._ensure_user("manager", "Nadia", "Karim", password, [Role.Key.MANAGER]),
            "customer": self._ensure_user("customer", "Sara", "Ahmed", password, [Role.Key.CUSTOMER]),
            "seller": self._ensure_user("seller", "Tanvir", "Islam", password, [Role.Key.CUSTOMER, Role.Key.SELLER]),
        }
        ManagerProfile.objects.get_or_create(
            user=users["manager"],
            defaults={
                "title": "Operations Manager",
                "business_unit": "SHOPLEX Operations",
                "created_by": users["owner"],
            },
        )
        return users

    def _ensure_categories(self):
        for index, (name, description) in enumerate(DEFAULT_CATEGORIES):
            Category.objects.get_or_create(
                slug=slugify(name),
                defaults={"name": name, "description": description, "sort_order": index, "is_active": True},
            )

    def _ensure_suppliers(self, owner):
        from apps.dropshipping.adapters import get_adapter_class
        from apps.dropshipping.models import Supplier, SupplierAccount

        default_suppliers = [
            ("CJdropshipping Official", "cjdropshipping", "https://cjdropshipping.com", "CN", "USD", Decimal("120.00"), "CJPacket"),
            ("Alibaba ICBU Dropshipping", "alibaba_icbu", "https://open.alibaba.com", "CN", "USD", Decimal("120.00"), ""),
            ("Fahadz Mart BD", "fahadz_mart", "", "BD", "BDT", Decimal("1.00"), "Pathao Courier"),
            ("ResellAPI Bangladesh", "resellapi", "https://resellapi.com", "BD", "BDT", Decimal("1.00"), ""),
            ("AliExpress Dropshipping", "aliexpress", "https://openservice.aliexpress.com", "CN", "USD", Decimal("120.00"), ""),
        ]
        for name, provider, website, country, currency, rate, logistic in default_suppliers:
            adapter_cls = get_adapter_class(provider)
            initial_status = (
                Supplier.Status.AWAITING_CREDENTIALS
                if adapter_cls.activation_state == "active"
                else Supplier.Status.PENDING_AUTHORIZATION
            )
            sup, _ = Supplier.objects.get_or_create(
                slug=slugify(name),
                defaults={
                    "name": name,
                    "provider": provider,
                    "website": website,
                    "country": country,
                    "currency": currency,
                    "exchange_rate_to_bdt": rate,
                    "status": initial_status,
                    "is_enabled": True,
                    "enabled_capabilities": sorted(adapter_cls.supported_capabilities),
                    "ship_from_country": country,
                    "default_logistic_name": logistic,
                    "created_by": owner,
                },
            )
            SupplierAccount.objects.get_or_create(
                supplier=sup,
                is_default=True,
                defaults={"label": "Primary account", "status": SupplierAccount.Status.AWAITING_CREDENTIALS},
            )

    def _print_accounts(self, password):
        self.stdout.write("\nPortal login accounts (password: %s)" % password)
        for local, portal in [
            ("customer", "Customer  http://localhost:3000"),
            ("seller", "Seller    http://localhost:3001"),
            ("admin", "Admin     http://localhost:3002"),
            ("manager", "Manager   http://localhost:3003"),
            ("owner", "Owner     http://localhost:3004"),
        ]:
            self.stdout.write(f"  {portal}  →  {local}@{DEMO_DOMAIN}")
