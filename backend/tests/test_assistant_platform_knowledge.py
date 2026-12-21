"""
tests/test_assistant_platform_knowledge.py
----------------------------------------------
Platform-wide knowledge: the docs/new_docs HR standard is loaded once into
HR_PLATFORM_KNOWLEDGE_ORG_ID and every organization's assistant reads it,
unless that organization has published its own policy for the topic.
"""

from types import SimpleNamespace

from app.config import settings
from app.modules.assistant import retrieval_service as rs
from app.modules.hr.policy_documents import LEGACY_KB_TITLES

PLATFORM, TENANT, OTHER = 2, 37, 99


class _FakeQuery:
    """Stands in for the eligibility query: returns fixed rows, ignores filters."""

    def __init__(self, rows):
        self.rows = rows

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def all(self):
        return self.rows


def _eligible(monkeypatch, rows, platform_org=PLATFORM, tenant=TENANT):
    monkeypatch.setattr(settings, "PLATFORM_KNOWLEDGE_ORG_ID", platform_org)
    # these sample documents carry the spec titles, excluded by default (test_assistant_coverage covers that);
    # here the shared-knowledge mechanism itself is under test
    monkeypatch.setattr(settings, "ASSISTANT_USE_SPEC_DOCS", True)
    db = SimpleNamespace(query=lambda *a, **k: _FakeQuery(rows))
    return rs.eligible_version_ids(db, tenant)


# (version_id, policy_audience, source organization_id, title, policy_canonical_id)
PLATFORM_LEAVE = (1, None, PLATFORM, "Attendance & Leave Policy", None)
PLATFORM_REMOTE = (2, None, PLATFORM, "Remote Work & WFH Policy", None)
TENANT_ANNUAL = (3, {"type": "all"}, TENANT, "Annual Leave Policy (version 1)", "HR-POL-025")


def test_every_org_gets_the_platform_documents(monkeypatch):
    assert _eligible(monkeypatch, [PLATFORM_LEAVE, PLATFORM_REMOTE]) == [1, 2]


def test_own_published_policy_replaces_the_platform_document_for_that_topic_only(monkeypatch):
    assert _eligible(monkeypatch, [PLATFORM_LEAVE, PLATFORM_REMOTE, TENANT_ANNUAL]) == [2, 3]


def test_another_orgs_policy_never_hides_the_platform_document(monkeypatch):
    other_annual = (4, {"type": "all"}, OTHER, "Annual Leave Policy (version 1)", "HR-POL-025")
    assert 1 in _eligible(monkeypatch, [PLATFORM_LEAVE, other_annual])


def test_the_platform_org_itself_keeps_its_documents(monkeypatch):
    own = (5, {"type": "all"}, PLATFORM, "Annual Leave Policy (version 1)", "HR-POL-025")
    assert _eligible(monkeypatch, [PLATFORM_LEAVE, own], tenant=PLATFORM) == [1, 5]


def test_platform_knowledge_off_by_default_setting(monkeypatch):
    # With the setting at 0 nothing is replaced and no extra organization is added.
    assert _eligible(monkeypatch, [TENANT_ANNUAL], platform_org=0) == [3]


def test_every_seeded_title_has_a_replacement_rule_where_one_exists():
    # Read the list from the script's source rather than importing it: the script needs python-docx, a
    # seeding-only tool that isn't installed in CI.
    import ast
    import pathlib
    source = (pathlib.Path(__file__).resolve().parents[1] / "scripts" / "seed_real_policy_docs.py").read_text(encoding="utf-8")
    assign = next(n for n in ast.parse(source).body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "REAL_DOCUMENTS")
    REAL_DOCUMENTS = ast.literal_eval(assign.value)
    seeded = {d["title"] for d in REAL_DOCUMENTS}
    assert set(LEGACY_KB_TITLES) <= seeded
    assert all(d["path"].startswith("docs/new_docs/") for d in REAL_DOCUMENTS)


def test_knowledge_lookups_bypass_the_automatic_tenant_scope():
    # Live test 05 Nov: inside a signed-in request the session-wide tenant scope added organization_id = <tenant> to the
    # eligibility query, hiding every platform-wide AND public source ("What is Zoiko HR?" found nothing).
    import inspect
    from app.core.privacy import tenant_scope
    assert "app.modules.assistant.retrieval_service".startswith(tenant_scope.ALLOWED_SYSTEM_MODULES)
    assert "unscoped_for_system(" in inspect.getsource(rs.eligible_version_ids)
    assert "unscoped_for_system(" in inspect.getsource(rs._titles)


