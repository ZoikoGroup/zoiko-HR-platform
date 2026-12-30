"""E-mails and integration events for generated documents.

Privacy rule (ZHR-ELT-TPL-001 §6): no document contents in notifications, logs or events. E-mails carry the document number,
a neutral label ("Document AB-2026-000012", or the template title for C2 documents only), dates and a link. Events carry ids,
numbers, template ids and statuses. Failures are logged by id and never break the action that triggered them.
"""
from __future__ import annotations

import contextvars
import logging
from contextlib import contextmanager
from typing import Optional

from app.config import settings
from app.modules.doc_templates.models import GeneratedDocument
from app.modules.doc_templates import registry

logger = logging.getLogger("zoiko.doc_templates")

ACTION_TEXT = {
    "ACKNOWLEDGE": ("Read and acknowledge", "read and acknowledge"),
    "SIGN_EMPLOYEE": ("Review and sign", "review and sign"),
    "SIGN_BOTH": ("Review and sign", "review and sign"),
    "SIGN_CANDIDATE": ("Review and sign", "review and sign"),
    "NONE": ("Read", "read"),
}


def app_url(path: str) -> str:
    return f"{(settings.FRONTEND_URL or '').rstrip('/')}{path}"


def label(doc: GeneratedDocument) -> str:
    """What an e-mail may call the document. C3/C4 titles can reveal a case or a medical matter, so they are never used."""
    if doc.sensitivity == "C2":
        return f"{doc.title} ({doc.document_number})"
    return f"Confidential document {doc.document_number}"


def fmt_day(value) -> Optional[str]:
    return value.strftime("%b %d, %Y") if value else None


def _first_name(person) -> str:
    return getattr(person, "first_name", None) or "there"


EMAIL_ATTEMPTS = 3


def _safe(fn, doc_id, what, *, attempts=EMAIL_ATTEMPTS):
    """Send an e-mail, retrying a transient failure (no sleep: the next attempt is immediate). Failures are logged by id only and
    never break the action that triggered them."""
    for attempt in range(1, attempts + 1):
        try:
            result = fn()
            if result is not False:
                return True
        except Exception:
            pass
        if attempt == attempts:
            logger.warning("doc_templates: %s e-mail failed for document id %s after %s attempts", what, doc_id, attempt)
    return False


def event(db, name: str, doc: GeneratedDocument) -> None:
    try:
        from app.modules.integrations.events import emit_event
        emit_event(db, name, {"id": doc.id, "document_number": doc.document_number, "canonical_id": doc.canonical_id,
                              "status": doc.status}, doc.organization_id)
    except Exception:
        logger.warning("doc_templates: event %s failed for document id %s", name, doc.id)


def variant_event(db, name: str, variant, organization_id: Optional[int]) -> None:
    try:
        from app.modules.integrations.events import emit_event
        emit_event(db, name, {"id": variant.id, "canonical_id": variant.canonical_id, "version": variant.version,
                              "status": variant.status}, organization_id)
    except Exception:
        logger.warning("doc_templates: event %s failed for variant id %s", name, variant.id)


def action_required(db, doc: GeneratedDocument, person, issuer) -> None:
    from app.services import email_service
    email = getattr(person, "work_email", None) or getattr(person, "email", None)
    if not email:
        return
    action_label, phrase = ACTION_TEXT.get(doc.execution_mode, ACTION_TEXT["NONE"])
    issuer_name = getattr(getattr(issuer, "organization", None), "organization_name", None) or "your HR team"
    url = app_url(f"/employee/documents/company?generated={doc.id}")
    from app.modules.doc_templates.golive import notify_in_app
    notify_in_app(db, doc, person)              # the in-app inbox: document number only (sign / acknowledge / issued, A5)
    if doc.family_id in registry.COMPENSATION_FAMILIES:
        # compensation letters never name an amount, a revision or even the letter type in an e-mail
        _safe(lambda: email_service.send_compensation_document_available_email(
            email, _first_name(person), doc.document_number, url, db=db, organization_id=doc.organization_id), doc.id, "compensation")
        return
    if doc.distribution_id:
        _safe(lambda: email_service.send_policy_published_email(
            email, _first_name(person), doc.title if doc.sensitivity == "C2" else "a policy", doc.document_number, phrase,
            fmt_day(doc.due_by), url, db=db, organization_id=doc.organization_id), doc.id, "policy published")
        return
    _safe(lambda: email_service.send_document_action_required_email(
        email, _first_name(person), label(doc), doc.document_number, action_label, phrase, issuer_name, fmt_day(doc.due_by), url,
        db=db, organization_id=doc.organization_id), doc.id, "action required")


