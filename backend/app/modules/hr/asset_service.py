import csv
import io
import logging
from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy import func, asc, desc
from sqlalchemy.orm import Session, selectinload

from app.modules.hr.models import (
    Asset, AssetMaintenanceRequest, AssetRequest, AssetCategory,
    AssetReport, AssetSetting, Employee,
    AssetCondition, AssetStatus, MaintenanceStatus, AssetRequestStatus, RequestPriority,
)
from app.modules.hr.schemas import (
    AssetCreate, AssetUpdate,
    MaintenanceCreate, MaintenanceUpdate, MaintenanceResolve,
    AssetRequestCreate,
    AssetCategoryCreate,
    AssetReportGenerate,
)
from app.core.exceptions import NotFoundException, AlreadyExistsException, BadRequestException, ZoikoException
from app.core.sanitize import sanitize_input, sanitize_dict
from app.core.spreadsheet import safe_cell, safe_row
from app.modules.employee.models import name_like
from app.modules.employee.ownership import (LEAVING_MESSAGE, WORKING_STATUSES, filter_ids, get_org_employee_or_404,
                                            is_departing, selectable_employee_criteria)
from app.modules.hr.asset_uniqueness import category_name_conflict, commit_or_conflict, tag_conflict

logger = logging.getLogger(__name__)


# -- Assignment rules (audit batch 2: A6, A7, A8, A9) -----------------------------------------------------------------
# An asset is handed to someone only when it is available (one in maintenance, retired, lost or broken cannot be handed
# out), and only to someone in the asset's organization who still works there. QA bug 20: an assigned asset never goes
# straight from one employee to another; it is returned to the organization first (Return), then assigned again.

class AssetConflict(ZoikoException):
    """409: the asset or the person is not in a state that allows this."""
    def __init__(self, message: str):
        super().__init__(status_code=409, error_code="CONFLICT", message=message)


def _status_value(status) -> str:
    return getattr(status, "value", status) or ""


def _working_employee(db: Session, organization_id: Optional[int], employee_id: int) -> Employee:
    """The employee if they belong to the organization (404 otherwise, so another organization's people never show) and
    still work there (409 with a clear message otherwise)."""
    employee = get_org_employee_or_404(db, organization_id, employee_id, active_only=False)
    status = _status_value(getattr(employee, "status", None))
    if status not in {s.value for s in WORKING_STATUSES}:
        raise AssetConflict(
            f"{employee.full_name} is no longer an active employee (status: {status or 'unknown'}); "
            "assets can only be given to active staff.")
    if is_departing(db, employee):
        raise AssetConflict(LEAVING_MESSAGE.format(name=employee.full_name))
    return employee


def _not_available_message(asset: Asset) -> str:
    status = _status_value(asset.status)
    if status == AssetStatus.ASSIGNED.value:
        holder = asset.employee.full_name if asset.employee else "someone"
        return (f"Asset {asset.asset_tag} is already assigned to {holder}. "
                "Return it to the organization first, then assign it to someone else.")
    return f"Asset {asset.asset_tag} is {status or 'not available'} and cannot be assigned; only available assets can be."


def _claim_available(db: Session, asset: Asset, employee_id: int, by: Optional[int]) -> None:
    """Hand an available asset to `employee_id` without committing. The UPDATE only matches while the row is still
    available, so two admins assigning the same asset at once cannot both win."""
    values = {Asset.employee_id: employee_id, Asset.status: AssetStatus.ASSIGNED,
              Asset.assigned_date: datetime.utcnow().date()}
    claimed = (db.query(Asset)
               .filter(Asset.id == asset.id, Asset.status == AssetStatus.AVAILABLE, Asset.deleted_at.is_(None))
               .update(values, synchronize_session=False))
    if claimed != 1:
        db.rollback()
        db.refresh(asset)
        raise AssetConflict(_not_available_message(asset))


EMPLOYEE_ASSETS_LINK = "/employee/profile/assets"
ADMIN_REQUESTS_LINK = "/organization-admin/assets/requests"


def _asset_label(asset: Asset) -> str:
    return f"{asset.name} ({asset.asset_tag})" if asset.asset_tag else (asset.name or "an asset")


def _notify_holder(db: Session, asset: Asset, employee_id: Optional[int], event: str, actor_id: Optional[int] = None) -> None:
    """BUG-51: tell the employee an asset event is about (never the admin who did it to their own record). Never raises."""
    if not employee_id or employee_id == actor_id:
        return
    from app.modules.hr import hr_notifications
    hr_notifications.notify_employee(db, asset.organization_id, employee_id, event, link=EMPLOYEE_ASSETS_LINK,
                                     title=_asset_label(asset))


def _after_assigned(db: Session, asset: Asset, actor_id: Optional[int]) -> None:
    """HR-ONB-015 equipment issuance form; never undoes the assignment if the document step fails. Someone who is leaving
    gets the asset on their offboarding Asset recovery list."""
    from app.modules.hr.offboarding import service as offboarding
    offboarding.on_asset_assigned(db, asset)
    try:
        from app.modules.employee.models import Employee as _Employee
        from app.modules.hr import onboarding_documents
        actor = db.get(_Employee, actor_id) if actor_id else None
        onboarding_documents.on_asset_assigned(db, asset, actor)          # HR-ONB-015 equipment issuance form
        db.refresh(asset)
    except Exception:
        db.rollback()
    _notify_holder(db, asset, asset.employee_id, "asset.assigned", actor_id)   # BUG-51


ASSIGNABLE_EMPLOYEES_MAX = 50


