"""
adapters/zoiko_hr/onboarding_action.py — "Prepare the onboarding for Jane HR" (AI-004, AI-010, AI-011).

The first Workflow Agent action beyond booking leave. It does NOT invent a second onboarding process: it runs the one the New
Hires screen already runs (hr.onboarding_flow.start_onboarding: the organization's checklist templates, the documents it asks
every new hire for, the pre-onboarding link, and the offer-package documents it has set to be prepared automatically). What
the agent adds is the conversation around it:

    draft      find the new hire named in the message, in the asker's organization only
    validate   what is missing (a joining date blocks; department, manager, work country are only flagged) and what is
               already done, so nothing is done twice
    plan       "If you confirm, I will: assign these checklists, ask for these documents, send the link to <email>"
    confirm    the asker confirms the exact plan (the engine's stale-proof token); nothing happens before that
    execute    the same service calls the screen makes, as the asker, once (idempotency key), with evidence and audit

Only HR admins and organization admins may use it (the privacy policy's update right on onboarding_new_hires, the same people
who can open New Hires), and only for their own organization. The agent never issues, signs or approves a document, never
creates the employee account and never completes onboarding: it prepares, a person reviews.
"""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed, _entitled

NOT_ALLOWED = ("Preparing onboarding is for HR admins and organization admins. Ask your HR team, or ask me "
               "\"What needs to be done next?\" to see your own items.")

# "Prepare the complete onboarding process for Jane HR", "complete the onboarding preparation for Jane at Zoiko Industries"
_VERB = r"(?:prepare|complete|set\s*up|start|begin|run|kick\s*off|initiate|handle|organi[sz]e|do|finish|finali[sz]e)"
_ONB_RE = re.compile(rf"\b{_VERB}\b.{{0,50}}\bonboarding\b.{{0,40}}\b(?:for|of)\s+[A-Za-z]", re.I)
# these have their own routes: a document draft ("prepare the onboarding documents for Jane") and questions about a screen
_DOC_WORDS = re.compile(r"\b(documents?|docs|pack|paperwork|check ?lists?|letters?|forms?)\b", re.I)
_HOW = re.compile(r"\b(how|where|why|when|what)\b", re.I)

_NAME_RE = re.compile(r"(?=\b(?:for|of)\s+(?P<rest>[A-Za-z][A-Za-z.'\- ]{0,60}))", re.I)     # lookahead: every for/of counts
_NAME_STOP = {"at", "in", "on", "from", "to", "with", "and", "who", "whom", "that", "which", "starting", "joining", "joins",
              "please", "by", "as", "after", "before", "today", "tomorrow", "now", "asap", "so", "then", "because"}
_NOT_A_PERSON = {"me", "us", "all", "everyone", "everybody", "staff", "employees", "team", "company", "him", "her", "them",
                 "the", "a", "an", "our", "my", "new", "hire", "hires", "this", "that"}


def is_prepare_request(text: str) -> bool:
    text = text or ""
    if _DOC_WORDS.search(text) or _HOW.match(text.strip()):
        return False
    return bool(_ONB_RE.search(text)) and person_name_in(text) is not None


def person_name_in(text: str, last: bool = False) -> Optional[str]:
    """Whom the request is about: the words after "for"/"of", up to "at <organization>", "who joins ..." and the like.
    `last`: take the last such phrase ("the Affidavit of Employment Exclusivity ... for Nora": the person is the last one)."""
    matches = list(_NAME_RE.finditer(text or ""))
    for m in (reversed(matches) if last else matches):
        words = []
        for w in re.sub(r"\s+", " ", m.group("rest")).strip().split(" "):
            bare = w.strip(".,;:!?'\"-")
            if not bare or bare.lower() in _NAME_STOP:
                break
            words.append(bare)
            if len(words) == 4:
                break
        name = " ".join(words)
        if len(name) >= 2 and words[0].lower() not in _NOT_A_PERSON:
            return name
    return None


