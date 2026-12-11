import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.email_quality import check_real_email

PLAN_INTEREST = ("core", "advanced", "enterprise", "not_sure")
COMPANY_SIZES = ("1-10", "11-50", "51-200", "201-500", "501-1000", "1000+")
TIMELINES = ("now", "1-3-months", "3-6-months", "just-exploring")
PRODUCTS = ("core_hr", "leave", "docs_pro")

PRODUCT_LABELS = {"core_hr": "Core HR", "leave": "Leave Management", "docs_pro": "Zoiko Docs Pro"}
PLAN_LABELS = {"core": "Core", "advanced": "Advanced", "enterprise": "Enterprise", "not_sure": "Not sure yet"}
TIMELINE_LABELS = {"now": "As soon as possible", "1-3-months": "In 1-3 months", "3-6-months": "In 3-6 months", "just-exploring": "Just exploring"}

_PHONE = re.compile(r"^\+?[0-9 ()\-.]{7,20}$")


def _clean(value: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


# A person's name, company or country must read as one: "99", "@@@" or "aaaa" are refused.
_PERSON = re.compile(r"^[^\W\d_][^\W\d_ .'\-]*(?:[ .'\-]+[^\W\d_]+)*\.?$")
_COUNTRY = re.compile(r"^[^\W\d_](?:[^\W\d_]|[ .'\-()&,])*$")


def lead_text_problem(field: str, value: str) -> Optional[str]:
    """The plain-language problem with a full name, company or country on a public request, or None."""
    v = _clean(value)
    if len(v) < 2:
        return "This field is required."
    letters = [c for c in v if c.isalpha()]
    if field == "full_name":
        if not _PERSON.match(v):
            return "Enter your name using letters (spaces, apostrophes, dots and hyphens are fine)."
        if len(letters) < 2 or len(set(c.lower() for c in letters)) < 2:
            return "Enter your real name."
    elif field == "country":
        if not _COUNTRY.match(v) or len(letters) < 2:
            return "Enter the country using letters."
    else:  # company: letters with digits and & . , - ' ( ) / + are fine ("3M", "H&M", "Acme 2.0")
        if not re.match(r"^[\w &.,'()/+\-]+$", v) or not letters:
            return "Enter your company name (it needs at least one letter)."
        if len(set(c.lower() for c in v if c.isalnum())) < 2:
            return "Enter your real company name."
    return None


class PricingRequestIn(BaseModel):
    full_name: str = Field(..., max_length=150)
    work_email: str = Field(..., max_length=255)
    phone: Optional[str] = Field(None, max_length=40)
    company: str = Field(..., max_length=200)
    job_title: Optional[str] = Field(None, max_length=120)
    country: str = Field(..., max_length=100)
    company_size: Literal["1-10", "11-50", "51-200", "201-500", "501-1000", "1000+"]
    plan_interest: Literal["core", "advanced", "enterprise", "not_sure"] = "not_sure"
    products: list[Literal["core_hr", "leave", "docs_pro"]] = Field(default_factory=list)
    billing_preference: Optional[Literal["monthly", "annual"]] = None
    timeline: Optional[Literal["now", "1-3-months", "3-6-months", "just-exploring"]] = None
    message: Optional[str] = Field(None, max_length=2000)
    consent: bool = False
    website: Optional[str] = Field(None, max_length=200)   # honeypot: a human never fills this in

    @field_validator("full_name", "company", "country")
    @classmethod
    def _required_text(cls, v, info):
        problem = lead_text_problem(info.field_name, v)
        if problem:
            raise ValueError(problem)
        return _clean(v)

    @field_validator("job_title", "message", mode="before")
    @classmethod
    def _optional_text(cls, v):
        v = (v or "").strip() if isinstance(v, str) else v
        return v or None

    @field_validator("work_email")
    @classmethod
    def _email(cls, v):
        v = _clean(v).lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$", v):
            raise ValueError("Enter a valid email address.")
        check_real_email(v, label="Work email")      # raises a plain message for placeholder / disposable addresses
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        v = _clean(v)
        if not v:
            return None
        if not _PHONE.match(v) or len(re.sub(r"\D", "", v)) < 7:
            raise ValueError("Enter a valid phone number.")
        return v

    @field_validator("consent")
    @classmethod
    def _consent(cls, v):
        if not v:
            raise ValueError("Please agree to be contacted about this request.")
        return v


class PricingRequestOut(BaseModel):
    reference: str
    message: str
    confirmation_email_sent: bool
