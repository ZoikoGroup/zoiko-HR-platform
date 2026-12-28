"""Emails the recruitment flow sends. Every function here is best effort: a mail problem is logged and never undoes or
fails the change that triggered it (the change is already committed when these run).

  interview booked / moved / cancelled  -> the candidate and the interviewer (with a calendar invitation)
  application under review / not taken  -> the candidate
  offer sent                            -> the candidate
  offer accepted / declined             -> the organization's admins and HR admins
  requisition submitted                 -> the organization's admins (approval needed)
  requisition approved / rejected       -> whoever raised it
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger("zoiko.recruitment")

INTERVIEW_TYPE_LABELS = {"phone": "Phone call", "video": "Video call", "in_person": "In person", "technical": "Technical interview",
                         "panel": "Panel interview", "hr": "HR interview"}
EMPLOYMENT_TYPE_LABELS = {"full_time": "Full-time", "part_time": "Part-time", "contract": "Contract", "internship": "Internship",
                          "freelance": "Freelance / consultant"}
PERIOD_LABELS = {"annual": "per year", "monthly": "per month", "weekly": "per week", "hourly": "per hour", "one_time": "one-time"}


def _app_base() -> str:
    try:
        from app.services.email_service import _login_url
        return _login_url().rsplit("/login", 1)[0]
    except Exception:
        return ""


def _org_name(db: Session, organization_id) -> str:
    from app.modules.hr.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first() if organization_id else None
    return (org.name if org is not None else "") or "our team"


def _person_name(emp) -> str:
    return f"{emp.first_name or ''} {emp.last_name or ''}".strip() or emp.email


def _hr_recipients(db: Session, organization_id, roles=("admin", "hr_admin")):
    from app.modules.employee.models import Employee, UserRole
    wanted = [UserRole(r) for r in roles]
    return (db.query(Employee)
            .filter(Employee.organization_id == organization_id, Employee.role.in_(wanted), Employee.is_active.is_(True))
            .all())


def _date_display(d) -> str:
    if not d:
        return "To be confirmed"
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    return d.strftime("%a, %b %d, %Y")


def zone_label(zone: Optional[str], on=None) -> str:
    """A time zone as people read it (BUG-9/10): "Kolkata time, UTC+05:30" instead of "Asia/Kolkata"; the id as given
    when it is not a known zone."""
    if not zone:
        return ""
    try:
        from datetime import datetime, time as _time
        from zoneinfo import ZoneInfo
        when = datetime.combine(on if isinstance(on, date) else date.today(), _time(12, 0), tzinfo=ZoneInfo(zone))
        minutes = int(when.utcoffset().total_seconds() // 60)
    except Exception:
        return zone
    sign = "-" if minutes < 0 else "+"
    hours, mins = divmod(abs(minutes), 60)
    city = "UTC" if zone in ("UTC", "Etc/UTC") else zone.split("/")[-1].replace("_", " ") + " time"
    return f"{city}, UTC{sign}{hours:02d}:{mins:02d}"


def _time_display(interview) -> Optional[str]:
    if not interview.start_time:
        return None
    t = interview.start_time + (f" – {interview.end_time}" if interview.end_time else "")
    when = interview.interview_date
    if isinstance(when, str):
        when = date.fromisoformat(when[:10])
    return f"{t} ({zone_label(interview.timezone, when)})" if interview.timezone else t


# ── calendar invitation ──────────────────────────────────────────────────────────────────────────────────────────────
def _ics_escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


_SEQUENCE_EPOCH = datetime(2024, 1, 1)


def _ics_sequence(now: Optional[datetime] = None) -> int:
    """A sequence number that only ever grows (minutes since 2024), so each update replaces the one before in every
    calendar; it fits a 32-bit integer for the next 4,000 years."""
    return max(0, int(((now or datetime.utcnow()) - _SEQUENCE_EPOCH).total_seconds() // 60))


def _utc(local: datetime, zone: Optional[str]) -> Optional[datetime]:
    """The interview's local time in UTC (None when its time zone is unknown)."""
    if not zone:
        return None
    try:
        from zoneinfo import ZoneInfo
        from datetime import timezone as _tz
        return local.replace(tzinfo=ZoneInfo(zone)).astimezone(_tz.utc).replace(tzinfo=None)
    except Exception:
        return None