def get_assignable_employees(db: Session, organization_id: Optional[int], search: Optional[str] = None,
                             limit: int = 20, include_inactive: bool = False) -> list[dict]:
    """People an admin can pick for an asset: the organization's staff who still work there (or everyone, for filtering
    the list by holder), searched on the server as the admin types and ordered by name."""
    if organization_id is None:
        return []
    q = db.query(Employee).filter(Employee.organization_id == organization_id)
    if not include_inactive:                       # offboarded people (left, or exit approved) are never offered
        q = q.filter(*selectable_employee_criteria(db, organization_id))
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(Employee.first_name.ilike(term) | name_like(term) | Employee.email.ilike(term)
                     | Employee.employee_code.ilike(term) | Employee.employee_id.ilike(term))
    limit = min(max(limit, 1), ASSIGNABLE_EMPLOYEES_MAX)
    rows = q.order_by(func.lower(Employee.first_name), func.lower(Employee.last_name), Employee.id).limit(limit).all()
    return [{"id": e.id, "first_name": e.first_name, "last_name": e.last_name, "full_name": e.full_name,
             "email": e.email, "employee_code": e.employee_code, "status": _status_value(e.status) or None}
            for e in rows]


def get_asset_dashboard(db: Session, organization_id: Optional[int] = None) -> dict:
    now = datetime.utcnow()
    thirty_days_ago = now - timedelta(days=30)

    base_filter = [Asset.deleted_at.is_(None)]
    cat_filter = [Asset.deleted_at.is_(None), Asset.category.isnot(None)]
    if organization_id:
        base_filter.append(Asset.organization_id == organization_id)
        cat_filter.append(Asset.organization_id == organization_id)

    total = db.query(func.count(Asset.id)).filter(*base_filter).scalar() or 0
    assigned = db.query(func.count(Asset.id)).filter(*base_filter, Asset.status == AssetStatus.ASSIGNED).scalar() or 0
    available = db.query(func.count(Asset.id)).filter(*base_filter, Asset.status == AssetStatus.AVAILABLE).scalar() or 0
    maintenance = db.query(func.count(Asset.id)).filter(*base_filter, Asset.status == AssetStatus.MAINTENANCE).scalar() or 0
    retired = db.query(func.count(Asset.id)).filter(*base_filter, Asset.status == AssetStatus.RETIRED).scalar() or 0
    lost = db.query(func.count(Asset.id)).filter(*base_filter, Asset.status == AssetStatus.LOST).scalar() or 0
    recently_added = db.query(func.count(Asset.id)).filter(*base_filter, Asset.created_at >= thirty_days_ago).scalar() or 0

    category_breakdown = (
        db.query(Asset.category, func.count(Asset.id))
        .filter(*cat_filter)
        .group_by(Asset.category)
        .all()
    )

    status_breakdown = (
        db.query(Asset.status, func.count(Asset.id))
        .filter(*base_filter)
        .group_by(Asset.status)
        .all()
    )

    req_filter = [AssetRequest.status == AssetRequestStatus.PENDING]
    maint_filter = [~AssetMaintenanceRequest.status.in_([MaintenanceStatus.RESOLVED, MaintenanceStatus.CANCELLED])]
    if organization_id:
        req_filter.append(AssetRequest.organization_id == organization_id)
        maint_filter.append(AssetMaintenanceRequest.organization_id == organization_id)

    pending_requests = db.query(func.count(AssetRequest.id)).filter(*req_filter).scalar() or 0
    open_maintenance = db.query(func.count(AssetMaintenanceRequest.id)).filter(*maint_filter).scalar() or 0

    return {
        "total_assets": total,
        "assigned_count": assigned,
        "available_count": available,
        "maintenance_count": maintenance,
        "retired_count": retired,
        "lost_count": lost,
        "recently_added": recently_added,
        "category_breakdown": [{"category": c, "count": cnt} for c, cnt in category_breakdown],
        "status_breakdown": [{"status": s.value, "count": cnt} for s, cnt in status_breakdown],
        "pending_requests": pending_requests,
        "open_maintenance": open_maintenance,
    }


def _record_asset_activity(db: Session, action_type: str, actor, asset: Asset, *, changes=None, details=None) -> None:
    """QA R1-19/R1-20: one row in the platform audit ledger (super_admin_audit_logs) for an asset change."""
    if actor is None:
        return
    from app.modules.super_admin import activity_service
    from app.modules.hr.models import Organization

    actor_row = db.get(Employee, actor) if isinstance(actor, int) else actor
    org = db.get(Organization, asset.organization_id) if asset.organization_id else None
    activity_service.record_activity(
        db, action_type=action_type, actor=actor_row, organization_id=asset.organization_id,
        organization_name=(org.organization_name or org.display_name) if org else None,
        target_name=asset.name, target_code=asset.asset_tag, entity_type="Asset", entity_id=asset.id,
        changes=changes, details=details,
    )


def create_asset(db: Session, data: AssetCreate, organization_id: int = None, created_by: Optional[int] = None) -> Asset:
    raw = data.model_dump()
    safe = sanitize_dict(raw)
    name = str(safe.get("name", ""))
    asset_tag = str(safe.get("asset_tag", ""))
    if not name.strip():
        raise BadRequestException("Asset name is required")
    if not asset_tag.strip():
        raise BadRequestException("Asset tag is required")
    safe["name"] = name
    safe["asset_tag"] = asset_tag

    tag_conflict(db, organization_id, asset_tag)
    # The org-admin Add form does not collect a serial. Derive it from the tag: tags are unique per organisation,
    # so the generated serial is too, and it stays tied to the asset's type prefix (LAP-0002 -> SN-LAP-0002).
    if not str(safe.get("serial_number") or "").strip():
        safe["serial_number"] = f"SN-{asset_tag}"
    if safe.get("category"):
        safe["category"] = ensure_category(db, organization_id, safe["category"])

    # Ensure enum fields use Python enum instances, not plain strings
    enum_fields = {
        "condition": AssetCondition,
        "status": AssetStatus,
    }
    for fld, enum_cls in enum_fields.items():
        if fld in safe and isinstance(safe[fld], str):
            safe[fld] = enum_cls(safe[fld])

    # A8: "assigned" needs someone to hold it, and naming someone means handing the asset to them in this one
    # transaction (no separate create-then-assign that can stop halfway and leave the tag taken).
    employee_id = safe.get("employee_id")
    status = safe.get("status") or AssetStatus.AVAILABLE
    if employee_id is not None:
        _working_employee(db, organization_id, employee_id)
        if status not in (AssetStatus.AVAILABLE, AssetStatus.ASSIGNED):
            raise BadRequestException(
                f"An asset created as {status.value} cannot be assigned to an employee; create it as available or "
                "leave the employee empty.")
        safe["status"] = AssetStatus.ASSIGNED
        safe["assigned_date"] = safe.get("assigned_date") or datetime.utcnow().date()
    elif status == AssetStatus.ASSIGNED:
        raise BadRequestException("Choose the employee to assign this asset to, or create it as available.")
    else:
        safe["assigned_date"] = None

    asset = Asset(**safe)
    if organization_id:
        asset.organization_id = organization_id
    db.add(asset)
    commit_or_conflict(db)
    db.refresh(asset)
    if asset.employee_id is not None:
        _after_assigned(db, asset, created_by)
    _record_asset_activity(db, "asset.created", created_by, asset)
    return asset


