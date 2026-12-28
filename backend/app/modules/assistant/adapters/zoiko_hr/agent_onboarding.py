"""M6.2: the "prepare the onboarding for <new hire>" goal for the workflow agent (assistant/agent).

Each step calls the same onboarding function the Onboarding screens use, with the organization's own settings, and
says whether it is still needed (checked when the plan is built and again just before it runs):

  assign_checklists        the organization's default checklists (Onboarding settings); assigning notifies the task
                           owners, so it is an outward step
  request_documents        the organization's required document categories; the new hire is not e-mailed here
                           (the portal invite tells them)
  prepare_welcome_letter   the commencement / welcome letter (HR-ONB-007) prepared in Generated documents for the
                           new hire's employee account (created at offer acceptance; the letter carries the employee
                           number), as the AI Drafts handoff does; never issued, sent or signed by the agent
  send_portal_invite       the pre-onboarding portal link e-mailed to the new hire: outward

The step that starts onboarding as a whole (onboarding_flow.start_onboarding) is not used: it swallows its own errors,
so the agent could not say honestly what was done.
"""
from __future__ import annotations

import datetime as dt

from app.modules.assistant.adapters.base import ActionRefused
from app.modules.assistant.agent.registry import INTERNAL, OUTWARD, GoalSpec, PlanBlocked, StepCheck, StepSpec

WELCOME_LETTER = "HR-ONB-007"
_DEAD_DOCUMENT = ("CANCELLED", "REJECTED", "DECLINED", "EXPIRED", "FAILED")


def _refusal(exc) -> str:
    """The product's own message from a refused call (BadRequest / NotFound / HTTPException detail)."""
    msg = getattr(exc, "message", None)
    if msg:
        return str(msg)
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("code") or "Refused.")
    return str(detail or exc)


# ── subject ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _resolve(db, actor, hire_id: int):
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingNewHire
    hire = (db.query(OnboardingNewHire)
            .filter(OnboardingNewHire.id == hire_id, OnboardingNewHire.organization_id == actor.organization_id,
                    OnboardingNewHire.is_deleted == False).first())  # noqa: E712
    if hire is None:
        raise PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    if hire.status not in onboarding_flow.ACTIVE_STATUSES:
        raise PlanBlocked("ONBOARDING_NOT_ACTIVE", f"Onboarding for {hire.candidate_name} is {hire.status.replace('_', ' ')}.")
    return hire


def _label(hire) -> str:
    return f"{hire.candidate_name} ({hire.position})"


def _snapshot(db, actor, hire) -> dict:
    """What the plan depends on: if any of this changes before confirmation, the plan is rebuilt."""
    return {"status": hire.status, "joining_date": hire.joining_date, "email": hire.email, "position": hire.position,
            "manager_id": hire.manager_id, "work_country": hire.work_country, "employee_id": hire.employee_id}


def find(db, organization_id: int, name: str):
    """The one active new hire of this organization the name points to: (id, None) or (None, what to ask)."""
    from sqlalchemy import func

    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingNewHire as H
    q = db.query(H).filter(H.organization_id == organization_id, H.is_deleted == False,  # noqa: E712
                           H.status.in_(onboarding_flow.ACTIVE_STATUSES))
    n = (name or "").strip().lower()
    hits = q.filter(func.lower(H.candidate_name) == n).all()
    if not hits:
        hits = [h for h in q.filter(func.lower(H.candidate_name).like(n + "%")).all()]
    if not hits:
        return None, (f"I couldn't find a new hire called \"{name}\" whose onboarding is in progress. "
                      "Check the name in Onboarding → New Hires.")
    if len(hits) > 1:
        listed = "; ".join(f"{h.candidate_name} ({h.position}, starting {h.joining_date or 'date not set'})" for h in hits[:6])
        return None, f"More than one new hire matches \"{name}\": {listed}. Ask again with the full name."
    return hits[0].id, None


# ── steps ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _settings(db, hire):
    from app.modules.hr import onboarding_flow
    return onboarding_flow.get_settings(db, hire.organization_id)


def _missing_checklists(db, hire) -> list:
    from app.modules.hr.models import OnboardingChecklist as C
    wanted = [int(t) for t in (_settings(db, hire).auto_template_ids or [])]
    if not wanted:
        return []
    templates = db.query(C).filter(C.id.in_(wanted), C.organization_id == hire.organization_id,
                                   C.onboarding_new_hire_id.is_(None), C.is_deleted == False).all()  # noqa: E712
    have = {t for (t,) in db.query(C.template_id).filter(C.onboarding_new_hire_id == hire.id, C.is_deleted == False)}  # noqa: E712
    return [t for t in templates if t.id not in have]


