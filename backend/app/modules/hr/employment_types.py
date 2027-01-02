"""Employment types: the organisation's own list of the kinds of staff it employs (Company Profile › Employment types).

- The list is stored in the Company Profile (`employment_types`: [{id, name, basis, active}]). It is the only list the notice
  rules choose from; engagement profiles, offers, new hires and employee records point at it by `id`, so renaming is safe.
- `basis` is the platform's fixed employment type the organisation's type counts as (billing, reports and the offer rules keep
  using that one). Ids start with "et_", which an engagement profile's slug can never do.
- Who a type covers: the type on the person's own record, else the one agreed while hiring, else that of the
  engagement profile agreed for them, else the only active type with their basis. A type that contradicts the person's fixed employment type is not used.
- `try_seed` gives an organisation from before this list its first types. A notice rule written for an engagement profile
  moves to the matching type only when that changes nobody's notice; otherwise the rule stays as it is, keeps applying to that
  profile's people, and the Company Profile asks HR to choose a type.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

from sqlalchemy import func

from app.modules.hr import onboarding_catalogue as CAT
from app.modules.hr.models import OnboardingNewHire, OrganizationConfig, RecruitmentOffer, RecruitmentRequisition

logger = logging.getLogger("zoiko.employment_types")

FIELD = "employment_types"
ID = re.compile(r"^et_[a-z0-9_]{1,57}$")
MAX_TYPES = 30
NAME_MAX = 60

# what a type counts as: the offer employment types, and the employee record's fixed type each stands for
BASES = {"full_time": "Full-time", "part_time": "Part-time", "contract": "Contract or fixed-term", "internship": "Internship",
         "freelance": "Freelance or consultant"}
RECORD_TYPE = {"full_time": "full_time", "part_time": "part_time", "contract": "contract", "internship": "intern",
               "freelance": "contract"}

SUGGESTED = (("et_full_time", "Full-time employees", "full_time"), ("et_part_time", "Part-time employees", "part_time"),
             ("et_fixed_term", "Fixed-term employees", "contract"), ("et_contract", "Contract employees", "contract"),
             ("et_temporary", "Temporary employees", "contract"), ("et_intern", "Interns", "internship"))
# the employment categories engagement profiles were made from before this list existed
_CATEGORY_TYPES = {"full_time_permanent": SUGGESTED[0], "part_time_permanent": SUGGESTED[1],
                   "full_time_associate": ("et_full_time_intern", "Full-time interns", "internship"),
                   "part_time_associate": ("et_part_time_intern", "Part-time interns", "internship"),
                   "contractor": ("et_contractor", "Contractors", "contract")}
_KIND_TYPES = {"full_time": SUGGESTED[0], "part_time": SUGGESTED[1], "contract": SUGGESTED[3], "internship": SUGGESTED[5],
               "freelance": ("et_consultant", "Consultants", "freelance")}


def _item(spec: tuple) -> dict:
    return {"id": spec[0], "name": spec[1], "basis": spec[2], "active": True}


def options() -> dict:
    """What the Company Profile form offers: ready suggestions and the fixed types a type can count as."""
    return {"suggestions": [_item(s) for s in SUGGESTED], "bases": [{"value": k, "label": v} for k, v in BASES.items()]}


def _norm(text) -> str:
    return " ".join(str(text or "").split())


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def find(types: list, type_id: Optional[str]) -> Optional[dict]:
    return next((t for t in types or [] if type_id and t["id"] == type_id), None)


def for_org(db, organization_id: int) -> list[dict]:
    """The organisation's employment types. Never creates or changes anything."""
    from app.modules.hr import company_profile as CP
    value = CP._load(CP._row(db, organization_id)).get(FIELD)
    return value if isinstance(value, list) else []


def of_profile(profile: Optional[dict], types: list) -> Optional[dict]:
    """The type an engagement profile is for: the one HR chose, else the one its category or wording clearly means."""
    if not profile or not types:
        return None
    chosen = profile.get("employment_type_id")
    if chosen is not None:
        return find(types, chosen)
    by_category = _CATEGORY_TYPES.get(profile.get("category") or "")
    if by_category and find(types, by_category[0]):
        return find(types, by_category[0])
    from app.modules.hr import onboarding_profiles as PR
    kind = PR._norm_kind(profile.get("employment_type"))
    same = [t for t in types if t["active"] and t["basis"] == kind]
    return same[0] if len(same) == 1 else None


