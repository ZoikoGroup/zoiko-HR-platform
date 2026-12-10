"""Billing currencies (Super Admin BUG-01): which currencies plans, discounts and invoices may be priced in.

The list is a platform setting (`billing.currencies`, a JSON list of ISO 4217 codes), so a Super Admin adds a currency from the
Billing Plans page without a code change. Any code must be a real ISO currency (app/core/regions.py). Until the setting is saved,
DEFAULT_BILLING_CURRENCIES applies.
"""
from __future__ import annotations

import json
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core import regions
from app.core.exceptions import BadRequestException

SETTING_KEY = "billing.currencies"

DEFAULT_BILLING_CURRENCIES = (
    "USD", "EUR", "GBP", "INR", "AED", "AUD", "CAD", "SGD", "JPY", "SAR", "ZAR", "CHF", "NZD", "HKD", "SEK", "NOK", "DKK",
    "PLN", "QAR", "KWD", "BHD", "OMR", "MYR", "PHP", "THB", "IDR", "KES", "NGN", "EGP", "BRL", "MXN",
)


def _row(db: Session):
    from app.modules.super_admin.models import PlatformSetting
    return db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()


def enabled_codes(db: Session) -> list[str]:
    row = _row(db)
    if row is not None and row.value:
        try:
            codes = [str(c).upper() for c in json.loads(row.value) if regions.is_currency(str(c))]
            if codes:
                return codes
        except (ValueError, TypeError):
            pass
    return list(DEFAULT_BILLING_CURRENCIES)


def describe(codes: Iterable[str]) -> list[dict]:
    return [{"code": c, "name": regions.CURRENCY_NAMES.get(c, c)} for c in codes]


def payload(db: Session) -> dict:
    return {"enabled": describe(enabled_codes(db)), "all": describe(regions.all_currencies())}


def save(db: Session, codes: Iterable[str], in_use: Iterable[str] = ()) -> dict:
    """Replace the list. Every code must be an ISO currency; a currency a plan still uses cannot be taken away."""
    from app.modules.super_admin.models import PlatformSetting
    clean, bad = [], []
    for c in codes or []:
        code = str(c or "").strip().upper()
        if not code:
            continue
        (clean if regions.is_currency(code) else bad).append(code)
    if bad:
        raise BadRequestException(f"Not a recognised currency code: {', '.join(sorted(set(bad)))}.")
    clean = list(dict.fromkeys(clean))
    if not clean:
        raise BadRequestException("Keep at least one billing currency.")
    missing = sorted({c.upper() for c in in_use if c} - set(clean))
    if missing:
        raise BadRequestException(f"{', '.join(missing)} is still used by a plan. Change those plans first, then remove it.")
    row = _row(db)
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, category="billing", description="Currencies plans and discounts can be priced in")
        db.add(row)
    row.value = json.dumps(clean)
    db.commit()
    return payload(db)


def check(db: Session, code: Optional[str], *, keep: Optional[str] = None) -> Optional[str]:
    """The upper-cased code, or a clear refusal. `keep` is the value already saved (an older record may keep its currency)."""
    if code is None:
        return None
    value = str(code).strip().upper()
    if not value:
        raise BadRequestException("Choose a currency.")
    if keep and value == str(keep).upper():
        return value
    if value not in enabled_codes(db):
        raise BadRequestException(f"{value} is not one of the billing currencies. Add it under Billing Plans → Currencies first.")
    return value