def reminder(db, doc: GeneratedDocument, person) -> None:
    from app.services import email_service
    email = getattr(person, "work_email", None) or getattr(person, "email", None)
    if not email:
        return
    _, phrase = ACTION_TEXT.get(doc.execution_mode, ACTION_TEXT["NONE"])
    _safe(lambda: email_service.send_document_reminder_email(
        email, _first_name(person), label(doc), doc.document_number, phrase, fmt_day(doc.due_by),
        app_url(f"/employee/documents/company?generated={doc.id}"), db=db, organization_id=doc.organization_id), doc.id, "reminder")


def candidate_link(db, doc: GeneratedDocument, candidate, raw_token: str, expires_at, organization_name: str,
                   *, wait: bool = False) -> bool:
    from app.services import email_service
    url = app_url(f"/sign/{raw_token}")
    from app.modules.hr.offer_letter_template import LETTER_IDS
    errors = [] if wait else None
    sent = _safe(lambda: email_service.send_candidate_document_sign_email(
        candidate.email, (getattr(candidate, "name", None) or getattr(candidate, "candidate_name", None) or "there").split()[0],
        organization_name, doc.document_number, fmt_day(expires_at), url, fmt_day(doc.due_by), db=db,
        organization_id=doc.organization_id, wait=wait, error_out=errors, sender=_issuer(db, doc),
        offer_letter=doc.canonical_id in LETTER_IDS), doc.id, "candidate link",
        attempts=1 if wait else EMAIL_ATTEMPTS)
    doc._delivery_errors = list(errors or [])           # why it failed, for the message HR sees (not stored)
    return sent


def delivery_problem(errors) -> str:
    """The delivery error in words HR can act on."""
    text = " ".join(str(e) for e in (errors or [])).lower()
    if "535" in text or "authentication" in text or "username and password" in text:
        return ("The mail server rejected the sign-in of the sending mailbox (SMTP_USERNAME / SMTP_PASSWORD). Update the "
                "mailbox password in the email settings, then send again.")
    if "not configured" in text or "smtp_host" in text or "no smtp" in text:
        return "Email sending is not set up on this server (SMTP settings are missing). Set them, then send again."
    if any(k in text for k in ("timed out", "timeout", "connection refused", "unreachable", "getaddrinfo", "network")):
        return "The mail server could not be reached (SMTP_HOST / SMTP_PORT, or the network). Check them, then send again."
    if any(k in text for k in ("550", "553", "recipient", "mailbox unavailable", "invalid address")):
        return "The mail server refused the candidate's e-mail address. Check the address on the candidate, then send again."
    return "Check the email (SMTP) settings, then send again."


def sign_code(db, doc: GeneratedDocument, email: str, first_name: str, code: str) -> bool:
    """True when the code e-mail was accepted for delivery."""
    from app.services import email_service
    return _safe(lambda: email_service.send_document_sign_code_email(
        email, first_name or "there", doc.document_number, code, settings.DOC_SIGN_OTP_TTL_MINUTES, db=db,
        organization_id=doc.organization_id), doc.id, "sign code")


def _issuer(db, doc: GeneratedDocument):
    """The colleague a candidate's document e-mail comes from (who issued or requested it): signs it and gets the replies.
    None when unknown; the e-mail then signs as the organization's HR contact or team."""
    try:
        people = {p.id: p for p in _hr_people(db, doc)}
        return people.get(doc.issued_by) or people.get(doc.requested_by)
    except Exception:
        return None


def _hr_people(db, doc: GeneratedDocument) -> list:
    from app.modules.employee.models import Employee
    ids = {i for i in (doc.requested_by, doc.issued_by) if i}
    return db.query(Employee).filter(Employee.id.in_(ids or [-1]), Employee.is_active.is_(True)).all()


# recruitment offer letters (recruitment_documents.OFFER_LETTERS): HR is told by the offer-outcome e-mail instead
_OFFER_LETTER_IDS = ("HR-HIR-011", "HR-HIR-012", "HR-HIR-014", "HR-HIR-015", "HR-HIR-016", "HR-HIR-017")


def _is_recruitment_offer_letter(doc: GeneratedDocument) -> bool:
    return doc.canonical_id in _OFFER_LETTER_IDS and (doc.source_ref or "").startswith("recruitment_offer:")


