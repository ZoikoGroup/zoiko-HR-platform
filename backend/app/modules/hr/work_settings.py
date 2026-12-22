"""Per-organization settings for the Prompt 3 document flows (policies, leave, working time, compensation).

Stored in `organization_configs` (one row per key, category = the group), like the recruitment privacy settings of Prompt 2, so a
new setting needs no migration. A setting with no default stays empty until the organization sets it: a policy field that reads
it is then missing and preflight refuses the document (fail closed) instead of printing an invented value.
"""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from fastapi import HTTPException

from app.modules.hr.models import OrganizationConfig

# key -> (type, default, description)
SETTINGS: dict[str, tuple[type, Any, str]] = {
    # policies (org-wide; owner_name / contact / scope_statement may also be set per policy: policies.<ID>.<field>)
    "policies.owner_name": (str, None, "Default policy owner"),
    "policies.contact": (str, None, "Default contact for policy questions"),
    "policies.scope_statement": (str, None, "Default 'applies to' statement"),
    "policies.review_months": (int, 12, "Months between policy reviews"),
    "policies.privacy_contact": (str, None, "Privacy / data protection contact"),
    "policies.absence_notification_rule": (str, None, "When to report an unplanned absence"),
    "policies.default_probation_months": (int, None, "Default probation length (months) where the contract is silent"),
    "policies.remote_cost_support": (str, None, "Support with remote working costs"),
    "policies.core_hours": (str, None, "Core hours"),
    "policies.leave_year_label": (str, None, "Leave year (when leave settings do not define it)"),
    "policies.annual_leave_notice_days": (int, None, "Days of notice for annual leave requests"),
    "policies.self_certification_days": (int, None, "Days of absence before evidence may be requested"),
    "policies.travel_class_rules": (str, None, "Class of travel and accommodation rules"),
    "policies.travel_assistance_contact": (str, None, "Travel assistance contact"),
    "policies.expense_limits_summary": (str, None, "Expense limits (when travel settings do not describe them)"),
    "policies.claim_deadline_days": (int, None, "Days to submit an expense claim"),
    "policies.eap_contact": (str, None, "Employee assistance programme contact"),
    "policies.claim_dispute_days": (int, None, "Days to dispute an expense decision"),
    # working time
    "attendance.standard_workday_hours": (Decimal, None, "Standard working day for timekeeping (hours)"),
    "attendance.shift_change_notice_days": (int, None, "Normal notice for a shift change (days)"),
    # attendance engine (attendance plan §4): grace, half day, overtime, default shift, punching, edits
    "attendance.grace_minutes": (int, 10, "Minutes after the shift start before a check-in counts as late (when the shift sets none)"),
    "attendance.half_day_min_hours": (Decimal, Decimal("4"), "Net hours below which a worked day counts as a half day"),
    "attendance.min_present_hours": (Decimal, Decimal("1"),
                                     "Net hours below which a worked day counts as absent (from here up to the half-day threshold: half day)"),
    "attendance.overtime_requires_approval": (bool, True, "Overtime counts only when an overtime request is approved"),
    "attendance.default_shift_id": (int, None, "Shift used for people with no roster entry or assigned shift"),
    "attendance.auto_close_punch_out": (bool, True, "Close a day with no punch-out as a missed punch at the end of the day"),
    "attendance.allow_web_punch": (bool, True, "Employees may punch in and out in the browser"),
    "attendance.edit_lock_days": (int, None, "Days after which past attendance can no longer be edited (empty: no limit)"),
    # leave
    "leave.document_map": (dict, None, "Leave type -> documents generated on creation / decision"),
    "leave.bereavement_evidence_enabled": (bool, False, "Ask for evidence of bereavement (only where policy allows)"),
    # performance and learning
    "performance.calibration_required": (bool, False, "Appraisals are calibrated by someone else before they are final"),
    "learning.reminder_days": (str, "60,30,7", "Days before a certification or training expires to remind the holder"),
    # compensation
    "compensation.managers_see_reports": (bool, False, "Managers may see compensation documents of their reports"),
    "compensation.expense_second_approval_threshold": (Decimal, None, "Claims above this total need a second approver"),
    # Copilot AI drafts (assistant/drafting/legal_review.py): types needing Legal review, and the Legal reviewers
    "copilot.legal_review_types": (str, None, "AI draft types that need a Legal reviewer's approval (comma-separated)"),
    "copilot.legal_reviewers": (str, None, "Legal reviewers for AI drafts (employee ids, comma-separated)"),
}
GROUP_ROLES = {"policies": "hr", "attendance": "hr", "leave": "hr", "compensation": "admin", "performance": "hr", "learning": "hr",
               "copilot": "admin"}
PER_POLICY_FIELDS = ("owner_name", "contact", "scope_statement")


def _cast(raw: Optional[str], typ):
    if raw in (None, ""):
        return None
    try:
        if typ is bool:
            return str(raw).lower() in ("1", "true", "yes", "on")
        if typ is int:
            return int(raw)
        if typ is Decimal:
            return Decimal(str(raw))
        if typ is dict:
            v = json.loads(raw)
            return v if isinstance(v, dict) else None
    except (ValueError, InvalidOperation, json.JSONDecodeError):
        return None
    return str(raw)


