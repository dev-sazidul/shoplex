"""Adapter registry. Adding a supplier = write one adapter class and register it here."""

from apps.dropshipping.adapters.base import AdapterContext, SupplierAdapter
from apps.dropshipping.adapters.cj import CJDropshippingAdapter
from apps.dropshipping.adapters.custom import CustomSupplierAdapter
from apps.dropshipping.adapters.pending import AlibabaICBUAdapter, AliExpressAdapter, FahadzMartAdapter, ResellAPIAdapter

ADAPTERS: dict[str, type[SupplierAdapter]] = {
    cls.provider_key: cls
    for cls in (
        CJDropshippingAdapter,
        AlibabaICBUAdapter,
        AliExpressAdapter,
        FahadzMartAdapter,
        ResellAPIAdapter,
        CustomSupplierAdapter,
    )
}

# Tests may inject a fake transport here; production always uses the real HTTP transport.
TRANSPORT_OVERRIDE = {"transport": None}


def get_adapter_class(provider: str) -> type[SupplierAdapter]:
    return ADAPTERS[provider]


def build_adapter(provider: str, context: AdapterContext) -> SupplierAdapter:
    return get_adapter_class(provider)(context, transport=TRANSPORT_OVERRIDE["transport"])


__all__ = ["ADAPTERS", "AdapterContext", "TRANSPORT_OVERRIDE", "build_adapter", "get_adapter_class"]
