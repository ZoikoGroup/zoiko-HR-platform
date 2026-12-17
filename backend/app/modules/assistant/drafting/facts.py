"""D9 verified facts: the drafting core's view of them. The implementation reads Zoiko HR records (employee, offboarding
case, employer entity, organization), so it lives in the product adapter (adapters/zoiko_hr/draft_facts.py); the assistant
core reaches HR data only through adapters/ (architecture plan, Step A)."""
from app.modules.assistant.adapters.zoiko_hr.draft_facts import (  # noqa: F401
    FACT_LABELS, Facts, FactsBlocked, for_organization, for_subject, not_joining, resolve_jurisdiction,
)
