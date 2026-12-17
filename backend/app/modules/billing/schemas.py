"""
modules/billing/schemas.py
---------------------------
Pydantic request/response models for the billing foundation + lifecycle endpoints.
List responses use { list, total } convention per super_admin pattern.
"""

import re
from datetime import datetime
from typing import Optional, List

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.billing.models import (
    BillingClassification,
    BillingCycle,
    BillingMetric,
    DataClassification,
    EvaluationStatus,
    PlanCode,
    RefundRequestStatus,
    RefundRequestType,
    TaxCategory,
)


# ── Existing foundation schemas ──────────────────────────────────────────────

class BillingOverviewResponse(BaseModel):
    organization_id: int
    billing_classification: Optional[str] = None
    status: Optional[str] = None
    billing_channel: Optional[str] = None
    plan_code: Optional[str] = None
    price_catalog_version: Optional[str] = None
    billing_metric: Optional[str] = None
    quantity: Optional[int] = None
    committed_quantity: Optional[int] = None
    service_start_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class WorkerStateItem(BaseModel):
    employee_id: int
    commercial_state: str
    worker_commercial_category: str

    model_config = {"from_attributes": True}


class WorkforceSnapshotResponse(BaseModel):
    organization_id: int
    quantity: int
    catalog_version: Optional[str] = None
    reconciliation_status: str
    snapshot_at: Optional[datetime] = None
    worker_states: List[WorkerStateItem] = []

    model_config = {"from_attributes": True}


class ClassificationUpdateRequest(BaseModel):
    billing_classification: BillingClassification
    reason: Optional[str] = None


class BillingAuditLogItem(BaseModel):
    id: int
    organization_id: int
    action: str
    entity_type: str
    entity_id: Optional[int] = None
    actor_email: Optional[str] = None
    before: Optional[dict] = None
    after: Optional[dict] = None
    reason: Optional[str] = None
    source: Optional[str] = None
    stripe_event_id: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ── Plan schemas ──────────────────────────────────────────────────────────────

class PlanResponse(BaseModel):
    id: int
    code: str
    name: Optional[str] = None
    catalog_version: str
    billing_metric: str
    is_active: bool
    is_contract_priced: bool
    is_self_serve_enabled: bool
    is_published: bool = False
    monthly_price: Optional[float] = None
    annual_price: Optional[float] = None
    currency: Optional[str] = None
    description: Optional[str] = None
    tax_category: Optional[str] = None
    stripe_product_id: Optional[str] = None
    stripe_monthly_price_id: Optional[str] = None
    stripe_annual_price_id: Optional[str] = None
    published_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# Super Admin BUG-03: a catalog version follows the catalog's naming (e.g. ZHR-COM-BILL-001-v9) and a plan name reads as words.
import re as _re

_VERSION_RE = _re.compile(r"^(?:[A-Z0-9]{1,12}-){0,6}v\d{1,4}$", _re.IGNORECASE)


def _check_catalog_version(v):
    if v is None:
        return v
    text = str(v).strip()
    if not _VERSION_RE.fullmatch(text) or len(text) > 60:
        raise ValueError("Catalog version must look like ZHR-COM-BILL-001-v9: letters, digits and hyphens, ending in -v and a number.")
    return text


def _check_price(v):
    """A plan price: blank (contract priced / not set) or a positive amount with at most two decimals."""
    if v is None:
        return v
    try:
        value = float(v)
    except (TypeError, ValueError):
        raise ValueError("Enter the price as a number, for example 12 or 12.50.")
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("Enter the price as a number, for example 12 or 12.50.")
    if value <= 0:
        raise ValueError("The price must be greater than zero. Leave it blank for a contract-priced plan.")
    if value > 1_000_000:
        raise ValueError("The price can be at most 1,000,000.")
    if round(value, 2) != value:
        raise ValueError("Use at most two decimal places.")
    return value


def _check_plan_name(v):
    if v is None:
        return v
    text = " ".join(str(v).split())
    if not text:
        return None
    if len(text) > 60:
        raise ValueError("Plan name can be at most 60 characters.")
    if not _re.fullmatch(r"[A-Za-z][A-Za-z0-9 &()'.+\-]*", text):
        raise ValueError("Plan name can contain letters, numbers, spaces and & ( ) ' . + - and must start with a letter.")
    from app.core.identity_formats import real_text_problem
    problem = real_text_problem(text, "Plan name")
    if problem:
        raise ValueError(problem)
    return text


