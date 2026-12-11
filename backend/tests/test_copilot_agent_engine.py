"""M6.1 workflow agent engine, with a test goal (the onboarding goal arrives in M6.2).

Nothing runs until the requester confirms; the plan holds only the steps still needed; confirmation is bound to the
fingerprint and to the record as it was; outward steps need their own confirmation; each step runs separately and is
checked again just before it runs; a refusal or an error ends that step only; a done step never runs twice; the kill
switch stops a running plan; only the requester sees their plan; switches, role and organization are enforced.
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.config import settings
from app.database import Base
from app.modules.assistant.adapters.base import ActionRefused
from app.modules.assistant.agent import registry, service
from app.modules.assistant.agent.service import AgentError
from app.modules.assistant.models import ChatAgentPlan, ChatAuditEvent, ChatOperationalControl, ControlType
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import Organization, OrganizationStatus

# ── a test goal: "set up" an employee with three steps, one of them outward ──────────────────────────────────────────

DONE: dict = {}          # (employee id, step) -> how many times it ran
BEHAVIOUR: dict = {}     # step -> "refuse" | "boom"


def _resolve(db, actor, subject_id):
    e = db.query(Employee).filter(Employee.id == subject_id, Employee.organization_id == actor.organization_id).first()
    if e is None:
        raise registry.PlanBlocked("SUBJECT_NOT_FOUND", status=404)
    return e


def _step(step_id, kind=registry.INTERNAL, requires=()):
    def check(db, actor, e):
        done = DONE.get((e.id, step_id), 0) > 0
        return registry.StepCheck(not done, "Already done" if done else f"Will do {step_id}")

    def run(db, actor, e, key):
        how = BEHAVIOUR.get(step_id)
        if how == "refuse":
            raise ActionRefused(f"{step_id} is not possible right now")
        if how == "boom":
            raise RuntimeError("secret internal detail")
        DONE[(e.id, step_id)] = DONE.get((e.id, step_id), 0) + 1
        return {"record_type": "thing", "record_id": 7, "key": key, "note": "x" * 200}
    return registry.StepSpec(step_id, step_id.replace("_", " ").title(), kind, check, run, requires)


GOAL = registry.GoalSpec(
    goal_id="test_setup", version="1", title="Set up a test employee", subject_type="employee",
    resolve=_resolve, label=lambda e: f"{e.first_name} ({e.employee_code})",
    snapshot=lambda db, actor, e: {"job_title": e.job_title},
    steps=(_step("assign_list"), _step("request_docs"), _step("send_invite", registry.OUTWARD, requires=("assign_list",))),
)
ALL = ["assign_list", "request_docs", "send_invite"]


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", True)
    DONE.clear()
    BEHAVIOUR.clear()
    registry.register(GOAL)
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    for i in (1, 2):
        db.add(Organization(id=i, name=f"Org{i}", organization_name=f"Org{i} Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()

    def person(code, role, org=1):
        e = Employee(email=f"{code}@org{org}.example.com", hashed_password="x", employee_code=f"C-{org}-{code}",
                     role=role, first_name=code.title(), last_name="User", job_title="Engineer",
                     employment_type=EmploymentType.FULL_TIME, status=EmployeeStatus.ACTIVE,
                     date_of_joining=dt.date(2022, 3, 1), organization_id=org)
        db.add(e)
        db.commit()
        return e
    p = {"hr": person("hr", UserRole.HR_ADMIN), "hr2": person("hrtwo", UserRole.HR_ADMIN),
         "admin": person("admin", UserRole.ADMIN), "emp": person("emp", UserRole.EMPLOYEE),
         "jane": person("jane", UserRole.EMPLOYEE), "other": person("other", UserRole.EMPLOYEE, org=2)}
    db.add(ChatOperationalControl(organization_id=1, control_type=ControlType.AGENT_ENABLED, is_enabled=True))
    db.commit()
    yield db, p
    registry.unregister(GOAL.goal_id)
    db.close()
    eng.dispose()


def _plan(db, p, who="hr", **kw):
    return service.create(db, p[who], goal_id="test_setup", subject_id=p["jane"].id, **kw)


def _confirm(db, p, plan, steps=ALL, outward=("send_invite",), who="hr"):
    return service.confirm(db, p[who], plan.id, fingerprint=plan.fingerprint, steps=list(steps),
                           outward_confirmed=list(outward))


def _states(db, plan):
    return {s.step_id: s.state for s in service.steps_of(db, plan)}


def _code(fn):
    with pytest.raises(AgentError) as e:
        fn()
    return e.value.code


# ── switches, role, organization ─────────────────────────────────────────────────────────────────────────────────────

def test_the_agent_is_off_unless_released_enabled_and_not_switched_off(world, monkeypatch):
    db, p = world
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", False)
    assert _code(lambda: _plan(db, p)) == "AGENT_NOT_RELEASED"
    monkeypatch.setattr(settings, "COPILOT_AGENT_RELEASED", True)
    db.query(ChatOperationalControl).update({"is_enabled": False})
    db.commit()
    assert _code(lambda: _plan(db, p)) == "AGENT_NOT_ENABLED"
    db.query(ChatOperationalControl).update({"is_enabled": True})
    db.add(ChatOperationalControl(organization_id=None, control_type=ControlType.ACTION_KILL_SWITCH, is_enabled=True))
    db.commit()
    assert _code(lambda: _plan(db, p)) == "AGENT_SWITCHED_OFF"
    assert db.query(ChatAgentPlan).count() == 0


def test_only_hr_of_the_same_organization_can_plan_and_never_for_another_organizations_person(world):
    db, p = world
    assert _code(lambda: _plan(db, p, who="emp")) == "ROLE_NOT_PERMITTED"
    assert _code(lambda: service.create(db, p["hr"], goal_id="test_setup", subject_id=p["other"].id)) == "SUBJECT_NOT_FOUND"
    assert _code(lambda: service.create(db, p["hr"], goal_id="nope", subject_id=p["jane"].id)) == "GOAL_NOT_REGISTERED"
    assert _plan(db, p, who="admin").state == "proposed"


# ── building and confirming ──────────────────────────────────────────────────────────────────────────────────────────

def test_a_plan_lists_only_what_is_still_needed_and_runs_nothing(world):
    db, p = world
    DONE[(p["jane"].id, "request_docs")] = 1                       # already done in the app
    plan = _plan(db, p)
    assert plan.state == "proposed" and len(plan.fingerprint) == 64
    assert _states(db, plan) == {"assign_list": "proposed", "request_docs": "not_needed", "send_invite": "proposed"}
    assert DONE == {(p["jane"].id, "request_docs"): 1}             # building a plan changed nothing
    out = service.serialize(db, p["hr"], plan)
    assert out["subject_label"] == "Jane (C-1-jane)" and out["steps"][2]["kind"] == "outward"
    assert out["steps"][2]["requires"] == ["assign_list"]


def test_nothing_left_to_do_is_said_plainly(world):
    db, p = world
    for s in ALL:
        DONE[(p["jane"].id, s)] = 1
    plan = _plan(db, p)
    assert (plan.state, plan.stop_code) == ("completed", "NOTHING_TO_DO")


def test_confirmation_checks_fingerprint_outward_steps_and_prerequisites(world):
    db, p = world
    plan = _plan(db, p)
    assert _code(lambda: service.confirm(db, p["hr"], plan.id, fingerprint="0" * 64, steps=ALL,
                                         outward_confirmed=["send_invite"])) == "STALE_PLAN"
    assert _code(lambda: _confirm(db, p, plan, outward=())) == "OUTWARD_NOT_CONFIRMED"
    assert _code(lambda: _confirm(db, p, plan, steps=["send_invite"])) == "STEP_REQUIRES"
    assert _code(lambda: _confirm(db, p, plan, steps=["made_up"])) == "VALIDATION_FAILED"
    assert _code(lambda: _confirm(db, p, plan, steps=[])) == "VALIDATION_FAILED"
    plan = _confirm(db, p, plan, steps=["assign_list", "request_docs"], outward=())
    assert plan.state == "confirmed"
    assert _states(db, plan) == {"assign_list": "pending", "request_docs": "pending", "send_invite": "not_selected"}
    assert DONE == {}                                              # confirming runs nothing either


def test_a_record_changed_since_the_plan_was_built_makes_it_stale(world):
    db, p = world
    plan = _plan(db, p)
    p["jane"].job_title = "Senior Engineer"
    db.commit()
    assert _code(lambda: _confirm(db, p, plan)) == "RECORD_CHANGED"
    assert db.get(ChatAgentPlan, plan.id).state == "stale"


def test_asking_again_replaces_the_older_open_plan_and_the_same_key_returns_the_same_plan(world):
    db, p = world
    first = _plan(db, p, idempotency_key="k1")
    assert _plan(db, p, idempotency_key="k1").id == first.id
    second = _plan(db, p)
    assert db.get(ChatAgentPlan, first.id).state == "stale" and second.state == "proposed"


def test_an_unconfirmed_plan_expires(world):
    db, p = world
    plan = _plan(db, p)
    plan.expires_at = dt.datetime.utcnow() - dt.timedelta(minutes=1)
    db.commit()
    assert _code(lambda: _confirm(db, p, plan)) == "PLAN_EXPIRED"


def test_only_the_requester_sees_or_acts_on_their_plan(world):
    db, p = world
    plan = _plan(db, p)
    assert _code(lambda: service.get(db, p["hr2"], plan.id)) == "NOT_FOUND"
    assert _code(lambda: _confirm(db, p, plan, who="hr2")) == "NOT_FOUND"


# ── running ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_confirmed_plan_runs_each_step_once_and_records_references_only(world):
    db, p = world
    plan = _confirm(db, p, _plan(db, p))
    plan = service.run(db, p["hr"], plan.id)
    assert plan.state == "completed"
    assert {k[1]: v for k, v in DONE.items()} == {"assign_list": 1, "request_docs": 1, "send_invite": 1}
    step = service.steps_of(db, plan)[0]
    assert step.result == {"record_type": "thing", "record_id": 7, "key": f"agent-plan-{plan.id}-assign_list"}
    assert _code(lambda: service.run(db, p["hr"], plan.id)) == "INVALID_STATE"    # never run twice
    events = [e.event_type for e in db.query(ChatAuditEvent).order_by(ChatAuditEvent.id)]
    assert events == ["agent_plan_created", "agent_plan_confirmed", "agent_step_done", "agent_step_done",
                      "agent_step_done", "agent_plan_finished"]


def test_a_refusal_or_error_ends_that_step_only_and_a_retry_runs_only_what_did_not_complete(world):
    db, p = world
    BEHAVIOUR.update({"assign_list": "refuse", "request_docs": "boom"})
    plan = service.run(db, p["hr"], _confirm(db, p, _plan(db, p)).id)
    assert plan.state == "failed"
    steps = {s.step_id: s for s in service.steps_of(db, plan)}
    assert steps["assign_list"].state == "refused" and "not possible right now" in steps["assign_list"].failure_message
    assert steps["request_docs"].state == "failed" and "secret" not in steps["request_docs"].failure_message
    assert steps["send_invite"].state == "blocked"                 # its prerequisite did not complete
    BEHAVIOUR.clear()
    BEHAVIOUR["request_docs"] = "boom"
    plan = service.run(db, p["hr"], plan.id)                       # retry
    assert plan.state == "partial"
    assert _states(db, plan) == {"assign_list": "done", "request_docs": "failed", "send_invite": "done"}
    BEHAVIOUR.clear()
    plan = service.run(db, p["hr"], plan.id)
    assert plan.state == "completed"
    assert {k[1]: v for k, v in DONE.items()} == {"assign_list": 1, "request_docs": 1, "send_invite": 1}


def test_a_step_done_elsewhere_meanwhile_is_skipped_not_repeated(world):
    db, p = world
    plan = _confirm(db, p, _plan(db, p))
    DONE[(p["jane"].id, "request_docs")] = 1                       # done on the onboarding screen after confirmation
    plan = service.run(db, p["hr"], plan.id)
    assert plan.state == "completed" and _states(db, plan)["request_docs"] == "skipped"
    assert DONE[(p["jane"].id, "request_docs")] == 1


def test_the_kill_switch_stops_a_running_plan_before_the_next_step(world):
    db, p = world
    plan = _confirm(db, p, _plan(db, p))
    original = GOAL.step("assign_list").run

    def run_then_switch_off(db_, actor, e, key):
        out = original(db_, actor, e, key)
        db_.add(ChatOperationalControl(organization_id=1, control_type=ControlType.ACTION_KILL_SWITCH, is_enabled=True))
        db_.commit()
        return out
    object.__setattr__(GOAL.step("assign_list"), "run", run_then_switch_off)
    try:
        plan = service.run(db, p["hr"], plan.id)
    finally:
        object.__setattr__(GOAL.step("assign_list"), "run", original)
    assert (plan.state, plan.stop_code) == ("stopped", "AGENT_SWITCHED_OFF")
    assert _states(db, plan) == {"assign_list": "done", "request_docs": "not_run", "send_invite": "not_run"}


def test_cancel(world):
    db, p = world
    plan = service.cancel(db, p["hr"], _plan(db, p).id)
    assert plan.state == "cancelled"
    assert _code(lambda: service.run(db, p["hr"], plan.id)) == "INVALID_STATE"


# ── API ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def api(world):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user
    from app.database import get_db
    from app.modules.assistant.router import assistant_router
    db, p = world
    app_ = FastAPI()
    app_.include_router(assistant_router)
    box = {"user": p["hr"]}
    app_.dependency_overrides[get_db] = lambda: db
    app_.dependency_overrides[get_current_user] = lambda: box["user"]
    return TestClient(app_, raise_server_exceptions=False), box, db, p


def test_api_flow_and_problem_details(api):
    client, box, db, p = api
    caps = client.get("/assistant/agent/capabilities").json()
    assert caps["enabled"] is True and {"goal_id": "test_setup", "title": "Set up a test employee",
                                         "subject_type": "employee"} in caps["goals"]
    r = client.post("/assistant/agent/plans", json={"goal_id": "test_setup", "subject_id": p["jane"].id},
                    headers={"Idempotency-Key": "a1"})
    assert r.status_code == 201 and r.headers["Cache-Control"] == "no-store"
    plan = r.json()
    bad = client.post(f"/assistant/agent/plans/{plan['id']}/confirm",
                      json={"fingerprint": plan["fingerprint"], "steps": ALL})
    assert bad.status_code == 422 and bad.headers["content-type"].startswith("application/problem+json")
    assert bad.json()["code"] == "OUTWARD_NOT_CONFIRMED" and bad.json()["fields"] == ["send_invite"]
    ok = client.post(f"/assistant/agent/plans/{plan['id']}/confirm",
                     json={"fingerprint": plan["fingerprint"], "steps": ALL, "outward_confirmed": ["send_invite"]})
    assert ok.status_code == 200 and ok.json()["state"] == "confirmed" and ok.json()["fingerprint"] is None
    done = client.post(f"/assistant/agent/plans/{plan['id']}/run").json()
    assert done["state"] == "completed" and all(s["state"] == "done" for s in done["steps"])
    assert [x["id"] for x in client.get("/assistant/agent/plans").json()] == [plan["id"]]
    box["user"] = p["hr2"]
    assert client.get(f"/assistant/agent/plans/{plan['id']}").status_code == 404
    box["user"] = p["emp"]
    r = client.post("/assistant/agent/plans", json={"goal_id": "test_setup", "subject_id": p["jane"].id})
    assert r.status_code == 403 and r.json()["code"] == "ROLE_NOT_PERMITTED"
    assert client.post("/assistant/agent/plans", json={"goal_id": "x", "subject_id": 1, "extra": 1}).status_code == 422
