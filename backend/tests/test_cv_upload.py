"""Uploading a CV fills the candidate form: PDF, Word, RTF and text CVs are read; unreadable files get a clear message."""
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db


@pytest.fixture
def client():
    from app.main import app
    from app.core.dependencies import get_current_admin, get_current_user
    from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
    from app.modules.hr.models import Organization, OrganizationStatus
    from datetime import date

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add(Organization(id=1, name="A", status=OrganizationStatus.ACTIVE))
    s.commit()
    admin = Employee(email="a@x.com", hashed_password="x", employee_code="C1", role=UserRole.ADMIN,
                     first_name="A", last_name="D", job_title="t", employment_type=EmploymentType.FULL_TIME,
                     status=EmployeeStatus.ACTIVE, date_of_joining=date.today(), organization_id=1)
    s.add(admin)
    s.commit()
    app.dependency_overrides[get_db] = lambda: s
    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[get_current_admin] = lambda: admin
    c = TestClient(app, raise_server_exceptions=False)
    yield c
    for dep in (get_db, get_current_user, get_current_admin):
        app.dependency_overrides.pop(dep, None)
    s.close()
    engine.dispose()


CV = """Jane Doe
jane.doe@gmail.com
+91 98765 43210
Senior Software Engineer
Bangalore, India
5 years of experience
"""


def _pdf(text: str = CV) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for line in text.splitlines() or [""]:
        if line:
            c.drawString(72, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


def _docx() -> bytes:
    from docx import Document
    d = Document()
    d.add_paragraph(CV.splitlines()[0])                    # name in a paragraph
    table = d.add_table(rows=2, cols=2)                    # contact details in a table
    table.cell(0, 0).text = "Email"
    table.cell(0, 1).text = "jane.doe@gmail.com"
    table.cell(1, 0).text = "Phone"
    table.cell(1, 1).text = "+91 98765 43210"
    d.add_paragraph("Senior Software Engineer")
    d.add_paragraph("Bangalore, India")
    d.add_paragraph("5 years of experience")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _rtf() -> bytes:
    body = CV.replace("\n", "\\par\n")
    return ("{\\rtf1\\ansi\\deff0 " + body + "}").encode("ascii")


@pytest.mark.parametrize("name,data", [
    ("resume.pdf", _pdf()),
    ("resume.docx", _docx()),
    ("resume.rtf", _rtf()),
    ("resume.txt", CV.encode()),
], ids=["pdf", "docx", "rtf", "txt"])
def test_a_cv_is_read_and_its_details_returned(client, name, data):
    r = client.post("/hr/recruitment/candidates/parse-cv", files={"file": (name, data, "application/octet-stream")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["email"] == "jane.doe@gmail.com", name
    assert body["name"] == "Jane Doe", name
    assert body["position"] == "Senior Software Engineer", name
    assert body["location"] == "Bangalore, India", name
    assert body["experience"] == 5, name
    assert "98765" in body["phone"], name


def test_a_scanned_pdf_without_text_gets_a_plain_message_not_a_500(client):
    r = client.post("/hr/recruitment/candidates/parse-cv",
                    files={"file": ("scan.pdf", _pdf(""), "application/pdf")})
    assert r.status_code == 422
    assert "No text could be read" in r.json()["detail"]


def test_an_empty_or_huge_file_is_refused_with_a_message(client):
    r = client.post("/hr/recruitment/candidates/parse-cv", files={"file": ("cv.pdf", b"", "application/pdf")})
    assert r.status_code == 422 and "empty" in r.json()["detail"].lower()
    r = client.post("/hr/recruitment/candidates/parse-cv",
                    files={"file": ("cv.txt", b"x" * (10 * 1024 * 1024 + 1), "text/plain")})
    assert r.status_code == 422 and "10 MB" in r.json()["detail"]


def test_a_year_range_is_not_mistaken_for_a_phone_and_placeholder_email_is_ignored():
    from app.modules.hr.cv_parser import parse_cv
    text = """Jane Doe
jane@example.com
Education: B.Tech, 2015 - 2019
Phone: +91 98765 43210
"""
    out = parse_cv(text.encode(), "cv.txt")
    assert out["phone"] == "+91 98765 43210"
    assert out["email"] == ""


def test_the_parser_handles_a_name_and_title_ahead_of_a_section_heading():
    from app.modules.hr.cv_parser import parse_cv
    text = """CURRICULUM VITAE
John A. Smith
john.smith@acme.io
+1 (415) 555-0132
PROFESSIONAL EXPERIENCE
Staff Product Designer at Acme
San Francisco, CA
"""
    out = parse_cv(text.encode(), "cv.txt")
    assert out["name"] == "John A. Smith"
    assert out["email"] == "john.smith@acme.io"
    assert out["position"] == "Staff Product Designer at Acme"
    assert "San Francisco" in out["location"]