def _fits(t: Optional[dict], record_type: Optional[str]) -> bool:
    """False when the type contradicts the person's fixed employment type (e.g. HR changed them to part-time since).
    "probation" is a stage, not a kind of employment, so it contradicts nothing."""
    return t is not None and (record_type in (None, "", "probation") or RECORD_TYPE[t["basis"]] == record_type)


def _only(types: list, record_type: Optional[str]) -> Optional[dict]:
    same = [t for t in types if t["active"] and RECORD_TYPE[t["basis"]] == record_type]
    return same[0] if len(same) == 1 else None


def resolve(types: list, record_type: Optional[str], own_key: Optional[str], agreed_key: Optional[str],
            profile: Optional[dict], fallback_type: Optional[str] = None) -> tuple[Optional[dict], Optional[str]]:
    """(type, source) for a person; source: record | offer | profile | basis, or None when no single type fits."""
    for t, source in ((find(types, own_key), "record"), (find(types, agreed_key), "offer"), (of_profile(profile, types), "profile")):
        if _fits(t, record_type):
            return t, source
    t = _only(types, fallback_type if fallback_type is not None else record_type)
    return (t, "basis") if t else (None, None)


def for_hire(types: list, hire, offer, profile: Optional[dict], profile_source: str) -> tuple[Optional[dict], Optional[str]]:
    """The type a new hire's documents are made for, and the one their employee record gets. An engagement profile HR chose
    for this hire's documents comes first, then the type on the new hire, then the offer's."""
    kind = getattr(hire, "employment_type", None) or getattr(offer, "employment_type", None)
    record_type = RECORD_TYPE.get(kind or "")
    if profile_source == "chosen":
        t = of_profile(profile, types)
        if t is not None:
            return t, "profile"
    # a profile merely guessed from the hire's fixed type does not decide between two types that both fit
    agreed = profile_source in ("chosen", "offer") or not kind
    return resolve(types, record_type, getattr(hire, "employment_type_key", None), getattr(offer, "employment_type_key", None),
                   profile if agreed else None)


# ── saving ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def clean(value, errors: dict) -> list[dict]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        errors[FIELD] = "Employment types must be a list."
        return []
    if len(value) > MAX_TYPES:
        errors[FIELD] = f"Employment types: at most {MAX_TYPES}."
    out, ids, names = [], set(), set()
    for n, item in enumerate(value[:MAX_TYPES], start=1):
        item = item if isinstance(item, dict) else {}
        type_id, name, basis = str(item.get("id") or ""), _norm(item.get("name")), str(item.get("basis") or "")
        if not ID.match(type_id) or type_id in ids:
            errors[FIELD] = f"Employment type {n} could not be read. Remove it and add it again."
        elif not name:
            errors[FIELD] = f"Employment type {n}: enter a name."
        elif len(name) > NAME_MAX:
            errors[FIELD] = f"“{name[:30]}…”: use {NAME_MAX} characters or fewer."
        elif name.casefold() in names:
            errors[FIELD] = f"There are two employment types called “{name}”."
        elif name.casefold() in ("all", "all employees", "everyone"):
            errors[FIELD] = f"“{name}” is already offered for the whole workforce. Use another name."
        elif basis not in BASES:
            errors[FIELD] = f"“{name}”: choose what it counts as."
        ids.add(type_id)
        names.add(name.casefold())
        out.append({"id": type_id, "name": name, "basis": basis, "active": item.get("active") is not False})
    return out


def _people_named(db, organization_id: int, names: set[str]) -> set[str]:
    from app.modules.employee.models import Employee
    full = func.lower(func.trim(Employee.first_name) + " " + func.trim(Employee.last_name))
    found = {n for (n,) in db.query(full).filter(Employee.organization_id == organization_id, full.in_(names)).all()}
    hire = func.lower(func.trim(OnboardingNewHire.candidate_name))
    return found | {n for (n,) in db.query(hire).filter(OnboardingNewHire.organization_id == organization_id, hire.in_(names)).all()}


