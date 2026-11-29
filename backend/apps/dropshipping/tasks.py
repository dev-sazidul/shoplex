"""Celery background tasks for scheduled and queued supplier product/inventory/tracking synchronization."""

import logging

from celery import shared_task

from apps.dropshipping.models import Supplier, SupplierOrder
from apps.dropshipping.services import (
    submit_supplier_order,
    sync_all_products_for_supplier,
    sync_supplier_order_status,
)

logger = logging.getLogger("shoplex.dropshipping")


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def sync_supplier_catalog_task(self, supplier_id: str, failed_only: bool = False):
    supplier = Supplier.objects.filter(pk=supplier_id, is_enabled=True).first()
    if not supplier:
        return {"status": "skipped", "reason": "supplier_not_found_or_disabled"}
    return sync_all_products_for_supplier(supplier, failed_only=failed_only)


@shared_task(bind=True)
def scheduled_sync_all_suppliers_task(self):
    suppliers = Supplier.objects.filter(is_enabled=True, status=Supplier.Status.CONNECTED)
    summary = {}
    for supplier in suppliers:
        summary[supplier.slug] = sync_all_products_for_supplier(supplier)
    return summary


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def submit_supplier_order_task(self, supplier_order_id: str):
    so = SupplierOrder.objects.filter(pk=supplier_order_id).first()
    if not so:
        return {"status": "not_found"}
    submit_supplier_order(so)
    return {"supplier_order_id": str(so.pk), "status": so.status, "external_order_id": so.external_order_id}


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def sync_supplier_tracking_task(self, supplier_order_id: str):
    so = SupplierOrder.objects.filter(pk=supplier_order_id).exclude(external_order_id="").first()
    if not so:
        return {"status": "skipped"}
    sync_supplier_order_status(so)
    return {"supplier_order_id": str(so.pk), "status": so.status}