class PlanCreateRequest(BaseModel):
    code: PlanCode
    name: Optional[str] = None
    catalog_version: str
    billing_metric: BillingMetric = BillingMetric.ACTIVE_WORKFORCE
    is_active: bool = True
    is_contract_priced: bool = False
    monthly_price: Optional[float] = None
    annual_price: Optional[float] = None
    currency: Optional[str] = "USD"
    description: Optional[str] = None

    @field_validator("monthly_price", "annual_price", mode="before")
    @classmethod
    def _v_price(cls, v):
        return _check_price(v)

    @field_validator("catalog_version", mode="before")
    @classmethod
    def _v_version(cls, v):
        return _check_catalog_version(v)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v):
        return _check_plan_name(v)


class PlanUpdateRequest(BaseModel):
    name: Optional[str] = None
    catalog_version: Optional[str] = None
    billing_metric: Optional[BillingMetric] = None
    is_active: Optional[bool] = None
    is_contract_priced: Optional[bool] = None
    monthly_price: Optional[float] = None
    annual_price: Optional[float] = None
    currency: Optional[str] = None
    description: Optional[str] = None

    @field_validator("monthly_price", "annual_price", mode="before")
    @classmethod
    def _v_price(cls, v):
        return _check_price(v)

    @field_validator("catalog_version", mode="before")
    @classmethod
    def _v_version(cls, v):
        return _check_catalog_version(v)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v):
        return _check_plan_name(v)


class PlanListResponse(BaseModel):
    list: List[PlanResponse]
    total: int


# ── Catalog schemas (Section 17) ──────────────────────────────────────────────

class CatalogPlanResponse(BaseModel):
    """Public-safe catalog projection. Prices may be null (P0: not yet
    approved) — frontend must render "pricing pending" not raw null/NaN."""
    id: int
    code: str
    name: Optional[str] = None
    catalog_version: str
    billing_metric: str
    is_active: bool
    is_contract_priced: bool
    is_self_serve_enabled: bool
    is_published: bool
    monthly_price: Optional[float] = None
    annual_price: Optional[float] = None
    currency: Optional[str] = None
    description: Optional[str] = None
    tax_category: Optional[str] = None
    stripe_product_id: Optional[str] = None
    stripe_monthly_price_id: Optional[str] = None
    stripe_annual_price_id: Optional[str] = None
    published_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CatalogResponse(BaseModel):
    version: Optional[str] = None
    list: List[CatalogPlanResponse]
    total: int


class CatalogPublishRequest(BaseModel):
    """Publishing is irreversible + append-only (Section 17), so the caller
    must echo the exact version string they intend to publish."""
    catalog_version: str


class CatalogPublishResponse(BaseModel):
    published: List[CatalogPlanResponse]
    total: int
    version: str


class CatalogCloneRequest(BaseModel):
    """Seed a new DRAFT catalog version from an existing one.

    Optional `from_version`; defaults to the latest published version. Every
    plan is copied across as an unpublished draft with published_at left NULL,
    so the new version can be re-priced freely and only becomes customer-visible
    once it is published as a complete set.
    """
    from_version: Optional[str] = None


class CatalogCloneResponse(BaseModel):
    from_version: str
    catalog_version: str
    plans: List[CatalogPlanResponse]
    total: int


class PlanRepriceRequest(BaseModel):
    """Change a published plan's rates.

    Published plans are append-only, so a rate change is expressed as: cut the
    next catalog version, apply the new rate there, sync Stripe, and publish.
    Existing subscribers keep the rate they signed up at — only new checkouts
    see the new one.
    """
    code: str
    monthly_price: Optional[float] = None
    annual_price: Optional[float] = None
    publish: bool = True
    # Optional override; defaults to the newest unpublished version, else a clone
    # of the latest published one.
    catalog_version: Optional[str] = None


# ── Evaluation schemas ────────────────────────────────────────────────────────

class EvaluationStartRequest(BaseModel):
    organization_id: int
    evaluation_ends_at: datetime
    approved_package_scope: Optional[str] = None
    data_classification: DataClassification = DataClassification.SYNTHETIC
    conversion_owner: Optional[str] = None