# ── who and what ─────────────────────────────────────────────────────────────────────────────────────────────────────
def authorize(db: Session, user) -> Optional[str]:
    """None when allowed; otherwise what to tell the person."""
    if not _allowed(user, "update", "onboarding_new_hires"):
        return NOT_ALLOWED
    if not _entitled(db, user.organization_id, "hr.lifecycle.onboarding"):
        return "Your organization's plan does not include onboarding, so I can't prepare it."
    return None


def _matches(db: Session, organization_id: int, name: str):
    from sqlalchemy import func
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingNewHire as H
    return (db.query(H).filter(H.organization_id == organization_id, H.is_deleted == False,  # noqa: E712
                               H.status.in_(onboarding_flow.ACTIVE_STATUSES),
                               func.lower(H.candidate_name).like(f"%{name.lower()}%"))
            .order_by(H.id).all())


def _hire(db: Session, organization_id: int, hire_id):
    from app.modules.hr.models import OnboardingNewHire as H
    if not hire_id:
        return None
    return db.query(H).filter(H.id == int(hire_id), H.organization_id == organization_id, H.is_deleted == False).first()  # noqa: E712


def draft(db: Session, user, text: str, last: bool = False) -> tuple[dict, list[str]]:
    """(fields, what is still needed from the person). Nothing is guessed: an unknown or ambiguous name asks again."""
    name = person_name_in(text, last=last)
    if not name:
        return {}, ["which new hire"]
    found = _matches(db, user.organization_id, name)
    if len(found) == 1:
        return {"new_hire_id": found[0].id, "candidate_name": found[0].candidate_name}, []
    if not found:
        return {"candidate_name": name}, [f"which new hire — I couldn't find \"{name}\" among people with onboarding in progress"]
    names = "; ".join(f"{h.candidate_name} ({h.position})" for h in found[:5])
    return {"candidate_name": name}, [f"which of these new hires you mean: {names}"]


# ── what is missing, what is done, what would happen ─────────────────────────────────────────────────────────────────
_ADVISORY = (("department_id", "department"), ("manager_id", "reporting manager"), ("work_country", "work country"),
             ("phone", "phone number"))


def _state(db: Session, hire) -> dict:
    from app.modules.hr import onboarding_flow, onboarding_org_settings as OS
    from app.modules.hr.models import OnboardingChecklist, OnboardingDocument
    settings = onboarding_flow.get_settings(db, hire.organization_id)
    lists = db.query(OnboardingChecklist).filter(OnboardingChecklist.onboarding_new_hire_id == hire.id,
                                                 OnboardingChecklist.is_deleted == False).all()  # noqa: E712
    docs = db.query(OnboardingDocument).filter(OnboardingDocument.onboarding_new_hire_id == hire.id,
                                               OnboardingDocument.is_deleted == False).all()  # noqa: E712
    have = {d.category for d in docs if d.status != "rejected" and d.kind != "form" and not d.form_submission_id}
    wanted = [c for c in (settings.required_document_categories or []) if c in OS.active_keys(db, hire.organization_id)]
    templates = []
    if settings.auto_template_ids and not lists:
        from app.modules.hr.models import OnboardingChecklist as C
        templates = [t.name for t in db.query(C).filter(C.id.in_([int(i) for i in settings.auto_template_ids]),
                                                        C.onboarding_new_hire_id == None,  # noqa: E711
                                                        C.is_deleted == False).all()]  # noqa: E712
    return {
        "settings": settings,
        "never_started": not lists and not docs,
        "templates": templates,
        "documents": [OS.label_for(db, hire.organization_id, c) for c in wanted if c not in have],
        "missing": [label for col, label in _ADVISORY if not getattr(hire, col, None)],
        "send_link": bool(settings.auto_send_portal_invite and hire.email and not hire.portal_invited_at
                          and hire.status in onboarding_flow.ACTIVE_STATUSES),
    }


