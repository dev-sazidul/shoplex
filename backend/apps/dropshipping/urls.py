from django.urls import path

from apps.dropshipping.views import (
    DropshippingOverviewView,
    ImportedProductListView,
    ImportedProductSyncView,
    PricingRuleListCreateView,
    SupplierAccountCredentialsView,
    SupplierCatalogSearchView,
    SupplierConnectionTestView,
    SupplierDetailView,
    SupplierListCreateView,
    SupplierOrderActionView,
    SupplierOrderListView,
    SupplierProductImportView,
    SupplierProductPreviewView,
    SupplierSyncLogListView,
)

urlpatterns = [
    path("dropshipping/overview/", DropshippingOverviewView.as_view(), name="dropshipping-overview"),
    path("dropshipping/suppliers/", SupplierListCreateView.as_view(), name="dropshipping-suppliers"),
    path("dropshipping/suppliers/<uuid:supplier_id>/", SupplierDetailView.as_view(), name="dropshipping-supplier-detail"),
    path(
        "dropshipping/suppliers/<uuid:supplier_id>/credentials/",
        SupplierAccountCredentialsView.as_view(),
        name="dropshipping-supplier-credentials",
    ),
    path(
        "dropshipping/suppliers/<uuid:supplier_id>/test/",
        SupplierConnectionTestView.as_view(),
        name="dropshipping-supplier-test",
    ),
    path(
        "dropshipping/suppliers/<uuid:supplier_id>/catalog/",
        SupplierCatalogSearchView.as_view(),
        name="dropshipping-supplier-catalog",
    ),
    path(
        "dropshipping/suppliers/<uuid:supplier_id>/catalog/<str:external_product_id>/",
        SupplierProductPreviewView.as_view(),
        name="dropshipping-supplier-product-preview",
    ),
    path(
        "dropshipping/suppliers/<uuid:supplier_id>/import/",
        SupplierProductImportView.as_view(),
        name="dropshipping-supplier-import",
    ),
    path("dropshipping/products/", ImportedProductListView.as_view(), name="dropshipping-imported-products"),
    path("dropshipping/products/sync/", ImportedProductSyncView.as_view(), name="dropshipping-products-sync"),
    path("dropshipping/pricing-rules/", PricingRuleListCreateView.as_view(), name="dropshipping-pricing-rules"),
    path("dropshipping/orders/", SupplierOrderListView.as_view(), name="dropshipping-orders"),
    path(
        "dropshipping/orders/<uuid:supplier_order_id>/action/",
        SupplierOrderActionView.as_view(),
        name="dropshipping-order-action",
    ),
    path("dropshipping/logs/", SupplierSyncLogListView.as_view(), name="dropshipping-logs"),
]