class EvaluationResponse(BaseModel):
    id: int
    organization_id: int
    evaluation_ends_at: datetime
    approved_package_scope: Optional[str] = None
    data_classification: str
    conversion_owner: Optional[str] = None
    status: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class EvaluationExtendRequest(BaseModel):
    evaluation_ends_at: datetime


class EvaluationListResponse(BaseModel):
    list: List[EvaluationResponse]
    total: int


class PlatformEvaluationItem(EvaluationResponse):
    organization_name: Optional[str] = None


class PlatformEvaluationListResponse(BaseModel):
    list: List[PlatformEvaluationItem]
    total: int
    page: int = 1
    limit: int = 50


# ── Conversion schemas ────────────────────────────────────────────────────────

class ConversionRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    plan_id: int
    billing_cycle: BillingCycle
    quantity_basis: str = Field(min_length=1, max_length=200)
    commercial_effective_at: datetime
    approver: str = Field(min_length=1, max_length=255)
    order_form_reference: Optional[str] = None
    implementation_sow_reference: Optional[str] = None
    signed_agreement_reference: Optional[str] = None


class ConversionResponse(BaseModel):
    id: int
    organization_id: int
    evaluation_id: Optional[int] = None
    catalog_version: str
    quantity_basis: str
    commercial_effective_at: datetime
    approver: str
    order_form_reference: Optional[str] = None
    implementation_sow_reference: Optional[str] = None
    signed_agreement_reference: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ConversionListResponse(BaseModel):
    list: List[ConversionResponse]
    total: int


# ── Subscription schemas ──────────────────────────────────────────────────────

class SubscriptionResponse(BaseModel):
    id: int
    organization_id: int
    billing_classification: Optional[str] = None
    status: Optional[str] = None
    billing_channel: Optional[str] = None
    plan_id: Optional[int] = None
    plan_code: Optional[str] = None
    billing_cycle: Optional[str] = None
    price_catalog_version: Optional[str] = None
    billing_metric: Optional[str] = None
    quantity: Optional[int] = None
    committed_quantity: Optional[int] = None
    renewal_anchor_date: Optional[datetime] = None
    commercial_effective_at: Optional[datetime] = None
    billing_timezone: Optional[str] = None
    service_start_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class UpgradeRequest(BaseModel):
    plan_id: int
    billing_cycle: BillingCycle
    effective_at: Optional[datetime] = None


class DowngradeRequest(BaseModel):
    plan_id: int
    billing_cycle: BillingCycle
    effective_at: Optional[datetime] = None


class DowngradeDryRunResponse(BaseModel):
    eligible: bool
    blockers: List[dict] = []
    change_type: Optional[str] = None
    from_plan_id: Optional[int] = None
    to_plan_id: Optional[int] = None
    from_plan_code: Optional[str] = None
    to_plan_code: Optional[str] = None
    effective_at: Optional[str] = None
    renewal_anchor_date: Optional[str] = None
    entitlement_delta: Optional[dict] = None
    proration_preview: Optional[dict] = None


class CancelRequest(BaseModel):
    reason: Optional[str] = None
    effective_at: Optional[datetime] = None


# ── Discount schemas ──────────────────────────────────────────────────────────

# Super Admin BUG-06: a campaign / contract id is a short reference made of letters, digits and simple
# separators, and it has to contain at least one letter or digit run (so "0*))*@)_*@" is refused).
CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-./()]{0,59}$")


def _check_campaign_id(v: str) -> str:
    v = (v or "").strip()
    if not v:
        raise ValueError("Enter the campaign or contract id.")
    if not CAMPAIGN_ID_RE.match(v):
        raise ValueError("Use letters, digits, spaces and - _ . / ( ) only (up to 60 characters), starting with a letter or digit.")
    if not re.search(r"[A-Za-z0-9]{2,}", v):
        raise ValueError("The campaign or contract id must contain a real reference, not just symbols.")
    return v


def _check_package(v):
    v = (v or "").strip().lower()
    if not v:
        return None
    if v not in {"core", "advanced", "enterprise"}:
        raise ValueError("Choose a package: core, advanced or enterprise (or leave it empty for any).")
    return v


def _check_dates(start, end):
    if start and end and end < start:
        raise ValueError("The end date cannot be before the start date.")


