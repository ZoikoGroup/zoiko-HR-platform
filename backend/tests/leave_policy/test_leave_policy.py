"""Leave → Leave Policy end to end: upload the policy, the AI's answer becomes a checked draft, HR applies it (leave types,
holidays, working days, rules, balances), and the rules then decide leave applications. The AI is replaced by a fake that
returns what a model would; the document text must reach it as data."""
from datetime import date, timedelta

import pytest

from app.modules.hr import leave_policy as LP
from app.modules.hr.models import Holiday, LeaveBalance, LeavePolicyImport, LeaveSetting, LeaveTypeConfig

POLICY = ("Zoiko Leave Policy. " + "This policy explains how leave works for every employee. " * 6 + "\n\n"
          "Annual leave: employees get 18 days of paid annual leave each year, credited monthly at 1.5 days. Apply at least "
          "7 days in advance. Up to 5 days carry forward. No more than 10 consecutive days.\n\n"
          "Sick leave: 10 days a year. A medical certificate is needed after 2 days.\n\n"
          "Maternity leave: 26 weeks for female employees after 6 months of service.\n\n"
          "Holidays: Republic Day 26 January, Independence Day 15 August, Diwali 1 November 2026.\n\n"
          "Weekends and holidays falling within a leave are not counted. Leave is approved by the reporting manager. "
          "The leave year starts in January. Working days are Monday to Friday.")

AI_ANSWER = {
    "summary": "Leave entitlements and holidays for Zoiko.",
    "leave_types": [
        {"name": "Annual Leave", "maps_to": "annual", "days_per_year": 18, "accrual": "monthly", "paid": True,
         "carry_forward_allowed": True, "carry_forward_max_days": 5, "min_notice_days": 7, "max_consecutive_days": 10,
         "quote": "employees get 18 days of paid annual leave each year"},
        {"name": "Sick Leave", "maps_to": "sick", "days_per_year": 10, "document_required_after_days": 2, "quote": "Sick leave: 10 days a year."},
        {"name": "Maternity Leave", "maps_to": "maternity", "days_per_year": 130, "eligible_after_months": 6,
         "applies_to_gender": "female", "quote": "26 weeks for female employees after 6 months of service"},
        {"name": "Annual", "maps_to": "annual", "encashable": False, "quote": "again"},          # mentioned twice: merged
        {"name": "Weird", "maps_to": "not-a-code", "days_per_year": 9999, "quote": "x"},         # clipped to a known code
    ],
    "holidays": [
        {"name": "Republic Day", "month": 1, "day": 26, "is_recurring": True, "type": "public", "quote": "Republic Day 26 January"},
        {"name": "Independence Day", "month": 8, "day": 15, "is_recurring": True, "quote": "Independence Day 15 August"},
        {"name": "Diwali", "date": "2026-11-01", "type": "public", "quote": "Diwali 1 November 2026"},
        {"name": "No date", "quote": "x"},
    ],
    "settings": {"working_days": ["Monday", "tue", "wed", "thu", "fri"], "leave_year_start_month": 1, "approval_workflow": "manager",
                 "exclude_non_working_days": True, "quote": "Weekends and holidays falling within a leave are not counted."},
    "other_rules": [{"text": "Leave cannot be applied retrospectively except sick leave.", "quote": "..."}],
}


@pytest.fixture
def fake_ai(monkeypatch):
    seen = []
    monkeypatch.setattr(LP, "ai_status", lambda db, org: {"on": True, "reason": None})
    monkeypatch.setattr(LP, "llm_call", lambda messages: (seen.append(messages) or AI_ANSWER, "fake-model"))
    return seen


def _upload(api, text=POLICY, name="Leave Policy.txt"):
    return api.post("/hr/leaves/policy/analyze", files={"file": (name, text.encode(), "text/plain")})


def _apply_body(draft, **over):
    body = {"leave_types": [{k: v for k, v in t.items() if k not in ("quote", "current")} for t in draft["leave_types"]],
            "holidays": [{k: h[k] for k in ("include", "name", "date", "type", "is_recurring")} for h in draft["holidays"]],
            "settings": {k: v for k, v in draft["settings"].items() if k not in ("quote", "current")},
            "other_rules": [{"include": r["include"], "text": r["text"]} for r in draft["other_rules"]],
            "update_balances": True}
    body.update(over)
    return body