def _check_checklists(db, actor, hire) -> StepCheck:
    if not (_settings(db, hire).auto_template_ids or []):
        return StepCheck(True, "Assign the default onboarding checklists",
                         unavailable="No default checklist is set. Choose one in Onboarding → Settings.")
    missing = _missing_checklists(db, hire)
    if not missing:
        return StepCheck(False, "The default checklists are already assigned")
    owners = {i.assignee_employee_id for t in missing for i in t.items if not i.is_deleted and i.assignee_employee_id}
    names = ", ".join(f"'{t.name}'" for t in missing)
    tell = f"; {len(owners)} task owner(s) are notified" if owners else "; no task owners to notify"
    return StepCheck(True, f"Assign {names}{tell}")


def _run_checklists(db, actor, hire, key) -> dict:
    from app.modules.hr import service
    done = []
    for t in _missing_checklists(db, hire):
        try:
            done.append(service.assign_checklist_template(db, hire.id, t.id, hire.organization_id).id)
        except Exception as e:                                       # BadRequest / NotFound from the onboarding service
            if getattr(e, "status_code", 500) < 500:
                raise ActionRefused(_refusal(e)) from e
            raise
    return {"checklist_ids": done}


def _missing_categories(db, hire) -> list[str]:
    from app.modules.hr import onboarding_org_settings as OS
    from app.modules.hr.models import OnboardingDocument as D
    from app.modules.hr.onboarding_package import PACKAGE_CATEGORIES
    wanted = [c for c in (_settings(db, hire).required_document_categories or []) if c not in PACKAGE_CATEGORIES]
    active = OS.active_keys(db, hire.organization_id)
    have = {d.category for d in db.query(D).filter(D.onboarding_new_hire_id == hire.id, D.is_deleted == False,  # noqa: E712
                                                   D.status != "rejected").all()
            if d.kind != "form" and not d.form_submission_id}
    return [c for c in dict.fromkeys(wanted) if c in active and c not in have]


def _check_documents(db, actor, hire) -> StepCheck:
    if not (_settings(db, hire).required_document_categories or []):
        return StepCheck(True, "Request the required documents",
                         unavailable="No required documents are set. Choose them in Onboarding → Settings.")
    missing = _missing_categories(db, hire)
    if not missing:
        return StepCheck(False, "The required documents are already requested")
    from app.modules.hr import onboarding_org_settings as OS
    labels = ", ".join(OS.label_for(db, hire.organization_id, c) for c in missing)
    return StepCheck(True, f"Request {labels} (the portal invite tells the new hire)")


def _run_documents(db, actor, hire, key) -> dict:
    from app.modules.hr import onboarding_flow
    try:
        created = onboarding_flow.request_documents(db, hire, _missing_categories(db, hire), notify=False)
    except Exception as e:
        if getattr(e, "status_code", 500) < 500:
            raise ActionRefused(_refusal(e)) from e
        raise
    return {"document_request_ids": [d.id for d in created]}


def _existing_letter(db, hire):
    from sqlalchemy import and_, or_

    from app.modules.doc_templates.models import GeneratedDocument as G
    about = [and_(G.subject_type == "new_hire", G.subject_id == hire.id)]
    if hire.employee_id:
        about.append(and_(G.subject_type == "employee", G.subject_id == hire.employee_id))
    return (db.query(G).filter(G.organization_id == hire.organization_id, G.canonical_id == WELCOME_LETTER, or_(*about),
                               G.status.notin_(_DEAD_DOCUMENT)).first())


_NO_ACCOUNT = ("The welcome letter is prepared for the new hire's employee account, which is created when the offer is "
               "accepted. Link or create it in Onboarding → New Hires.")


_ENGINE_REASONS = {
    "NO_ACTIVE_VARIANT": ("The welcome letter is not released for this country yet. An organization admin can release it: "
                          "open a welcome letter draft in Documents → AI Drafts and choose \"Set up onboarding documents\"."),
    "NO_ACTIVE_PACK": "Documents are not set up for this new hire's work country yet (Documents → Jurisdiction Packs).",
    "NO_EMPLOYER_ENTITY": "No employing legal entity is set up (Organization Admin → Legal Entities).",
    "WORK_COUNTRY_UNKNOWN": "The new hire's work country is not set.",
}