def _titles_named(db, organization_id: int, names: set[str]) -> set[str]:
    from app.modules.employee.models import Employee
    from app.modules.hr import onboarding_profiles as PR
    # "Contractor" or "Intern" may also be somebody's job title: wording that names a kind of employment is always fine
    names = {n for n in names if PR._norm_kind(n) is None}
    if not names:
        return set()
    title = func.lower(func.trim(Employee.job_title))
    roles = {"admin", "organization admin", "hr", "hr admin", "manager", "employee", "super admin"}
    return (names & roles) | {n for (n,) in db.query(title).filter(Employee.organization_id == organization_id, title.in_(names)).all()}


def usage(db, organization_id: int, profile: dict) -> dict:
    """{type id: {"employees", "requisitions", "offers", "hires", "profiles", "rules"}}: where each type is used."""
    from app.modules.employee.models import Employee
    from app.modules.hr import onboarding_profiles as PR
    types = profile.get(FIELD) or []
    out = {t["id"]: {"employees": 0, "hires": 0, "offers": 0, "requisitions": 0, "profiles": 0, "rules": 0} for t in types}
    for key, model in (("employees", Employee), ("hires", OnboardingNewHire), ("offers", RecruitmentOffer),
                       ("requisitions", RecruitmentRequisition)):
        for type_id, n in (db.query(model.employment_type_key, func.count(model.id))
                           .filter(model.organization_id == organization_id, model.employment_type_key.isnot(None))
                           .group_by(model.employment_type_key).all()):
            if type_id in out:
                out[type_id][key] = n
    for p in PR._load(db, organization_id)["engagement_profiles"]:
        t = of_profile(p, types)
        if t:
            out[t["id"]]["profiles"] += 1
    for r in profile.get("notice_rules") or []:
        if r.get("employee_type") in out:
            out[r["employee_type"]]["rules"] += 1
    return out


_USED = (("employees", "employee record"), ("hires", "new hire"), ("offers", "offer"), ("requisitions", "requisition"), ("profiles", "engagement profile"),
         ("rules", "notice rule"))


def _used_text(counts: dict) -> str:
    return ", ".join(f"{counts[k]} {label}{'' if counts[k] == 1 else 's'}" for k, label in _USED if counts.get(k))


def check_types(db, organization_id: int, before: dict, after: dict, errors: dict) -> None:
    """A used type cannot be removed or count as something else; a new name is not a person or a job title."""
    old, new = {t["id"]: t for t in before.get(FIELD) or []}, {t["id"]: t for t in after[FIELD]}
    touched = [t for t in old.values() if t["id"] not in new or new[t["id"]]["basis"] != t["basis"]]
    if touched:
        # rules are counted as they will be after this save, everything else as it is stored
        used = usage(db, organization_id, {FIELD: list(old.values()), "notice_rules": after.get("notice_rules")})
        for t in touched:
            counts = dict(used[t["id"]])
            if t["id"] in new:
                counts["rules"] = 0                         # a rule does not care what the type counts as
            text = _used_text(counts)
            if text:
                errors[FIELD] = (f"“{t['name']}” is used by {text}, so " + (
                    "what it counts as cannot change. Add another employment type instead." if t["id"] in new
                    else "it cannot be removed. Deactivate it instead."))
                return
    names = {t["name"].casefold(): t["name"] for t in new.values()
             if t["id"] not in old or old[t["id"]]["name"].casefold() != t["name"].casefold()}
    if not names:
        return
    person = next(iter(_people_named(db, organization_id, set(names))), None)
    if person:
        errors[FIELD] = (f"“{names[person]}” is a person's name. Employment types are kinds of employment, such as Full-time. "
                         "Set one person's notice period on their employee record.")
        return
    title = next(iter(_titles_named(db, organization_id, set(names))), None)
    if title:
        errors[FIELD] = f"“{names[title]}” is a job title or role. Employment types are kinds of employment, such as Full-time."


def check_rules(before: dict, after: dict, errors: dict) -> None:
    """Every rule is for all employees or one of the organisation's types. A rule saved earlier for a deactivated type or an
    engagement profile may stay as it is; nobody can add another."""
    types = {t["id"]: t for t in after.get(FIELD) or []}
    kept = {r.get("employee_type") for r in before.get("notice_rules") or []}
    for n, r in enumerate(after.get("notice_rules") or [], start=1):
        who = r["employee_type"]
        if who == "all" or (who in types and (types[who]["active"] or who in kept)):
            continue
        if who.startswith("et_") or who not in kept:
            errors["notice_rules"] = f"Rule {n}: choose All employees or one of your active employment types."
            return


