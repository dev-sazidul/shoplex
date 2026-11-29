"""Providers whose official API access requires approval or whose public documentation could not be verified.

These adapters expose configuration metadata (credential fields, setup steps, verification notes) so the Owner can
prepare the integration, but they perform NO network calls and claim NO active capabilities until an official,
tested implementation is added. This avoids scraping, undocumented endpoints, or fake responses.
"""

from apps.dropshipping.adapters.base import Capability, CredentialField, IntegrationNotActivated, SupplierAdapter


class _NotActivatedAdapter(SupplierAdapter):
    supported_capabilities = frozenset()

    def test_connection(self):
        raise IntegrationNotActivated(
            f"{self.display_name}: {self.activation_state.replace('_', ' ')}. Complete the setup steps before connecting."
        )


class AlibabaICBUAdapter(_NotActivatedAdapter):
    provider_key = "alibaba_icbu"
    display_name = "Alibaba ICBU Dropshipping"
    docs_url = "https://open.alibaba.com/"
    activation_state = "pending_approval"
    documented_capabilities = (
        Capability.CATALOG,
        Capability.PRODUCT_DETAILS,
        Capability.VARIANTS,
        Capability.INVENTORY,
        Capability.PRICING,
        Capability.ORDER_CREATE,
        Capability.ORDER_STATUS,
        Capability.TRACKING,
    )
    credential_fields = (
        CredentialField("app_key", "App Key", secret=False),
        CredentialField("app_secret", "App Secret"),
        CredentialField("access_token", "OAuth Access Token", help_text="Issued after the ICBU OAuth authorization (sp=ICBU)."),
        CredentialField("refresh_token", "OAuth Refresh Token", required=False),
    )
    setup_steps = (
        "Register as a developer on the Alibaba.com Open Platform (https://open.alibaba.com) and create an application.",
        "Apply for the ICBU dropshipping / buyer API permission packages and wait for Alibaba approval.",
        "Complete OAuth 2.0 authorization (https://oauth.alibaba.com/authorize?response_type=code&client_id=<APP_KEY>&redirect_uri=<CALLBACK>&sp=ICBU).",
        "Store App Key, App Secret and the OAuth tokens in SHOPLEX (encrypted).",
        "A SHOPLEX developer must then implement and test the signed request calls against the approved API list before this supplier can be marked Connected.",
    )
    verification_notes = (
        "Official Open Platform exists with product (alibaba.icbu.product.*) and trade/logistics APIs.",
        "Access requires an approved app, signed requests (App Secret) and OAuth — not free/self-serve.",
        "Bangladesh shipping, quotas and order-creation permissions must be confirmed in the approved app console.",
    )


class AliExpressAdapter(_NotActivatedAdapter):
    provider_key = "aliexpress"
    display_name = "AliExpress Dropshipping"
    docs_url = "https://openservice.aliexpress.com/"
    activation_state = "pending_approval"
    documented_capabilities = (
        Capability.CATALOG,
        Capability.PRODUCT_DETAILS,
        Capability.VARIANTS,
        Capability.SHIPPING_ESTIMATE,
        Capability.ORDER_CREATE,
        Capability.ORDER_STATUS,
        Capability.TRACKING,
    )
    credential_fields = (
        CredentialField("app_key", "App Key", secret=False),
        CredentialField("app_secret", "App Secret"),
        CredentialField("access_token", "OAuth Access Token (session)"),
    )
    setup_steps = (
        "Register on the AliExpress Open Platform and create an app with the 'Dropshipping' business category.",
        "Wait for AliExpress to approve the AE-Dropshipper API package (e.g. aliexpress.ds.product.get).",
        "Complete OAuth authorization for the dropshipper account and store the credentials in SHOPLEX.",
        "Implement and test signed calls against the approved API package before enabling this supplier.",
    )
    verification_notes = (
        "Optional provider: only activate when official, approved API access is confirmed.",
        "Requires app review, request signing and OAuth user authorization.",
    )


class FahadzMartAdapter(_NotActivatedAdapter):
    provider_key = "fahadz_mart"
    display_name = "Fahadz Mart"
    docs_url = ""
    activation_state = "awaiting_official_docs"
    documented_capabilities = ()
    credential_fields = (
        CredentialField("api_key", "API Key / Token", required=False),
        CredentialField("base_url", "API Base URL", secret=False, required=False),
    )
    setup_steps = (
        "No public Fahadz Mart dropshipping API documentation could be verified.",
        "Contact Fahadz Mart to request an official reseller/dropshipping API agreement and documentation.",
        "If their API is provided, either map it through the 'Custom Supplier API' adapter (if it follows the SHOPLEX contract) or have a developer implement a dedicated adapter.",
        "Until then, products can be added manually as platform products with product source 'supplier'.",
    )
    verification_notes = ("Public API availability, quotas, BD shipping and order APIs are unverified.",)


class ResellAPIAdapter(_NotActivatedAdapter):
    provider_key = "resellapi"
    display_name = "ResellAPI"
    docs_url = "https://resellapi.com/"
    activation_state = "awaiting_official_docs"
    documented_capabilities = ()
    credential_fields = (
        CredentialField("api_key", "API Key / Bearer Token"),
        CredentialField("base_url", "API Base URL", secret=False, required=False),
    )
    setup_steps = (
        "Create a ResellAPI account at https://resellapi.com and open the API / developer section of the dashboard.",
        "Obtain the official API documentation and an API key (documentation is only available after login).",
        "Share the official endpoint reference with a developer to implement a dedicated adapter, or connect it via the 'Custom Supplier API' adapter if compatible.",
    )
    verification_notes = (
        "ResellAPI is a Bangladesh-focused multi-supplier aggregator; its API reference is not publicly accessible, so no endpoints are assumed.",
    )