SORTABLE_FIELDS = {
    "name": Asset.name,
    "asset_tag": Asset.asset_tag,
    "category": Asset.category,
    "department": Asset.department,
    "status": Asset.status,
    "condition": Asset.condition,
    "created_at": Asset.created_at,
    "updated_at": Asset.updated_at,
    "assigned_date": Asset.assigned_date,
    "purchase_date": Asset.purchase_date,
    "purchase_cost": Asset.purchase_cost,
}


def _get_asset_query(db: Session, search, status, category, department, employee_id, organization_id=None, employee_ids=None):
    query = db.query(Asset).filter(Asset.deleted_at.is_(None))
    query = filter_ids(query, Asset.employee_id, employee_ids)          # employees and managers: their own assets only

    if organization_id:
        query = query.filter(Asset.organization_id == organization_id)

    if search:
        search_term = f"%{search}%"
        query = query.outerjoin(Employee, Asset.employee_id == Employee.id).filter(
            (Asset.name.ilike(search_term)) |
            (Asset.asset_tag.ilike(search_term)) |
            (Asset.serial_number.ilike(search_term)) |
            (Asset.category.ilike(search_term)) |
            (Employee.first_name.ilike(search_term)) |
            (name_like(search_term))
        )

    if status:
        query = query.filter(Asset.status == status)

    if category:
        query = query.filter(Asset.category == category)

    if department:
        query = query.filter(Asset.department == department)

    if employee_id:
        query = query.filter(Asset.employee_id == employee_id)

    return query


def get_assets(
    db: Session,
    page: int = 1,
    per_page: int = 20,
    search: Optional[str] = None,
    status: Optional[AssetStatus] = None,
    category: Optional[str] = None,
    department: Optional[str] = None,
    employee_id: Optional[int] = None,
    sort_by: Optional[str] = "created_at",
    sort_order: Optional[str] = "desc",
    organization_id: Optional[int] = None,
    employee_ids: Optional[list[int]] = None,
) -> dict:
    per_page = min(per_page, 100)
    query = _get_asset_query(db, search, status, category, department, employee_id, organization_id, employee_ids)

    total = query.count()

    sort_col = SORTABLE_FIELDS.get(sort_by, Asset.created_at)
    sort_fn = desc if sort_order == "desc" else asc
    assets = (query.options(selectinload(Asset.employee)).order_by(sort_fn(sort_col), sort_fn(Asset.id))   # stable pages
              .offset((page - 1) * per_page).limit(per_page).all())

    items = []
    for a in assets:
        items.append({
            "id": a.id,
            "employee_id": a.employee_id,
            "name": a.name,
            "asset_tag": a.asset_tag,
            "category": a.category,
            "serial_number": a.serial_number,
            "department": a.department,
            "assigned_date": a.assigned_date,
            "purchase_date": a.purchase_date,
            "purchase_cost": a.purchase_cost,
            "condition": a.condition,
            "status": a.status,
            "notes": a.notes,
            "created_at": a.created_at,
            "updated_at": a.updated_at,
            "employee_name": a.employee.full_name if a.employee else None,
        })

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "items": items,
    }


def get_asset_by_id(db: Session, asset_id: int, organization_id: Optional[int] = None) -> Asset:
    query = db.query(Asset).filter(Asset.id == asset_id, Asset.deleted_at.is_(None))
    if organization_id:
        query = query.filter(Asset.organization_id == organization_id)
    asset = query.first()
    if not asset:
        raise NotFoundException("Asset", asset_id)
    return asset


def update_asset(db: Session, asset_id: int, data: AssetUpdate, updated_by: int = None, organization_id: Optional[int] = None) -> Asset:
    asset = get_asset_by_id(db, asset_id, organization_id)
    update_data = sanitize_dict(data.model_dump(exclude_unset=True))
    if "name" in update_data and not str(update_data["name"]).strip():
        raise BadRequestException("Asset name cannot be empty")
    if "asset_tag" in update_data and not str(update_data["asset_tag"]).strip():
        raise BadRequestException("Asset tag cannot be empty")
    if update_data.get("asset_tag") and update_data["asset_tag"] != asset.asset_tag:
        tag_conflict(db, asset.organization_id, update_data["asset_tag"], exclude_id=asset.id)
    if update_data.get("category"):
        update_data["category"] = ensure_category(db, asset.organization_id, update_data["category"])
    # Who holds an asset changes through assign / transfer / return, not through an edit (A7, A8). An edit form that
    # sends employee_id unchanged or null (it does not manage the holder) is accepted and leaves the holder alone.
    new_holder = update_data.pop("employee_id", None)
    if new_holder is not None and new_holder != asset.employee_id:
        get_org_employee_or_404(db, asset.organization_id, new_holder)
        raise BadRequestException("Use Assign (for an available asset), or Return an assigned one first, to change who "
                                  "holds an asset.")
    new_status = update_data.get("status")
    if isinstance(new_status, str):
        new_status = update_data["status"] = AssetStatus(new_status)
    if new_status == AssetStatus.ASSIGNED and asset.status != AssetStatus.ASSIGNED:
        raise BadRequestException("An asset becomes assigned through Assign, which records who holds it.")
    released_from = None
    if new_status is not None and new_status != AssetStatus.ASSIGNED and asset.status == AssetStatus.ASSIGNED:
        released_from = asset.employee_id
        update_data["employee_id"] = None            # no longer held by anyone
        update_data["assigned_date"] = None
    from app.modules.super_admin import activity_service
    before = activity_service.snapshot(asset, list(update_data))
    for field, value in update_data.items():
        setattr(asset, field, value)
    if updated_by is not None:
        asset.updated_by = updated_by
    commit_or_conflict(db)
    db.refresh(asset)
    changes = activity_service.changes_from(before, update_data)
    if changes:
        _record_asset_activity(db, "asset.updated", updated_by, asset, changes=changes)
    if released_from:                                 # a leaver's asset: their Asset recovery list records the outcome
        from app.modules.hr.offboarding import service as offboarding
        offboarding.on_asset_released(db, asset, released_from, updated_by)
        _notify_holder(db, asset, released_from, "asset.returned", updated_by)          # BUG-51
    elif changes and asset.employee_id:
        _notify_holder(db, asset, asset.employee_id, "asset.updated", updated_by)       # BUG-51
    return asset


