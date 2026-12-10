"""My Profile: banking and identity details are checked for their format (ZHR-84), and a profile belongs to its owner."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import identity_formats as f
from app.database import Base, get_db
from app.modules.hr.models import Organization, OrganizationStatus


# ── the formats themselves
@pytest.mark.parametrize("fn,good,expected", [
    (f.pan_number, " abcpe 1234-f ", "ABCPE1234F"), (f.aadhar_number, "2345 6789 0123", "234567890123"), (f.ifsc_code, "hdfc0001234", "HDFC0001234"),
    (f.bank_account, "1234 5678 9012", "123456789012"), (f.uan_number, "1001 2345 6789", "100123456789"), (f.esic_number, "1234567890", "1234567890"),
    (f.passport_number, "k 1234567", "K1234567"), (f.pf_number, "mh/ban/1234567/000/0001234", "MH/BAN/1234567/000/0001234"), (f.visa_number, "ab12345", "AB12345"),
])
def test_valid_values_are_cleaned_up(fn, good, expected):
    assert fn(good) == expected
    assert fn("") is None and fn("   ") is None and fn(None) is None          # a blank box clears the value


@pytest.mark.parametrize("fn,bad", [
    (f.pan_number, "ABCDE12345"), (f.pan_number, "ABCD1234E"), (f.pan_number, "12345ABCDE"), (f.pan_number, "ABC<script>"),
    (f.aadhar_number, "12345678901"), (f.aadhar_number, "1234567890123"), (f.aadhar_number, "023456789012"), (f.aadhar_number, "ABCD56789012"),
    (f.ifsc_code, "HDFC1001234"), (f.ifsc_code, "HDF0001234"), (f.ifsc_code, "HDFC000123"), (f.ifsc_code, "1234A001234"),
    (f.bank_account, "12345678"), (f.bank_account, "1234567890123456789"), (f.bank_account, "12345ABC6789"), (f.bank_account, "000000000000"),
    (f.uan_number, "12345678901"), (f.uan_number, "ABCDEFGHIJKL"), (f.esic_number, "12345678901"), (f.esic_number, "12AB"),
    (f.passport_number, "12345"), (f.passport_number, "ABCDEFGH"), (f.passport_number, "K12345678901"), (f.visa_number, "AB1"), (f.pf_number, "A#B"),
])
def test_wrong_formats_are_refused_with_a_message_saying_what_is_expected(fn, bad):
    with pytest.raises(ValueError) as e:
        fn(bad)
    assert len(str(e.value)) > 20


def test_names_and_lists():
    assert f.bank_name("  State  Bank of India ") == "State Bank of India"
    with pytest.raises(ValueError):
        f.bank_name("123 Bank")
    assert f.blood_group("ab+") == "AB+" and f.marital_status("Married") == "married"
    with pytest.raises(ValueError):
        f.blood_group("Z+")
    with pytest.raises(ValueError):
        f.marital_status("complicated")
    assert f.person_text("Anne-Marie O'Neil", "Name") == "Anne-Marie O'Neil"
    with pytest.raises(ValueError):
        f.person_text("R2D2", "Name")


# ── through the real endpoints
@pytest.fixture
def env():
    from app.main import app
    from app.core.dependencies import get_current_admin, get_current_user
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add_all([Organization(id=1, name="A", status=OrganizationStatus.ACTIVE), Organization(id=2, name="B", status=OrganizationStatus.ACTIVE)])
    s.commit()

    def person(email, org, n, role=UserRole.EMPLOYEE):
        return Employee(email=email, hashed_password="x", employee_code=f"C{n}", role=role, first_name="Pat", last_name=f"P{n}".replace("1", "a").replace("2", "b").replace("3", "c"),
                        job_title="t", employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE, date_of_joining=date.today(), organization_id=org,
                        basic_salary=1000, ctc=12000)

    me, colleague, admin = person("me@x.com", 1, 1), person("col@x.com", 1, 2), person("adm@x.com", 1, 3, UserRole.ADMIN)
    s.add_all([me, colleague, admin])
    s.commit()
    box = {"user": me}
    app.dependency_overrides[get_db] = lambda: s
    app.dependency_overrides[get_current_user] = lambda: box["user"]
    app.dependency_overrides[get_current_admin] = lambda: box["user"]
    c = TestClient(app, raise_server_exceptions=False)
    c.db, c.box, c.me, c.colleague, c.admin = s, box, me, colleague, admin
    yield c
    for dep in (get_db, get_current_user, get_current_admin):
        app.dependency_overrides.pop(dep, None)
    s.close()
    engine.dispose()


def _profile_url(emp):
    return f"/hr/employee-management/employees/{emp.id}/profile"


def _saved_pan(env):
    """The saved PAN, or None when nothing has been saved yet (the profile then does not exist)."""
    r = env.get(_profile_url(env.me))
    return r.json().get("pan_number") if r.status_code == 200 else None


def _fields(r):
    assert r.status_code == 422, r.text
    return {e["loc"][-1]: e["msg"] for e in r.json()["detail"]}


GOOD = {"pan_number": "abcpe1234f", "aadhar_number": "2345 6789 0123", "bank_name": "State Bank of India", "bank_account": "123456789012", "bank_ifsc": "sbin0001234",
        "uan_number": "100123456789", "passport_number": "k1234567", "passport_expiry": "2032-05-01", "blood_group": "o+", "marital_status": "single"}


def test_valid_banking_and_identity_details_save_in_their_clean_form(env):
    r = env.put(_profile_url(env.me), json=GOOD)
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["pan_number"], b["aadhar_number"], b["bank_ifsc"], b["bank_account"], b["passport_number"], b["blood_group"]) == \
        ("ABCPE1234F", "234567890123", "SBIN0001234", "123456789012", "K1234567", "O+")
    assert env.get(_profile_url(env.me)).json()["pan_number"] == "ABCPE1234F"


def test_every_invalid_value_is_refused_and_nothing_is_saved(env):
    bad = {"pan_number": "ABCDE12345", "aadhar_number": "12345", "bank_account": "12AB", "bank_ifsc": "HDFC1001234", "uan_number": "123", "esic_number": "12",
           "passport_number": "123", "visa_number": "A", "pf_number": "#", "bank_name": "123", "blood_group": "Z", "emergency_contact_phone": "12345",
           "passport_expiry": "1980-01-01"}
    f_ = _fields(env.put(_profile_url(env.me), json=bad))
    assert set(bad) <= set(f_), set(bad) - set(f_)
    assert "PAN" in f_["pan_number"] and "IFSC" in f_["bank_ifsc"] and "Aadhar" in f_["aadhar_number"]
    assert _saved_pan(env) is None


def test_one_bad_value_blocks_the_whole_save(env):
    r = env.put(_profile_url(env.me), json={"pan_number": "ABCPE1234F", "bank_ifsc": "BAD"})
    assert r.status_code == 422
    assert _saved_pan(env) is None


def test_a_blank_value_clears_what_was_saved(env):
    env.put(_profile_url(env.me), json={"pan_number": "ABCPE1234F", "bank_name": "Axis Bank"})
    r = env.put(_profile_url(env.me), json={"pan_number": "", "bank_name": None})
    assert r.status_code == 200 and r.json()["pan_number"] is None and r.json()["bank_name"] is None


def test_only_the_owner_or_an_admin_can_open_or_change_a_profile(env):
    assert env.get(_profile_url(env.colleague)).status_code == 403             # a colleague's bank details are not mine to read
    assert env.put(_profile_url(env.colleague), json={"bank_account": "123456789012"}).status_code == 403
    env.box["user"] = env.admin
    assert env.put(_profile_url(env.colleague), json={"bank_account": "123456789012"}).status_code == 200
    assert env.get(_profile_url(env.colleague)).json()["bank_account"] == "123456789012"


def test_my_personal_details_are_checked_too(env):
    ok = env.put("/hr/employees/me", json={"first_name": " Anne ", "last_name": "Lee", "phone": "+91 98765 43210", "personal_email": "ANNE@Example.com",
                                           "date_of_birth": "1990-05-04", "pincode": "560 001", "city": "Pune"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["firstName"] == "Anne" if "firstName" in ok.json() else ok.json()["first_name"] == "Anne"
    f_ = _fields(env.put("/hr/employees/me", json={"phone": "123", "personal_email": "nope", "date_of_birth": "2999-01-01", "pincode": "!!", "first_name": ""}))
    assert {"phone", "personal_email", "date_of_birth", "pincode", "first_name"} <= set(f_)
    recent = (date.today() - timedelta(days=365 * 5)).isoformat()
    assert "date_of_birth" in _fields(env.put("/hr/employees/me", json={"date_of_birth": recent}))


def test_an_employee_cannot_change_their_own_pay_role_or_status(env):
    for field, value in (("basic_salary", 999999), ("ctc", 9999999), ("status", "inactive"), ("department_id", 1), ("reporting_manager_id", 1), ("job_title", "CEO"), ("employment_type", "contract")):
        r = env.put("/hr/employees/me", json={field: value})
        assert r.status_code == 422, (field, r.status_code)
    env.db.refresh(env.me)
    assert (float(env.me.basic_salary), float(env.me.ctc), env.me.job_title) == (1000.0, 12000.0, "t")


# ── ZHR-86: emergency contacts
def _contact(name="Jane Doe", rel="Spouse", phone="9876543210", alt="", addr="12 Park Road, Pune", primary=False):
    return {"id": name, "name": name, "relationship": rel, "primaryPhone": phone, "alternatePhone": alt, "address": addr, "isPrimary": primary}


def _msg(r):
    assert r.status_code == 422, r.text
    return r.json()["detail"][0]["msg"]


def test_emergency_contacts_save_and_are_cleaned(env):
    r = env.put("/hr/employees/me", json={"emergency_contacts": [_contact(phone="+91 98765 43210", primary=True), _contact("Raj Kumar", "Parent", "9123456789")]})
    assert r.status_code == 200, r.text
    got = env.get("/hr/employees/me").json()["emergencyContacts"]
    assert [c["primaryPhone"] for c in got] == ["+919876543210", "9123456789"]


def test_the_same_person_or_phone_cannot_be_added_twice(env):
    url = "/hr/employees/me"
    assert "already in your emergency contacts" in _msg(env.put(url, json={"emergency_contacts": [_contact(), _contact("  jane   DOE ", "spouse", "9111111112")]}))
    assert "already used" in _msg(env.put(url, json={"emergency_contacts": [_contact(), _contact("Raj", "Parent", "+91 98765 43210")]}))
    assert "already used" in _msg(env.put(url, json={"emergency_contacts": [_contact(), _contact("Raj", "Parent", "9123456789", alt="9876543210")]}))
    assert "alternate phone cannot be the same" in _msg(env.put(url, json={"emergency_contacts": [_contact(alt="98765 43210")]}))
    assert not env.get(url).json().get("emergencyContacts")


def test_emergency_contact_details_are_required_and_checked(env):
    url = "/hr/employees/me"
    for bad, word in ((_contact(name=""), "name is required"), (_contact(phone="123"), "valid 10-digit"), (_contact(addr=""), "address is required"),
                      (_contact(name="R2D2"), "Contact name")):
        assert word in _msg(env.put(url, json={"emergency_contacts": [bad]})), word
    assert "only one" in _msg(env.put(url, json={"emergency_contacts": [_contact(primary=True), _contact("Raj", "Parent", "9123456789", primary=True)]})).lower()
    many = [_contact(f"Person{chr(97 + i)}", "Friend", f"91234567{i:02d}") for i in range(6)]
    assert "at most 5" in _msg(env.put(url, json={"emergency_contacts": many}))


# ── ZHR-87: forgot the current password
def test_a_signed_in_employee_can_email_themselves_a_reset_link(env, monkeypatch):
    from app.services import email_service
    sent = []
    monkeypatch.setattr(email_service, "send_org_admin_password_reset_email", lambda **kw: sent.append(kw) or True)
    r = env.post("/auth/me/forgot-password")
    assert r.status_code == 200, r.text
    assert r.json()["email"].startswith("me") and "@x.com" in r.json()["email"] and "me@x.com" != r.json()["email"]
    assert len(sent) == 1 and sent[0]["email"] == "me@x.com" and "reset-password?token=" in sent[0]["action_url"]


def test_bug77_reset_email_that_could_not_be_sent_is_not_reported_as_sent(env, monkeypatch):
    from app.services import email_service
    monkeypatch.setattr(email_service, "send_org_admin_password_reset_email", lambda **kw: False)
    r = env.post("/auth/me/forgot-password")
    assert r.status_code == 503 and "couldn't send the reset email" in r.text


def test_bug77_an_employee_turns_on_the_authenticator_and_sign_in_then_needs_its_code(env):
    import pyotp
    assert env.get("/auth/me/mfa").json() == {"enabled": False}
    info = env.post("/auth/me/mfa/start").json()
    totp = pyotp.TOTP(info["secret"])
    assert env.post("/auth/me/mfa/confirm", json={"code": "000000"}).status_code == 400
    assert env.post("/auth/me/mfa/confirm", json={"code": totp.now()}).json() == {"enabled": True}
    assert env.get("/auth/me/mfa").json() == {"enabled": True}
    from app.core.exceptions import ZoikoException
    from app.core.privacy import mfa
    env.db.refresh(env.me)
    assert env.me.mfa_enabled
    with pytest.raises(ZoikoException):
        mfa.gate_platform_sign_in(env.me, None)          # issue_login asks this for anyone with mfa_enabled
    # turning it off needs a current code (the one just used cannot be replayed, so use the next window)
    import time as _t
    assert env.post("/auth/me/mfa/disable", json={"code": "000000"}).status_code == 400
    assert env.post("/auth/me/mfa/disable", json={"code": totp.at(_t.time() + 30)}).json() == {"enabled": False}