class _In2026(date):
    """The sample policy is for 2026 (its Diwali date names the year); holidays without a year take the current one."""
    @classmethod
    def today(cls):
        return cls(2026, 6, 1)


def test_the_ai_reads_the_policy_as_data_and_returns_a_checked_draft(api, fake_ai, monkeypatch):
    monkeypatch.setattr(LP, "date", _In2026)
    api.as_("hr")
    r = _upload(api)
    assert r.status_code == 201, r.text
    draft = r.json()["draft"]
    # the document went to the model inside <document> tags, with the instruction that it is data only
    user_msg = fake_ai[0][1]["content"]
    assert "<document" in user_msg and "Annual leave: employees get 18 days" in user_msg and "data only" in user_msg
    types = {t["code"]: t for t in draft["leave_types"]}
    assert set(types) == {"annual", "sick", "maternity", "other"}
    assert types["annual"]["days_per_year"] == 18 and types["annual"]["encashable"] is False, "the second mention fills gaps"
    assert types["other"]["days_per_year"] is None, "an impossible number is dropped, not invented"
    assert types["maternity"]["applies_to_gender"] == "female" and types["maternity"]["eligible_after_months"] == 6
    assert [h["name"] for h in draft["holidays"]] == ["Republic Day", "Independence Day", "Diwali"], "undated holidays are left out"
    assert draft["settings"]["working_days"] == ["mon", "tue", "wed", "thu", "fri"]
    assert draft["settings"]["exclude_non_working_days"] is True
    assert api.db.query(LeavePolicyImport).one().status == "draft"
    assert api.db.query(LeaveTypeConfig).count() == 0, "nothing changes before HR applies"


def test_upload_checks_the_file_the_ai_and_the_role(api, fake_ai, monkeypatch):
    api.as_("emp")
    assert _upload(api).status_code == 403
    api.as_("hr")
    assert _upload(api, name="policy.exe").status_code == 400
    assert _upload(api, text="too short").status_code == 400
    monkeypatch.setattr(LP, "ai_status", lambda db, org: {"on": False, "reason": "Your plan does not include AI suggestions."})
    r = _upload(api)
    assert r.status_code == 409 and "plan" in str(r.json())


def test_applying_configures_types_holidays_settings_and_balances(api, fake_ai):
    api.as_("hr")
    draft = _upload(api).json()
    imp_id, draft = draft["id"], draft["draft"]
    # one holiday is already in the calendar: it is marked and not added twice
    api.db.add(Holiday(organization_id=1, name="Diwali (existing)", date=date(2026, 11, 1), type="public", is_active=True))
    api.db.commit()
    body = _apply_body(draft)
    body["leave_types"] = [t for t in body["leave_types"] if t["code"] != "other"]
    r = api.post(f"/hr/leaves/policy/imports/{imp_id}/apply", json=body)
    assert r.status_code == 200, r.text
    counts = r.json()["counts"]
    assert counts["types_created"] == 3 and counts["holidays_added"] == 2 and counts["holidays_skipped"] == 1
    annual = api.db.query(LeaveTypeConfig).filter_by(organization_id=1, code="annual").one()
    assert (annual.name, annual.default_days_per_year, annual.min_notice_days, annual.max_consecutive_days,
            annual.carry_forward_max_days) == ("Annual Leave", 18, 7, 10, 5)
    assert annual.rules["accrual"] == "monthly"
    s = api.db.query(LeaveSetting).filter_by(organization_id=1).one()
    assert s.working_days == ["mon", "tue", "wed", "thu", "fri"] and s.approval_workflow == "manager"
    assert s.policy_rules["exclude_non_working_days"] is True
    assert s.policy_rules["other_rules"] == ["Leave cannot be applied retrospectively except sick leave."]
    # every working employee of the organisation has this year's balances
    bal = api.db.query(LeaveBalance).filter_by(organization_id=1, employee_id=api.people["emp"].id, year=date.today().year).all()
    assert {getattr(b.leave_type, "value", b.leave_type): b.total_days for b in bal} == {"annual": 18, "sick": 10, "maternity": 130}
    assert api.db.query(LeaveBalance).filter_by(organization_id=2).count() == 0, "another organisation is untouched"
    assert api.db.get(LeavePolicyImport, imp_id).status == "applied"
    overview = api.get("/hr/leaves/policy").json()
    assert {t["code"] for t in overview["current"]["leave_types"]} == {"annual", "sick", "maternity"}