DISCOUNT_TYPES = ("percent", "amount")
MAX_DISCOUNT_AMOUNT = 1_000_000


def _check_discount_value(discount_type, percent_off, amount_off):
    """A discount takes off either a percent (0.01-100, two decimals) or a fixed amount per invoice."""
    if discount_type not in DISCOUNT_TYPES:
        raise ValueError("Choose what the discount takes off: a percent or a fixed amount.")
    if discount_type == "percent":
        if percent_off is None:
            raise ValueError("Enter the percent to take off.")
        if not (0 < float(percent_off) <= 100) or round(float(percent_off), 2) != float(percent_off):
            raise ValueError("The percent must be more than 0 and at most 100, with up to 2 decimals.")
    else:
        if amount_off is None:
            raise ValueError("Enter the amount to take off each invoice.")
        if not (0 < float(amount_off) <= MAX_DISCOUNT_AMOUNT) or round(float(amount_off), 2) != float(amount_off):
            raise ValueError("The amount must be more than 0 and at most 1,000,000, with up to 2 decimals.")


class DiscountCreateRequest(BaseModel):
    organization_id: int
    campaign_or_contract_id: str
    # The approver's email: one of the people GET /billing/discounts/approvers lists (checked in the router).
    approver: str
    package_eligibility: Optional[str] = None
    currency: Optional[str] = "USD"
    effective_start: datetime
    effective_end: Optional[datetime] = None
    is_stackable: bool = False
    # What it takes off (required): "percent" with percent_off, or "amount" with amount_off (in `currency`).
    discount_type: Optional[str] = None
    percent_off: Optional[float] = None
    amount_off: Optional[float] = None

    @field_validator("campaign_or_contract_id")
    @classmethod
    def _campaign(cls, v):
        return _check_campaign_id(v)

    @field_validator("package_eligibility")
    @classmethod
    def _package(cls, v):
        return _check_package(v)

    @field_validator("approver")
    @classmethod
    def _approver(cls, v):
        return (v or "").strip().lower()

    @model_validator(mode="after")
    def _dates(self):
        _check_dates(self.effective_start, self.effective_end)
        _check_discount_value(self.discount_type, self.percent_off, self.amount_off)
        return self


class DiscountUpdateRequest(BaseModel):
    """Super Admin BUG-06: every field but the organization can be corrected after creation."""
    campaign_or_contract_id: Optional[str] = None
    approver: Optional[str] = None
    package_eligibility: Optional[str] = None
    currency: Optional[str] = None
    effective_start: Optional[datetime] = None
    effective_end: Optional[datetime] = None
    is_stackable: Optional[bool] = None
    discount_type: Optional[str] = None
    percent_off: Optional[float] = None
    amount_off: Optional[float] = None

    @field_validator("campaign_or_contract_id")
    @classmethod
    def _campaign(cls, v):
        return None if v is None else _check_campaign_id(v)

    @model_validator(mode="after")
    def _value(self):
        if self.discount_type is not None:
            _check_discount_value(self.discount_type, self.percent_off, self.amount_off)
        return self

    @field_validator("package_eligibility")
    @classmethod
    def _package(cls, v):
        return _check_package(v)

    @field_validator("approver")
    @classmethod
    def _approver(cls, v):
        return None if v is None else v.strip().lower()


class DiscountApprover(BaseModel):
    email: str
    name: str
    role: str


class DiscountResponse(BaseModel):
    id: int
    organization_id: int
    campaign_or_contract_id: str
    approver: str
    package_eligibility: Optional[str] = None
    currency: Optional[str] = None
    effective_start: datetime
    effective_end: Optional[datetime] = None
    is_stackable: bool
    created_at: Optional[datetime] = None
    discount_type: Optional[str] = None
    percent_off: Optional[float] = None
    amount_off: Optional[float] = None
    value_label: str = "No value set"          # "20% off", "USD 50.00 off each invoice"
    status: str = "No value"                   # Scheduled / Applied / Waiting / Expired / No value / Failed
    applied_subscription_id: Optional[str] = None
    applied_at: Optional[datetime] = None
    apply_error: Optional[str] = None

    model_config = {"from_attributes": True}

    @model_validator(mode="before")
    @classmethod
    def _derived(cls, obj):
        if isinstance(obj, dict):
            return obj
        from app.modules.billing.discount_service import describe_value, status_of

        data = {k: getattr(obj, k, None) for k in cls.model_fields if hasattr(obj, k)}
        cents = getattr(obj, "amount_off_cents", None)
        data["amount_off"] = cents / 100 if cents else None
        data["percent_off"] = float(obj.percent_off) if getattr(obj, "percent_off", None) is not None else None
        data["value_label"] = describe_value(obj)
        data["status"] = status_of(obj)
        return data