def delete_asset(db: Session, asset_id: int, organization_id: Optional[int] = None, deleted_by: Optional[int] = None) -> None:
    asset = get_asset_by_id(db, asset_id, organization_id)
    if asset.status == AssetStatus.ASSIGNED:          # A12: an asset someone holds is returned first, never deleted from under them
        holder = asset.employee.full_name if asset.employee else 'an employee'
        raise AssetConflict(f'Asset {asset.asset_tag} is assigned to {holder}. Return it before deleting it.')
    asset.deleted_at = datetime.utcnow()
    db.commit()
    _record_asset_activity(db, "asset.deleted", deleted_by, asset)


def assign_asset(db: Session, asset_id: int, employee_id: int, assigned_by: int, organization_id: Optional[int] = None) -> Asset:
    asset = get_asset_by_id(db, asset_id, organization_id)
    _working_employee(db, asset.organization_id, employee_id)              # same organization as the asset, still working here
    if asset.status != AssetStatus.AVAILABLE:                              # A7: reassigning goes through /transfer
        raise AssetConflict(_not_available_message(asset))
    _claim_available(db, asset, employee_id, assigned_by)
    db.commit()
    db.refresh(asset)
    _after_assigned(db, asset, assigned_by)
    return asset


def return_asset(db: Session, asset_id: int, reason: str, condition: Optional[str] = None, returned_by: int = None, organization_id: Optional[int] = None) -> Asset:
    asset = get_asset_by_id(db, asset_id, organization_id)
    if asset.status != AssetStatus.ASSIGNED:
        raise BadRequestException("Asset is not currently assigned")
    holder = asset.employee.full_name if asset.employee else None
    previous_holder = asset.employee_id
    asset.employee_id = None
    asset.status = AssetStatus.AVAILABLE
    asset.assigned_date = None
    if condition:
        asset.condition = condition
    if returned_by:
        asset.updated_by = returned_by
    db.commit()
    db.refresh(asset)
    # QA bug 20: the return is the step between two holders; keep it on record (who had it, why, in what condition)
    try:
        _record_asset_activity(db, "asset.returned", returned_by, asset, details={
            "returned_from": holder, "reason": (reason or "").strip() or None,
            "condition": _status_value(asset.condition) or None})
    except Exception:
        logger.warning("asset return %s could not be recorded in the activity log", asset.id, exc_info=True)
        db.rollback()
    if previous_holder:                                       # a leaver's asset: their Asset recovery list records it
        from app.modules.hr.offboarding import service as offboarding
        offboarding.on_asset_released(db, asset, previous_holder, returned_by)
    _notify_holder(db, asset, previous_holder, "asset.returned", returned_by)   # BUG-51
    return asset


def transfer_asset(db: Session, asset_id: int, new_employee_id: int, transferred_by: int, organization_id: Optional[int] = None) -> Asset:
    """QA bug 20: an asset is not handed from one employee to another directly. It comes back to the organization first
    (Return, which records the reason and its condition), and is then assigned to the next person. The route stays so an
    older client gets a clear 409 instead of a 404; another organization's asset is still a 404."""
    asset = get_asset_by_id(db, asset_id, organization_id)
    get_org_employee_or_404(db, asset.organization_id, new_employee_id, active_only=False)   # other org / made-up id: 404
    if asset.status == AssetStatus.ASSIGNED:
        holder = asset.employee.full_name if asset.employee else "an employee"
        raise AssetConflict(f"Asset {asset.asset_tag} is held by {holder}. An asset cannot be transferred directly: "
                            "return it to the organization first, then assign it to someone else.")
    if asset.status == AssetStatus.AVAILABLE:
        raise AssetConflict(f"Asset {asset.asset_tag} is not assigned to anyone; use Assign.")
    raise AssetConflict(_not_available_message(asset))


def export_assets_csv(db: Session, search=None, status=None, category=None, department=None, employee_id=None, sort_by="created_at", sort_order="desc", organization_id=None, employee_ids=None) -> str:
    query = _get_asset_query(db, search, status, category, department, employee_id, organization_id, employee_ids)
    sort_col = SORTABLE_FIELDS.get(sort_by, Asset.created_at)
    sort_fn = desc if sort_order == "desc" else asc
    assets = query.options(selectinload(Asset.employee)).order_by(sort_fn(sort_col)).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Name", "Asset Tag", "Category", "Serial Number", "Department",
                     "Status", "Condition", "Assigned Date", "Purchase Date", "Purchase Cost",
                     "Employee Name", "Notes", "Created At", "Updated At"])
    for a in assets:
        writer.writerow(safe_row([
            a.id, a.name, a.asset_tag, a.category, a.serial_number, a.department,
            a.status.value if a.status else "", a.condition.value if a.condition else "",
            a.assigned_date, a.purchase_date, a.purchase_cost,
            a.employee.full_name if a.employee else "", a.notes,
            a.created_at, a.updated_at,
        ]))
    return output.getvalue()


