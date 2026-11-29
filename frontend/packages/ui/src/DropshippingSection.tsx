"use client";

import { useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  Notification,
  SelectInput,
  StatCard,
  StatusPill,
  TextareaInput,
  TextInput,
} from "./index";

function money(amount: string | number | undefined | null) {
  const num = Number(amount ?? 0);
  return `৳${num.toLocaleString("en-BD", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function statusTone(status: string): "success" | "warning" | "danger" | "info" | "neutral" {
  switch (status) {
    case "connected":
    case "ok":
    case "success":
    case "delivered":
    case "submitted":
      return "success";
    case "syncing":
    case "processing":
    case "shipped":
    case "pending_review":
      return "info";
    case "awaiting_credentials":
    case "pending_authorization":
    case "pending":
    case "rate_limited":
    case "partial":
      return "warning";
    case "sync_failed":
    case "failed":
    case "disconnected":
    case "unavailable":
      return "danger";
    default:
      return "neutral";
  }
}

export interface DropshippingSectionProps {
  apiFetch: (path: string, init?: RequestInit) => Promise<Response>;
  isOwner: boolean;
  canManageSuppliers?: boolean;
  canImportProducts?: boolean;
  canPublishProducts?: boolean;
  canManageOrders?: boolean;
  canViewFinance?: boolean;
}

export function DropshippingSection({
  apiFetch,
  isOwner,
  canManageSuppliers = true,
  canImportProducts = true,
  canPublishProducts = false,
  canManageOrders = true,
  canViewFinance = false,
}: DropshippingSectionProps) {
  const [subView, setSubView] = useState<
    | "overview"
    | "suppliers"
    | "add-supplier"
    | "api-settings"
    | "import"
    | "imported"
    | "sync"
    | "pricing"
    | "orders"
    | "tracking"
    | "logs"
  >("overview");

  const [overview, setOverview] = useState<any>(null);
  const [suppliers, setSuppliers] = useState<any[]>([]);
  const [providers, setProviders] = useState<any[]>([]);
  const [categories, setCategories] = useState<any[]>([]);
  const [importedProducts, setImportedProducts] = useState<any[]>([]);
  const [pricingRules, setPricingRules] = useState<any[]>([]);
  const [profitSummary, setProfitSummary] = useState<any>(null);
  const [supplierOrders, setSupplierOrders] = useState<any[]>([]);
  const [syncLogs, setSyncLogs] = useState<any[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  // Add Supplier state
  const [supName, setSupName] = useState("");
  const [supProvider, setSupProvider] = useState("cjdropshipping");
  const [supWebsite, setSupWebsite] = useState("https://cjdropshipping.com");
  const [supCountry, setSupCountry] = useState("CN");
  const [supCurrency, setSupCurrency] = useState("USD");
  const [supRate, setSupRate] = useState("120.00");
  const [supContact, setSupContact] = useState("");
  const [supEmail, setSupEmail] = useState("");
  const [supLogistic, setSupLogistic] = useState("CJPacket");
  const [supOutOfStock, setSupOutOfStock] = useState("mark_out_of_stock");
  const [customBaseUrl, setCustomBaseUrl] = useState("");
  const [customProductsPath, setCustomProductsPath] = useState("products");
  const [customProductPath, setCustomProductPath] = useState("products/{id}");
  const [customInventoryPath, setCustomInventoryPath] = useState("inventory");
  const [customOrdersPath, setCustomOrdersPath] = useState("orders");
  const [customOrderPath, setCustomOrderPath] = useState("orders/{id}");
  const [customTrackingPath, setCustomTrackingPath] = useState("tracking/{tracking}");

  // Supplier API Credentials state
  const [selectedSupplierId, setSelectedSupplierId] = useState("");
  const [accountLabel, setAccountLabel] = useState("Primary account");
  const [credInputs, setCredInputs] = useState<Record<string, string>>({});

  // Product Import state
  const [searchKeyword, setSearchKeyword] = useState("");
  const [searchCategory, setSearchCategory] = useState("");
  const [searchMinPrice, setSearchMinPrice] = useState("");
  const [searchMaxPrice, setSearchMaxPrice] = useState("");
  const [searchAvailOnly, setSearchAvailOnly] = useState(false);
  const [catalogResults, setCatalogResults] = useState<any[]>([]);
  const [selectedExtIds, setSelectedExtIds] = useState<Record<string, boolean>>({});
  const [previewItem, setPreviewItem] = useState<any>(null);
  const [selectedPreviewImg, setSelectedPreviewImg] = useState("");
  const [editImages, setEditImages] = useState<string[]>([]);
  const [newImageUrl, setNewImageUrl] = useState("");
  const [importCategorySlug, setImportCategorySlug] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editPriceBdt, setEditPriceBdt] = useState("");
  const [publishOnImport, setPublishOnImport] = useState(true);

  // Pricing Rule state
  const [ruleName, setRuleName] = useState("");
  const [ruleScope, setRuleScope] = useState("global");
  const [ruleSupplierId, setRuleSupplierId] = useState("");
  const [ruleCategorySlug, setRuleCategorySlug] = useState("");
  const [ruleMarkupType, setRuleMarkupType] = useState("percent");
  const [ruleMarkupVal, setRuleMarkupVal] = useState("30.00");
  const [ruleFixedPrice, setRuleFixedPrice] = useState("");
  const [ruleIncludeShip, setRuleIncludeShip] = useState(true);
  const [ruleExtraCost, setRuleExtraCost] = useState("0.00");

  // Actual cost recording state for delivered supplier orders
  const [actualCostInputs, setActualCostInputs] = useState<Record<string, { product: string; shipping: string }>>({});

  async function loadDropshippingData() {
    try {
      const calls: Promise<void>[] = [
        apiFetch("/dropshipping/overview/").then(async (res) => {
          if (res.ok) {
            const data = await res.json();
            setOverview(data);
            setSuppliers(data.suppliers ?? []);
            setProviders(data.providers ?? []);
            if (data.profit_summary) setProfitSummary(data.profit_summary);
            if (data.suppliers?.[0]?.id && !selectedSupplierId) {
              setSelectedSupplierId(data.suppliers[0].id);
            }
          }
        }),
        apiFetch("/categories/").then(async (res) => {
          if (res.ok) {
            const data = await res.json();
            const list = data.results ?? data;
            setCategories(list);
            if (list[0]?.slug && !importCategorySlug) {
              setImportCategorySlug(list[0].slug);
              setRuleCategorySlug(list[0].slug);
            }
          }
        }),
      ];

      if (isOwner || canManageSuppliers || canImportProducts) {
        calls.push(
          apiFetch("/dropshipping/products/").then(async (res) => {
            if (res.ok) {
              const data = await res.json();
              setImportedProducts(data.products ?? []);
            }
          }),
          apiFetch("/dropshipping/logs/").then(async (res) => {
            if (res.ok) {
              const data = await res.json();
              setSyncLogs(data.logs ?? []);
            }
          })
        );
      }

      if (isOwner || canManageSuppliers || canViewFinance) {
        calls.push(
          apiFetch("/dropshipping/pricing-rules/").then(async (res) => {
            if (res.ok) {
              const data = await res.json();
              setPricingRules(data.rules ?? []);
              if (data.profit_summary) setProfitSummary(data.profit_summary);
            }
          })
        );
      }

      if (isOwner || canManageOrders || canManageSuppliers) {
        calls.push(
          apiFetch("/dropshipping/orders/").then(async (res) => {
            if (res.ok) {
              const data = await res.json();
              setSupplierOrders(data.supplier_orders ?? []);
            }
          })
        );
      }

      await Promise.all(calls);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load Dropshipping data.");
    }
  }

  useEffect(() => {
    void loadDropshippingData();
  }, []);

  const activeSupplier = suppliers.find((s) => s.id === selectedSupplierId) ?? suppliers[0];
  const selectedProviderMeta = providers.find((p) => p.provider === supProvider);

  async function handleCreateSupplier(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setMessage("");
    const extraSettings =
      supProvider === "custom"
        ? {
            base_url: customBaseUrl,
            products_path: customProductsPath,
            product_path: customProductPath,
            inventory_path: customInventoryPath,
            orders_path: customOrdersPath,
            order_path: customOrderPath,
            tracking_path: customTrackingPath,
          }
        : {};
    const res = await apiFetch("/dropshipping/suppliers/", {
      method: "POST",
      body: JSON.stringify({
        name: supName,
        provider: supProvider,
        website: supWebsite,
        country: supCountry,
        currency: supCurrency,
        exchange_rate_to_bdt: supRate,
        contact_name: supContact,
        contact_email: supEmail,
        default_logistic_name: supLogistic,
        out_of_stock_behavior: supOutOfStock,
        extra_settings: extraSettings,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.detail ?? Object.values(data).flat().join(" ") ?? "Supplier could not be created.");
      return;
    }
    setSupName("");
    setSelectedSupplierId(data.id);
    setMessage(`Supplier "${data.name}" (${data.provider_display}) added. Configure encrypted API credentials to connect.`);
    await loadDropshippingData();
    setSubView("api-settings");
  }

  async function handleToggleSupplier(supplier: any) {
    setError("");
    setMessage("");
    const res = await apiFetch(`/dropshipping/suppliers/${supplier.id}/`, {
      method: "PATCH",
      body: JSON.stringify({ is_enabled: !supplier.is_enabled }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.detail ?? "Supplier status could not be updated.");
      return;
    }
    setMessage(`Supplier "${data.name}" is now ${data.is_enabled ? "enabled" : "disabled"}.`);
    await loadDropshippingData();
  }

  async function handleArchiveOrDeleteSupplier(supplier: any) {
    setError("");
    setMessage("");
    const res = await apiFetch(`/dropshipping/suppliers/${supplier.id}/`, { method: "DELETE" });
    const data = await res.json();
    if (!res.ok) {
      setError(data.detail ?? "Supplier could not be removed.");
      return;
    }
    setMessage(
      data.archived
        ? `Supplier "${supplier.name}" archived safely (linked products/orders preserved).`
        : `Supplier "${supplier.name}" removed.`
    );
    await loadDropshippingData();
  }

  async function handleSaveCredentials(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeSupplier) return;
    setError("");
    setMessage("");
    const hasAnyValue = Object.values(credInputs).some((v) => String(v || "").trim() !== "");
    if (!hasAnyValue) {
      setError("Please paste your API Key into the 'CJ API Key' input field first, then click 'Encrypt & Save Credentials'.");
      return;
    }
    const defaultAccount = activeSupplier.accounts?.[0];
    const res = await apiFetch(`/dropshipping/suppliers/${activeSupplier.id}/credentials/`, {
      method: "POST",
      body: JSON.stringify({
        account_id: defaultAccount?.id,
        label: accountLabel || defaultAccount?.label || "Primary account",
        credentials: credInputs,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.detail ?? Object.values(data).flat().join(" ") ?? "Credentials could not be saved.");
      return;
    }
    setCredInputs({});
    if (data.status === "connected") {
      setMessage(`Encrypted API credentials stored and "${data.name}" is now Connected!`);
    } else if (data.last_error) {
      setError(`Credentials saved, but connection failed: ${data.last_error}`);
    } else {
      setMessage(`Encrypted API credentials stored for "${data.name}". Plaintext secrets are never returned.`);
    }
    await loadDropshippingData();
  }

  async function handleTestConnection(supplierId: string) {
    setError("");
    setMessage("");
    const res = await apiFetch(`/dropshipping/suppliers/${supplierId}/test/`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    const data = await res.json();
    if (data.ok) {
      setMessage(data.message ?? "Supplier connection verified.");
    } else {
      setError(data.message ?? "Connection test did not succeed.");
    }
    await loadDropshippingData();
  }

  async function handleSearchCatalog(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeSupplier) return;
    setError("");
    setMessage("");
    const params = new URLSearchParams();
    if (searchKeyword) params.set("q", searchKeyword);
    if (searchCategory) params.set("category", searchCategory);
    if (searchMinPrice) params.set("min_price", searchMinPrice);
    if (searchMaxPrice) params.set("max_price", searchMaxPrice);
    if (searchAvailOnly) params.set("available_only", "1");
    const res = await apiFetch(`/dropshipping/suppliers/${activeSupplier.id}/catalog/?${params.toString()}`);
    const data = await res.json();
    if (!res.ok) {
      setError(data.supplier_api ?? data.detail ?? "Supplier catalogue search failed.");
      return;
    }
    setCatalogResults(data.results ?? []);
    setSelectedExtIds({});
    setMessage(`Found ${data.results?.length ?? 0} products from ${activeSupplier.name}.`);
  }

  async function handlePreviewProduct(item: any) {
    if (!activeSupplier) return;
    setError("");
    const res = await apiFetch(
      `/dropshipping/suppliers/${activeSupplier.id}/catalog/${encodeURIComponent(item.external_product_id)}/?country=BD`
    );
    const data = await res.json();
    if (!res.ok) {
      setError(data.supplier_api ?? data.detail ?? "Product preview could not be loaded.");
      return;
    }
    const imgs: string[] =
      Array.isArray(data.images) && data.images.length
        ? data.images
        : data.image
          ? [data.image]
          : Array.isArray(item.images) && item.images.length
            ? item.images
            : item.image
              ? [item.image]
              : [];
    setPreviewItem(data);
    setEditImages(imgs);
    setSelectedPreviewImg(imgs[0] ?? "");
    setNewImageUrl("");
    setEditTitle(data.title ?? "");
    setEditDescription(data.description ?? "");
    setEditPriceBdt(data.pricing_preview?.selling_price_bdt ?? "");
    setPublishOnImport(true);
  }

  async function handleImportPreviewed(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeSupplier || !previewItem) return;
    setError("");
    setMessage("");
    const res = await apiFetch(`/dropshipping/suppliers/${activeSupplier.id}/import/`, {
      method: "POST",
      body: JSON.stringify({
        external_product_id: previewItem.external_product_id,
        category: importCategorySlug,
        title: editTitle,
        description: editDescription,
        images: editImages,
        selling_price_bdt: editPriceBdt || undefined,
        publish: publishOnImport,
        product_payload: { ...previewItem, images: editImages },
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.supplier_api ?? data.detail ?? Object.values(data).flat().join(" ") ?? "Product import failed.");
      return;
    }
    const first = data.imported?.[0];
    setPreviewItem(null);
    setMessage(
      `Imported "${first?.title}" into SHOPLEX (Owner: ${first?.product_owner}, Status: ${first?.shoplex_product_status}).`
    );
    await loadDropshippingData();
  }

  async function handleBulkImportSelected() {
    if (!activeSupplier) return;
    const chosen = catalogResults.filter((r) => selectedExtIds[r.external_product_id]);
    if (!chosen.length) {
      setError("Select at least one supplier product to import.");
      return;
    }
    setError("");
    setMessage("");
    const res = await apiFetch(`/dropshipping/suppliers/${activeSupplier.id}/import/`, {
      method: "POST",
      body: JSON.stringify({
        category: importCategorySlug,
        items: chosen.map((item) => ({
          external_product_id: item.external_product_id,
          category: importCategorySlug,
          publish: false,
        })),
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.supplier_api ?? data.detail ?? "Bulk import failed.");
      return;
    }
    setSelectedExtIds({});
    setMessage(`Imported ${data.count} products into SHOPLEX as platform-owned drafts.`);
    await loadDropshippingData();
  }

  async function handleSyncProduct(supplierProductId?: string, failedOnly = false) {
    setError("");
    setMessage("");
    const body = supplierProductId
      ? { supplier_product_id: supplierProductId }
      : { supplier_id: activeSupplier?.id, failed_only: failedOnly };
    const res = await apiFetch("/dropshipping/products/sync/", {
      method: "POST",
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.supplier_api ?? data.detail ?? "Synchronization failed.");
      await loadDropshippingData();
      return;
    }
    setMessage(
      supplierProductId
        ? `Synchronized "${data.product?.title}" (stock: ${data.product?.stock_quantity ?? "unconfirmed"}).`
        : `Batch sync completed: ${data.processed ?? 0} succeeded, ${data.failed ?? 0} failed.`
    );
    await loadDropshippingData();
  }

  async function handleCreatePricingRule(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setMessage("");
    const res = await apiFetch("/dropshipping/pricing-rules/", {
      method: "POST",
      body: JSON.stringify({
        name: ruleName,
        scope: ruleScope,
        supplier_id: ruleScope === "supplier" ? ruleSupplierId || activeSupplier?.id : undefined,
        category_slug: ruleScope === "category" ? ruleCategorySlug : undefined,
        markup_type: ruleMarkupType,
        markup_value: ruleMarkupVal,
        fixed_selling_price: ruleFixedPrice || undefined,
        include_shipping: ruleIncludeShip,
        additional_cost: ruleExtraCost,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.detail ?? Object.values(data).flat().join(" ") ?? "Pricing rule could not be created.");
      return;
    }
    setRuleName("");
    setRuleFixedPrice("");
    setMessage(`Pricing rule "${data.name}" (${data.scope}) saved.`);
    await loadDropshippingData();
  }

  async function handleSupplierOrderAction(
    supplierOrderId: string,
    action: "submit" | "retry" | "sync" | "cancel" | "record_actual_costs"
  ) {
    setError("");
    setMessage("");
    const costInput = actualCostInputs[supplierOrderId];
    const payload: Record<string, unknown> = { action };
    if (action === "record_actual_costs" && costInput) {
      payload.actual_supplier_cost = costInput.product;
      payload.actual_shipping_cost = costInput.shipping;
    }
    const res = await apiFetch(`/dropshipping/orders/${supplierOrderId}/action/`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.supplier_api ?? data.detail ?? Object.values(data).flat().join(" ") ?? "Order action failed.");
      await loadDropshippingData();
      return;
    }
    setMessage(`Supplier fulfillment order (${data.order_number} · ${data.supplier_name}) -> ${data.status}.`);
    await loadDropshippingData();
  }

  const summary = overview?.summary;
  const subTabs: Array<{ id: typeof subView; label: string }> = [
    { id: "overview", label: "Supplier Overview" },
    { id: "suppliers", label: "Connected Suppliers" },
    ...(isOwner ? [{ id: "add-supplier" as const, label: "Add Supplier" }] : []),
    ...(isOwner ? [{ id: "api-settings" as const, label: "Supplier API Settings" }] : []),
    ...(isOwner || canImportProducts
      ? [
          { id: "import" as const, label: "Product Import" },
          { id: "imported" as const, label: "Imported Products" },
        ]
      : []),
    ...(isOwner || canManageSuppliers || canImportProducts
      ? [{ id: "sync" as const, label: "Inventory Synchronization" }]
      : []),
    ...(isOwner || canViewFinance ? [{ id: "pricing" as const, label: "Pricing Rules" }] : []),
    ...(isOwner || canManageOrders || canManageSuppliers
      ? [
          { id: "orders" as const, label: "Supplier Orders" },
          { id: "tracking" as const, label: "Shipment Tracking" },
        ]
      : []),
    { id: "logs", label: "Integration Logs" },
  ];

  return (
    <div style={{ display: "grid", gap: 20 }}>
      {message && (
        <Notification title="Dropshipping operation completed" tone="success">
          {message}
        </Notification>
      )}
      {error && (
        <Notification title="Dropshipping notice" tone="danger">
          {error}
        </Notification>
      )}

      <Card>
        <CardHeader
          title="Multi-Supplier Dropshipping Integration Center"
          subtitle="Centralized adapter-based supplier management, catalog import, pricing rules, inventory synchronization, and split-order fulfillment."
          action={<Badge tone="navy">{summary?.connected_suppliers ?? 0} Connected</Badge>}
        />
        <CardBody>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {subTabs.map((t) => (
              <Button
                key={t.id}
                size="sm"
                variant={subView === t.id ? "primary" : "secondary"}
                onClick={() => setSubView(t.id)}
              >
                {t.label}
              </Button>
            ))}
          </div>
        </CardBody>
      </Card>

      {subView === "overview" && (
        <>
          <div className="lx-stat-grid">
            <StatCard
              tone="navy"
              label="Configured Suppliers"
              value={summary?.total_suppliers ?? 0}
              meta={`${summary?.connected_suppliers ?? 0} actively connected`}
              icon="store"
            />
            <StatCard
              label="Imported Supplier Products"
              value={summary?.imported_products_count ?? 0}
              meta={`${summary?.published_imported_products_count ?? 0} published on storefront`}
              icon="box"
            />
            <StatCard
              tone="gold"
              label="Pending Fulfillment Orders"
              value={summary?.pending_fulfillment_orders ?? 0}
              meta="Awaiting review or retry"
              icon="orders"
            />
            <StatCard
              label="Active Supplier Shipments"
              value={summary?.active_shipments_count ?? 0}
              meta="Synchronized tracking numbers"
              icon="truck"
            />
          </div>

          {profitSummary && (isOwner || canViewFinance) && (
            <Card>
              <CardHeader
                title="Estimated Pipeline vs. Actual Realized Dropshipping Profit"
                subtitle={profitSummary.note}
                action={<Badge tone="gold">Strict Financial Separation</Badge>}
              />
              <CardBody>
                <div className="lx-stat-grid">
                  <StatCard
                    label="Estimated Pipeline Profit"
                    value={money(profitSummary.estimated_pipeline_profit_bdt)}
                    meta={`Est. Revenue ${money(profitSummary.estimated_pipeline_revenue_bdt)} − Est. Cost ${money(
                      profitSummary.estimated_pipeline_cost_bdt
                    )}`}
                    icon="chart"
                  />
                  <StatCard
                    tone="navy"
                    label="Actual Realized Net Profit"
                    value={money(profitSummary.actual_realized_net_profit_bdt)}
                    meta={`${profitSummary.realized_orders_count} delivered orders with verified costs`}
                    icon="wallet"
                  />
                  <StatCard
                    label="Actual Supplier & Shipping Charges"
                    value={money(
                      Number(profitSummary.actual_supplier_charges_bdt) +
                        Number(profitSummary.actual_shipping_charges_bdt)
                    )}
                    meta={`Product ${money(profitSummary.actual_supplier_charges_bdt)} · Shipping ${money(
                      profitSummary.actual_shipping_charges_bdt
                    )}`}
                    icon="box"
                  />
                  <StatCard
                    label="Gateway Fees & Refund Deductions"
                    value={money(
                      Number(profitSummary.actual_payment_fees_bdt) +
                        Number(profitSummary.actual_refund_deductions_bdt)
                    )}
                    meta={`Fees ${money(profitSummary.actual_payment_fees_bdt)} · Refunds ${money(
                      profitSummary.actual_refund_deductions_bdt
                    )}`}
                    icon="refresh"
                  />
                </div>
              </CardBody>
            </Card>
          )}

          <Card>
            <CardHeader
              title="Supported Supplier Providers & API Verification Matrix"
              subtitle="Only officially documented capabilities are enabled. Providers requiring app review or official API docs are clearly marked."
            />
            <CardBody>
              <div style={{ display: "grid", gap: 14 }}>
                {providers.map((p: any) => (
                  <article
                    key={p.provider}
                    style={{
                      padding: 16,
                      border: "1px solid var(--line)",
                      borderRadius: "var(--radius-sm)",
                      display: "grid",
                      gap: 8,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                      <div>
                        <strong style={{ fontSize: 15 }}>{p.display_name}</strong>
                        {p.docs_url && (
                          <a
                            href={p.docs_url}
                            target="_blank"
                            rel="noreferrer"
                            style={{ marginLeft: 10, fontSize: 12, color: "var(--cobalt)" }}
                          >
                            Official Docs ↗
                          </a>
                        )}
                      </div>
                      <StatusPill
                        tone={
                          p.activation_state === "active"
                            ? "success"
                            : p.activation_state === "pending_approval"
                              ? "warning"
                              : "neutral"
                        }
                      >
                        {p.activation_state.replaceAll("_", " ")}
                      </StatusPill>
                    </div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                      {(p.supported_capabilities?.length ? p.supported_capabilities : p.documented_capabilities ?? []).map(
                        (cap: string) => (
                          <Badge key={cap} tone={p.activation_state === "active" ? "indigo" : "slate"}>
                            {cap.replaceAll("_", " ")}
                          </Badge>
                        )
                      )}
                      {!p.supported_capabilities?.length && !p.documented_capabilities?.length && (
                        <span style={{ fontSize: 12, color: "var(--slate)" }}>
                          Awaiting verified official API documentation
                        </span>
                      )}
                    </div>
                    {p.verification_notes?.length > 0 && (
                      <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: 12, color: "var(--slate)" }}>
                        {p.verification_notes.map((note: string, idx: number) => (
                          <li key={idx}>{note}</li>
                        ))}
                      </ul>
                    )}
                  </article>
                ))}
              </div>
            </CardBody>
          </Card>
        </>
      )}

      {subView === "suppliers" && (
        <Card>
          <CardHeader
            title="Connected & Configured Suppliers"
            subtitle="Inspect real-time connection statuses, last successful synchronization, capabilities, and account health."
            action={
              isOwner ? (
                <Button size="sm" onClick={() => setSubView("add-supplier")}>
                  + Add Supplier
                </Button>
              ) : undefined
            }
          />
          <CardBody>
            {suppliers.length ? (
              <div style={{ display: "grid", gap: 16 }}>
                {suppliers.map((sup) => (
                  <article
                    key={sup.id}
                    style={{
                      padding: 18,
                      border: "1px solid var(--line)",
                      borderRadius: "var(--radius-sm)",
                      display: "grid",
                      gap: 10,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                      <div>
                        <strong style={{ fontSize: 16 }}>{sup.name}</strong>
                        <span style={{ marginLeft: 10, fontSize: 12, color: "var(--slate)" }}>
                          {sup.provider_display} · {sup.country || "Global"} · {sup.currency} (1 {sup.currency} = ৳
                          {sup.exchange_rate_to_bdt})
                        </span>
                      </div>
                      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                        <StatusPill tone={statusTone(sup.status)}>{sup.status.replaceAll("_", " ")}</StatusPill>
                        <Button size="sm" variant="secondary" onClick={() => void handleTestConnection(sup.id)}>
                          Test Connection
                        </Button>
                        {isOwner && (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => {
                              setSelectedSupplierId(sup.id);
                              setSubView("api-settings");
                            }}
                          >
                            API Credentials
                          </Button>
                        )}
                        <Button size="sm" variant="secondary" onClick={() => void handleToggleSupplier(sup)}>
                          {sup.is_enabled ? "Disable" : "Enable"}
                        </Button>
                        {isOwner && (
                          <Button size="sm" variant="danger" onClick={() => void handleArchiveOrDeleteSupplier(sup)}>
                            Delete / Archive
                          </Button>
                        )}
                      </div>
                    </div>
                    <div style={{ fontSize: 12, color: "var(--slate)", display: "flex", flexWrap: "wrap", gap: 16 }}>
                      <span>Imported Products: <strong>{sup.imported_products_count}</strong></span>
                      <span>Fulfillment Orders: <strong>{sup.supplier_orders_count}</strong></span>
                      <span>
                        Last Successful Sync:{" "}
                        <strong>
                          {sup.last_successful_sync_at ? new Date(sup.last_successful_sync_at).toLocaleString() : "Never"}
                        </strong>
                      </span>
                      <span>Out-of-Stock Policy: <strong>{sup.out_of_stock_behavior.replaceAll("_", " ")}</strong></span>
                    </div>
                    {sup.last_error && (
                      <p style={{ margin: 0, fontSize: 12, color: "var(--danger, #b91c1c)" }}>
                        <strong>Last Error / Notice:</strong> {sup.last_error}
                      </p>
                    )}
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                      {(sup.enabled_capabilities ?? []).map((c: string) => (
                        <Badge key={c} tone="navy">
                          {c.replaceAll("_", " ")}
                        </Badge>
                      ))}
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <EmptyState title="No suppliers configured yet">
                Add a supplier (such as CJdropshipping or Custom Supplier API) to begin importing products.
              </EmptyState>
            )}
          </CardBody>
        </Card>
      )}

      {subView === "add-supplier" && isOwner && (
        <div className="lx-grid-2">
          <Card>
            <CardHeader
              title="Add New Supplier"
              subtitle="Register a dropshipping provider and configure currency, shipping defaults, and stock policy."
            />
            <CardBody>
              <form onSubmit={handleCreateSupplier} style={{ display: "grid", gap: 12 }}>
                <TextInput
                  label="Supplier Name"
                  required
                  value={supName}
                  onChange={(e) => setSupName(e.target.value)}
                  placeholder="e.g. CJdropshipping Global"
                />
                <SelectInput
                  label="Provider Adapter"
                  value={supProvider}
                  onChange={(e) => setSupProvider(e.target.value)}
                  options={providers.map((p: any) => ({
                    value: p.provider,
                    label: `${p.display_name} (${p.activation_state.replaceAll("_", " ")})`,
                  }))}
                />
                <div className="lx-grid-2">
                  <TextInput
                    label="Country (ISO-2)"
                    maxLength={2}
                    value={supCountry}
                    onChange={(e) => setSupCountry(e.target.value)}
                    placeholder="CN or BD"
                  />
                  <TextInput
                    label="Supplier Currency"
                    maxLength={3}
                    value={supCurrency}
                    onChange={(e) => setSupCurrency(e.target.value)}
                    placeholder="USD or BDT"
                  />
                </div>
                <div className="lx-grid-2">
                  <TextInput
                    label="Exchange Rate to BDT"
                    type="number"
                    step="0.0001"
                    min="0.0001"
                    required
                    value={supRate}
                    onChange={(e) => setSupRate(e.target.value)}
                  />
                  <TextInput
                    label="Default Logistics Method"
                    value={supLogistic}
                    onChange={(e) => setSupLogistic(e.target.value)}
                    placeholder="e.g. CJPacket"
                  />
                </div>
                <SelectInput
                  label="When Supplier Stock Becomes Unavailable"
                  value={supOutOfStock}
                  onChange={(e) => setSupOutOfStock(e.target.value)}
                  options={[
                    { value: "mark_out_of_stock", label: "Mark out of stock (set stock to 0)" },
                    { value: "unpublish", label: "Move SHOPLEX product back to Draft" },
                  ]}
                />
                <div className="lx-grid-2">
                  <TextInput
                    label="Website"
                    value={supWebsite}
                    onChange={(e) => setSupWebsite(e.target.value)}
                    placeholder="https://..."
                  />
                  <TextInput
                    label="Contact Email"
                    type="email"
                    value={supEmail}
                    onChange={(e) => setSupEmail(e.target.value)}
                    placeholder="support@supplier.com"
                  />
                </div>

                {supProvider === "custom" && (
                  <div
                    style={{
                      padding: 12,
                      border: "1px solid var(--line)",
                      borderRadius: "var(--radius-sm)",
                      display: "grid",
                      gap: 10,
                    }}
                  >
                    <strong style={{ fontSize: 13 }}>Custom Supplier REST Endpoint Paths</strong>
                    <TextInput
                      label="HTTPS Base URL"
                      required
                      value={customBaseUrl}
                      onChange={(e) => setCustomBaseUrl(e.target.value)}
                      placeholder="https://api.supplier.com/v1"
                    />
                    <div className="lx-grid-2">
                      <TextInput
                        label="Products List Path"
                        value={customProductsPath}
                        onChange={(e) => setCustomProductsPath(e.target.value)}
                      />
                      <TextInput
                        label="Product Detail Path"
                        value={customProductPath}
                        onChange={(e) => setCustomProductPath(e.target.value)}
                      />
                    </div>
                    <div className="lx-grid-2">
                      <TextInput
                        label="Inventory Path"
                        value={customInventoryPath}
                        onChange={(e) => setCustomInventoryPath(e.target.value)}
                      />
                      <TextInput
                        label="Orders Create Path"
                        value={customOrdersPath}
                        onChange={(e) => setCustomOrdersPath(e.target.value)}
                      />
                    </div>
                    <div className="lx-grid-2">
                      <TextInput
                        label="Order Status Path"
                        value={customOrderPath}
                        onChange={(e) => setCustomOrderPath(e.target.value)}
                      />
                      <TextInput
                        label="Tracking Path"
                        value={customTrackingPath}
                        onChange={(e) => setCustomTrackingPath(e.target.value)}
                      />
                    </div>
                  </div>
                )}

                <Button type="submit">Create Supplier</Button>
              </form>
            </CardBody>
          </Card>

          {selectedProviderMeta && (
            <Card>
              <CardHeader
                title={`${selectedProviderMeta.display_name} — Activation & Setup Guide`}
                subtitle={`Activation State: ${selectedProviderMeta.activation_state.replaceAll("_", " ")}`}
              />
              <CardBody>
                <ol style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 8, fontSize: 13 }}>
                  {(selectedProviderMeta.setup_steps ?? []).map((step: string, idx: number) => (
                    <li key={idx}>{step}</li>
                  ))}
                </ol>
              </CardBody>
            </Card>
          )}
        </div>
      )}

      {subView === "api-settings" && isOwner && (
        <Card>
          <CardHeader
            title="Supplier API Credentials & Multi-Account Encryption"
            subtitle="API secrets are encrypted at rest with Fernet (SUPPLIER_CREDENTIALS_ENCRYPTION_KEYS) and are never returned in API responses."
          />
          <CardBody>
            {suppliers.length ? (
              <div className="lx-grid-2">
                <form onSubmit={handleSaveCredentials} style={{ display: "grid", gap: 12 }}>
                  <SelectInput
                    label="Select Supplier"
                    value={activeSupplier?.id ?? ""}
                    onChange={(e) => {
                      setSelectedSupplierId(e.target.value);
                      setCredInputs({});
                    }}
                    options={suppliers.map((s) => ({
                      value: s.id,
                      label: `${s.name} (${s.provider_display})`,
                    }))}
                  />
                  <TextInput
                    label="Account Label"
                    value={accountLabel}
                    onChange={(e) => setAccountLabel(e.target.value)}
                    placeholder="Primary account"
                  />
                  {(activeSupplier?.adapter?.credential_fields ?? []).map((field: any) => (
                    <TextInput
                      key={field.key}
                      label={`${field.label}${field.required ? " *" : ""}`}
                      type={field.secret ? "password" : "text"}
                      value={credInputs[field.key] ?? ""}
                      onChange={(e) => setCredInputs({ ...credInputs, [field.key]: e.target.value })}
                      placeholder={
                        activeSupplier?.accounts?.[0]?.credential_hints?.[field.key]
                          ? `Stored: ${activeSupplier.accounts[0].credential_hints[field.key]} (enter new to rotate)`
                          : field.help_text || `Enter ${field.label}`
                      }
                    />
                  ))}
                  <div style={{ display: "flex", gap: 10 }}>
                    <Button type="submit">Encrypt &amp; Save Credentials</Button>
                    {activeSupplier && (
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => void handleTestConnection(activeSupplier.id)}
                      >
                        Test Connection Now
                      </Button>
                    )}
                  </div>
                </form>

                {activeSupplier && (
                  <div style={{ display: "grid", gap: 12 }}>
                    <div
                      style={{
                        padding: 16,
                        border: "1px solid var(--line)",
                        borderRadius: "var(--radius-sm)",
                        display: "grid",
                        gap: 8,
                      }}
                    >
                      <strong>{activeSupplier.name} — Connection &amp; Accounts</strong>
                      <div>
                        <StatusPill tone={statusTone(activeSupplier.status)}>
                          {activeSupplier.status.replaceAll("_", " ")}
                        </StatusPill>
                      </div>
                      {(activeSupplier.accounts ?? []).map((acc: any) => (
                        <div key={acc.id} style={{ fontSize: 12, color: "var(--slate)" }}>
                          <div>
                            <strong>{acc.label}</strong> ({acc.status.replaceAll("_", " ")}) · Credentials configured:{" "}
                            <strong>{acc.has_credentials ? "Yes (Encrypted)" : "No"}</strong>
                          </div>
                          {Object.keys(acc.credential_hints ?? {}).length > 0 && (
                            <div>
                              Masked Hints:{" "}
                              <code>
                                {Object.entries(acc.credential_hints)
                                  .map(([k, v]) => `${k}=${v}`)
                                  .join(", ")}
                              </code>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <EmptyState title="Add a supplier first to configure API credentials" />
            )}
          </CardBody>
        </Card>
      )}

      {subView === "import" && (
        <>
          <Card>
            <CardHeader
              title="Browse & Import Supplier Catalogue"
              subtitle="Search authorized supplier catalogues, preview shipping & BDT profit breakdown, and import as platform-owned SHOPLEX products."
            />
            <CardBody>
              {suppliers.length ? (
                <form onSubmit={handleSearchCatalog} style={{ display: "grid", gap: 12 }}>
                  <div className="lx-grid-2">
                    <SelectInput
                      label="Supplier"
                      value={activeSupplier?.id ?? ""}
                      onChange={(e) => setSelectedSupplierId(e.target.value)}
                      options={suppliers.map((s) => ({
                        value: s.id,
                        label: `${s.name} (${s.status.replaceAll("_", " ")})`,
                      }))}
                    />
                    <SelectInput
                      label="Target SHOPLEX Category for Import"
                      value={importCategorySlug}
                      onChange={(e) => setImportCategorySlug(e.target.value)}
                      options={
                        categories.length
                          ? categories.map((c: any) => ({ value: c.slug, label: c.name }))
                          : [{ value: "electronics", label: "Electronics" }]
                      }
                    />
                  </div>
                  <div className="lx-grid-2">
                    <TextInput
                      label="Keyword"
                      value={searchKeyword}
                      onChange={(e) => setSearchKeyword(e.target.value)}
                      placeholder="Search supplier catalogue..."
                    />
                    <TextInput
                      label="Supplier Category ID / Filter"
                      value={searchCategory}
                      onChange={(e) => setSearchCategory(e.target.value)}
                      placeholder="Optional supplier category"
                    />
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
                    <TextInput
                      label="Min Supplier Price"
                      type="number"
                      step="0.01"
                      value={searchMinPrice}
                      onChange={(e) => setSearchMinPrice(e.target.value)}
                    />
                    <TextInput
                      label="Max Supplier Price"
                      type="number"
                      step="0.01"
                      value={searchMaxPrice}
                      onChange={(e) => setSearchMaxPrice(e.target.value)}
                    />
                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, paddingBottom: 10 }}>
                      <input
                        type="checkbox"
                        checked={searchAvailOnly}
                        onChange={(e) => setSearchAvailOnly(e.target.checked)}
                      />
                      In-stock only
                    </label>
                    <Button type="submit">Search Supplier API</Button>
                    {Object.values(selectedExtIds).some(Boolean) && (
                      <Button type="button" variant="secondary" onClick={() => void handleBulkImportSelected()}>
                        Bulk Import Selected ({Object.values(selectedExtIds).filter(Boolean).length}) as Drafts
                      </Button>
                    )}
                  </div>
                </form>
              ) : (
                <EmptyState title="No suppliers configured" />
              )}
            </CardBody>
          </Card>

          {previewItem && (
            <Card>
              <CardHeader
                title={`Product Details & Import Studio: ${previewItem.title}`}
                subtitle={`Supplier: ${previewItem.supplier_name} · External ID: ${previewItem.external_product_id} · SKU: ${previewItem.sku || "—"} · Owner: SHOPLEX Official`}
                action={
                  <Button size="sm" variant="secondary" onClick={() => setPreviewItem(null)}>
                    Close Preview ✕
                  </Button>
                }
              />
              <CardBody>
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "minmax(300px, 400px) 1fr",
                    gap: 24,
                    alignItems: "start",
                  }}
                >
                  {/* Left Column: Product Image Gallery + Specifications + Shipping Quotes */}
                  <div style={{ display: "grid", gap: 16 }}>
                    <div
                      style={{
                        border: "1px solid var(--line, #e2e8f0)",
                        borderRadius: "var(--radius-sm, 12px)",
                        background: "var(--ivory, #faf9f6)",
                        padding: 14,
                        display: "grid",
                        gap: 12,
                      }}
                    >
                      {selectedPreviewImg || editImages[0] ? (
                        <img
                          src={selectedPreviewImg || editImages[0]}
                          alt={editTitle || previewItem.title}
                          style={{
                            width: "100%",
                            height: 320,
                            objectFit: "contain",
                            borderRadius: 8,
                            background: "#ffffff",
                            border: "1px solid var(--line, #e2e8f0)",
                          }}
                        />
                      ) : (
                        <div
                          style={{
                            height: 260,
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "center",
                            background: "#ffffff",
                            borderRadius: 8,
                            color: "var(--slate)",
                            fontSize: 13,
                          }}
                        >
                          No product image available
                        </div>
                      )}

                      {editImages.length > 0 && (
                        <div>
                          <div style={{ fontSize: 11, fontWeight: 600, color: "var(--slate)", marginBottom: 6 }}>
                            Product Gallery ({editImages.length} photos — click to preview, ✕ to remove)
                          </div>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                            {editImages.map((imgUrl, idx) => (
                              <div key={`${imgUrl}-${idx}`} style={{ position: "relative" }}>
                                <img
                                  src={imgUrl}
                                  alt={`Gallery ${idx + 1}`}
                                  onClick={() => setSelectedPreviewImg(imgUrl)}
                                  style={{
                                    width: 58,
                                    height: 58,
                                    objectFit: "cover",
                                    borderRadius: 6,
                                    cursor: "pointer",
                                    border:
                                      (selectedPreviewImg || editImages[0]) === imgUrl
                                        ? "2px solid var(--cobalt, #2563eb)"
                                        : "1px solid var(--line, #e2e8f0)",
                                    background: "#fff",
                                  }}
                                />
                                {editImages.length > 1 && (
                                  <button
                                    type="button"
                                    title="Remove image"
                                    onClick={() => {
                                      const next = editImages.filter((_, i) => i !== idx);
                                      setEditImages(next);
                                      if (selectedPreviewImg === imgUrl) {
                                        setSelectedPreviewImg(next[0] ?? "");
                                      }
                                    }}
                                    style={{
                                      position: "absolute",
                                      top: -5,
                                      right: -5,
                                      width: 18,
                                      height: 18,
                                      borderRadius: "50%",
                                      border: "none",
                                      background: "#0f172a",
                                      color: "#fff",
                                      fontSize: 10,
                                      cursor: "pointer",
                                      lineHeight: "18px",
                                      padding: 0,
                                    }}
                                  >
                                    ✕
                                  </button>
                                )}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      <div style={{ display: "flex", gap: 6 }}>
                        <input
                          className="field__input"
                          style={{ minHeight: 34, fontSize: 12 }}
                          placeholder="Add extra image URL (https://...)"
                          value={newImageUrl}
                          onChange={(e) => setNewImageUrl(e.target.value)}
                        />
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            const url = newImageUrl.trim();
                            if (url.startsWith("http") && !editImages.includes(url)) {
                              const next = [...editImages, url];
                              setEditImages(next);
                              setSelectedPreviewImg(url);
                              setNewImageUrl("");
                            }
                          }}
                        >
                          + Add
                        </Button>
                      </div>
                    </div>

                    {/* Structured Specifications Card */}
                    <div
                      style={{
                        border: "1px solid var(--line, #e2e8f0)",
                        borderRadius: "var(--radius-sm, 10px)",
                        padding: 14,
                        fontSize: 12,
                        display: "grid",
                        gap: 8,
                        background: "#ffffff",
                      }}
                    >
                      <strong style={{ fontSize: 13 }}>Product Specifications</strong>
                      <div style={{ display: "grid", gridTemplateColumns: "120px 1fr", rowGap: 6, columnGap: 10 }}>
                        <span style={{ color: "var(--slate)" }}>Supplier:</span>
                        <strong>{previewItem.supplier_name}</strong>
                        <span style={{ color: "var(--slate)" }}>External PID:</span>
                        <code>{previewItem.external_product_id}</code>
                        <span style={{ color: "var(--slate)" }}>Master SKU:</span>
                        <code>{previewItem.sku || "Auto-generated"}</code>
                        <span style={{ color: "var(--slate)" }}>Supplier Category:</span>
                        <span>{previewItem.category || previewItem.specifications?.category || "General"}</span>
                        {previewItem.specifications?.material && (
                          <>
                            <span style={{ color: "var(--slate)" }}>Material:</span>
                            <span>{previewItem.specifications.material}</span>
                          </>
                        )}
                        {previewItem.specifications?.weight_grams && (
                          <>
                            <span style={{ color: "var(--slate)" }}>Weight:</span>
                            <span>{previewItem.specifications.weight_grams} g</span>
                          </>
                        )}
                        {previewItem.specifications?.packing && (
                          <>
                            <span style={{ color: "var(--slate)" }}>Packaging:</span>
                            <span>{previewItem.specifications.packing}</span>
                          </>
                        )}
                        <span style={{ color: "var(--slate)" }}>Supplier Base Price:</span>
                        <strong>
                          {previewItem.supplier_price_raw || previewItem.supplier_price} {previewItem.currency}
                        </strong>
                        <span style={{ color: "var(--slate)" }}>Total Variants:</span>
                        <strong>{previewItem.variants?.length ?? 0}</strong>
                      </div>
                    </div>

                    {/* Shipping & Delivery Estimates to Bangladesh */}
                    <div
                      style={{
                        border: "1px solid var(--line, #e2e8f0)",
                        borderRadius: "var(--radius-sm, 10px)",
                        padding: 14,
                        fontSize: 12,
                        display: "grid",
                        gap: 8,
                        background: "#ffffff",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <strong style={{ fontSize: 13 }}>Shipping Estimates to Bangladesh (BD)</strong>
                        <Badge tone="indigo">{previewItem.shipping_quotes?.length ?? 0} methods</Badge>
                      </div>
                      {previewItem.shipping_quotes?.length ? (
                        <div style={{ display: "grid", gap: 6 }}>
                          {previewItem.shipping_quotes.slice(0, 4).map((sq: any, idx: number) => (
                            <div
                              key={idx}
                              style={{
                                display: "flex",
                                justifyContent: "space-between",
                                padding: "6px 8px",
                                borderRadius: 6,
                                background: "var(--ivory, #faf9f6)",
                              }}
                            >
                              <span>
                                <strong>{sq.method}</strong> {sq.estimate ? `(${sq.estimate})` : ""}
                              </span>
                              <strong>
                                {sq.cost} {sq.currency}
                              </strong>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <span style={{ color: "var(--slate)" }}>
                          Standard international / supplier shipping rules apply at checkout.
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Right Column: Financial Breakdown, Editable Details & Variants Table */}
                  <form onSubmit={handleImportPreviewed} style={{ display: "grid", gap: 16 }}>
                    {previewItem.pricing_preview && (
                      <div
                        style={{
                          display: "grid",
                          gridTemplateColumns: "repeat(auto-fit, minmax(145px, 1fr))",
                          gap: 10,
                          padding: 14,
                          borderRadius: "var(--radius-sm, 10px)",
                          border: "1px solid var(--line, #e2e8f0)",
                          background: "var(--ivory, #faf9f6)",
                        }}
                      >
                        <div>
                          <span style={{ fontSize: 11, color: "var(--slate)", display: "block" }}>
                            Supplier Cost (BDT)
                          </span>
                          <strong style={{ fontSize: 16 }}>
                            {money(previewItem.pricing_preview.supplier_cost_bdt)}
                          </strong>
                        </div>
                        <div>
                          <span style={{ fontSize: 11, color: "var(--slate)", display: "block" }}>
                            Est. Shipping + Other
                          </span>
                          <strong style={{ fontSize: 16 }}>
                            {money(
                              Number(previewItem.pricing_preview.shipping_cost_bdt) +
                                Number(previewItem.pricing_preview.other_costs_bdt)
                            )}
                          </strong>
                        </div>
                        <div>
                          <span style={{ fontSize: 11, color: "var(--slate)", display: "block" }}>
                            SHOPLEX Selling Price
                          </span>
                          <strong style={{ fontSize: 16, color: "var(--cobalt, #2563eb)" }}>
                            {money(editPriceBdt || previewItem.pricing_preview.selling_price_bdt)}
                          </strong>
                        </div>
                        <div>
                          <span style={{ fontSize: 11, color: "var(--slate)", display: "block" }}>
                            Estimated Profit (BDT)
                          </span>
                          <strong style={{ fontSize: 16, color: "#15803d" }}>
                            {money(
                              (Number(editPriceBdt || previewItem.pricing_preview.selling_price_bdt) || 0) -
                                Number(previewItem.pricing_preview.total_estimated_cost_bdt || 0)
                            )}
                          </strong>
                        </div>
                      </div>
                    )}

                    <div className="lx-grid-2">
                      <TextInput
                        label="SHOPLEX Product Title"
                        required
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                      />
                      <SelectInput
                        label="Target SHOPLEX Category"
                        value={importCategorySlug}
                        onChange={(e) => setImportCategorySlug(e.target.value)}
                        options={
                          categories.length
                            ? categories.map((c: any) => ({ value: c.slug, label: c.name }))
                            : [{ value: "electronics", label: "Electronics" }]
                        }
                      />
                    </div>

                    <div className="lx-grid-2">
                      <TextInput
                        label="Selling Price on SHOPLEX (BDT)"
                        type="number"
                        step="0.01"
                        min="1"
                        value={editPriceBdt}
                        onChange={(e) => setEditPriceBdt(e.target.value)}
                      />
                      <div style={{ fontSize: 12, color: "var(--slate)", alignSelf: "end", paddingBottom: 8 }}>
                        Pricing rule applied: <code>{previewItem.pricing_preview?.rule_applied || "default"}</code>
                      </div>
                    </div>

                    <TextareaInput
                      label="Clean Product Description & Specifications (Editable)"
                      rows={6}
                      required
                      value={editDescription}
                      onChange={(e) => setEditDescription(e.target.value)}
                    />

                    {/* Variants Table with Variant Photos */}
                    {(previewItem.variants?.length ?? 0) > 0 && (
                      <div
                        style={{
                          border: "1px solid var(--line, #e2e8f0)",
                          borderRadius: "var(--radius-sm, 10px)",
                          overflow: "hidden",
                        }}
                      >
                        <div
                          style={{
                            padding: "10px 14px",
                            background: "var(--ivory, #faf9f6)",
                            borderBottom: "1px solid var(--line, #e2e8f0)",
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                          }}
                        >
                          <strong style={{ fontSize: 13 }}>
                            Available Product Variants ({previewItem.variants.length})
                          </strong>
                          <span style={{ fontSize: 11, color: "var(--slate)" }}>
                            Click any variant photo to preview
                          </span>
                        </div>
                        <div className="table-wrap" style={{ maxHeight: 260, overflowY: "auto" }}>
                          <table className="data-table">
                            <thead>
                              <tr>
                                <th>Photo</th>
                                <th>Variant / Option</th>
                                <th>Variant SKU</th>
                                <th>Supplier Cost</th>
                                <th>Stock</th>
                              </tr>
                            </thead>
                            <tbody>
                              {previewItem.variants.map((v: any) => (
                                <tr key={v.external_variant_id}>
                                  <td>
                                    {v.image ? (
                                      <img
                                        src={v.image}
                                        alt={v.name}
                                        onClick={() => setSelectedPreviewImg(v.image)}
                                        style={{
                                          width: 42,
                                          height: 42,
                                          objectFit: "cover",
                                          borderRadius: 6,
                                          cursor: "pointer",
                                          border: "1px solid var(--line, #e2e8f0)",
                                        }}
                                      />
                                    ) : (
                                      "—"
                                    )}
                                  </td>
                                  <td>
                                    <strong>{v.name}</strong>
                                    <span style={{ display: "block", fontSize: 11, color: "var(--slate)" }}>
                                      VID: {v.external_variant_id}
                                    </span>
                                  </td>
                                  <td style={{ fontSize: 12 }}>
                                    <code>{v.sku || "—"}</code>
                                  </td>
                                  <td style={{ fontSize: 12 }}>
                                    <strong>
                                      {v.supplier_price} {previewItem.currency}
                                    </strong>
                                  </td>
                                  <td style={{ fontSize: 12 }}>
                                    <Badge tone="indigo">{v.stock_quantity ?? 25} units</Badge>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        flexWrap: "wrap",
                        gap: 12,
                        paddingTop: 8,
                        borderTop: "1px solid var(--line, #e2e8f0)",
                      }}
                    >
                      {(isOwner || canPublishProducts) ? (
                        <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, fontWeight: 600 }}>
                          <input
                            type="checkbox"
                            checked={publishOnImport}
                            onChange={(e) => setPublishOnImport(e.target.checked)}
                          />
                          Publish immediately to Customer Storefront (http://localhost:3000)
                        </label>
                      ) : (
                        <span style={{ fontSize: 12, color: "var(--slate)" }}>
                          Will be imported as a platform-owned Draft for Owner publication.
                        </span>
                      )}
                      <div style={{ display: "flex", gap: 10 }}>
                        <Button type="button" variant="secondary" onClick={() => setPreviewItem(null)}>
                          Cancel
                        </Button>
                        <Button type="submit">
                          {publishOnImport ? "Import & Publish Product ↗" : "Import as Draft"}
                        </Button>
                      </div>
                    </div>
                  </form>
                </div>
              </CardBody>
            </Card>
          )}

          {catalogResults.length > 0 && (
            <Card>
              <CardHeader
                title={`Supplier Catalogue Results (${catalogResults.length} products)`}
                subtitle="Click any product photo or 'Preview & Customize' to inspect gallery, variants, shipping, and profit before importing."
              />
              <CardBody>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Select</th>
                        <th>Picture</th>
                        <th>Product Details</th>
                        <th>Supplier Cost</th>
                        <th>SHOPLEX Price &amp; Est. Profit</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {catalogResults.map((item) => {
                        const thumb = item.image || item.images?.[0] || "";
                        return (
                          <tr key={item.external_product_id}>
                            <td>
                              <input
                                type="checkbox"
                                checked={Boolean(selectedExtIds[item.external_product_id])}
                                onChange={(e) =>
                                  setSelectedExtIds({
                                    ...selectedExtIds,
                                    [item.external_product_id]: e.target.checked,
                                  })
                                }
                              />
                            </td>
                            <td>
                              {thumb ? (
                                <img
                                  src={thumb}
                                  alt={item.title}
                                  onClick={() => void handlePreviewProduct(item)}
                                  style={{
                                    width: 68,
                                    height: 68,
                                    objectFit: "cover",
                                    borderRadius: 8,
                                    border: "1px solid var(--line, #e2e8f0)",
                                    background: "#fff",
                                    cursor: "pointer",
                                  }}
                                />
                              ) : (
                                <div
                                  style={{
                                    width: 68,
                                    height: 68,
                                    borderRadius: 8,
                                    border: "1px solid var(--line, #e2e8f0)",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "center",
                                    fontSize: 10,
                                    color: "var(--slate)",
                                  }}
                                >
                                  No Image
                                </div>
                              )}
                            </td>
                            <td>
                              <strong
                                style={{ fontSize: 14, display: "block", marginBottom: 4, cursor: "pointer" }}
                                onClick={() => void handlePreviewProduct(item)}
                              >
                                {item.title}
                              </strong>
                              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                                {item.category && <Badge tone="slate">{item.category}</Badge>}
                                <span style={{ fontSize: 11, color: "var(--slate)" }}>
                                  PID: <code>{item.external_product_id}</code> · SKU: <code>{item.sku || "—"}</code>
                                </span>
                                {item.imported_supplier_product_id && (
                                  <StatusPill tone="success">Already Imported</StatusPill>
                                )}
                              </div>
                            </td>
                            <td>
                              <strong style={{ fontSize: 14 }}>
                                {item.supplier_price_raw || item.supplier_price} {item.currency}
                              </strong>
                              <span style={{ display: "block", fontSize: 11, color: "var(--slate)" }}>
                                {item. pricing_preview ? `≈ ${money(item.pricing_preview.supplier_cost_bdt)}` : ""}
                              </span>
                            </td>
                            <td>
                              {item.pricing_preview ? (
                                <div>
                                  <strong style={{ fontSize: 14, color: "var(--cobalt, #2563eb)" }}>
                                    {money(item.pricing_preview.selling_price_bdt)}
                                  </strong>
                                  <span style={{ display: "block", fontSize: 11, color: "#15803d", fontWeight: 600 }}>
                                    Est. Profit: +{money(item.pricing_preview.estimated_profit_bdt)}
                                  </span>
                                </div>
                              ) : (
                                "—"
                              )}
                            </td>
                            <td>
                              <Button size="sm" onClick={() => void handlePreviewProduct(item)}>
                                Preview &amp; Import
                              </Button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </CardBody>
            </Card>
          )}
        </>
      )}

      {(subView === "imported" || subView === "sync") && (
        <Card>
          <CardHeader
            title="Imported Supplier Products & Live Inventory Synchronization"
            subtitle="All imported products are owned by SHOPLEX Official. Stale supplier inventory is never shown as confirmed live stock."
            action={
              activeSupplier ? (
                <div style={{ display: "flex", gap: 8 }}>
                  <Button size="sm" onClick={() => void handleSyncProduct(undefined, false)}>
                    Sync All ({activeSupplier.name})
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => void handleSyncProduct(undefined, true)}>
                    Retry Failed Syncs
                  </Button>
                </div>
              ) : undefined
            }
          />
          <CardBody>
            {importedProducts.length ? (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Picture</th>
                      <th>Product</th>
                      <th>Supplier &amp; External ID</th>
                      <th>Owner / Imported By</th>
                      <th>Cost Breakdown (BDT)</th>
                      <th>Selling Price &amp; Est. Profit</th>
                      <th>Live Stock</th>
                      <th>Sync Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {importedProducts.map((sp) => (
                      <tr key={sp.id}>
                        <td>
                          {sp.images?.[0] ? (
                            <img
                              src={sp.images[0]}
                              alt={sp.title}
                              style={{
                                width: 56,
                                height: 56,
                                objectFit: "cover",
                                borderRadius: 8,
                                border: "1px solid var(--line, #e2e8f0)",
                                background: "#fff",
                              }}
                            />
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>
                          <strong>{sp.title}</strong>
                          <span style={{ display: "block", fontSize: 11, color: "var(--slate)" }}>
                            SHOPLEX Status: <strong>{sp.shoplex_product_status || "draft"}</strong> ·{" "}
                            {sp.variants?.length ?? 0} variants · {sp.images?.length ?? 0} photos
                          </span>
                          {sp.shoplex_product_slug && sp.shoplex_product_status === "published" && (
                            <a
                              href={`http://localhost:3000/products/${sp.shoplex_product_slug}`}
                              target="_blank"
                              rel="noreferrer"
                              style={{ fontSize: 11, color: "var(--cobalt, #2563eb)", fontWeight: 600 }}
                            >
                              View on Customer Storefront ↗
                            </a>
                          )}
                        </td>
                        <td>
                          <strong>{sp.supplier_name}</strong>
                          <span style={{ display: "block", fontSize: 11, color: "var(--slate)" }}>
                            ID: {sp.external_product_id}
                          </span>
                        </td>
                        <td>
                          <Badge tone="gold">{sp.product_owner}</Badge>
                          <span style={{ display: "block", fontSize: 11, color: "var(--slate)" }}>
                            by {sp.imported_by_email || "Owner"}
                          </span>
                        </td>
                        <td style={{ fontSize: 12 }}>
                          Cost: {money(sp.pricing_breakdown?.supplier_cost_bdt)}
                          <br />
                          Ship: {money(sp.pricing_breakdown?.shipping_cost_bdt)} · Other:{" "}
                          {money(sp.pricing_breakdown?.other_costs_bdt)}
                        </td>
                        <td style={{ fontSize: 12 }}>
                          <strong>{money(sp.shoplex_selling_price_bdt)}</strong>
                          <span style={{ display: "block", color: "var(--slate)" }}>
                            Est. Profit: {money(sp.pricing_breakdown?.estimated_profit_bdt)}
                          </span>
                        </td>
                        <td>
                          {sp.is_stock_stale ? (
                            <StatusPill tone="warning">Stale / Unconfirmed</StatusPill>
                          ) : (
                            <strong>{sp.stock_quantity ?? 0}</strong>
                          )}
                        </td>
                        <td>
                          <StatusPill tone={statusTone(sp.sync_status)}>{sp.sync_status}</StatusPill>
                          {sp.last_sync_error && (
                            <span style={{ display: "block", fontSize: 11, color: "var(--danger, #b91c1c)" }}>
                              {sp.last_sync_error}
                            </span>
                          )}
                        </td>
                        <td>
                          <Button size="sm" variant="secondary" onClick={() => void handleSyncProduct(sp.id)}>
                            Sync Now
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="No imported supplier products yet" />
            )}
          </CardBody>
        </Card>
      )}

      {subView === "pricing" && (
        <div className="lx-grid-2">
          {isOwner && (
            <Card>
              <CardHeader
                title="Create Pricing & Profit Rule"
                subtitle="Precedence: Product-specific → Supplier-specific → Category-specific → Global default"
              />
              <CardBody>
                <form onSubmit={handleCreatePricingRule} style={{ display: "grid", gap: 12 }}>
                  <TextInput
                    label="Rule Name"
                    value={ruleName}
                    onChange={(e) => setRuleName(e.target.value)}
                    placeholder="e.g. CJdropshipping 35% Markup"
                  />
                  <SelectInput
                    label="Scope"
                    value={ruleScope}
                    onChange={(e) => setRuleScope(e.target.value)}
                    options={[
                      { value: "global", label: "Global Default" },
                      { value: "supplier", label: "Supplier-Specific" },
                      { value: "category", label: "Category-Specific" },
                    ]}
                  />
                  {ruleScope === "supplier" && (
                    <SelectInput
                      label="Supplier"
                      value={ruleSupplierId || activeSupplier?.id || ""}
                      onChange={(e) => setRuleSupplierId(e.target.value)}
                      options={suppliers.map((s) => ({ value: s.id, label: s.name }))}
                    />
                  )}
                  {ruleScope === "category" && (
                    <SelectInput
                      label="Category"
                      value={ruleCategorySlug}
                      onChange={(e) => setRuleCategorySlug(e.target.value)}
                      options={categories.map((c: any) => ({ value: c.slug, label: c.name }))}
                    />
                  )}
                  <div className="lx-grid-2">
                    <SelectInput
                      label="Markup Type"
                      value={ruleMarkupType}
                      onChange={(e) => setRuleMarkupType(e.target.value)}
                      options={[
                        { value: "percent", label: "Percentage Markup (%)" },
                        { value: "fixed", label: "Fixed Profit Amount (BDT)" },
                      ]}
                    />
                    <TextInput
                      label={ruleMarkupType === "percent" ? "Markup (%)" : "Fixed Profit (BDT)"}
                      type="number"
                      step="0.01"
                      min="0"
                      value={ruleMarkupVal}
                      onChange={(e) => setRuleMarkupVal(e.target.value)}
                    />
                  </div>
                  <div className="lx-grid-2">
                    <TextInput
                      label="Additional Cost Adjustment (BDT)"
                      type="number"
                      step="0.01"
                      min="0"
                      value={ruleExtraCost}
                      onChange={(e) => setRuleExtraCost(e.target.value)}
                    />
                    <TextInput
                      label="Optional Fixed Selling Price (BDT)"
                      type="number"
                      step="0.01"
                      min="0"
                      value={ruleFixedPrice}
                      onChange={(e) => setRuleFixedPrice(e.target.value)}
                      placeholder="Leave blank to use markup"
                    />
                  </div>
                  <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
                    <input
                      type="checkbox"
                      checked={ruleIncludeShip}
                      onChange={(e) => setRuleIncludeShip(e.target.checked)}
                    />
                    Include estimated supplier shipping cost in base cost
                  </label>
                  <Button type="submit">Save Pricing Rule</Button>
                </form>
              </CardBody>
            </Card>
          )}

          <Card>
            <CardHeader
              title="Configured Pricing Rules"
              subtitle="Formula: Supplier Cost + Shipping + Other Costs + Markup = Selling Price (Estimated Profit)"
            />
            <CardBody>
              {pricingRules.length ? (
                <div style={{ display: "grid", gap: 10 }}>
                  {pricingRules.map((r) => (
                    <article
                      key={r.id}
                      style={{
                        padding: 12,
                        border: "1px solid var(--line)",
                        borderRadius: "var(--radius-sm)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                      }}
                    >
                      <div>
                        <strong>{r.name}</strong>
                        <span style={{ display: "block", fontSize: 12, color: "var(--slate)" }}>
                          Scope: {r.scope} {r.supplier_name ? `(${r.supplier_name})` : ""}{" "}
                          {r.category_name ? `(${r.category_name})` : ""} · Extra cost: {money(r.additional_cost)} ·{" "}
                          {r.include_shipping ? "Includes shipping" : "Excludes shipping"}
                        </span>
                      </div>
                      <Badge tone="gold">
                        {r.fixed_selling_price
                          ? `Fixed ${money(r.fixed_selling_price)}`
                          : r.markup_type === "percent"
                            ? `+${r.markup_value}%`
                            : `+${money(r.markup_value)}`}
                      </Badge>
                    </article>
                  ))}
                </div>
              ) : (
                <EmptyState title="No custom pricing rules configured (using default 30% markup)" />
              )}
            </CardBody>
          </Card>
        </div>
      )}

      {subView === "orders" && (
        <Card>
          <CardHeader
            title="Dropshipping Supplier Fulfillment Orders"
            subtitle="Customer orders containing supplier products are automatically split per supplier and held for review with idempotency protection."
          />
          <CardBody>
            {supplierOrders.length ? (
              <div style={{ display: "grid", gap: 14 }}>
                {supplierOrders.map((so) => (
                  <article
                    key={so.id}
                    style={{
                      padding: 16,
                      border: "1px solid var(--line)",
                      borderRadius: "var(--radius-sm)",
                      display: "grid",
                      gap: 10,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                      <div>
                        <strong>Order {so.order_number}</strong> → <strong>{so.supplier_name}</strong>
                        <span style={{ marginLeft: 10, fontSize: 12, color: "var(--slate)" }}>
                          Customer: {so.customer_email} · Idempotency Key: <code>{so.idempotency_key}</code>
                          {so.external_order_id ? ` · Supplier Order ID: ${so.external_order_id}` : ""}
                        </span>
                      </div>
                      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                        <StatusPill tone={statusTone(so.status)}>{so.status.replaceAll("_", " ")}</StatusPill>
                        {!so.external_order_id && so.status !== "cancelled" && (
                          <Button size="sm" onClick={() => void handleSupplierOrderAction(so.id, "submit")}>
                            Submit to Supplier API
                          </Button>
                        )}
                        {so.status === "failed" && (
                          <Button size="sm" variant="secondary" onClick={() => void handleSupplierOrderAction(so.id, "retry")}>
                            Retry (Idempotent)
                          </Button>
                        )}
                        {so.external_order_id && (
                          <Button size="sm" variant="secondary" onClick={() => void handleSupplierOrderAction(so.id, "sync")}>
                            Sync Status &amp; Tracking
                          </Button>
                        )}
                        {so.status !== "shipped" && so.status !== "delivered" && so.status !== "cancelled" && (
                          <Button size="sm" variant="danger" onClick={() => void handleSupplierOrderAction(so.id, "cancel")}>
                            Cancel
                          </Button>
                        )}
                      </div>
                    </div>

                    <div style={{ fontSize: 12, color: "var(--slate)" }}>
                      Items:{" "}
                      {(so.items ?? [])
                        .map((i: any) => `${i.product_name} × ${i.quantity} (ext: ${i.external_variant_id || i.external_product_id})`)
                        .join(" · ")}
                    </div>

                    {(isOwner || canViewFinance) && so.estimated_supplier_cost !== undefined && (
                      <div style={{ fontSize: 12, display: "flex", flexWrap: "wrap", gap: 16 }}>
                        <span>
                          Est. Supplier Cost: <strong>{so.estimated_supplier_cost} {so.currency}</strong>
                        </span>
                        <span>
                          Est. Shipping: <strong>{so.estimated_shipping_cost} {so.currency}</strong>
                        </span>
                        <span>
                          Actual Supplier Cost:{" "}
                          <strong>{so.actual_supplier_cost ? `${so.actual_supplier_cost} ${so.currency}` : "Not recorded"}</strong>
                        </span>
                        <span>
                          Actual Shipping:{" "}
                          <strong>{so.actual_shipping_cost ? `${so.actual_shipping_cost} ${so.currency}` : "Not recorded"}</strong>
                        </span>
                      </div>
                    )}

                    {isOwner && (
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                        <input
                          className="field__input"
                          style={{ maxWidth: 160, minHeight: 34, fontSize: 12 }}
                          placeholder={`Actual product (${so.currency})`}
                          value={actualCostInputs[so.id]?.product ?? ""}
                          onChange={(e) =>
                            setActualCostInputs({
                              ...actualCostInputs,
                              [so.id]: {
                                product: e.target.value,
                                shipping: actualCostInputs[so.id]?.shipping ?? "",
                              },
                            })
                          }
                        />
                        <input
                          className="field__input"
                          style={{ maxWidth: 160, minHeight: 34, fontSize: 12 }}
                          placeholder={`Actual shipping (${so.currency})`}
                          value={actualCostInputs[so.id]?.shipping ?? ""}
                          onChange={(e) =>
                            setActualCostInputs({
                              ...actualCostInputs,
                              [so.id]: {
                                product: actualCostInputs[so.id]?.product ?? "",
                                shipping: e.target.value,
                              },
                            })
                          }
                        />
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => void handleSupplierOrderAction(so.id, "record_actual_costs")}
                        >
                          Record Actual Costs
                        </Button>
                      </div>
                    )}

                    {so.last_error && (
                      <p style={{ margin: 0, fontSize: 12, color: "var(--danger, #b91c1c)" }}>
                        <strong>Error:</strong> {so.last_error}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            ) : (
              <EmptyState title="No supplier fulfillment orders yet">
                When a customer places an order containing a supplier product, SHOPLEX automatically splits and queues it here.
              </EmptyState>
            )}
          </CardBody>
        </Card>
      )}

      {subView === "tracking" && (
        <Card>
          <CardHeader
            title="Supplier Shipment Tracking"
            subtitle="Synchronized carrier tracking numbers and delivery events propagated to customer orders."
          />
          <CardBody>
            {supplierOrders.some((so) => so.shipments?.length) ? (
              <div style={{ display: "grid", gap: 12 }}>
                {supplierOrders.flatMap((so) =>
                  (so.shipments ?? []).map((sh: any) => (
                    <article
                      key={sh.id}
                      style={{
                        padding: 14,
                        border: "1px solid var(--line)",
                        borderRadius: "var(--radius-sm)",
                        display: "grid",
                        gap: 6,
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <div>
                          <strong>{sh.tracking_number}</strong> · {sh.carrier || so.supplier_name}
                          <span style={{ marginLeft: 10, fontSize: 12, color: "var(--slate)" }}>
                            Order {so.order_number} ({so.customer_email})
                          </span>
                        </div>
                        <StatusPill tone={sh.delivered_at ? "success" : "info"}>
                          {sh.status || (sh.delivered_at ? "Delivered" : "In Transit")}
                        </StatusPill>
                      </div>
                      {(sh.events ?? []).length > 0 && (
                        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "var(--slate)" }}>
                          {sh.events.slice(0, 5).map((ev: any, idx: number) => (
                            <li key={idx}>
                              {ev.time ? `${ev.time}: ` : ""}
                              {ev.description} {ev.location ? `(${ev.location})` : ""}
                            </li>
                          ))}
                        </ul>
                      )}
                    </article>
                  ))
                )}
              </div>
            ) : (
              <EmptyState title="No active supplier shipments yet" />
            )}
          </CardBody>
        </Card>
      )}

      {subView === "logs" && (
        <Card>
          <CardHeader
            title="Supplier Integration & Synchronization Logs"
            subtitle="All API calls, connection tests, imports, syncs, and order submissions (secrets automatically redacted)."
          />
          <CardBody>
            {syncLogs.length ? (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Supplier</th>
                      <th>Job Type</th>
                      <th>Status</th>
                      <th>Message</th>
                      <th>Processed / Failed</th>
                      <th>Actor</th>
                      <th>Timestamp</th>
                    </tr>
                  </thead>
                  <tbody>
                    {syncLogs.map((log) => (
                      <tr key={log.id}>
                        <td><strong>{log.supplier_name}</strong></td>
                        <td><Badge tone="navy">{log.job_type.replaceAll("_", " ")}</Badge></td>
                        <td><StatusPill tone={statusTone(log.status)}>{log.status}</StatusPill></td>
                        <td style={{ fontSize: 12 }}>{log.message}</td>
                        <td style={{ fontSize: 12 }}>
                          {log.items_processed} / {log.items_failed} (attempts: {log.attempts})
                        </td>
                        <td style={{ fontSize: 12 }}>{log.triggered_by_email}</td>
                        <td style={{ fontSize: 12 }}>{new Date(log.started_at).toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="No supplier integration logs recorded yet" />
            )}
          </CardBody>
        </Card>
      )}
    </div>
  );
}