def check_key(db, organization_id: int, key: Optional[str], current: Optional[str] = None) -> Optional[dict]:
    """The chosen type, for an offer, a new hire or an employee record. A deactivated type is accepted only where it is
    already saved. Raises 422."""
    from fastapi import HTTPException
    if not key:
        return None
    t = find(for_org(db, organization_id), key)
    if t is None or (not t["active"] and key != current):
        raise HTTPException(422, "Choose an employment type from the list (Company Profile › Employment types).")
    return t


def apply_choice(db, organization_id: int, values: dict, current=None) -> None:
    """Keep an offer's or new hire's `employment_type_key` and fixed `employment_type` in step, in place. Choosing a type sets
    the fixed one; changing only the fixed one to something else drops a type that no longer fits."""
    if "employment_type_key" in values:
        t = check_key(db, organization_id, values["employment_type_key"], getattr(current, "employment_type_key", None))
        values["employment_type_key"] = t["id"] if t else None
        if t:
            values["employment_type"] = t["basis"]
    elif "employment_type" in values and getattr(current, "employment_type_key", None):
        t = find(for_org(db, organization_id), current.employment_type_key)
        if t is None or t["basis"] != values["employment_type"]:
            values["employment_type_key"] = None


def apply_to_record(db, organization_id: int, values: dict, current=None) -> None:
    """The same for an employee record, whose fixed type may also be "probation": a stage that choosing a type never ends."""
    if "employment_type_key" in values:
        t = check_key(db, organization_id, values["employment_type_key"], getattr(current, "employment_type_key", None))
        values["employment_type_key"] = t["id"] if t else None
        stage = values.get("employment_type", getattr(current, "employment_type", None))
        if t and getattr(stage, "value", stage) != "probation":
            from app.modules.employee.models import EmploymentType
            values["employment_type"] = EmploymentType(RECORD_TYPE[t["basis"]])
    elif "employment_type" in values and getattr(current, "employment_type_key", None):
        kind = values["employment_type"]
        if not _fits(find(for_org(db, organization_id), current.employment_type_key), getattr(kind, "value", kind)):
            values["employment_type_key"] = None


# ── organisations from before this list ──────────────────────────────────────────────────────────────────────────────

def _first_types(profiles: list[dict]) -> tuple[list[dict], dict]:
    """(types, {profile slug: type id}) from the categories and clear wording of the saved engagement profiles."""
    from app.modules.hr import onboarding_profiles as PR
    types, links = [], {}

    def add(spec):
        if not find(types, spec[0]):
            types.append(_item(spec))
        return spec[0]
    rest = []
    for p in profiles:
        spec = _CATEGORY_TYPES.get(p.get("category") or "")
        if spec:
            links[p["slug"]] = add(spec)
        else:
            rest.append(p)
    for p in rest:
        kind = PR._norm_kind(p.get("employment_type"))
        if kind is None:
            continue
        same = [t for t in types if t["basis"] == kind]
        if len(same) < 2:
            links[p["slug"]] = same[0]["id"] if same else add(_KIND_TYPES[kind])
    order = list(BASES)
    return sorted(types, key=lambda t: order.index(t["basis"])), links


def _content(rules: dict) -> tuple:
    return tuple((r["value"], r["unit"]) if r else None for r in (rules["during"], rules["after"]))


def _move_rules(db, organization_id: int, stored: dict, types: list, links: dict, profiles: list[dict]) -> list[dict]:
    """The notice rules with each engagement profile replaced by its type, where nobody's notice changes."""
    from app.modules.hr import notice_terms as N
    rules = [dict(r) for r in stored.get("notice_rules") or [] if isinstance(r, dict)]
    slugs = {r.get("employee_type") for r in rules} - {"all"}
    targets = {s: links[s] for s in slugs if s in links}
    alone = {s: t for s, t in targets.items() if list(targets.values()).count(t) == 1}
    if not alone:
        return rules
    current = {**stored, FIELD: types, "notice_rules": rules}
    # before: the same people with no types at all, which is how the rules were read until now
    people = N.people_of(db, organization_id)
    wanted = [_content(r) for r in N.rules_of_people(people, {**current, FIELD: []}, profiles)]
    for slug in sorted(alone):
        moved = [{**r, "employee_type": alone[slug]} if r.get("employee_type") == slug else r for r in current["notice_rules"]]
        trial = {**current, "notice_rules": moved}
        if [_content(r) for r in N.rules_of_people(people, trial, profiles)] == wanted:
            current = trial
    return current["notice_rules"]