_FIELD_WORDS = {"worker.employee_code": "the employee number (it exists once onboarding creates the employee account)"}


def _engine_reason(result) -> str:
    reasons = list(result.reasons or ["PREFLIGHT_DENIED"])
    missing = [r.split(":", 1)[1] for r in reasons if r.startswith("MISSING_FIELD:")] + list(result.missing_fields or [])
    if missing:
        words = [_FIELD_WORDS.get(f, str(f).split(".")[-1].replace("_", " ")) for f in dict.fromkeys(missing)][:6]
        return "The welcome letter needs " + ", ".join(words) + "."
    code = reasons[0]
    return _ENGINE_REASONS.get(code, f"The document engine cannot prepare it yet ({code}).")


def _check_letter(db, actor, hire) -> StepCheck:
    if _existing_letter(db, hire) is not None:
        return StepCheck(False, "The welcome letter is already in Generated documents")
    if not hire.employee_id:
        return StepCheck(True, "Prepare the welcome letter", unavailable=_NO_ACCOUNT)
    from app.modules.doc_templates import preflight
    sp = db.begin_nested()                                           # a dry run: nothing is kept
    try:
        r = preflight.run_preflight(db, organization_id=actor.organization_id, actor=actor, canonical_id=WELCOME_LETTER,
                                    subject_type="employee", subject_id=hire.employee_id, organization=actor.organization)
    finally:
        sp.rollback()
    if not r.allowed:
        return StepCheck(True, "Prepare the welcome letter", unavailable=_engine_reason(r))
    return StepCheck(True, "Prepare the welcome letter in Generated documents (not issued: you issue it there)")


def _run_letter(db, actor, hire, key) -> dict:
    from app.modules.doc_templates import service as docs
    if not hire.employee_id:
        raise ActionRefused(_NO_ACCOUNT)
    try:
        doc = docs.generate(db, actor, canonical_id=WELCOME_LETTER, subject_type="employee", subject_id=hire.employee_id,
                            source_ref=f"copilot-agent:{key}", idempotency_key=key)
    except docs.PreflightDenied as e:
        raise ActionRefused(_engine_reason(e.result)) from e
    db.commit()
    return {"document_id": doc.id, "document_number": doc.document_number}


def _check_invite(db, actor, hire) -> StepCheck:
    if hire.portal_invited_at and hire.portal_expires_at and hire.portal_expires_at > dt.datetime.utcnow():
        return StepCheck(False, f"The portal invite was already sent on {hire.portal_invited_at:%d %b %Y}")
    if not hire.email:
        return StepCheck(True, "Send the pre-onboarding portal invite", unavailable="The new hire has no e-mail address.")
    if (hire.email_status or "") == "bounced":
        return StepCheck(True, "Send the pre-onboarding portal invite",
                         unavailable="E-mail to the new hire's address bounced. Correct it in Onboarding → New Hires.")
    from app.modules.hr import welcome_message
    if welcome_message.start_passed(hire):
        return StepCheck(True, "Send the pre-onboarding portal invite",
                         unavailable="The new hire's start date has passed. Update it in Onboarding → New Hires, then send the link.")
    return StepCheck(True, f"E-mail the pre-onboarding portal link to {hire.candidate_name}")


def _run_invite(db, actor, hire, key) -> dict:
    from app.modules.hr import onboarding_flow
    try:
        onboarding_flow.issue_portal_link(db, hire, send=True)
    except Exception as e:
        if getattr(e, "status_code", 500) < 500:
            raise ActionRefused(_refusal(e)) from e
        raise
    return {"invited": True}                                         # never the link itself


PREPARE_ONBOARDING = GoalSpec(
    goal_id="prepare_onboarding", version="1", title="Prepare the onboarding", subject_type="new_hire",
    resolve=_resolve, label=_label, snapshot=_snapshot,
    steps=(
        StepSpec("assign_checklists", "Assign onboarding checklists", OUTWARD, _check_checklists, _run_checklists),
        StepSpec("request_documents", "Request documents from the new hire", INTERNAL, _check_documents, _run_documents),
        StepSpec("prepare_welcome_letter", "Prepare the welcome letter", INTERNAL, _check_letter, _run_letter),
        StepSpec("send_portal_invite", "Send the pre-onboarding portal invite", OUTWARD, _check_invite, _run_invite),
    ),
)

GOALS = {PREPARE_ONBOARDING.goal_id: PREPARE_ONBOARDING}