class DiscountListResponse(BaseModel):
    list: List[DiscountResponse]
    total: int


# ── Registration quotation decision (public, token-based) ──────────────────

class QuotationDecisionRequest(BaseModel):
    token: str
    decision: str  # "accept" | "reject" — validated in quotation_service.decide_quotation


class QuotationInvoiceResponse(BaseModel):
    """Authenticated, org-scoped invoice summary for the pay-invoice page —
    distinct from QuotationDecisionRequest's public token-based flow."""
    quote_number: str
    invoice_number: Optional[str] = None
    plan_id: int
    plan_code: str
    plan_name: str
    billing_cycle: str
    currency: str
    amount_display: str
    status: str
    organization_id: int
    organization_name: str


# ── Checkout session schemas (Prompt 3) ────────────────────────────────────

class CheckoutSessionRequest(BaseModel):
    organization_id: int
    plan_id: int
    billing_cycle: BillingCycle
    success_url: str                      # Stripe redirects here on success
    cancel_url: str                       # Stripe redirects here on cancel


class CheckoutSessionResponse(BaseModel):
    checkout_session_id: Optional[str] = None
    checkout_url: Optional[str] = None
    organization_id: int
    plan_id: int
    # An org that already subscribes gets its existing Stripe subscription
    # repriced in place instead of a second subscription — no Checkout
    # redirect is involved, so both session fields are null on that path.
    updated: bool = False
    unchanged: bool = False
    status: Optional[str] = None
    message: Optional[str] = None


class CheckoutConfirmRequest(BaseModel):
    organization_id: int
    checkout_session_id: str


class CheckoutConfirmResponse(BaseModel):
    status: str                       # confirmed | pending | failed
    organization_id: int
    plan_id: Optional[int] = None
    plan_code: Optional[str] = None
    subscription_status: Optional[str] = None
    message: str


# ── Provider ref schemas ────────────────────────────────────────────────────

class ProviderRefResponse(BaseModel):
    organization_id: int
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    stripe_payment_method_id: Optional[str] = None
    stripe_latest_invoice_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ── Invoice schemas ─────────────────────────────────────────────────────────

class BillingInvoiceResponse(BaseModel):
    id: int
    organization_id: int
    stripe_invoice_id: str
    amount_due_cents: int
    amount_paid_cents: int
    currency: str
    status: str
    hosted_invoice_url: Optional[str] = None
    invoice_pdf_url: Optional[str] = None
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class PlatformInvoiceItem(BillingInvoiceResponse):
    organization_name: Optional[str] = None


class InvoiceCurrencyTotal(BaseModel):
    currency: str
    billed_cents: int = 0
    paid_cents: int = 0


class InvoiceSummary(BaseModel):
    """Totals over every invoice matching the filters (not just the page shown)."""
    by_currency: List[InvoiceCurrencyTotal] = []
    open_count: int = 0


class PlatformInvoiceListResponse(BaseModel):
    list: List[PlatformInvoiceItem]
    total: int
    page: int = 1
    limit: int = 50
    summary: InvoiceSummary = InvoiceSummary()


class InvoiceListResponse(BaseModel):
    list: List[BillingInvoiceResponse]
    total: int



# ── Reconciliation schemas ──────────────────────────────────────────────────

class ReconciliationCaseResponse(BaseModel):
    # Optional: a clean-match result (or the no-case-found fallback) has no
    # BillingReconciliationCase row to report an id for — router.py's
    # reconcile_subscription omits it in both of those branches, which a
    # required int field would reject at response-validation time.
    id: Optional[int] = None
    organization_id: int
    reason: Optional[str] = None
    status: str
    local_snapshot: Optional[dict] = None
    stripe_snapshot: Optional[dict] = None
    notes: Optional[str] = None
    opened_by: Optional[str] = None
    resolved_by: Optional[str] = None
    resolved_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    # Super Admin BUG-16/25: the run's outcome in plain words, and what was compared.
    matched: Optional[bool] = None
    summary: Optional[str] = None
    comparison: Optional[List[dict]] = None
    differences: Optional[List[str]] = None
    organization_name: Optional[str] = None
    checked_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class PlatformReconciliationCaseItem(ReconciliationCaseResponse):
    organization_name: Optional[str] = None


