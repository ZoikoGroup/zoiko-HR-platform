"""
modules/hr/hr_notifications.py
------------------------------
In-app notifications to the employee an HR action is about (A5, QA report 10 Nov 2026).

One call per event, from the service function that makes the decision, so every screen that decides gets it:

    notify_employee(db, org_id, employee_id, EVENT, link="/employee/...")

Rules (ZHR-PRIV-001): the text names the event and, at most, the date or document title. It never carries a reason,
an amount, a leave type or any other detail; the employee opens the linked page for those. A failure is logged with ids
only and never breaks the action. The notification is written in a savepoint and committed by this helper, so it is
saved even when the action's own transaction was already committed by the caller.

Support tickets and assistant workflows are owned elsewhere and must not call this module.
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger("zoiko.notifications.hr")

# event -> (type, title, message). Messages may use {date} / {title} only.
EVENTS = {
    "overtime.approved": ("attendance", "Overtime approved", "Your overtime request for {date} has been approved."),
    "overtime.rejected": ("attendance", "Overtime not approved", "Your overtime request for {date} was not approved."),
    "attendance.missed_punch": ("attendance", "You did not punch out", "You punched in on {date} but never punched out, so the day counts 0 hours. Request a correction in My Attendance."),
    "correction.approved": ("attendance", "Attendance correction approved", "Your attendance correction for {date} has been approved."),
    "correction.rejected": ("attendance", "Attendance correction not approved", "Your attendance correction for {date} was not approved."),
    "shift.assigned": ("attendance", "Your shift", "From {date} your shift is {title}. See My Attendance for the details."),
    "shift.changed": ("attendance", "Your shift is changing", "Your shift changes to {title} from {date}. See My Attendance for the details."),
    "shift.updated": ("attendance", "Your shift was updated", "Your shift {title} was updated. See My Attendance for the new timing."),
    "expense.approved": ("expense", "Expense claim approved", "Your expense claim has been approved."),
    "expense.rejected": ("expense", "Expense claim not approved", "Your expense claim was not approved."),
    "expense.reimbursed": ("expense", "Expense claim reimbursed", "Your expense claim has been marked as reimbursed."),
    "leave.rescheduled": ("leave", "Leave dates changed", "HR moved your leave to {title}. See My Leave for the details."),
    "travel.approved": ("travel", "Travel request approved", "Your travel request has been approved."),
    "travel.rejected": ("travel", "Travel request not approved", "Your travel request was not approved."),
    "document.to_sign": ("document", "Document to sign", "“{title}” is ready for your signature."),
    "document.to_acknowledge": ("document", "Document to acknowledge", "Please read and acknowledge “{title}”."),
    "document.issued": ("document", "New document", "“{title}” has been issued to you."),
    # documents module (ZHR-DOCS-ARCH-001): uploads, decisions, reminders and expiry
    "document.approved": ("document", "Document approved", "Your “{title}” has been approved."),
    "document.rejected": ("document", "Document not approved", "Your “{title}” was not approved. Open My Files to see why and upload a new copy."),
    "document.reupload_requested": ("document", "New copy requested", "HR asked for a new copy of your “{title}”. Open My Files to upload it."),
    "document.upload_requested": ("document", "Documents to upload", "Please upload your {title} in My Files."),
    "document.upload_reminder": ("document", "Reminder: documents to upload", "Your {title} still need to be uploaded in My Files."),
    "document.requested": ("document", "Document requested", "HR asked you to upload your {title} in My Files."),
    "document.expiring": ("document", "Document expiring soon", "Your “{title}” expires on {date}. Upload a valid copy in My Files."),
    "document.expired": ("document", "Document expired", "Your “{title}” has expired. Upload a valid copy in My Files."),
    "document.review_needed": ("document", "Document to review", "“{title}” is waiting for review in Approval Workflow."),
    "document.task_escalated": ("document", "Overdue document task", "{title} is overdue."),
    "document.signed_filed": ("document", "Signed copy saved", "The signed copy of “{title}” is saved in your documents."),
    "document.retention_due": ("document", "Retention period ended", "The retention period ended for {title}. Review them before anything is removed."),
    "document.weekly_digest": ("document", "Weekly documents summary", "This week: {title}. Open Approval Workflow for details."),
    "onboarding.tasks_assigned": ("onboarding", "Onboarding tasks assigned", "You have new onboarding tasks to complete."),
    "onboarding.task_overdue": ("onboarding", "Onboarding task overdue", "“{title}” is overdue."),
    "probation.review_overdue": ("performance", "Probation review overdue", "{title} was due on {date}."),
    # onboarding package automation (to the organisation's admins and HR admins); {title} = "<n> document(s) for <hire>"
    "onboarding.documents_ready": ("onboarding", "Documents ready to send", "{title} are prepared. Review and send them in Onboarding › Documents."),
    "onboarding.documents_sent": ("onboarding", "Documents sent automatically", "{title} were sent automatically."),
    "onboarding.documents_held": ("onboarding", "Documents need details", "{title} are on hold until missing details are added. Open Onboarding › Documents to see what is missing."),
    # offboarding (ZHR-PRIV-001: no reason for leaving, no names of the leaver's colleagues)
    "offboarding.resignation_submitted": ("offboarding", "Resignation to review", "A resignation is waiting for your decision."),
    "offboarding.approval_needed": ("offboarding", "Exit to approve", "An exit is waiting for approval in Offboarding."),
    "offboarding.resignation_approved": ("offboarding", "Resignation accepted", "Your resignation has been accepted. Your last working day is {date}."),
    "offboarding.resignation_rejected": ("offboarding", "Resignation not accepted", "Your resignation was not accepted. Open My Exit to see why."),
    "offboarding.exit_started": ("offboarding", "Your exit details", "Your exit details are in My Exit. Your last working day is {date}."),
    "offboarding.tasks_assigned": ("offboarding", "Clearance tasks assigned", "You have new clearance tasks. Open Clearance Tasks to see and complete them."),
    "offboarding.task_overdue": ("offboarding", "Offboarding task overdue", "“{title}” is overdue."),
    "offboarding.interview_requested": ("offboarding", "Exit interview", "Please complete your exit interview in My Exit."),
    "offboarding.document_issued": ("offboarding", "Exit document issued", "“{title}” is ready in My Exit."),
    "offboarding.withdrawal_requested": ("offboarding", "Withdrawal requested", "An employee asked to withdraw their resignation."),
    "offboarding.withdrawal_decided": ("offboarding", "Withdrawal decided", "HR has decided on your withdrawal request. Open My Exit for details."),
    "performance.review_shared": ("performance", "Performance review shared", "Your performance review has been shared with you."),
    "performance.self_review_open": ("performance", "Your self-assessment is open", "The {title} review has started: write your self-assessment in My Performance."),
    "performance.reviews_to_do": ("performance", "Team reviews to complete", "Your team's {title} reviews have started: assess each person when their self-assessment is in."),
    "performance.self_review_submitted": ("performance", "Self-assessment submitted", "{title} has submitted their self-assessment. Add your manager assessment."),
    "performance.ready_to_finalise": ("performance", "Appraisal ready to finalise", "The manager assessment for {title} is in: the appraisal can be finalised."),
    "performance.goal_assigned": ("performance", "New goal", "You have a new goal: {title}."),
    "performance.goal_added": ("performance", "Goal added by your report", "{title}"),
    "performance.pip_comment": ("performance", "Comment on an improvement plan", "{title} commented on their improvement plan."),
    # recruitment: the interview schedule (QA bug 13: admins were never told); {title} = "<type> with <candidate> for <role>"
    "requisition.approved": ("recruitment", "Requisition approved", "{title} was approved and is open for candidates."),
    "requisition.rejected": ("recruitment", "Requisition rejected", "{title} was rejected."),
    "interview.scheduled": ("recruitment", "Interview scheduled", "{title} on {date}."),
    "interview.rescheduled": ("recruitment", "Interview rescheduled", "{title} moved to {date}."),
    "interview.cancelled": ("recruitment", "Interview cancelled", "{title} on {date} was cancelled."),
    "interview.response": ("recruitment", "Interview response", "{title} on {date}."),
    # assets (BUG-51/53): {title} = "<asset name> (<tag>)" for the holder, "<requester>" for admins
    "asset.assigned": ("asset", "New asset assigned", "New asset assigned: {title}. See it in Asset Details."),
    "asset.returned": ("asset", "Asset returned", "{title} has been returned to the organization."),
    "asset.updated": ("asset", "Asset details updated", "The details of {title} were updated. See Asset Details."),
    "asset.request_submitted": ("asset", "New asset request", "New asset request from {title} awaiting approval."),
    "asset.request_approved": ("asset", "Asset request approved", "Your request for {title} has been approved. You'll be told when it is handed over."),
    "asset.request_rejected": ("asset", "Asset request not approved", "Your request for {title} was not approved. See Asset Details."),
    "learning.course_assigned": ("learning", "New course assigned", "You have been assigned the course {title}. Open Learning to start it."),
    "learning.program_assigned": ("learning", "Added to a training program", "You have been added to the training program {title}."),
}


def _fmt_date(value) -> str:
    try:
        return f"{value.day} {value:%b %Y}"
    except Exception:
        return "the selected date"


def notify_employee(db: Session, org_id: Optional[int], employee_ids, event: str, *, link: Optional[str] = None,
                    date=None, title: Optional[str] = None, commit: bool = True,
                    heading: Optional[str] = None, message: Optional[str] = None) -> None:
    """Notify one or more employees (login ids = employees.id) of ``event``. Never raises."""
    if org_id is None or event not in EVENTS:
        return
    ids: Iterable = employee_ids if isinstance(employee_ids, (list, tuple, set)) else [employee_ids]
    kind, default_heading, template = EVENTS[event]
    safe_title = (title or "a document").strip()[:120]
    # heading / message: an organization's own wording (documents notification templates), already rendered
    heading = (heading or default_heading)[:200]
    message = message or template.format(date=_fmt_date(date), title=safe_title)
    try:
        from app.modules.super_admin.admin_notifications import notify_users
        with db.begin_nested():
            notify_users(db, org_id=org_id, user_ids=list(ids), title=heading, message=message,
                         notification_type=kind, link=link)
        if commit:
            db.commit()
    except Exception:
        logger.exception("notification %s failed (org %s)", event, org_id)
        try:
            if commit:
                db.rollback()
        except Exception:
            pass