def executed(db, doc: GeneratedDocument) -> None:
    from app.services import email_service
    if _is_onboarding_document(db, doc):
        return          # onboarding documents: HR gets one summary email when the new hire submits the package
    if _is_recruitment_offer_letter(doc):
        return          # the signed offer letter: HR gets the "Offer accepted" e-mail, the candidate one welcome e-mail
    for person in _hr_people(db, doc):
        _safe(lambda p=person: email_service.send_document_executed_email(
            p.work_email or p.email, _first_name(p), label(doc), doc.document_number,
            doc.status_changed_at.strftime("%b %d, %Y %H:%M UTC") if doc.status_changed_at else "",
            app_url(f"/zoiko-hr/documents/generated?id={doc.id}"), db=db, organization_id=doc.organization_id), doc.id, "executed")


def _is_onboarding_document(db, doc: GeneratedDocument) -> bool:
    if getattr(doc, "subject_type", None) == "new_hire":
        return True
    try:
        from app.modules.hr import onboarding_package
        return onboarding_package.hire_for_document(db, doc) is not None
    except Exception:
        return False


def declined(db, doc: GeneratedDocument, party: str) -> None:
    from app.services import email_service
    for person in _hr_people(db, doc):
        _safe(lambda p=person: email_service.send_document_declined_email(
            p.work_email or p.email, _first_name(p), label(doc), doc.document_number, party.capitalize(),
            app_url(f"/zoiko-hr/documents/generated?id={doc.id}"), db=db, organization_id=doc.organization_id), doc.id, "declined")


def expired(db, doc: GeneratedDocument) -> None:
    from app.services import email_service
    for person in _hr_people(db, doc):
        _safe(lambda p=person: email_service.send_document_expired_email(
            p.work_email or p.email, _first_name(p), label(doc), doc.document_number, fmt_day(doc.expires_at) or "",
            app_url(f"/zoiko-hr/documents/generated?id={doc.id}"), db=db, organization_id=doc.organization_id), doc.id, "expired")


def variant_review(db, variant, reviewers, author, step_label: str, jurisdiction: str) -> None:
    from app.services import email_service
    author_name = " ".join(p for p in (getattr(author, "first_name", None), getattr(author, "last_name", None)) if p) or "a colleague"
    for person in reviewers:
        _safe(lambda p=person: email_service.send_template_variant_review_required_email(
            p.work_email or p.email, _first_name(p), variant.canonical_id, variant.version, jurisdiction, author_name, step_label,
            app_url(f"/zoiko-hr/documents/templates/{variant.canonical_id}?variant={variant.id}"), db=db,
            organization_id=p.organization_id), variant.id, "variant review")


# While set to a list, candidate "document available" e-mails are held in it instead of being sent: the offer-accepted
# welcome e-mail carries their link and attachment (one e-mail on acceptance). Each item keeps a `send` callable so the
# e-mail can still go out on its own if the welcome e-mail is not sent.
_HELD_CANDIDATE_MAIL: contextvars.ContextVar[Optional[list]] = contextvars.ContextVar("held_candidate_mail", default=None)


@contextmanager
def hold_candidate_mail(into: list):
    token = _HELD_CANDIDATE_MAIL.set(into)
    try:
        yield into
    finally:
        _HELD_CANDIDATE_MAIL.reset(token)


def candidate_view_link(db, doc: GeneratedDocument, candidate, raw_token: str, expires_at, organization_name: str, attachment=None) -> None:
    """A document the candidate only needs to read (privacy notice, rejection, withdrawal, acceptance confirmation)."""
    from app.services import email_service
    url = app_url(f"/sign/{raw_token}")
    first = (getattr(candidate, "name", None) or getattr(candidate, "candidate_name", None) or "there").split()[0]
    email, doc_id, number, doc_label, org_id = candidate.email, doc.id, doc.document_number, label(doc), doc.organization_id
    expires = fmt_day(expires_at)
    sender = _issuer(db, doc)

    def send():
        return _safe(lambda: email_service.send_candidate_document_available_email(
            email, first, organization_name, doc_label, number, expires, url,
            attachment=attachment, db=db, organization_id=org_id, sender=sender), doc_id, "candidate view link")

    held = _HELD_CANDIDATE_MAIL.get()
    if held is not None:
        held.append({"label": doc.title if doc.sensitivity == "C2" else doc_label, "url": url, "attachment": attachment,
                     "send": send})
        return
    send()