class PlatformReconciliationCaseListResponse(BaseModel):
    list: List[PlatformReconciliationCaseItem]
    total: int
    page: int = 1
    limit: int = 50


class ReconcileRequest(BaseModel):
    organization_id: int


class ResolveReconciliationCaseRequest(BaseModel):
    notes: Optional[str] = None


# ── Webhook event schemas ───────────────────────────────────────────────────

class WebhookEventListResponse(BaseModel):
    id: int
    stripe_event_id: str
    event_type: str
    processed: bool
    error_message: Optional[str] = None
    payload: Optional[dict] = None
    created_at: Optional[datetime] = None
    processed_at: Optional[datetime] = None
    # Super Admin BUG-15: who and how much, read from the Stripe object.
    organization_id: Optional[int] = None
    organization_name: Optional[str] = None
    amount_cents: Optional[int] = None
    currency: Optional[str] = None

    model_config = {"from_attributes": True}


class WebhookReplayResponse(BaseModel):
    status: str
    message: str
    event_id: str



# ── Plan Change schemas (Prompt 4) ────────────────────────────────────────

class PlanChangePreviewRequest(BaseModel):
    plan_id: int


class PlanChangePreviewResponse(BaseModel):
    eligible: bool
    blockers: List[dict] = []
    change_type: Optional[str] = None
    from_plan_id: Optional[int] = None
    to_plan_id: Optional[int] = None
    from_plan_code: Optional[str] = None
    to_plan_code: Optional[str] = None
    effective_at: Optional[str] = None
    renewal_anchor_date: Optional[str] = None
    entitlement_delta: Optional[dict] = None
    proration_preview: Optional[dict] = None


class PlanChangeScheduleRequest(BaseModel):
    plan_id: int
    billing_cycle: BillingCycle
    effective_at: Optional[datetime] = None


class PlanChangeResponse(BaseModel):
    id: int
    organization_id: int
    organization_name: Optional[str] = None
    change_type: str
    from_plan_id: Optional[int] = None
    from_plan_code: Optional[str] = None
    to_plan_id: int
    to_plan_code: Optional[str] = None
    billing_cycle: str
    effective_at: datetime
    status: str
    blockers_snapshot: Optional[List[dict]] = None
    proration_preview: Optional[dict] = None
    entitlement_delta: Optional[dict] = None
    requested_by: Optional[str] = None
    cancel_reason: Optional[str] = None
    canceled_at: Optional[datetime] = None
    executed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class PlanChangeListResponse(BaseModel):
    list: List[PlanChangeResponse]
    total: int


class PlanChangeCancelRequest(BaseModel):
    cancel_reason: Optional[str] = None


# ── Refund / Credit schemas (Section 12 I3) ───────────────────────────────

class RefundRequest(BaseModel):
    amount_cents: int
    reason: str
    request_type: RefundRequestType = RefundRequestType.REFUND
    stripe_subscription_id: Optional[str] = None
    stripe_invoice_id: Optional[str] = None


class RefundApproveRequest(BaseModel):
    rejection_reason: Optional[str] = None


class RefundResponse(BaseModel):
    id: int
    organization_id: int
    organization_name: Optional[str] = None
    request_type: str
    amount_cents: int
    currency: str
    reason: str
    stripe_subscription_id: Optional[str] = None
    stripe_invoice_id: Optional[str] = None
    stripe_refund_id: Optional[str] = None
    status: str
    requested_by: str
    approved_by: Optional[str] = None
    rejection_reason: Optional[str] = None
    processed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class RefundListResponse(BaseModel):
    list: List[RefundResponse]
    total: int
    page: int = 1
    page_size: int = 20
    # Set when the payment provider is unavailable; the list is still served.
    provider_warning: Optional[str] = None


class RefundSummaryResponse(BaseModel):
    """Stat-card figures. Money is integer cents; every value is 0 on empty data."""
    pending_count: int = 0
    approved_total_cents: int = 0
    credits_issued_cents: int = 0
    processed_count: int = 0
    currency: str = "USD"
    provider_warning: Optional[str] = None


