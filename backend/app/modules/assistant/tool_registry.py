"""Mira's tool registry (ZHR-PRIV-001 D06).

Everything the assistant can DO on tenant data is listed here, with the resource it touches, the action, and the classes of data
involved. A tool runs only after `authorize()` says yes for the CALLING PERSON: the assistant has no identity or rights of its
own, a platform user cannot use it against tenant data (the assistant routes are closed to platform identities), and nothing a
person types or a document says can change the answer, because the decision is made from the signed account, never from text.

Adding a tool means adding it here; `tests/privacy/test_mira.py` fails for an intent that has no registered tool.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from app.core.privacy import policy
from app.core.privacy.policy import AI, Context, Resource, Subject

REFUSAL = "I can't help with that request."
# M7.2 HR reports (docs/privacy/m7_offboarding_reports_plan.md, Part B): HR admins and organization admins only, with the
# same rights as the report screen (adapters/zoiko_hr/reports.may_ask) on top of the policy check below
HR_REPORT_INTENTS = ("hr_headcount_by_department", "hr_joiners", "hr_exits", "hr_leave_taken", "hr_attendance_week")
HR_REPORT_REFUSAL = "Reports like this are for HR admins and organization admins."


@dataclass(frozen=True)
class Tool:
    name: str
    intent: str
    resource: str                      # a tenant table (the classification registry knows its fields)
    action: str
    fields: Optional[tuple]            # None = every field the answer might read; () = an aggregate (no field values)
    about_a_person: bool               # True: the record belongs to one employee, checked against the caller's scope


TOOLS: dict[str, Tool] = {t.intent: t for t in (
    Tool("leave_balance", "leave_balance", "leave_balances", "read", ("leave_type", "total_days", "used_days", "year"), True),
    Tool("attendance_status", "attendance_status", "attendance_records", "read", ("status", "check_in", "check_out"), True),
    Tool("org_headcount", "org_headcount", "employees", "count", (), False),
    Tool("department_directory", "department_directory", "employees", "list", ("first_name", "last_name", "job_title", "designation_id", "department_id"), False),
    Tool("employee_roster", "employee_roster", "employees", "list", ("first_name", "last_name", "job_title", "designation_id"), False),
    # the asker's own direct reports (reporting line only), same directory fields as the roster
    Tool("my_team", "my_team", "employees", "list", ("first_name", "last_name", "job_title", "reporting_manager_id"), False),
    # M7.2 HR reports: counts and short name lists, never pay, exit reasons or a leave's reason
    Tool("hr_headcount_by_department", "hr_headcount_by_department", "employees", "count", (), False),
    Tool("hr_joiners", "hr_joiners", "onboarding_new_hires", "list", ("candidate_name", "position", "joining_date", "status"), False),
    Tool("hr_exits", "hr_exits", "offboarding_cases", "list", ("employee_id", "last_working_day", "status"), False),
    Tool("hr_leave_taken", "hr_leave_taken", "leave_requests", "count", ("leave_type", "start_date", "end_date", "status"), False),
    Tool("hr_attendance_week", "hr_attendance_week", "attendance_records", "count", ("employee_id", "date", "status"), False),
    Tool("book_leave", "book_leave", "leave_requests", "create", ("leave_type", "start_date", "end_date", "days"), True),
    Tool("policy_qa", "policy_qa", "knowledge_sources", "read", ("title",), False),
    # the caller's (or an authorized report's) own leave requests: type, dates, length and status — never the reason
    Tool("leave_status", "leave_status", "leave_requests", "read", ("leave_type", "start_date", "end_date", "days", "status"), True),
    # the caller's (or an authorized report's) own work profile facts
    Tool("my_profile", "my_profile", "employees", "read",
         ("job_title", "designation_id", "department_id", "reporting_manager_id", "employee_code", "date_of_joining",
          "employment_type", "work_email", "date_of_birth"), True),
    # the organization's holiday list (org-wide reference data)
    Tool("holidays", "holidays", "holidays", "list", ("name", "date"), False),
    # the caller's own pending documents: number, title (C2 only), status and due date — never the document contents
    Tool("document_actions", "document_actions", "generated_documents", "read", ("document_number", "title", "status", "due_by"), True),
)}

# intents that call no tool (no tenant data): greetings, the hand-off prompt,
# and product-navigation guidance (a static screen map, no tenant record read)
NO_DATA_INTENTS = ("chitchat:greeting", "chitchat:how_are_you", "chitchat:about", "chitchat:thanks", "chitchat:farewell", "chitchat:ack", "chitchat:capabilities",
                   "chitchat:nothing_to_cancel", "cancel_leave",               # fixed text: how a submitted leave request is cancelled
                   "handoff_request", "navigation_help", "navigation_guide",
                   # a fixed refusal of any document operation, and catalogue metadata (platform data, no tenant record)
                   "document_refused", "template_explain")


def tool_for(intent: str) -> Optional[Tool]:
    return TOOLS.get(intent)


def ai_subject(user, *, scope_employee_ids: Iterable[int] = ()) -> Subject:
    """The assistant acting for `user`. `scope_employee_ids` are people the user was already authorized to act for (a manager's
    reports, checked by the scope service before the turn started)."""
    caller = policy.subject_for_user(user, report_ids=tuple(scope_employee_ids))
    return Subject(actor_id=getattr(user, "id", None), plane=AI, on_behalf_of=caller)


# intents that read several areas, each authorised SEPARATELY for the asker inside its own reader with the same policy:
# "what needs to be done next" (adapters/zoiko_hr/work_items.py checks onboarding, offboarding, leave, documents and
# probation one by one, so an employee or a manager only ever sees what they may see)
COMPOSITE_INTENTS = ("next_actions", "person_status")

# intents whose tool authorizes itself with a stricter, dedicated policy on every call: "prepare a welcome letter for Ada"
# goes through drafting.service.create (kill switch, release flag, organization opt-in, HR role, Category B/C refusal,
# jurisdiction, verified facts, limits) exactly like the AI Drafts page; the chat adds no rights of its own
# "prepare the onboarding for Jane" / "coordinate the offboarding for Sam" go through agent.service (action kill switch,
# release flag, organization opt-in, HR role, the requester's own organization; offboarding also the plan's offboarding
# feature and an approved exit) and run nothing until the HR person confirms each step
DELEGATED_INTENTS = ("draft_request", "agent_plan")


def authorize_intent(user, intent: str, *, organization_id: Optional[int], target_employee_id: Optional[int] = None, department_id: Optional[int] = None,
                     scope_employee_ids: Iterable[int] = ()) -> policy.Decision:
    """May this person's assistant run the tool for `intent`? Unknown intents are refused (fail closed)."""
    if intent in NO_DATA_INTENTS or intent in COMPOSITE_INTENTS or intent in DELEGATED_INTENTS:
        return policy.Decision(True, policy.ALLOWED)
    tool = tool_for(intent)
    if tool is None:
        return policy.deny(policy.UNKNOWN_RESOURCE)
    if intent in HR_REPORT_INTENTS:
        target_employee_id, scope_employee_ids = None, ()          # organization-wide: about no one person
    subject = ai_subject(user, scope_employee_ids=scope_employee_ids)
    resource = Resource(tool.resource, organization_id, entity_id=target_employee_id, owner_id=target_employee_id if tool.about_a_person else None,
                        department_id=department_id)
    fields = list(tool.fields) if tool.fields is not None else None
    return policy.authorize(subject, tool.action, resource, fields=fields, context=Context(source="ai"))