def _steps(db: Session, hire) -> list[str]:
    st = _state(db, hire)
    steps = []
    if st["templates"]:
        steps.append("Assign the onboarding checklist: " + ", ".join(st["templates"]))
    if st["documents"]:
        steps.append("Ask " + hire.candidate_name.split(" ")[0] + " for: " + ", ".join(st["documents"]))
    if st["send_link"]:
        steps.append(f"Send the pre-onboarding link to {hire.email}")
    if st["never_started"]:
        steps.append("Prepare the onboarding documents your organization has set to be prepared when a hire is created "
                     "(each stays in review: nothing is issued or signed)")
    return steps


def validate(db: Session, workflow, fields: dict) -> list[tuple[str, bool, str]]:
    hire = _hire(db, workflow.organization_id, fields.get("new_hire_id"))
    if hire is None:
        return [("new_hire_found", False, "Choose which new hire to prepare (ask again with their full name).")]
    checks = [("new_hire_found", True, "")]
    checks.append(("joining_date", bool(hire.joining_date),
                   "" if hire.joining_date else f"{hire.candidate_name} has no joining date yet. Set it on New Hires, then ask me again."))
    steps = _steps(db, hire)
    checks.append(("something_to_prepare", bool(steps),
                   "" if steps else f"Onboarding for {hire.candidate_name} is already prepared: the checklist, document "
                                    "requests and link are in place. Ask \"What's left for them?\" to see what remains."))
    return checks


def describe(db: Session, workflow, fields: dict) -> dict:
    """What the person is being asked to approve, and, once done, what happened. Shown on the confirm card."""
    hire = _hire(db, workflow.organization_id, fields.get("new_hire_id"))
    if hire is None:
        return {"summary": "", "plan": [], "notes": []}
    st = _state(db, hire)
    when = hire.joining_date.strftime("%d %b %Y") if hire.joining_date else "no joining date"
    notes = [f"Still missing on the record: {', '.join(st['missing'])}. This does not block preparation."] if st["missing"] else []
    return {"summary": f"{hire.candidate_name} — {hire.position}, joining {when}", "plan": _steps(db, hire), "notes": notes}


# ── do it ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def execute(db: Session, workflow, fields: dict, employee_id: int):
    """The same service calls the New Hires screen makes. Returns (new hire id, lines for the result card)."""
    from app.modules.hr import onboarding_flow
    from app.modules.hr.models import OnboardingChecklist, OnboardingChecklistItem
    hire = _hire(db, workflow.organization_id, fields.get("new_hire_id"))
    if hire is None:
        raise ValueError("new hire not found in this organization")
    before = _state(db, hire)
    if before["never_started"]:
        onboarding_flow.start_onboarding(db, hire)
    else:                                                  # already started: only what is missing, never a second checklist
        if before["documents"]:
            from app.modules.hr import onboarding_org_settings as OS
            keys = [c for c in (before["settings"].required_document_categories or [])
                    if OS.label_for(db, hire.organization_id, c) in before["documents"]]
            onboarding_flow.request_documents(db, hire, keys, notify=False)
        if before["send_link"]:
            onboarding_flow.issue_portal_link(db, hire, send=True)
    db.refresh(hire)
    items = []
    if before["templates"]:                                # the people who now own checklist tasks are told, like the screen does
        items = (db.query(OnboardingChecklistItem).join(OnboardingChecklist, OnboardingChecklistItem.checklist_id == OnboardingChecklist.id)
                 .filter(OnboardingChecklist.onboarding_new_hire_id == hire.id, OnboardingChecklistItem.is_deleted == False).all())  # noqa: E712
    told = onboarding_flow.notify_task_assignees(db, hire, items) if items else 0
    p = onboarding_flow.progress(db, hire)
    lines = [f"Checklist: {p['checklist_total']} items assigned" if p["checklist_total"] else "Checklist: none set up for new hires yet (Onboarding settings)",
             f"Documents: {p['documents_total']} on file or requested, {p['documents_waiting']} waiting for the new hire",
             "Pre-onboarding link: sent" if hire.portal_invited_at else "Pre-onboarding link: not sent"]
    if told:
        lines.append(f"Task owners told: {told}")
    return hire.id, lines