# ── Delinquency & Support Access (Section 10 G1-G5, Section 18 O3) ─────────

class DelinquencyStatusResponse(BaseModel):
    organization_id: int
    has_open_case: bool
    stage: Optional[str] = None
    status: Optional[str] = None
    failed_at: Optional[datetime] = None
    recovered_at: Optional[datetime] = None
    retention_hold_until: Optional[datetime] = None
    days_elapsed: Optional[int] = None


class PlatformDelinquencyItem(DelinquencyStatusResponse):
    organization_name: Optional[str] = None
    amount_outstanding_cents: Optional[int] = 0
    billing_contact_email: Optional[str] = None


class PlatformDelinquencyListResponse(BaseModel):
    list: List[PlatformDelinquencyItem]
    total: int



SUPPORT_ACCESS_MAX_TTL_HOURS = 168  # a support grant is time-bounded: at most one week


# Support access schemas have been retired in favor of just-in-time grants.
# The following models are kept for database history but no longer exposed via API.


# ── Existing foundation schemas ──────────────────────────────────────────────


# ── Commercial exception entitlements (ZHR-COM-ENT-001 §19.1) ──────────────

class CommercialExceptionRequest(BaseModel):
    """Tenant request for a time-bound entitlement override. Window is
    mandatory — an exception is never indefinite."""
    feature_key: str
    mode: str = "enabled"          # grantable: enabled | read_only
    reason: str
    starts_at: datetime
    expires_at: datetime


class CommercialExceptionResponse(BaseModel):
    id: int
    organization_id: int
    feature_key: str
    mode: str
    reason: str
    requested_by: str
    approved_by: Optional[str] = None
    starts_at: datetime
    expires_at: datetime
    status: str
    rejection_reason: Optional[str] = None
    rejected_by: Optional[str] = None
    revoked_by: Optional[str] = None
    revoked_at: Optional[datetime] = None
    approved_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CommercialExceptionListResponse(BaseModel):
    list: List[CommercialExceptionResponse]
    total: int


class CommercialExceptionDecisionRequest(BaseModel):
    decision_reason: Optional[str] = None


# ── Customer Self-Serve Billing (/billing/me/*) — Prompt 6 ────────────────

class MeSubscriptionResponse(BaseModel):
    """Subscription scoped to the caller's own organization. Trimming (Section 19)
    is applied server-side for HR Admin only: financial detail and billing
    classification are nulled as in to_overview_response(trimmed=True).
    Organization Admin ("admin") is an org decision-maker and gets the full
    response. evaluation_ends_at is never trimmed — the trial countdown isn't
    financial detail and both admin and hr_admin should see it."""
    organization_id: int
    billing_classification: Optional[str] = None
    status: Optional[str] = None
    billing_channel: Optional[str] = None
    plan_id: Optional[int] = None
    plan_code: Optional[str] = None
    plan_name: Optional[str] = None
    billing_cycle: Optional[str] = None
    price_catalog_version: Optional[str] = None
    billing_metric: Optional[str] = None
    quantity: Optional[int] = None
    committed_quantity: Optional[int] = None
    renewal_anchor_date: Optional[datetime] = None
    commercial_effective_at: Optional[datetime] = None
    billing_timezone: Optional[str] = None
    service_start_at: Optional[datetime] = None
    evaluation_ends_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class MeEntitlementsResponse(BaseModel):
    organization_id: int
    catalog_version: str
    states: dict
    contract_overrides: dict


class MeCancelRequest(BaseModel):
    reason: Optional[str] = None
    effective_at: Optional[datetime] = None


class MeReactivateRequest(BaseModel):
    reason: Optional[str] = None


class MeReactivateResponse(BaseModel):
    organization_id: int
    status: str
    plan_code: Optional[str] = None
    billing_empty_card: bool = False


class MeDowngradeImpactRequest(BaseModel):
    target_plan_code: str


class MeDowngradeImpactResponse(BaseModel):
    organization_id: int
    eligible: bool
    blockers: List[dict] = []
    current_plan_code: Optional[str] = None
    target_plan_code: str
    # BUG-48: what the confirmation shows — when the change happens and which features stop working then
    effective_at: Optional[datetime] = None
    features_lost: List[str] = []