def _ics_person(kind: str, email: str, name: str, extra: str = "") -> str:
    cn = (name or email or "").replace('"', "'")
    return f'{kind};CN="{cn}"{extra}:mailto:{email}'


def interview_ics(interview, organization_name: str, cancel: bool = False, attendees: Optional[list] = None,
                  organizer_email: Optional[str] = None, for_candidate: bool = False) -> Optional[str]:
    """An iCalendar invitation for the interview (METHOD:CANCEL withdraws it). None without a date.

    The candidate's copy is published rather than requested (BUG-36): it can be added to a calendar, but the mail program
    shows no Yes / Maybe / No of its own, whose answer would never reach Zoiko HR. The e-mail has its own buttons.

    Times are written in UTC (…Z), which every calendar reads the same way, so the slot is right in each attendee's own
    time zone without a VTIMEZONE block; an interview with no known time zone keeps its local (floating) time. The
    organiser is the address the invitation is sent from and each attendee is listed, so Outlook and Google apply a
    reschedule or a cancellation to the event they already have."""
    if not interview.interview_date:
        return None
    d = interview.interview_date
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Zoiko HR//Recruitment//EN", "CALSCALE:GREGORIAN",
             f"METHOD:{'CANCEL' if cancel else 'PUBLISH' if for_candidate else 'REQUEST'}", "BEGIN:VEVENT",
             f"UID:interview-{interview.id}@zoikohr.com", f"DTSTAMP:{stamp}", f"SEQUENCE:{_ics_sequence()}"]
    if organizer_email is None:
        try:
            from app.config import settings
            organizer_email = getattr(settings, "SMTP_FROM_EMAIL", None)
        except Exception:
            organizer_email = None
    if organizer_email:
        lines.append(_ics_person("ORGANIZER", organizer_email, organization_name))
    for email, name, _is_candidate in ([] if for_candidate and not cancel else attendees or []):
        if email:
            lines.append(_ics_person("ATTENDEE", email, name,
                                     ";CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;RSVP=FALSE"))
    if interview.start_time:
        sh, sm = (int(x) for x in interview.start_time.split(":")[:2])
        start = datetime(d.year, d.month, d.day, sh, sm)
        if interview.end_time:
            eh, em = (int(x) for x in interview.end_time.split(":")[:2])
            end = datetime(d.year, d.month, d.day, eh, em)
        else:
            end = start + timedelta(hours=1)
        if end <= start:
            end = start + timedelta(hours=1)
        start_utc, end_utc = _utc(start, interview.timezone), _utc(end, interview.timezone)
        if start_utc and end_utc:
            lines += [f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}", f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}"]
        else:
            lines += [f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}", f"DTEND:{end.strftime('%Y%m%dT%H%M%S')}"]
    else:
        lines += [f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{(d + timedelta(days=1)).strftime('%Y%m%d')}"]
    where = interview.meeting_link or interview.location or ""
    lines += [f"SUMMARY:{_ics_escape('Interview: ' + interview.position + ' - ' + organization_name)}",
              f"DESCRIPTION:{_ics_escape('Interview with ' + interview.candidate_name + ' for ' + interview.position + ('. Join: ' + interview.meeting_link if interview.meeting_link else ''))}",
              f"LOCATION:{_ics_escape(where)}",
              f"STATUS:{'CANCELLED' if cancel else 'CONFIRMED'}", "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


# ── interviews ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _interview_recipients(db: Session, interview):
    """[(email, name, is_candidate)] for the linked candidate and interviewer."""
    from app.modules.employee.models import Employee
    from app.modules.hr.models import RecruitmentCandidate
    out = []
    if interview.candidate_id:
        cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == interview.candidate_id).first()
        if cand is not None and cand.email:
            out.append((cand.email, cand.name, True))
    if interview.interviewer_id:
        emp = db.query(Employee).filter(Employee.id == interview.interviewer_id, Employee.is_active.is_(True)).first()
        if emp is not None and emp.email:
            out.append((emp.email, _person_name(emp), False))
    return out


def interviewer_name(db: Session, interview) -> Optional[str]:
    if interview.interviewer_id:
        from app.modules.employee.models import Employee
        emp = db.query(Employee).filter(Employee.id == interview.interviewer_id).first()
        if emp is not None:
            return _person_name(emp)
    return interview.interviewer


def notify_interview_in_app(db: Session, interview, kind: str, answer: str = "") -> int:
    """The bell: organisation admins, HR admins and the interviewer see the interview scheduled / rescheduled / cancelled
    (QA bug 13) and the candidate's `answer` to the invitation (BUG-36). Independent of the calendar e-mails, which the person scheduling may switch off. Never raises."""
    try:
        from app.modules.hr.hr_notifications import notify_employee
        ids = {e.id for e in _hr_recipients(db, interview.organization_id)}
        if interview.interviewer_id:
            ids.add(interview.interviewer_id)
        if not ids:
            return 0
        label = INTERVIEW_TYPE_LABELS.get(interview.interview_type, interview.interview_type or "Interview")
        title = f"{label} with {interview.candidate_name or 'a candidate'}" + (f" for {interview.position}" if interview.position else "")
        if answer:
            title = f"{interview.candidate_name or 'The candidate'} {answer}: {label}" + (f" for {interview.position}" if interview.position else "")
        notify_employee(db, interview.organization_id, sorted(ids), f"interview.{kind}", link="/zoiko-hr/recruitment/interviews",
                        date=interview.interview_date, title=title[:120])
        return len(ids)
    except Exception:
        logger.exception("interview %s notification failed", kind)
        return 0


def notify_interview(db: Session, interview, kind: str, previous_display: Optional[str] = None) -> int:
    """kind: scheduled | rescheduled | cancelled. Returns how many emails were queued."""
    try:
        from app.modules.hr.interview_rsvp import response_url
        from app.services import email_service as es
        org = _org_name(db, interview.organization_id)
        sent = 0
        common = dict(candidate_name=interview.candidate_name, position=interview.position, organization_name=org,
                      date_display=_date_display(interview.interview_date), time_display=_time_display(interview),
                      db=db, organization_id=interview.organization_id)
        recipients = _interview_recipients(db, interview)
        for email, name, is_candidate in recipients:
            ics = interview_ics(interview, org, cancel=(kind == "cancelled"), attendees=recipients, for_candidate=is_candidate)
            if kind == "cancelled":
                ok = es.send_interview_cancelled(email, name, is_candidate, ics=ics, **common)
            else:
                extra = dict(interview_type_label=INTERVIEW_TYPE_LABELS.get(interview.interview_type, interview.interview_type or "Interview"),
                             location=interview.location, meeting_link=interview.meeting_link,
                             interviewer_name=interviewer_name(db, interview), ics=ics,
                             response_url=response_url(db, interview) if is_candidate else None)
                if kind == "rescheduled":
                    ok = es.send_interview_rescheduled(email, name, is_candidate, previous_display=previous_display, **extra, **common)
                else:
                    ok = es.send_interview_scheduled(email, name, is_candidate, **extra, **common)
            sent += 1 if ok else 0
        return sent
    except Exception:
        logger.exception("interview %s email failed", kind)
        return 0


def notify_interview_result(db: Session, interview, cleared: bool, message: Optional[str], email_candidate: bool,
                            recorded_by=None) -> dict:
    """The candidate hears the outcome (unless HR chose not to e-mail them); HR admins and the interviewer are told it was
    recorded. Returns {"candidate": bool, "internal": int}."""
    out = {"candidate": False, "internal": 0}
    try:
        from app.modules.employee.models import Employee
        from app.modules.hr.models import RecruitmentCandidate
        from app.services import email_service as es
        org = _org_name(db, interview.organization_id)
        type_label = INTERVIEW_TYPE_LABELS.get(interview.interview_type, interview.interview_type or "Interview")
        when = _date_display(interview.interview_date)
        if email_candidate and interview.candidate_id:
            cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == interview.candidate_id).first()
            if cand is not None and cand.email:
                out["candidate"] = bool(es.send_interview_result(
                    cand.email, cand.name or interview.candidate_name, interview.position, org, cleared, type_label, when,
                    message=message, db=db, organization_id=interview.organization_id, sender=recorded_by))
        people = {e.id: e for e in _hr_recipients(db, interview.organization_id)}
        if interview.interviewer_id and interview.interviewer_id not in people:
            emp = db.query(Employee).filter(Employee.id == interview.interviewer_id, Employee.is_active.is_(True)).first()
            if emp is not None:
                people[emp.id] = emp
        by = _person_name(recorded_by) if recorded_by is not None else None
        for emp in people.values():
            if not emp.email or (recorded_by is not None and emp.id == getattr(recorded_by, "id", None)):
                continue                                   # the person who recorded it already knows
            ok = es.send_interview_result_recorded(
                emp.email, _person_name(emp), interview.candidate_name, interview.position, org, cleared, type_label, when,
                rating=interview.rating, recorded_by=by, candidate_emailed=out["candidate"],
                review_url=f"{_app_base()}/zoiko-hr/recruitment/interviews", db=db, organization_id=interview.organization_id)
            out["internal"] += 1 if ok else 0
    except Exception:
        logger.exception("interview result e-mails failed for interview %s", getattr(interview, "id", None))
    return out