def export_assets_excel(db: Session, search=None, status=None, category=None, department=None, employee_id=None, sort_by="created_at", sort_order="desc", organization_id=None, employee_ids=None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    query = _get_asset_query(db, search, status, category, department, employee_id, organization_id, employee_ids)
    sort_col = SORTABLE_FIELDS.get(sort_by, Asset.created_at)
    sort_fn = desc if sort_order == "desc" else asc
    assets = query.options(selectinload(Asset.employee)).order_by(sort_fn(sort_col)).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Assets"

    headers = ["ID", "Name", "Asset Tag", "Category", "Serial Number", "Department",
               "Status", "Condition", "Assigned Date", "Purchase Date", "Purchase Cost",
               "Employee Name", "Notes", "Created At", "Updated At"]
    bold = Font(bold=True)
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = bold

    for row_idx, a in enumerate(assets, 2):
        ws.cell(row=row_idx, column=1, value=a.id)
        ws.cell(row=row_idx, column=2, value=safe_cell(a.name))
        ws.cell(row=row_idx, column=3, value=safe_cell(a.asset_tag))
        ws.cell(row=row_idx, column=4, value=safe_cell(a.category))
        ws.cell(row=row_idx, column=5, value=safe_cell(a.serial_number))
        ws.cell(row=row_idx, column=6, value=safe_cell(a.department))
        ws.cell(row=row_idx, column=7, value=a.status.value if a.status else "")
        ws.cell(row=row_idx, column=8, value=a.condition.value if a.condition else "")
        ws.cell(row=row_idx, column=9, value=str(a.assigned_date) if a.assigned_date else "")
        ws.cell(row=row_idx, column=10, value=str(a.purchase_date) if a.purchase_date else "")
        ws.cell(row=row_idx, column=11, value=float(a.purchase_cost) if a.purchase_cost else "")
        ws.cell(row=row_idx, column=12, value=safe_cell(a.employee.full_name if a.employee else ""))
        ws.cell(row=row_idx, column=13, value=safe_cell(a.notes))
        ws.cell(row=row_idx, column=14, value=str(a.created_at) if a.created_at else "")
        ws.cell(row=row_idx, column=15, value=str(a.updated_at) if a.updated_at else "")

    # Auto-adjust column widths
    for col in ws.columns:
        max_length = 0
        col_letter = col[0].column_letter
        for cell in col:
            if cell.value:
                max_length = max(max_length, len(str(cell.value)))
        ws.column_dimensions[col_letter].width = min(max_length + 3, 40)

    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def create_maintenance(db: Session, data: MaintenanceCreate, organization_id: int = None) -> AssetMaintenanceRequest:
    if data.reported_by_id is not None:
        get_org_employee_or_404(db, organization_id, data.reported_by_id, active_only=False)
    record = AssetMaintenanceRequest(**data.model_dump())
    if organization_id:
        record.organization_id = organization_id
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def get_maintenance_by_asset(db: Session, asset_id: int, organization_id: Optional[int] = None) -> list[AssetMaintenanceRequest]:
    query = db.query(AssetMaintenanceRequest).filter(
        AssetMaintenanceRequest.asset_id == asset_id
    )
    if organization_id:
        query = query.filter(AssetMaintenanceRequest.organization_id == organization_id)
    return query.order_by(AssetMaintenanceRequest.created_at.desc()).all()


def get_maintenance_by_id(db: Session, maintenance_id: int, organization_id: Optional[int] = None) -> AssetMaintenanceRequest:
    query = db.query(AssetMaintenanceRequest).filter(AssetMaintenanceRequest.id == maintenance_id)
    if organization_id:
        query = query.filter(AssetMaintenanceRequest.organization_id == organization_id)
    record = query.first()
    if not record:
        raise NotFoundException("AssetMaintenanceRequest", maintenance_id)
    return record


def update_maintenance(db: Session, maintenance_id: int, data: MaintenanceUpdate, organization_id: Optional[int] = None) -> AssetMaintenanceRequest:
    record = get_maintenance_by_id(db, maintenance_id, organization_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(record, field, value)
    db.commit()
    db.refresh(record)
    return record


def resolve_maintenance(db: Session, maintenance_id: int, data: MaintenanceResolve, organization_id: Optional[int] = None) -> AssetMaintenanceRequest:
    record = get_maintenance_by_id(db, maintenance_id, organization_id)
    if data.resolved_by is not None:
        get_org_employee_or_404(db, record.organization_id, data.resolved_by, active_only=False)
    record.status = MaintenanceStatus.RESOLVED
    record.resolution = data.resolution
    if data.resolved_by is not None:
        record.resolved_by = data.resolved_by
    record.resolved_on = datetime.utcnow()
    db.commit()
    db.refresh(record)
    return record


def create_asset_request(
    db: Session,
    data: AssetRequestCreate,
    organization_id: int = None,
    current_user=None,
) -> AssetRequest:
    req = AssetRequest(**data.model_dump(exclude={"employee_id", "employee_name"}))
    if organization_id:
        req.organization_id = organization_id
    if current_user:
        req.employee_id = current_user.id
        req.employee_name = current_user.full_name
    db.add(req)
    db.commit()
    db.refresh(req)
    _notify_admins_of_request(db, req)
    return req


def _notify_admins_of_request(db: Session, req: AssetRequest) -> None:
    """BUG-53: the organization's admins and HR admins hear about a new asset request; it opens the Requests tab."""
    if not req.organization_id:
        return
    try:
        from app.modules.hr import hr_notifications
        from app.modules.super_admin.admin_notifications import org_admin_user_ids
        admins = [i for i in org_admin_user_ids(db, req.organization_id) if i != req.employee_id]
        if not admins:
            return
        who = req.employee_name or "an employee"
        hr_notifications.notify_employee(db, req.organization_id, admins, "asset.request_submitted",
                                         link=ADMIN_REQUESTS_LINK, title=who)
    except Exception:
        logger.warning("asset request %s: admins could not be notified", req.id, exc_info=True)


def _notify_requester(db: Session, req: AssetRequest, event: str) -> None:
    """BUG-51: the requester hears when their request is approved or not."""
    if not req.employee_id or not req.organization_id:
        return
    from app.modules.hr import hr_notifications
    what = req.asset_type or "an asset"
    if req.quantity and req.quantity > 1:
        what = f"{req.quantity} × {what}"
    hr_notifications.notify_employee(db, req.organization_id, req.employee_id, event, link=EMPLOYEE_ASSETS_LINK, title=what)


def get_asset_requests(
    db: Session,
    page: int = 1,
    per_page: int = 20,
    status: Optional[AssetRequestStatus] = None,
    priority: Optional[RequestPriority] = None,
    employee_id: Optional[int] = None,
    organization_id: Optional[int] = None,
    employee_ids: Optional[list[int]] = None,
    search: Optional[str] = None,
) -> dict:
    per_page = min(per_page, 100)
    query = db.query(AssetRequest)
    query = filter_ids(query, AssetRequest.employee_id, employee_ids)   # employees and managers: their own requests only

    if organization_id:
        query = query.filter(AssetRequest.organization_id == organization_id)

    if status:
        query = query.filter(AssetRequest.status == status)

    if priority:
        query = query.filter(AssetRequest.priority == priority)

    if employee_id:
        query = query.filter(AssetRequest.employee_id == employee_id)

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.outerjoin(Employee, AssetRequest.employee_id == Employee.id).filter(
            AssetRequest.employee_name.ilike(term) | AssetRequest.asset_type.ilike(term) | AssetRequest.reason.ilike(term)
            | Employee.first_name.ilike(term) | name_like(term))

    total = query.count()
    requests = query.order_by(AssetRequest.created_at.desc(), AssetRequest.id.desc()).offset((page - 1) * per_page).limit(per_page).all()

    items = []
    # A16: every name the page needs (requesters without a stored name, approvers) in one query, not two per row
    wanted = {r.employee_id for r in requests if not r.employee_name and r.employee_id} | {r.approved_by for r in requests if r.approved_by}
    names = {}
    if wanted:
        names = {eid: f"{first} {last}" for eid, first, last in
                 db.query(Employee.id, Employee.first_name, Employee.last_name).filter(Employee.id.in_(wanted)).all()}
    for req in requests:
        ename = req.employee_name or (names.get(req.employee_id) if req.employee_id else None)
        aname = names.get(req.approved_by) if req.approved_by else None
        items.append({
            "id": req.id,
            "employee_id": req.employee_id,
            "employee_name": ename,
            "asset_type": req.asset_type,
            "quantity": req.quantity,
            "priority": req.priority,
            "reason": req.reason,
            "notes": req.notes,
            "status": req.status,
            "requested_on": req.requested_on,
            "approved_by": req.approved_by,
            "approved_by_name": aname,
            "approved_on": req.approved_on,
            "fulfilled_on": req.fulfilled_on,
            "cancelled_on": req.cancelled_on,
            "created_at": req.created_at,
            "updated_at": req.updated_at,
        })

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "items": items,
    }


def _get_asset_request_by_id(db: Session, request_id: int, organization_id: Optional[int] = None) -> AssetRequest:
    query = db.query(AssetRequest).filter(AssetRequest.id == request_id)
    if organization_id:
        query = query.filter(AssetRequest.organization_id == organization_id)
    req = query.first()
    if not req:
        raise NotFoundException("AssetRequest", request_id)
    return req


def approve_asset_request(db: Session, request_id: int, approved_by: int, organization_id: Optional[int] = None) -> AssetRequest:
    req = _get_asset_request_by_id(db, request_id, organization_id)
    if req.status != AssetRequestStatus.PENDING:
        raise BadRequestException("Asset request is not in PENDING status")
    req.status = AssetRequestStatus.APPROVED
    req.approved_by = approved_by
    req.approved_on = datetime.utcnow()
    db.commit()
    db.refresh(req)
    _notify_requester(db, req, "asset.request_approved")
    return req


def reject_asset_request(db: Session, request_id: int, organization_id: Optional[int] = None) -> AssetRequest:
    req = _get_asset_request_by_id(db, request_id, organization_id)
    if req.status != AssetRequestStatus.PENDING:
        raise BadRequestException("Asset request is not in PENDING status")
    req.status = AssetRequestStatus.REJECTED
    db.commit()
    db.refresh(req)
    _notify_requester(db, req, "asset.request_rejected")
    return req


def fulfill_asset_request(db: Session, request_id: int, asset_id: int, fulfilled_by: Optional[int] = None,
                          organization_id: Optional[int] = None) -> AssetRequest:
    """A9: fulfilling a request hands the requester an available asset of the same organization, in the same transaction."""
    req = _get_asset_request_by_id(db, request_id, organization_id)
    if req.status != AssetRequestStatus.APPROVED:
        raise BadRequestException("Asset request is not in APPROVED status")
    if req.employee_id is None:
        raise AssetConflict("This request has no requesting employee to give the asset to.")
    asset = get_asset_by_id(db, asset_id, req.organization_id)              # another organization's asset: 404
    _working_employee(db, req.organization_id, req.employee_id)
    if asset.status != AssetStatus.AVAILABLE:
        raise AssetConflict(_not_available_message(asset))
    _claim_available(db, asset, req.employee_id, fulfilled_by)
    req.status = AssetRequestStatus.FULFILLED
    req.fulfilled_on = datetime.utcnow()
    line = f"Fulfilled with asset {asset.asset_tag} ({asset.name})."
    req.notes = f"{req.notes}\n{line}" if req.notes else line
    db.commit()
    db.refresh(req)
    db.refresh(asset)
    _after_assigned(db, asset, fulfilled_by)
    db.refresh(req)
    return req


def cancel_asset_request(db: Session, request_id: int, organization_id: Optional[int] = None) -> AssetRequest:
    req = _get_asset_request_by_id(db, request_id, organization_id)
    if req.status not in (AssetRequestStatus.PENDING, AssetRequestStatus.APPROVED):
        raise BadRequestException("Asset request cannot be cancelled in its current status")
    req.status = AssetRequestStatus.CANCELLED
    req.cancelled_on = datetime.utcnow()
    db.commit()
    db.refresh(req)
    return req


def create_asset_category(db: Session, data: AssetCategoryCreate, organization_id: int = None) -> AssetCategory:
    category_name_conflict(db, organization_id, data.name)
    category = AssetCategory(**data.model_dump())
    if organization_id:
        category.organization_id = organization_id
    db.add(category)
    commit_or_conflict(db)
    db.refresh(category)
    return category


def ensure_category(db: Session, organization_id: Optional[int], name) -> Optional[str]:
    """The organisation's category with this name (case and spacing ignored), created when it does not exist yet, so a
    category chosen or typed in the Add Asset form joins the organisation's list. Returns the stored spelling. Not
    committed here: it is saved with the asset."""
    label = " ".join(str(name or "").split())[:100]
    if not label or not organization_id:
        return label or None
    row = (db.query(AssetCategory)
             .filter(AssetCategory.organization_id == organization_id, func.lower(AssetCategory.name) == label.lower())
             .first())
    if row is not None:
        if not row.is_active:
            row.is_active = True
        return row.name
    db.add(AssetCategory(name=label, organization_id=organization_id, is_active=True))
    db.flush()
    return label


# ── the organisation's own asset types (beyond the common ones the Add Asset form lists) ────────────────────────────
CUSTOM_TYPES_KEY = "custom_asset_types"
CUSTOM_TYPES_MAX = 200


def _clean_label(value, limit: int) -> str:
    # plain text, spaces tidied (never HTML-escaped: "Access & ID" must stay as typed; the pages escape on output)
    return " ".join(str(value or "").replace("<", "").replace(">", "").split())[:limit]


def get_custom_asset_types(db: Session, organization_id: int) -> list[dict]:
    """[{name, category, prefix}] the organisation added (Assets › Asset types), sorted by name. Stored as JSON in the
    organisation's own asset_settings row; a missing or unreadable value is an empty list."""
    import json
    row = (db.query(AssetSetting)
             .filter(AssetSetting.organization_id == organization_id, AssetSetting.setting_key == CUSTOM_TYPES_KEY)
             .first())
    if row is None or not row.setting_value:
        return []
    try:
        items = json.loads(row.setting_value)
    except (TypeError, ValueError):
        logger.warning("asset types of org %s are not valid JSON", organization_id)
        return []
    out = [{"name": _clean_label(t.get("name"), 100), "category": _clean_label(t.get("category"), 100) or None,
            "prefix": _clean_prefix(t.get("prefix"), t.get("name"))}
           for t in items if isinstance(t, dict) and _clean_label(t.get("name"), 100)]
    return sorted(out, key=lambda t: t["name"].lower())


def _clean_prefix(prefix, name) -> str:
    import re as _re
    clean = _re.sub(r"[^A-Za-z0-9]", "", str(prefix or "")).upper()[:6]
    if not clean:
        clean = _re.sub(r"[^A-Za-z0-9]", "", str(name or "")).upper()[:3]
    return clean or "AST"


def _save_custom_asset_types(db: Session, organization_id: int, items: list[dict], updated_by: Optional[int]) -> None:
    import json
    value = json.dumps(items, ensure_ascii=False)
    row = (db.query(AssetSetting)
             .filter(AssetSetting.organization_id == organization_id, AssetSetting.setting_key == CUSTOM_TYPES_KEY)
             .first())
    if row is None:
        db.add(AssetSetting(setting_key=CUSTOM_TYPES_KEY, setting_value=value, organization_id=organization_id,
                            updated_by=updated_by))
    else:
        row.setting_value, row.updated_by = value, updated_by


def add_custom_asset_type(db: Session, organization_id: int, *, name, category=None, prefix=None,
                          updated_by: Optional[int] = None) -> dict:
    """Add (or update, when the name already exists, case ignored) one of the organisation's asset types. Its category
    joins the organisation's category list."""
    label = _clean_label(name, 100)
    if len(label) < 2:
        raise BadRequestException("Give the asset type a name of at least 2 characters.")
    items = get_custom_asset_types(db, organization_id)
    others = [t for t in items if t["name"].lower() != label.lower()]
    if len(others) >= CUSTOM_TYPES_MAX:
        raise BadRequestException(f"An organisation can keep up to {CUSTOM_TYPES_MAX} asset types of its own.")
    cat = ensure_category(db, organization_id, category) if _clean_label(category, 100) else None
    entry = {"name": label, "category": cat, "prefix": _clean_prefix(prefix, label)}
    _save_custom_asset_types(db, organization_id, sorted(others + [entry], key=lambda t: t["name"].lower()), updated_by)
    db.commit()
    return entry


def remove_custom_asset_type(db: Session, organization_id: int, name, updated_by: Optional[int] = None) -> None:
    """Remove one of the organisation's asset types from the list. Assets already made with that name keep it."""
    label = _clean_label(name, 100).lower()
    items = get_custom_asset_types(db, organization_id)
    kept = [t for t in items if t["name"].lower() != label]
    if len(kept) == len(items):
        raise NotFoundException("Asset type")
    _save_custom_asset_types(db, organization_id, kept, updated_by)
    db.commit()


def next_asset_tag(db: Session, organization_id: int, prefix: str) -> str:
    """The next free tag for a prefix in this organisation: LAP -> LAP-0001, then LAP-0002 ... (one past the highest
    number already used with that prefix)."""
    import re as _re
    clean = _re.sub(r"[^A-Za-z0-9]", "", str(prefix or "")).upper()[:6] or "AST"
    pattern = _re.compile(rf"^{_re.escape(clean)}-(\d+)$", _re.IGNORECASE)
    tags = (db.query(Asset.asset_tag)
              .filter(Asset.organization_id == organization_id, Asset.asset_tag.ilike(f"{clean}-%"))
              .all())
    highest = max((int(m.group(1)) for (t,) in tags if (m := pattern.match(t or ""))), default=0)
    return f"{clean}-{highest + 1:04d}"


REQUESTABLE_STATUSES = (AssetStatus.AVAILABLE, AssetStatus.ASSIGNED, AssetStatus.MAINTENANCE, AssetStatus.BROKEN)


def get_requestable_asset_types(db: Session, organization_id: int) -> list[dict]:
    """QA bug 19: what an employee can ask for = the assets their organisation actually holds (Assets page), one entry per
    asset name (spelling differences in case/spaces merged), with how many are free to hand out right now. Retired, lost
    and deleted assets are not offered."""
    rows = (db.query(Asset.name, Asset.status)
              .filter(Asset.organization_id == organization_id, Asset.deleted_at.is_(None),
                      Asset.status.in_(REQUESTABLE_STATUSES))
              .all())
    kinds: dict[str, dict] = {}
    for name, status in rows:
        label = " ".join(str(name or "").split())
        if not label:
            continue
        k = kinds.setdefault(label.casefold(), {"name": label, "total": 0, "available": 0})
        k["total"] += 1
        if status == AssetStatus.AVAILABLE:
            k["available"] += 1
    return sorted(kinds.values(), key=lambda k: k["name"].casefold())


def get_asset_categories(db: Session, organization_id: Optional[int] = None) -> list[AssetCategory]:
    query = db.query(AssetCategory).filter(AssetCategory.is_active == True)
    if organization_id:
        query = query.filter(AssetCategory.organization_id == organization_id)
    return query.order_by(AssetCategory.name).all()


def delete_asset_category(db: Session, category_id: int, organization_id: Optional[int] = None) -> None:
    query = db.query(AssetCategory).filter(AssetCategory.id == category_id)
    if organization_id:
        query = query.filter(AssetCategory.organization_id == organization_id)
    category = query.first()
    if not category:
        raise NotFoundException("AssetCategory", category_id)
    db.delete(category)
    db.commit()


def update_asset_category(db: Session, category_id: int, data: AssetCategoryCreate, organization_id: Optional[int] = None) -> AssetCategory:
    query = db.query(AssetCategory).filter(AssetCategory.id == category_id)
    if organization_id:
        query = query.filter(AssetCategory.organization_id == organization_id)
    category = query.first()
    if not category:
        raise NotFoundException("AssetCategory", category_id)
    category_name_conflict(db, category.organization_id, data.name, exclude_id=category.id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(category, field, value)
    commit_or_conflict(db)
    db.refresh(category)
    return category


def create_asset_report(db: Session, data: AssetReportGenerate, generated_by: int, organization_id: int | None = None) -> AssetReport:
    report = AssetReport(
        report_type=data.report_type,
        title=data.title,
        description=data.description,
        parameters=data.parameters,
        generated_by=generated_by,
        organization_id=organization_id,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


ASSET_REPORTS_MAX = 200


def get_asset_reports(db: Session, page: int | None = None, per_page: int | None = None, organization_id: int | None = None):
    """Newest first. With page/per_page: (rows, total) for that page. Without: the plain list the page has always used,
    capped at ASSET_REPORTS_MAX (a warning is logged when the cap cuts rows off)."""
    q = db.query(AssetReport)
    if organization_id is not None:                   # None = platform super admin
        q = q.filter(AssetReport.organization_id == organization_id)
    q = q.order_by(AssetReport.created_at.desc(), AssetReport.id.desc())
    if page is None and per_page is None:
        rows = q.limit(ASSET_REPORTS_MAX + 1).all()
        if len(rows) > ASSET_REPORTS_MAX:
            import logging
            logging.getLogger("zoiko").warning("[assets] GET /hr/assets/reports without paging hit the %d-row cap; "
                                               "pass page/per_page to see the rest.", ASSET_REPORTS_MAX)
        return rows[:ASSET_REPORTS_MAX]
    page = max(page or 1, 1)
    per_page = min(max(per_page or 25, 1), ASSET_REPORTS_MAX)
    return q.offset((page - 1) * per_page).limit(per_page).all(), q.order_by(None).count()


def get_asset_settings(db: Session, organization_id: int | None = None) -> list[AssetSetting]:
    """The organization's settings: its own value for a key where it has one, otherwise the platform default
    (organization_id NULL). A platform super admin (organization_id None) sees the defaults."""
    defaults = db.query(AssetSetting).filter(AssetSetting.organization_id.is_(None)).all()
    if organization_id is None:
        return sorted(defaults, key=lambda s: s.setting_key)
    own = {s.setting_key: s for s in db.query(AssetSetting).filter(AssetSetting.organization_id == organization_id)}
    merged = {s.setting_key: s for s in defaults}
    merged.update(own)
    return [merged[k] for k in sorted(merged)]


def update_asset_setting(db: Session, setting_key: str, setting_value: str, updated_by: int,
                         organization_id: int | None = None) -> AssetSetting:
    """Writes the caller's organization's own row (never the platform default, never another org's)."""
    q = db.query(AssetSetting).filter(AssetSetting.setting_key == setting_key)
    q = q.filter(AssetSetting.organization_id.is_(None)) if organization_id is None else q.filter(AssetSetting.organization_id == organization_id)
    setting = q.first()
    if setting:
        setting.setting_value = setting_value
        setting.updated_by = updated_by
    else:
        setting = AssetSetting(
            setting_key=setting_key,
            setting_value=setting_value,
            updated_by=updated_by,
            organization_id=organization_id,
        )
        db.add(setting)
    db.commit()
    db.refresh(setting)
    return setting
