"""Assets › Asset types: an organisation adds its own asset types (beyond the common ones the Add Asset form lists), with a
usual category and tag prefix. Admins manage them; everyone in the organisation can read them; another organisation never
sees them."""
from app.modules.hr.models import AssetCategory


def _add(w, who="a_admin", **body):
    return w.post(who, "/hr/assets/types", json={"name": "Projector", "category": "AV Equipment", "prefix": "prj", **body})


def test_an_admin_adds_a_type_its_category_joins_the_list_and_the_prefix_is_tidied(world):
    r = _add(world)
    assert r.status_code == 201, r.text
    assert r.json() == {"name": "Projector", "category": "AV Equipment", "prefix": "PRJ"}
    items = world.get("a_admin", "/hr/assets/types").json()["items"]
    assert items == [{"name": "Projector", "category": "AV Equipment", "prefix": "PRJ"}]
    assert world.db.query(AssetCategory).filter_by(organization_id=1, name="AV Equipment").count() == 1
    # adding the same name again (any case) updates it instead of adding a second one
    assert _add(world, name="  projector ", category="", prefix="").status_code == 201
    items = world.get("a_admin", "/hr/assets/types").json()["items"]
    assert items == [{"name": "projector", "category": None, "prefix": "PRO"}]


def test_text_is_stored_as_typed_not_html_escaped(world):
    assert _add(world, name="Tools & Parts", category="Access & ID").status_code == 201
    item = world.get("a_admin", "/hr/assets/types").json()["items"][0]
    assert item["name"] == "Tools & Parts" and item["category"] == "Access & ID"


def test_validation_and_removal(world):
    assert _add(world, name="x").status_code == 400
    assert _add(world).status_code == 201
    assert world.delete("a_admin", "/hr/assets/types", params={"name": "PROJECTOR"}).status_code == 204
    assert world.get("a_admin", "/hr/assets/types").json()["items"] == []
    assert world.delete("a_admin", "/hr/assets/types", params={"name": "Projector"}).status_code == 404


def test_only_admins_change_the_list_everyone_in_the_organisation_reads_it_and_other_organisations_never_see_it(world):
    assert _add(world, who="a_emp1").status_code == 403
    assert _add(world).status_code == 201
    assert world.delete("a_emp1", "/hr/assets/types", params={"name": "Projector"}).status_code == 403
    assert [t["name"] for t in world.get("a_emp1", "/hr/assets/types").json()["items"]] == ["Projector"]
    assert world.get("b_admin", "/hr/assets/types").json()["items"] == []
    assert world.delete("b_admin", "/hr/assets/types", params={"name": "Projector"}).status_code == 404