# ── candidates ───────────────────────────────────────────────────────────────────────────────────────────────────────
CANDIDATE_EMAIL_STATUS = {"screening": ("Under review", False), "rejected": ("Not selected", True)}


def notify_candidate_status(db: Session, candidate, status_value: str) -> bool:
    if status_value not in CANDIDATE_EMAIL_STATUS or not candidate.email:
        return False
    try:
        from app.services.email_service import send_candidate_status_update
        label, rejection = CANDIDATE_EMAIL_STATUS[status_value]
        return bool(send_candidate_status_update(candidate.email, candidate.name, candidate.position,
                                                 _org_name(db, candidate.organization_id), label, is_rejection=rejection,
                                                 db=db, organization_id=candidate.organization_id))
    except Exception:
        logger.exception("candidate status email failed")
        return False


# ── offers ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def money_display(amount, currency: Optional[str], period: Optional[str]) -> str:
    """"INR 25,000 per month" - the currency code is unambiguous in every mail client."""
    if amount is None:
        return "To be confirmed"
    n = float(amount)
    text = f"{(currency or 'USD').upper()} {n:,.0f}" if n == int(n) else f"{(currency or 'USD').upper()} {n:,.2f}"
    if period == "one_time":
        return f"{text} (one-time)"
    suffix = PERIOD_LABELS.get(period or "")
    return f"{text} {suffix}" if suffix else text