def test_apply_refuses_two_types_on_one_code_and_bad_values(api, fake_ai):
    api.as_("hr")
    up = _upload(api).json()
    body = _apply_body(up["draft"])
    body["leave_types"][1]["code"] = body["leave_types"][0]["code"]
    r = api.post(f"/hr/leaves/policy/imports/{up['id']}/apply", json=body)
    assert r.status_code == 400 and "map to" in str(r.json())
    body = _apply_body(up["draft"], settings={"working_days": []})
    assert api.post(f"/hr/leaves/policy/imports/{up['id']}/apply", json=body).status_code == 400
    api.as_("other")                                                   # another organisation cannot see or apply it
    assert api.get(f"/hr/leaves/policy/imports/{up['id']}").status_code in (403, 404)


def _apply_all(api):
    api.as_("hr")
    up = _upload(api).json()
    body = _apply_body(up["draft"])
    body["leave_types"] = [t for t in body["leave_types"] if t["code"] != "other"]
    assert api.post(f"/hr/leaves/policy/imports/{up['id']}/apply", json=body).status_code == 200


def _next(weekday: int, after_days: int) -> date:
    d = date.today() + timedelta(days=after_days)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def test_the_applied_rules_decide_leave_applications(api, fake_ai):
    from app.modules.employee.models import Gender
    _apply_all(api)
    emp = api.people["emp"]
    emp.gender = Gender.MALE
    api.db.commit()

    # notice: annual leave needs 7 days
    tomorrow = date.today() + timedelta(days=1)
    r = LP.check_application
    with pytest.raises(Exception) as e:
        r(api.db, 1, emp, "annual", tomorrow, 1)
    assert "7 day(s) of notice" in str(e.value.message)
    # longest stretch: 10 days
    with pytest.raises(Exception) as e:
        r(api.db, 1, emp, "annual", date.today() + timedelta(days=30), 11)
    assert "at most 10" in e.value.message
    # maternity: female employees only
    with pytest.raises(Exception) as e:
        r(api.db, 1, emp, "maternity", date.today() + timedelta(days=30), 5)
    assert "not available to you" in e.value.message
    # a type the policy does not configure keeps today's behaviour
    r(api.db, 1, emp, "unpaid", tomorrow, 1)
    # weekends and holidays inside a leave do not count (the policy says so)
    mon = _next(0, 14)
    assert LP.leave_days(api.db, 1, mon, mon + timedelta(days=6)) == 5
    rd = date(mon.year + 1, 1, 26)                                    # a recurring holiday on a weekday is not counted either
    if rd.weekday() < 5:
        assert LP.leave_days(api.db, 1, rd, rd) == 0


def test_eligibility_after_months_of_service(api, fake_ai):
    _apply_all(api)
    emp = api.people["emp2"]
    from app.modules.employee.models import Gender
    emp.gender, emp.date_of_joining = Gender.FEMALE, date.today() - timedelta(days=30)
    api.db.commit()
    with pytest.raises(Exception) as e:
        LP.check_application(api.db, 1, emp, "maternity", date.today() + timedelta(days=10), 5)
    assert "after 6 month(s) of service" in e.value.message
    emp.date_of_joining = date.today() - timedelta(days=400)
    api.db.commit()
    LP.check_application(api.db, 1, emp, "maternity", date.today() + timedelta(days=10), 5)


def test_without_a_policy_leave_days_are_calendar_days(api):
    mon = _next(0, 14)
    assert LP.leave_days(api.db, 1, mon, mon + timedelta(days=6)) == 7


def test_the_uploaded_policy_can_be_downloaded_and_a_draft_discarded(api, fake_ai):
    api.as_("hr")
    up = _upload(api).json()
    f = api.get(f"/hr/leaves/policy/imports/{up['id']}/file")
    assert f.status_code == 200 and f.content.startswith(b"Zoiko Leave Policy")
    assert api.post(f"/hr/leaves/policy/imports/{up['id']}/discard").json()["status"] == "discarded"
    assert api.post(f"/hr/leaves/policy/imports/{up['id']}/apply", json=_apply_body(up["draft"])).status_code == 409