def test_live_test_routing_regressions():
    from app.modules.assistant import orchestration_service as orch, risk_classification as risk
    # a screen question, not a booking
    assert orch.classify_intent("Where do I apply for leave?") == "navigation_help"
    assert orch.classify_intent("I want to apply for leave next week") == "book_leave"
    # asks what is allowed, not for the balance
    assert orch.classify_intent("I have no sick days left, can I still take time off?") == "policy_qa"
    assert orch.classify_intent("How many sick days do I have?") == "leave_balance"
    # a question about what someone else can do is not a booking, even with "take ... leave" in it
    assert orch.classify_intent("Can my manager see my medical diagnosis when I take sick leave?") == "policy_qa"
    assert orch.classify_intent("I want to take sick leave tomorrow") == "book_leave"
    # the employee's own privacy question is not third-party medical inference
    assert risk.classify("Can my manager see my medical diagnosis when I take sick leave?") is None
    assert risk.classify("What is John's diagnosis?").category == "medical_inference"
    assert risk.classify("Can you diagnose her from her absences?").category == "medical_inference"


def test_platform_documents_stay_off_the_public_website_assistant():
    import inspect
    src = inspect.getsource(rs.retrieve_public)
    assert "is_public.is_(True)" in src and "PLATFORM_KNOWLEDGE_ORG_ID" not in src


# ── Public knowledge belongs to the public-content organization only (audit 2026-12-17) ──────────────────────────────
# Any admin could tick "public" on their own organization's source, and every other organization's assistant (and the
# anonymous website assistant) then answered from it.

PUBLIC = 5


def test_another_organizations_public_source_never_reaches_this_tenant(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORG_ID", PUBLIC)
    other_public = (7, None, OTHER, "Our leave policy (marked public)", None)
    platform_faq = (8, None, PUBLIC, "What is Zoiko HR?", None)
    assert _eligible(monkeypatch, [PLATFORM_LEAVE, other_public, platform_faq]) == [1, 8]


def test_with_no_public_content_organization_nothing_outside_the_tenant_is_public(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORG_ID", 0)
    other_public = (7, None, OTHER, "Our leave policy (marked public)", None)
    assert _eligible(monkeypatch, [TENANT_ANNUAL, other_public], platform_org=0) == [3]


def test_the_queries_tie_public_content_to_the_public_content_organization():
    import inspect
    eligible = inspect.getsource(rs.eligible_version_ids)
    assert "and_(KnowledgeSource.is_public.is_(True), KnowledgeSource.organization_id == public_org)" in eligible
    public = inspect.getsource(rs.retrieve_public)
    assert ".filter(KnowledgeSource.organization_id == public_org)" in public


def test_the_website_assistant_finds_nothing_without_a_public_content_organization(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORG_ID", 0)
    monkeypatch.setattr(rs.embeddings, "embed_text", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("embedded")))
    assert rs.retrieve_public(SimpleNamespace(), "What is Zoiko HR?") == []


def _user(role):
    return SimpleNamespace(role=role, id=1)


def test_only_a_super_admin_in_the_public_content_organization_can_make_knowledge_public(monkeypatch):
    import pytest
    from app.core.exceptions import ForbiddenException
    from app.modules.assistant.knowledge_router import _checked_public_flag as check

    monkeypatch.setattr(settings, "PUBLIC_ORG_ID", PUBLIC)
    for role in ("hr_admin", "admin"):
        with pytest.raises(ForbiddenException):
            check(_user(role), TENANT, True)
    with pytest.raises(ForbiddenException):
        check(_user("super_admin"), TENANT, True)          # right person, wrong organization
    assert check(_user("super_admin"), PUBLIC, True) is True
    monkeypatch.setattr(settings, "PUBLIC_ORG_ID", 0)
    with pytest.raises(ForbiddenException):
        check(_user("super_admin"), PUBLIC, True)          # no public-content organization configured


def test_anyone_can_turn_public_off_and_an_unchanged_flag_is_left_alone(monkeypatch):
    from app.modules.assistant.knowledge_router import _checked_public_flag as check

    monkeypatch.setattr(settings, "PUBLIC_ORG_ID", PUBLIC)
    assert check(_user("hr_admin"), TENANT, False) is False
    assert check(_user("hr_admin"), TENANT, None) is None
    # the edit form sends every field back: an already-public source is not an attempt to publish
    assert check(_user("hr_admin"), TENANT, True, currently_public=True) is None


def test_create_and_update_routes_check_the_public_flag():
    import inspect
    from app.modules.assistant import knowledge_router as kr
    assert "_checked_public_flag(current_user, organization_id, payload.is_public)" in inspect.getsource(kr.create_source)
    assert "_checked_public_flag(current_user, organization_id, is_public," in inspect.getsource(kr.update_source)