def _row(db, organization_id: int, key: str):
    return db.query(OrganizationConfig).filter(OrganizationConfig.organization_id == organization_id,
                                               OrganizationConfig.key == key).first()


def _type_of(key: str):
    if key in SETTINGS:
        return SETTINGS[key][0]
    parts = key.split(".")
    if len(parts) == 3 and parts[0] == "policies" and parts[2] in PER_POLICY_FIELDS:
        return str
    raise KeyError(key)


# ── read cache ───────────────────────────────────────────────────────────────────────────────────────────────────
# A document pulls ~20 settings and a bulk policy rollout renders hundreds of documents: one query per key made that the
# largest cost of a rollout. All of an organization's settings are read in one query and kept on the session until it
# commits, rolls back, or flushes a change to any organization_configs row, so a value saved is always read back at once.
_CACHE_KEY = "work_settings_values"
_PREFIXES = sorted({k.split(".", 1)[0] for k in SETTINGS})


def _values(db, organization_id: int) -> dict:
    info = getattr(db, "info", None)
    cache = info.setdefault(_CACHE_KEY, {}) if isinstance(info, dict) else {}
    if organization_id not in cache:
        from sqlalchemy import or_
        rows = (db.query(OrganizationConfig.key, OrganizationConfig.value)
                .filter(OrganizationConfig.organization_id == organization_id,
                        or_(*[OrganizationConfig.key.like(f"{p}.%") for p in _PREFIXES])).all())
        cache[organization_id] = {k: v for k, v in rows}
    return cache[organization_id]


def _drop_cache(session, *_args) -> None:
    session.info.pop(_CACHE_KEY, None)


def _drop_on_config_change(session, _flush_context, _instances) -> None:
    if _CACHE_KEY in session.info and any(isinstance(o, OrganizationConfig)
                                          for o in (*session.new, *session.dirty, *session.deleted)):
        session.info.pop(_CACHE_KEY, None)


def _install_cache_events() -> None:
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    if not event.contains(Session, "after_commit", _drop_cache):
        event.listen(Session, "after_commit", _drop_cache)
        event.listen(Session, "after_rollback", _drop_cache)
        event.listen(Session, "after_soft_rollback", _drop_cache)
        event.listen(Session, "before_flush", _drop_on_config_change)


_install_cache_events()


def get(db, organization_id: int, key: str):
    typ = _type_of(key)
    value = _cast(_values(db, organization_id).get(key), typ)
    return SETTINGS[key][1] if value is None and key in SETTINGS else value


def group(db, organization_id: int, prefix: str) -> dict:
    out = {k.split(".", 1)[1]: get(db, organization_id, k) for k in SETTINGS if k.startswith(prefix + ".")}
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in out.items()}


def save(db, actor, data: dict, prefix: str) -> dict:
    """Validated write of `prefix.*` settings; unknown keys are refused (422)."""
    from app.modules.doc_templates import access
    if GROUP_ROLES.get(prefix) == "admin":
        access.require_org_admin(actor)
    else:
        access.require_hr(actor)
    for short, value in (data or {}).items():
        key = f"{prefix}.{short}"
        try:
            typ = _type_of(key)
        except KeyError:
            raise HTTPException(422, f"Unknown setting {short}.")
        if value not in (None, "") and typ in (int, Decimal):
            try:
                if (int(value) if typ is int else Decimal(str(value))) < 0:
                    raise ValueError
            except (ValueError, InvalidOperation):
                raise HTTPException(422, f"{short} must be a non-negative number.")
        if typ is dict and value is not None and not isinstance(value, dict):
            raise HTTPException(422, f"{short} must be an object.")
        row = _row(db, actor.organization_id, key)
        if row is None:
            row = OrganizationConfig(organization_id=actor.organization_id, key=key, category=prefix,
                                     description=(SETTINGS.get(key) or (None, None, f"Policy setting {short}"))[2][:255])
            db.add(row)
        if value is None or value == "":
            row.value = ""
        elif typ is bool:
            row.value = "true" if value else "false"
        elif typ is dict:
            row.value = json.dumps(value)
        else:
            row.value = str(value).strip()[:2000]
    if prefix == "attendance":
        _check_attendance_thresholds(db, actor.organization_id)
    db.commit()
    return group(db, actor.organization_id, prefix)


def _check_attendance_thresholds(db, organization_id: int) -> None:
    """The minimum worked time for a day to count at all may not exceed the half-day threshold (pending, unflushed
    writes are read back through the session, so the check sees the values being saved)."""
    db.flush()
    minimum = get(db, organization_id, "attendance.min_present_hours")
    half = get(db, organization_id, "attendance.half_day_min_hours")
    if minimum is not None and half is not None and minimum > half:
        db.rollback()
        raise HTTPException(422, "min_present_hours cannot be more than half_day_min_hours.")
