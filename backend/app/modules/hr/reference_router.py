"""Reference data shared by every form that records pay or an address.

    GET /hr/reference/regions            countries with their currency, the currency list, and the organization's own default
    GET /hr/reference/business-formats   per country: business ID types (GSTIN, EIN, ABN, VAT...), formats, address labels
    GET /hr/reference/employer-details   the organization itself as an employer: name, address, country, ID number
    GET /hr/reference/business-lookup    legal name + registered address for a tax / VAT / company registration number
"""
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core import regions
from app.core.dependencies import get_current_admin, get_current_user
from app.core.exceptions import ZoikoException
from app.core.rate_limiter import limiter
from app.database import get_db

reference_router = APIRouter(prefix="/hr/reference", tags=["HR - Reference data"])


@reference_router.get("/regions", summary="Countries, currencies and the organization's default currency")
def get_regions(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    payload = regions.reference_payload()
    org_country, org_currency = None, regions.DEFAULT_CURRENCY
    if current_user.organization_id:
        from app.modules.hr.models import Organization
        org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
        if org is not None:
            org_country = regions.country_code(org.country)
            org_currency = (org.currency or "").upper() if regions.is_currency(org.currency) else regions.currency_for(org.country)
    payload["organization"] = {"country_code": org_country, "currency": org_currency}
    return payload


@reference_router.get("/business-formats", summary="Per country: which business IDs exist, their format, and how addresses are written")
def business_formats(current_user=Depends(get_current_user)):
    from app.core import business_ids
    return business_ids.payload()


@reference_router.get("/employer-details", summary="The organization's own details as the employer on an offer")
def employer_details(db: Session = Depends(get_db), current_user=Depends(get_current_admin)):
    """What "Use my organization's details" fills in (HR Admin BUG-1/6): the Company Profile first, then the default legal
    entity and the organization record. Only values that are valid for the country are returned. Changes nothing."""
    from app.core import business_ids
    from app.modules.hr import company_profile
    from app.modules.hr.models import Organization
    org_id = current_user.organization_id
    if not org_id:
        raise ZoikoException(404, "NO_ORGANIZATION", "Your account is not linked to an organization.")
    profile = company_profile.get_profile(db, org_id)
    known = {**company_profile.prefill(db, org_id)["proposal"], **{k: v for k, v in profile.items() if v not in (None, "", [])}}

    def text(*keys):
        return ", ".join(str(known[k]).strip().strip(",") for k in keys if str(known.get(k) or "").strip())

    org = db.get(Organization, org_id)
    country = regions.country_code_strict(known.get("country")) or (regions.country_code_strict(org.country) if org else None)
    region = text("state")
    listed = business_ids.REGIONS.get(country or "")
    if listed:
        region = next((r for r in listed if r.lower() == region.lower()), "")
    postal = text("postal_code").upper()
    if postal and business_ids.validate_postal(country, postal):
        postal = ""
    # the number: the country's own ID types in order, from whichever field holds one that fits
    id_type = number = None
    candidates = [(k, known.get(k)) for k in ("gstin", "cin", "pan")] if country == "IN" else []
    org_country = regions.country_code_strict(getattr(org, "country", None) or "")
    if org_country in (None, "", country):                 # a US number is not the UK entity's VAT number
        candidates.append((None, getattr(org, "tax_number", None)))
    candidates += [(None, known.get("other_registration_number"))]
    for key, value in candidates:
        if not str(value or "").strip():
            continue
        types = [t["key"] for t in business_ids.format_for(country)["ids"] if key in (None, t["key"])]
        id_type = next((t for t in types if business_ids.validate_id(country, t, value) is None), None)
        if id_type:
            number = business_ids.clean(value)
            break
    return {"entity_country": country, "entity_id_type": id_type, "entity_tax_id": number or "", "entity_name": text("legal_name"),
            "entity_address": text("address_line1", "address_line2", "district"), "entity_city": text("city"),
            "entity_region": region, "entity_postal_code": postal}


@reference_router.get("/business-lookup", summary="Look a business up in the official register by its tax / VAT / company number")
@limiter.limit("20/minute")
def business_lookup(
    request: Request,
    country: str = Query(..., min_length=2, max_length=2, description="ISO country code the business is registered in"),
    number: str = Query(..., min_length=4, max_length=40, description="VAT / TIN / TRN / company registration number"),
    id_type: str = Query(None, max_length=30, description="Which number it is (gstin, ein, abn, vat...); defaults to the country's main one"),
    current_user=Depends(get_current_admin),
):
    from app.services import business_registry
    try:
        return business_registry.lookup(country, number, id_type)
    except business_registry.LookupError_ as e:
        code = "LOOKUP_NOT_CONFIGURED" if e.status == 501 else "LOOKUP_UNAVAILABLE" if e.status == 503 else "LOOKUP_INVALID"
        raise ZoikoException(e.status if e.status in (400, 501, 503) else 400, code, e.message)
