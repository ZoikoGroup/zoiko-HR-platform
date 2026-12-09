"""
adapters/zoiko_hr/reminders_action.py — "Remind everyone about the overdue onboarding tasks" (AI-004, AI-011).

The agent finds checklist tasks that are past their due date and still open (onboarding: tasks on active new hires; exit:
clearance tasks on approved or exited cases), groups them by the person who owns each, and shows the plan: who would be
reminded about how many. After the asker approves that plan it sends one in-app notification per person (the same kind the
overdue-task job sends) and nothing else changes: no task is closed, reassigned or edited, and no e-mail is sent.

HR admins and organization admins only (the update right on onboarding_new_hires), own organization. An exit task that was
reminded in the last day is skipped, so asking twice does not nag the same person.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.assistant.adapters.zoiko_hr.work_items import _allowed, _entitled

NOT_ALLOWED = "Sending task reminders is for HR admins and organization admins."
_ASK = re.compile(r"\b(?:remind|nudge|chase|ping|send\s+(?:out\s+)?(?:a\s+)?reminders?|notify)\b", re.I)
_HOW = re.compile(r"^\s*(?:how|where|why|when|what|which|can\s+you\s+explain|explain)\b", re.I)
_ME = re.compile(r"\bremind\s+me\b|\bremind\s+us\b", re.I)
_SUBJECT = re.compile(r"\btasks?\b|\bchecklists?\b|\bonboarding\b|\boffboarding\b|\bclearance\b|\bexit\b", re.I)
_OVERDUE = re.compile(r"\boverdue\b|\blate\b|\bpast\s+due\b|\boutstanding\b|\bpending\b|\bopen\b|\bbehind\b", re.I)
_OFF = re.compile(r"\boffboarding\b|\bclearance\b|\bexit\b|\bleaving\b", re.I)
_ON = re.compile(r"\bonboarding\b|\bnew\s+hires?\b|\bjoiners?\b", re.I)
COOLDOWN = dt.timedelta(days=1)


def is_reminder_request(text: str) -> bool:
    text = text or ""
    return bool(_ASK.search(text) and _SUBJECT.search(text) and _OVERDUE.search(text)
                and not _HOW.match(text) and not _ME.search(text))


def scope_in(text: str) -> str:
    off, on = bool(_OFF.search(text or "")), bool(_ON.search(text or ""))
    return "offboarding" if off and not on else "onboarding" if on and not off else "both"


def authorize(db: Session, user) -> Optional[str]:
    return None if _allowed(user, "update", "onboarding_new_hires") else NOT_ALLOWED


def draft(db: Session, user, text: str) -> tuple[dict, list[str]]:
    return {"scope": scope_in(text)}, []


# ── what is overdue, and whose it is ─────────────────────────────────────────────────────────────────────────────────
def overdue(db: Session, organization_id: int, scope: str, today: Optional[dt.date] = None, *, user=None) -> dict[int, dict]:
    """person id -> {"name", "onboarding": [(item id, title)], "offboarding": [(task id, title)]}."""
    today = today or dt.date.today()
    people: dict[int, dict] = {}

    def add(pid, kind, ident, title):
        people.setdefault(pid, {"onboarding": [], "offboarding": []})[kind].append((ident, title))

    if scope in ("onboarding", "both"):
        from app.modules.hr import onboarding_flow
        from app.modules.hr.models import OnboardingChecklist as C, OnboardingChecklistItem as I, OnboardingNewHire as H
        rows = (db.query(I).join(C, C.id == I.checklist_id).join(H, H.id == C.onboarding_new_hire_id)
                .filter(I.organization_id == organization_id, I.is_deleted == False, I.completed == False,  # noqa: E712
                        I.due_date.isnot(None), I.due_date < today, I.assignee_employee_id.isnot(None),
                        C.is_deleted == False, H.is_deleted == False,  # noqa: E712
                        H.status.in_(onboarding_flow.ACTIVE_STATUSES)).order_by(I.due_date, I.id).all())
        for r in rows:
            add(r.assignee_employee_id, "onboarding", r.id, r.title)
    if scope in ("offboarding", "both") and (user is None or (_allowed(user, "list", "offboarding_cases")
                                                              and _entitled(db, organization_id, "hr.lifecycle.offboarding"))):
        from app.modules.hr.offboarding.models import OffboardingCase as OC, OffboardingTask as T
        cutoff = dt.datetime.utcnow() - COOLDOWN
        rows = (db.query(T).join(OC, OC.id == T.case_id)
                .filter(T.organization_id == organization_id, T.status == "open", T.due_date.isnot(None), T.due_date < today,
                        T.assignee_id.isnot(None), OC.status.in_(("approved", "exited")))
                .order_by(T.due_date, T.id).all())
        for r in rows:
            if r.reminded_at is None or r.reminded_at < cutoff:
                add(r.assignee_id, "offboarding", r.id, r.title)
    if people:
        from app.modules.employee.models import Employee as E
        for e in db.query(E).filter(E.id.in_(list(people)), E.organization_id == organization_id, E.is_active.is_(True)).all():
            people[e.id]["name"] = f"{e.first_name or ''} {e.last_name or ''}".strip() or e.email
        people = {k: v for k, v in people.items() if "name" in v}          # only people who are still here
    return people


def _n(k: int, noun: str) -> str:
    return f"{k} {noun} task{'s' if k != 1 else ''}"


def _who(p: dict) -> str:
    bits = [_n(len(p[k]), n) for k, n in (("onboarding", "onboarding"), ("offboarding", "exit")) if p[k]]
    return f"{p['name']}: " + ", ".join(bits)


def validate(db: Session, workflow, fields: dict) -> list[tuple[str, bool, str]]:
    found = overdue(db, workflow.organization_id, fields.get("scope", "both"))
    return [("something_overdue", bool(found), "" if found else "No overdue onboarding or exit tasks need a reminder right now.")]


def describe(db: Session, workflow, fields: dict) -> dict:
    found = overdue(db, workflow.organization_id, fields.get("scope", "both"))
    people = sorted(found.values(), key=lambda p: p["name"])
    plan = [f"Remind {_who(p)}" for p in people[:10]]
    if len(people) > 10:
        plan.append(f"…and {len(people) - 10} more people")
    total = sum(len(p["onboarding"]) + len(p["offboarding"]) for p in people)
    return {"summary": f"{len(people)} people with {total} overdue tasks" if people else "",
            "plan": plan,
            "notes": ["Each person gets one in-app notification. No task is closed, moved or edited, and no e-mail is sent."]}


def execute(db: Session, workflow, fields: dict, employee_id: int):
    from app.modules.hr.hr_notifications import notify_employee
    found = overdue(db, workflow.organization_id, fields.get("scope", "both"))
    sent = 0
    for pid, p in found.items():
        for kind, event, link in (("onboarding", "onboarding.task_overdue", "/zoiko-hr/onboarding/checklists"),
                                  ("offboarding", "offboarding.task_overdue", "/employee/ess/offboarding-tasks")):
            items = p[kind]
            if not items:
                continue
            titles = ", ".join(t for _, t in items[:3]) + (f" and {len(items) - 3} more" if len(items) > 3 else "")
            word = "onboarding" if kind == "onboarding" else "offboarding"
            notify_employee(db, workflow.organization_id, [pid], event, link=link, title=titles,
                            message=f"You have {len(items)} overdue {word} task{'s' if len(items) != 1 else ''}: {titles}.")
            sent += 1
            if kind == "offboarding":
                from app.modules.hr.offboarding.models import OffboardingTask as T
                for tid, _ in items:
                    t = db.get(T, tid)
                    if t is not None:
                        t.reminded_at = dt.datetime.utcnow()
    db.flush()
    return workflow.id, [f"Reminded {len(found)} people ({sent} notification{'s' if sent != 1 else ''}).",
                         "Nothing else was changed."]