def _seed(db, organization_id: int) -> bool:
    """Give the organisation its first employment types when it has never had the list. True when written (not committed).
    A Company Profile somebody saves at the same moment wins: the row is replaced only while it is unchanged."""
    from app.modules.hr import company_profile as CP
    from app.modules.hr import onboarding_profiles as PR
    row = CP._row(db, organization_id)
    if row is None:
        return False
    original = row.value
    stored = CP._load(row)
    if isinstance(stored.get(FIELD), list) or (original and not stored):
        return False                                        # already has the list, or the row cannot be read
    store = PR._load(db, organization_id)
    own = [p for p in store["engagement_profiles"] if p.get("slug") and p["slug"] != PR.STANDARD_SLUG]
    types, links = _first_types(own)
    for p in own:
        if p["slug"] in links and p.get("employment_type_id") is None:
            p["employment_type_id"] = links[p["slug"]]
    rules = _move_rules(db, organization_id, stored, types, links, store["engagement_profiles"])
    value = {**stored, FIELD: types}
    if "notice_rules" in stored:
        value["notice_rules"] = rules
    done = (db.query(OrganizationConfig).filter(OrganizationConfig.id == row.id, OrganizationConfig.value == original)
            .update({"value": json.dumps(value)}, synchronize_session=False))
    if not done:
        return False
    if links:
        PR._row(db, organization_id).value = json.dumps(store)
    db.flush()
    db.expire(row)
    left = sorted({r["employee_type"] for r in rules if r.get("employee_type") not in ("all", *(t["id"] for t in types))})
    logger.info("employment types for org %s: %s; rules waiting for HR: %s", organization_id,
                ", ".join(t["id"] for t in types) or "none", ", ".join(left) or "none")
    return True


def try_seed(db, organization_id: int) -> bool:
    """Set up the first employment types once, in a savepoint: a failure never stops or undoes the caller's work, and until it
    succeeds the old rules keep applying."""
    from app.modules.hr import company_profile as CP
    row = CP._row(db, organization_id)
    if row is None or isinstance(CP._load(row).get(FIELD), list):
        return False
    try:
        with db.begin_nested():
            done = _seed(db, organization_id)
    except Exception:
        logger.exception("employment types for org %s could not be set up", organization_id)
        return False
    if done:
        db.commit()
        from app.core.cache_middleware import invalidate_org_reads
        invalidate_org_reads(organization_id, "/hr/onboarding")
    return done


CATEGORY_TERMS = {spec[0]: CAT.EMPLOYMENT_CATEGORIES[key][1] for key, spec in _CATEGORY_TYPES.items()}
_BASIS_TERMS = {"full_time": "full_time_permanent", "part_time": "part_time_permanent", "internship": "full_time_associate",
                "contract": "contractor", "freelance": "contractor"}


def starting_terms(t: dict) -> dict:
    """The starting terms of an engagement profile made for this type (the ready-made ones for its category or basis)."""
    terms = dict(CATEGORY_TERMS.get(t["id"]) or CAT.EMPLOYMENT_CATEGORIES[_BASIS_TERMS[t["basis"]]][1])
    if t["id"] not in CATEGORY_TERMS:
        if t["basis"] == "internship":
            terms["employment_type"] = "Internship"
        elif t["basis"] == "freelance":
            terms["employment_type"] = "Freelance"
        elif t["basis"] == "contract":
            # employed for a limited time (fixed-term, temporary, seasonal ...): an employee on a salary. Only the ready-made
            # contractor type and freelancers are paid a fee as contractors.
            wording = {"et_contract": "Contract", "et_temporary": "Temporary, fixed-term"}.get(t["id"], "Fixed-term")
            terms.update(employment_type=wording, party_term="Employee", engagement_term="employment", remuneration_type="salary",
                         remuneration_label="Salary", assessment_label="Probation")
    return terms
