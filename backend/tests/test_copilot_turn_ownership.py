"""A Copilot turn (question and answer) belongs to the person who asked it. A colleague in the same organization could
read, stream and rate it by its id (ids are sequential): the answer can hold the asker's leave, profile or HR answers
about other people, and streaming a pending turn ran the asker's question under the caller's identity."""
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.core.dependencies import get_current_user, get_organization_id
from app.core.exceptions import NotFoundException
from app.database import Base, get_db
from app.modules.assistant import conversation_service
from app.modules.assistant.models import ChatConversation, ChatTurn, TurnStatus
from app.modules.employee.models import Employee, EmployeeStatus, EmploymentType, UserRole
from app.modules.hr.models import Organization, OrganizationStatus


@pytest.fixture
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    db.add(Organization(id=1, name="Org1", organization_name="Org1 Ltd", status=OrganizationStatus.ACTIVE))
    db.commit()

    def person(name, role):
        e = Employee(email=f"{name}@org1.example.com", hashed_password="x", employee_code=f"C-{name}", role=role,
                     first_name=name.title(), last_name="User", job_title="Staff", employment_type=EmploymentType.FULL_TIME,
                     status=EmployeeStatus.ACTIVE, date_of_joining=dt.date(2024, 1, 5), organization_id=1)
        db.add(e)
        db.commit()
        return e

    hr, colleague = person("hana", UserRole.HR_ADMIN), person("carl", UserRole.EMPLOYEE)
    conv = ChatConversation(organization_id=1, employee_id=hr.id, title="t")
    db.add(conv)
    db.commit()
    turn = ChatTurn(organization_id=1, conversation_id=conv.id, employee_id=hr.id, sequence_no=1,
                    user_input_text="What is left for Sam Leaving?", intent="person_status", status=TurnStatus.COMPLETED)
    db.add(turn)
    db.commit()
    yield db, hr, colleague, turn
    db.close()
    eng.dispose()


def test_only_the_asker_gets_their_turn(world):
    db, hr, colleague, turn = world
    assert conversation_service.get_turn(db, 1, turn.id, employee_id=hr.id).id == turn.id
    with pytest.raises(NotFoundException):
        conversation_service.get_turn(db, 1, turn.id, employee_id=colleague.id)


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/assistant/turns/{id}", None),
    ("GET", "/assistant/turns/{id}/stream", None),
    ("POST", "/assistant/feedback", {"rating": "down"}),
])
def test_a_colleague_cannot_read_stream_or_rate_someone_elses_turn(world, method, path, body):
    db, hr, colleague, turn = world
    from app.main import app as the_app
    from app.modules.assistant import plan_gate
    overrides = {get_db: lambda: db, get_current_user: lambda: colleague, get_organization_id: lambda: 1}
    overrides.update({dep.dependency: (lambda: None) for dep in plan_gate.CHAT})      # plan checks are not under test
    the_app.dependency_overrides.update(overrides)
    try:
        client = TestClient(the_app)
        url = path.format(id=turn.id)
        r = client.get(url) if method == "GET" else client.post(url, json={**body, "turn_id": turn.id})
    finally:
        for dep in overrides:
            the_app.dependency_overrides.pop(dep, None)
    assert r.status_code == 404, r.text
    assert "Sam Leaving" not in r.text
