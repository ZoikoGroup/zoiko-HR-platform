"""Add Asset dropdowns: a category chosen or typed in the form joins the organisation's list (no separate set-up step,
no duplicates by case), and the next free tag is suggested per prefix within the organisation."""
from app.modules.hr.models import Asset, AssetCategory, AssetStatus


def _create(w, who, **body):
    payload = {"name": "Laptop", "asset_tag": "T-1", "status": "available", **body}
    return w.post(who, "/hr/assets", json=payload)


def test_a_new_category_is_added_to_the_list_and_reused_whatever_its_case(world):
    r = _create(world, "a_admin", asset_tag="C-1", category="  IT   Equipment ")
    assert r.status_code == 201, r.text
    assert r.json()["category"] == "IT Equipment"
    r = _create(world, "a_admin", asset_tag="C-2", category="it equipment")
    assert r.status_code == 201 and r.json()["category"] == "IT Equipment", "the stored spelling is reused"
    names = [c["name"] for c in world.get("a_admin", "/hr/assets/categories").json()]
    assert names == ["IT Equipment"]
    # another organisation's list is its own
    assert world.get("b_admin", "/hr/assets/categories").json() == []


def test_editing_an_asset_into_a_new_category_adds_it_too(world):
    a = _create(world, "a_admin", asset_tag="E-1").json()
    r = world.put("a_admin", f"/hr/assets/{a['id']}", json={"category": "Peripherals"})
    assert r.status_code == 200, r.text
    assert world.db.query(AssetCategory).filter_by(organization_id=1, name="Peripherals").count() == 1


def test_the_next_tag_is_one_past_the_highest_for_that_prefix_in_the_organisation(world):
    assert world.get("a_admin", "/hr/assets/next-tag?prefix=lap").json() == {"asset_tag": "LAP-0001"}
    for tag, org in (("LAP-0001", 1), ("LAP-0007", 1), ("LAP-notanumber", 1), ("LAP-0050", 2), ("MON-0003", 1)):
        world.db.add(Asset(name="x", asset_tag=tag, organization_id=org, status=AssetStatus.AVAILABLE))
    world.db.commit()
    assert world.get("a_admin", "/hr/assets/next-tag?prefix=LAP").json() == {"asset_tag": "LAP-0008"}
    assert world.get("a_admin", "/hr/assets/next-tag?prefix=MON").json() == {"asset_tag": "MON-0004"}
    assert world.get("a_admin", "/hr/assets/next-tag?prefix=%25%25").json() == {"asset_tag": "AST-0001"}, "junk falls back to AST"


def test_only_admins_get_tag_suggestions(world):
    assert world.get("a_emp1", "/hr/assets/next-tag?prefix=LAP").status_code == 403
