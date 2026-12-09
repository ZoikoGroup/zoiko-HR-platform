"""BUG-28: Leave Reports Monthly Trend must keep rejected leave (and pending leave) in their own series.

The statistics endpoint used to return one monthly total, so the frontend drew every request as approved. These tests
pin the per-status split, the real Rejected/Pending cards, and the fact that another organization never leaks in.
"""
from datetime import date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import LeaveRequest, LeaveType, Organization, OrganizationStatus, RequestStatus
from app.modules.hr.service import get_leave_statistics


def _db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    db.add_all([Organization(id=1, name="A", status=OrganizationStatus.ACTIVE),
                Organization(id=2, name="B", status=OrganizationStatus.ACTIVE)])
    emp = Employee(email="emp@x.com", hashed_password="x", employee_code="EMP", role=UserRole.EMPLOYEE,
                   first_name="Emp", last_name="Person", job_title="t", employment_type=EmploymentType.FULL_TIME,
                   status=EmployeeStatus.ACTIVE, date_of_joining=date.today(), organization_id=1, is_active=True)
    db.add(emp)
    db.commit()
    return engine, db, emp.id


def _leave(db, employee_id, status, created, org=1, days=2):
    db.add(LeaveRequest(employee_id=employee_id, organization_id=org, leave_type=LeaveType.CASUAL,
                        start_date=date(2026, 11, 12), end_date=date(2026, 11, 13), days=days, status=status,
                        created_at=created))
    db.commit()


def test_monthly_trend_splits_approved_pending_and_rejected():
    engine, db, emp = _db()
    try:
        _leave(db, emp, RequestStatus.APPROVED, datetime(2026, 1, 15, 9, 0))
        _leave(db, emp, RequestStatus.PENDING, datetime(2026, 1, 20, 9, 0))
        _leave(db, emp, RequestStatus.REJECTED, datetime(2026, 2, 10, 9, 0))
        _leave(db, emp, RequestStatus.CANCELLED, datetime(2026, 2, 11, 9, 0))
        _leave(db, emp, RequestStatus.APPROVED, datetime(2026, 2, 12, 9, 0))
        _leave(db, emp, RequestStatus.APPROVED, datetime(2026, 2, 12, 9, 0), org=2)   # another organization

        stats = get_leave_statistics(db, 1)
        assert stats.total_requests == 5
        assert stats.approved_requests == 2
        assert stats.pending_requests == 1
        assert stats.rejected_requests == 1, "pending requests must never be counted as rejected"

        months = {(m["year"], m["month"]): m for m in stats.monthly_trend}
        assert set(months) == {(2026, 1), (2026, 2)}, "only months with rows are returned; the report fills the gaps"
        assert months[(2026, 1)] == {"year": 2026, "month": 1, "count": 2, "approved": 1, "pending": 1, "rejected": 0}
        # cancelled is part of the month's total but has no approved/pending/rejected colour of its own
        assert months[(2026, 2)] == {"year": 2026, "month": 2, "count": 3, "approved": 1, "pending": 0, "rejected": 1}
        assert stats.approval_rate == 40.0
    finally:
        db.close()
        engine.dispose()


def test_a_month_with_nothing_still_has_zero_counts_in_its_split():
    engine, db, emp = _db()
    try:
        _leave(db, emp, RequestStatus.REJECTED, datetime(2026, 3, 5, 9, 0))
        stats = get_leave_statistics(db, 1)
        assert stats.monthly_trend == [{"year": 2026, "month": 3, "count": 1, "approved": 0, "pending": 0, "rejected": 1}]
        assert stats.rejected_requests == 1
        assert stats.pending_requests == 0
    finally:
        db.close()
        engine.dispose()
