"""Company details read from data sheets: a PDF table keeps each value beside its label, an address is split into its parts,
and nothing of a new hire's record ever becomes the company's."""
import io

import pytest

from app.modules.hr import docs_company_facts as F
from app.modules.hr import docs_setup as DS

COMPANY = [("Field Name", "Template Placeholder", "Value"),
           ("Company Legal Name", "[COMPANY_LEGAL_NAME]", "Kestrel Cloud Systems Pvt. Ltd."),
           ("Headquarters Address", "[COMPANY_ADDRESS]", "Floor 6, WaveRock Tower 2, Financial District, Hyderabad, Telangana 500032, India"),
           ("HR Contact Email", "[HR_CONTACT_EMAIL]", "people-ops@kestrelcloud.example"),
           ("HR Contact Phone", "[HR_CONTACT_PHONE]", "+91 40 4123 8900"),
           ("IT Support Portal", "[IT_SUPPORT_PORTAL]", "https://helpdesk.kestrelcloud.example"),
           ("Authorized Signatory Name", "[AUTHORIZED_SIGNATORY_NAME]", "Meera Krishnan"),
           ("Authorized Signatory Title", "[AUTHORIZED_SIGNATORY_TITLE]", "Head of People & Culture"),
           ("Probation Period", "[PROBATION_PERIOD]", "90 Days (3 Months) from Date of Joining"),
           ("Notice Period (Confirmed)", "[NOTICE_PERIOD]", "60 Days (30 Days during probation)"),
           ("Governing Law & Jurisdiction", "[GOVERNING_LAW]", "Laws of India; Courts of Hyderabad, Telangana")]
HIRE = [("Field Name", "Template Placeholder", "Value"),
        ("Candidate Full Name", "[CANDIDATE_FULL_NAME]", "Rohan Deshmukh"),
        ("Personal Email", "[PERSONAL_EMAIL]", "rohan@example.com"),
        ("Phone Number", "[PHONE_NUMBER]", "+91 98491 54321"),
        ("Residential Address", "[RESIDENTIAL_ADDRESS]", "Plot 18, Aparna Sarovar Grande, Nallagandla, Hyderabad, Telangana 500019"),
        ("PAN / Tax ID", "[TAX_ID]", "FGHIJ5678K")]


def sheet(rows, borders=True) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table
    st = getSampleStyleSheet()["BodyText"]
    buf = io.BytesIO()
    t = Table([[Paragraph(c.replace("&", "&amp;"), st) for c in r] for r in rows], colWidths=[150, 160, 170],
              style=[("GRID", (0, 0), (-1, -1), 0.5, colors.grey)] if borders else [])
    SimpleDocTemplate(buf).build([Paragraph("Reference record", st), t])
    return buf.getvalue()


def chunks(rows, fid=1, borders=True):
    out = DS._pdf_chunks(sheet(rows, borders), lambda *a: None, DS._pdf_rows(sheet(rows, borders)))
    return [{**c, "id": f"f{fid}-c{i}", "file_id": fid} for i, c in enumerate(out)]


def test_a_pdf_table_is_read_row_by_row():
    texts = [c["text"] for c in chunks(COMPANY)]
    assert "Headquarters Address | [COMPANY_ADDRESS] | " + COMPANY[2][2] in texts
    assert "Governing Law & Jurisdiction | [GOVERNING_LAW] | " + COMPANY[-1][2] in texts


def test_every_labelled_company_detail_is_read():
    got = {k: v for _t, k, v, _c, _q in F.company_items(chunks(COMPANY))}
    assert got == {"legal_name": "Kestrel Cloud Systems Pvt. Ltd.", "address_line1": "Floor 6, WaveRock Tower 2, Financial District",
                   "city": "Hyderabad", "state": "Telangana", "postal_code": "500032", "country": "IN",
                   "hr_contact_email": "people-ops@kestrelcloud.example", "phone": "+91 40 4123 8900",
                   "signatory_name": "Meera Krishnan", "signatory_title": "Head of People & Culture", "employee.assessment_months": 3,
                   "employee_notice": {"value": 60, "unit": "calendar_days"}, "employer_notice": {"value": 60, "unit": "calendar_days"},
                   "probation_notice": {"value": 30, "unit": "calendar_days"}, "jurisdiction_country": "IN",
                   "jurisdiction_city": "Hyderabad", "governing_law_text": "Laws of India; Courts of Hyderabad, Telangana"}


