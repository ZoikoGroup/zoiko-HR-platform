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
HR_REPORT_INTENTS = ("hr_on_leave", "hr_attendance", "hr_pending_approvals", "hr_new_joiners", "hr_celebrations",
                     "hr_probation_ending", "hr_expiring_documents")
# reports with no team version: the expiry register is HR's (its API is HR only), so a manager gets the refusal
HR_ONLY_REPORTS = ("hr_expiring_documents",)
HR_ONLY_REFUSAL = "The document expiry register is for HR and admins. HR can tell you about a document of yours."
HR_REPORT_REFUSAL = ("Reports like this are for HR and admins, and for managers about the people who report to them. "
                     "You can ask about your own leave and attendance.")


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
    # M7.2 HR reports: organization-wide, so only roles whose grant covers the whole organization (HR, admins, owner)
    # pass; a manager's or employee's grant is limited to their reports / themselves. Never a leave's type or reason.
    Tool("hr_on_leave", "hr_on_leave", "leave_requests", "list", ("employee_id", "start_date", "end_date", "status"), False),
    Tool("hr_attendance", "hr_attendance", "attendance_records", "list", ("employee_id", "date", "status"), False),
    Tool("hr_pending_approvals", "hr_pending_approvals", "leave_requests", "list",
         ("employee_id", "start_date", "end_date", "days", "status"), False),
    Tool("hr_new_joiners", "hr_new_joiners", "employees", "list", ("first_name", "last_name", "job_title", "date_of_joining"), False),
    # birthdays as day and month only (never the year or an age), and years of service
    Tool("hr_celebrations", "hr_celebrations", "employees", "list", ("first_name", "last_name", "date_of_birth", "date_of_joining"), False),
    Tool("hr_probation_ending", "hr_probation_ending", "employee_lifecycle", "list", ("employee_id", "event_type", "event_date", "status"), False),
    Tool("hr_expiring_documents", "hr_expiring_documents", "document_expiry_items", "list",
         ("title", "owner_employee_id", "expiry_date", "action_required", "status"), False),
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
NO_DATA_INTENTS = ("chitchat:greeting", "chitchat:how_are_you", "chitchat:about", "chitchat:thanks", "chitchat:farewell", "chitchat:ack", "chitchat:capabilities", "handoff_request", "navigation_help", "navigation_guide",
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
        # organization-wide: about no one person, so the asker's own record must not put it "in scope" for a manager
        target_employee_id, scope_employee_ids = None, ()
    subject = ai_subject(user, scope_employee_ids=scope_employee_ids)
    resource = Resource(tool.resource, organization_id, entity_id=target_employee_id, owner_id=target_employee_id if tool.about_a_person else None,
                        department_id=department_id)
    fields = list(tool.fields) if tool.fields is not None else None
    return policy.authorize(subject, tool.action, resource, fields=fields, context=Context(source="ai"))


def team_report_ids(user, intent: str, *, organization_id: Optional[int], member_ids: Iterable[int]) -> list[int]:
    """A manager's version of an HR report (M7.2): which of their direct reports the report may cover. Each person is
    authorized on their own, as a personal record in the manager's scope, by the same policy as every other tool; a role
    without that right (an employee) gets none, so the report is refused."""
    tool = tool_for(intent)
    if intent not in HR_REPORT_INTENTS or intent in HR_ONLY_REPORTS or tool is None:
        return []
    members = list(member_ids)
    subject = ai_subject(user, scope_employee_ids=members)
    fields = list(tool.fields) if tool.fields is not None else None
    return [m for m in members
            if policy.authorize(subject, tool.action, Resource(tool.resource, organization_id, entity_id=m, owner_id=m),
                                fields=fields, context=Context(source="ai")).allow]