def send_offer(db: Session, offer) -> bool:
    """Email the offer's key terms to the linked candidate. False when there is nobody to email."""
    from app.modules.hr.models import RecruitmentCandidate
    cand = db.query(RecruitmentCandidate).filter(RecruitmentCandidate.id == offer.candidate_id).first() if offer.candidate_id else None
    if cand is None or not cand.email:
        return False
    try:
        from app.services.email_service import send_offer_letter
        rem = (offer.remuneration_type or "salary").capitalize()
        return bool(send_offer_letter(
            cand.email, offer.candidate_name, offer.position, _org_name(db, offer.organization_id),
            EMPLOYMENT_TYPE_LABELS.get(offer.employment_type or "", "Employment"), rem,
            money_display(offer.salary, offer.currency, offer.pay_period),
            start_date_display=_date_display(offer.joining_date) if offer.joining_date else None,
            equity=offer.equity, entity_name=offer.entity_name, db=db, organization_id=offer.organization_id,
        ))
    except Exception:
        logger.exception("offer letter email failed")
        return False


def notify_offer_outcome(db: Session, offer, accepted: bool) -> int:
    try:
        from app.services.email_service import send_offer_outcome
        org = _org_name(db, offer.organization_id)
        url = f"{_app_base()}/zoiko-hr/recruitment/offers"
        n = 0
        for admin in _hr_recipients(db, offer.organization_id):
            n += bool(send_offer_outcome(admin.email, admin.first_name or "there", offer.candidate_name, offer.position, org,
                                         accepted, url,
                                         start_date_display=_date_display(offer.joining_date) if offer.joining_date else None,
                                         db=db, organization_id=offer.organization_id))
        return n
    except Exception:
        logger.exception("offer outcome email failed")
        return 0