def test_a_new_hires_details_never_become_the_companys():
    company, hire = chunks(COMPANY, 1), chunks(HIRE, 2)
    assert F.personal_document(hire) and not F.personal_document(company)
    assert F.company_items(hire) == []
    out = DS._Collector()
    row = next(c for c in hire if c["text"].startswith("Residential"))
    portal = next(c for c in company if "Portal" in c["text"])
    for key, value, ch in [("address_line1", "Plot 18, Aparna Sarovar Grande, Nallagandla", row), ("city", "Hyderabad", row),
                           ("website", "https://helpdesk.kestrelcloud.example", portal)]:          # what the AI once answered
        out.add("company_profile", key, value, ch, value, 0.99, origin="ai")
    assert F.keep_company_facts(out.items, {1: company, 2: hire}) == []
    head = {"id": "f3-c1", "file_id": 3, "page": 1, "paragraph": 1,
            "text": "Acme Ltd, having its office at 1 High Street, Pune (Company); and Asha Rao, residing at 9 Lake Road, Pune (Employee)."}
    out = DS._Collector()
    out.add("company_profile", "address_line1", "9 Lake Road", head, "9 Lake Road", 0.9, origin="ai")
    out.add("company_profile", "address_line1", "1 High Street", head, "1 High Street", 0.9, origin="ai")
    assert [i["value"] for i in F.keep_company_facts(out.items, {3: [head]})] == ["1 High Street"]


@pytest.mark.parametrize("text, want", [
    ("4th Floor, Tech Park, Bengaluru - 560103, Karnataka", ("4th Floor, Tech Park", "Bengaluru", "Karnataka", "560103", "IN")),
    ("10 Downing St, London SW1A 2AA, United Kingdom", ("10 Downing St", "London", None, "SW1A 2AA", "GB")),
    ("500 Market Street, Suite 200, San Francisco, CA 94105, USA", ("500 Market Street, Suite 200", "San Francisco", "CA", "94105", "US")),
    ("Somewhere nice", (None,) * 5)])
def test_addresses_are_split(text, want):
    got = F.parse_address(text)
    assert tuple(got.get(k) for k in ("address_line1", "city", "state", "postal_code", "country")) == want


def test_a_plain_text_page_is_left_as_paragraphs():
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate
    buf = io.BytesIO()
    SimpleDocTemplate(buf).build([Paragraph("The company pays salaries monthly. " * 12, getSampleStyleSheet()["BodyText"])] * 3)
    assert DS._pdf_rows(buf.getvalue()) == {}


@pytest.mark.parametrize("name, title", [
    ("Template 4 - Personal and Emergency Information Sheet.pdf", "Personal and Emergency Information Sheet"),
    ("Template 3 - IT Asset Allocation and Acceptance Form.pdf", "IT Asset Allocation and Acceptance Form"),
    ("Form 16.pdf", "Form 16"), ("Code_of_Conduct_Template.docx", "Code of Conduct")])
def test_a_documents_title_leaves_out_the_files_number(name, title):
    assert DS.document_title(name, []) == title


GUIDE = [("Field", "What to enter"),
         ("Legal company name", "Exact registered company / employer name used in contracts, payroll and statutory records."),
         ("Trading name", "Trading or commonly used organisation name, if different from the legal entity."),
         ("Authorized Signatory Title", "Job title of the person who signs letters")]


def test_a_field_guides_explanations_are_never_company_details():
    assert F.company_items(chunks(GUIDE)) == []
    ch = {"id": "f1-c1", "file_id": 1, "text": " | ".join(GUIDE[1])}
    item = {"target": "company_profile", "target_key": "legal_name", "value": GUIDE[1][1], "source": {"file_id": 1, "chunk_id": "f1-c1"}}
    assert F.keep_company_facts([item], {1: [ch]}) == [], "not when the AI read it either"


@pytest.mark.parametrize("name", ["Kestrel Cloud Systems Pvt. Ltd.", "The Bank of New York and Trust Company", "acme cloud systems pvt ltd",
                                  "Zoiko Industries Private Limited", "Marks & Spencer", "eBay India", "Head of People & Culture"])
def test_real_names_and_titles_are_kept(name):
    assert not F.is_description(name)