# ── requisitions ─────────────────────────────────────────────────────────────────────────────────────────────────────
def notify_requisition_submitted(db: Session, req, requester) -> int:
    try:
        from app.services.email_service import send_requisition_approval_request
        org = _org_name(db, req.organization_id)
        url = f"{_app_base()}/zoiko-hr/recruitment/job-requisitions"
        n = 0
        for admin in _hr_recipients(db, req.organization_id, roles=("admin",)):
            if requester is not None and admin.id == getattr(requester, "id", None):
                continue                                   # the approver does not need to be told about their own request
            n += bool(send_requisition_approval_request(
                admin.email, admin.first_name or "there", _person_name(requester) if requester is not None else "A colleague",
                req.title, req.department, req.openings or 1, (req.priority or "medium").capitalize(), org, url,
                location=req.location, db=db, organization_id=req.organization_id, sender=requester))
        return n
    except Exception:
        logger.exception("requisition approval request email failed")
        return 0


def requisition_code(req) -> str:
    return f"REQ-{int(req.id):04d}"


def notify_requisition_decision_in_app(db: Session, req, approved: bool, decider) -> bool:
    """BUG-6: the bell of the person who raised the requisition says it was approved (or rejected, with the reason),
    linking straight to it. Independent of the e-mail. Not sent to someone who decided their own requisition."""
    if not req.created_by or (decider is not None and req.created_by == getattr(decider, "id", None)):
        return False
    try:
        from app.modules.hr.hr_notifications import notify_employee
        who = _person_name(decider) if decider is not None else "an admin"
        title = f"{requisition_code(req)} {req.title}"
        if approved:
            message = f"{title} was approved by {who} and is now open for candidates."
        else:
            reason = (req.decision_comment or "").strip()
            message = f"{title} was rejected by {who}." + (f" Reason: {reason}" if reason else "")
        notify_employee(db, req.organization_id, [req.created_by], "requisition.approved" if approved else "requisition.rejected",
                        link=f"/zoiko-hr/recruitment/job-requisitions?open={req.id}", title=title[:120],
                        message=message[:500])
        return True
    except Exception:
        logger.exception("requisition decision notification failed")
        return False


def notify_requisition_decision(db: Session, req, approved: bool, decider) -> bool:
    notify_requisition_decision_in_app(db, req, approved, decider)
    if not req.created_by or (decider is not None and req.created_by == decider.id):
        return False
    try:
        from app.modules.employee.models import Employee
        from app.services.email_service import send_requisition_decision
        requester = db.query(Employee).filter(Employee.id == req.created_by, Employee.is_active.is_(True)).first()
        if requester is None:
            return False
        return bool(send_requisition_decision(
            requester.email, requester.first_name or "there", req.title, req.department, approved,
            _person_name(decider) if decider is not None else "an admin",
            f"{_app_base()}/zoiko-hr/recruitment/job-requisitions", db=db, organization_id=req.organization_id,
            organization_name=_org_name(db, req.organization_id), sender=decider, reason=req.decision_comment))
    except Exception:
        logger.exception("requisition decision email failed")
        return False
