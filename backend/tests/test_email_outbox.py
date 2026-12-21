"""The durable email outbox: queued mail survives a restart, is retried with backoff, and is never sent twice."""
import email
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.database import engine
from app.services import email_outbox as ob
from app.services import email_service as es

T = ob.EmailOutbox.__table__
CTX = {"subject": "Welcome", "organization_name": "Acme", "action_url": "https://app.zoikohr.com/login", "temp_password": "s3cret"}


@pytest.fixture(autouse=True)
def outbox_table():
    T.create(bind=engine, checkfirst=True)
    with engine.begin() as conn:
        conn.execute(T.delete())
    yield
    es.flush_email_queue(5)
    with engine.begin() as conn:
        conn.execute(T.delete())


@pytest.fixture
def smtp(monkeypatch):
    """A fake mail server. `fail` maps an address to the error string the next sends to it return."""
    state = {"sent": [], "fail": {}, "gate": threading.Event()}
    state["gate"].set()

    def deliver(smtp_settings, envelope_from, to_email, msg):
        state["gate"].wait(3)
        if to_email in state["fail"]:
            return state["fail"][to_email]
        text = msg if isinstance(msg, str) else msg.as_string()
        state["sent"].append((to_email, email.message_from_string(text)))
        return ""

    logs = []
    monkeypatch.setattr(es, "_async_enabled", lambda: True)
    monkeypatch.setattr(es, "_deliver_via_smtp", deliver)
    monkeypatch.setattr(es, "_get_smtp_settings", lambda db=None: {"host": "smtp.example.com", "port": "465", "username": "u",
                                                                   "password": "p", "from_email": "info@example.com", "use_tls": "true"})
    monkeypatch.setattr(es, "_log_email_delivery", lambda **k: logs.append(k))
    monkeypatch.setattr(es, "_get_org_branding", lambda organization_id=None, db=None: dict(es._BRANDING_DEFAULTS))
    state["logs"] = logs
    return state


def rows():
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(T).order_by(T.c.id)).mappings()]


def _queue_only(monkeypatch):
    """Write to the outbox without the worker sending it (as if the process died right after the request)."""
    monkeypatch.setattr(es, "_kick_outbox", lambda: None)


def test_enqueue_writes_a_row_and_returns_at_once(smtp, monkeypatch):
    _queue_only(monkeypatch)
    start = time.monotonic()
    assert es.send_approval_email("a@example.com", "registration_received.html", CTX, organization_id=None) is True
    assert time.monotonic() - start < 2
    [row] = rows()
    assert row["status"] == "pending" and row["attempts"] == 0 and row["to_address"] == "a@example.com"
    assert row["envelope_from"] == "info@example.com" and row["subject"] == "Welcome"
    parsed = email.message_from_string(row["message"])
    assert parsed["To"] == "a@example.com" and parsed["Subject"] == "Welcome" and "Zoiko HR" in parsed["From"]
    assert "temp_password" not in row["log_context"], "secrets are not copied into the log context"
    assert smtp["sent"] == []


def test_the_worker_sends_and_marks_sent(smtp):
    assert es.send_approval_email("a@example.com", "registration_received.html", CTX) is True
    assert es.flush_email_queue(5) is True
    [row] = rows()
    assert row["status"] == "sent" and row["sent_at"] is not None and row["attempts"] == 1
    assert row["message"] is None, "the body is not kept once sent"
    assert [to for to, _ in smtp["sent"]] == ["a@example.com"]
    assert [l["status"] for l in smtp["logs"]] == ["sent"]


def test_attachments_are_sent_exactly(smtp):
    es.send_approval_email("a@example.com", "registration_received.html", CTX, attachments=[("offer.pdf", b"%PDF-1.4 bytes\x00\xff")])
    es.flush_email_queue(5)
    [(_, msg)] = smtp["sent"]
    parts = [p for p in msg.walk() if p.get_filename() == "offer.pdf"]
    assert parts and parts[0].get_payload(decode=True) == b"%PDF-1.4 bytes\x00\xff"


def test_a_failure_is_retried_with_backoff_then_failed(smtp, monkeypatch):
    _queue_only(monkeypatch)
    smtp["fail"]["a@example.com"] = "SMTPServerDisconnected | Connection unexpectedly closed"
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    row_id = rows()[0]["id"]
    for attempt in range(1, ob.MAX_ATTEMPTS + 1):
        before = ob._now()
        assert es.drain_outbox() == 1
        row = rows()[0]
        assert row["attempts"] == attempt
        if attempt < ob.MAX_ATTEMPTS:
            assert row["status"] == "pending"
            wait = row["next_attempt_at"] - before
            assert ob.backoff_for(attempt) <= wait <= ob.backoff_for(attempt) + timedelta(seconds=5)
            assert es.drain_outbox() == 0, "not retried before its backoff"
            with engine.begin() as conn:        # time passes
                conn.execute(update(T).where(T.c.id == row_id).values(next_attempt_at=ob._now() - timedelta(seconds=1)))
    row = rows()[0]
    assert row["status"] == "failed" and "Connection unexpectedly closed" in row["last_error"]
    assert ob.backoff_for(1) == timedelta(minutes=1) and ob.backoff_for(2) == timedelta(minutes=5)
    assert [l["status"] for l in smtp["logs"]] == ["failed"], "one failure entry, when final"


def test_a_permanent_refusal_fails_at_once_and_marks_the_bounce(smtp, monkeypatch):
    _queue_only(monkeypatch)
    bounced = []
    from app.modules.hr import email_status
    monkeypatch.setattr(email_status, "mark_bounced", lambda db, org, addr: bounced.append((org, addr)))
    smtp["fail"]["gone@example.com"] = "SMTPRecipientsRefused | SMTP 550 | {'gone@example.com': (550, b'no such user')}"
    es.send_approval_email("gone@example.com", "registration_received.html", CTX, organization_id=7)
    es.drain_outbox()
    [row] = rows()
    assert row["status"] == "failed" and row["attempts"] == 1
    assert bounced == [(7, "gone@example.com")]


def test_an_authentication_failure_is_retried_not_failed(smtp, monkeypatch):
    _queue_only(monkeypatch)
    smtp["fail"]["a@example.com"] = "SMTPAuthenticationError | SMTP 535 | bad credentials"
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    es.drain_outbox()
    assert rows()[0]["status"] == "pending"


def test_a_sender_that_raises_does_not_lose_the_row(smtp, monkeypatch):
    _queue_only(monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(es, "_deliver_via_smtp", boom)
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    es.drain_outbox()
    row = rows()[0]
    assert row["status"] == "pending" and "boom" in row["last_error"]


def test_a_crashed_sending_row_is_reclaimed(smtp, monkeypatch):
    _queue_only(monkeypatch)
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    [claimed] = ob.claim(1, claimer="dead-process")
    assert rows()[0]["status"] == "sending"
    assert ob.reclaim_stuck() == 0, "a recent claim is left alone"
    with engine.begin() as conn:
        conn.execute(update(T).values(claimed_at=ob._now() - ob.STUCK_AFTER - timedelta(seconds=1)))
    assert ob.reclaim_stuck() == 1
    assert rows()[0]["status"] == "pending"
    ob.mark_failed_attempt(claimed["id"], claimed["attempts"], "late", claimer="dead-process")
    assert rows()[0]["status"] == "pending" and rows()[0]["last_error"] is None, "the dead claimer can no longer change the row"
    assert es.drain_outbox() == 1
    assert rows()[0]["status"] == "sent" and rows()[0]["attempts"] == 2


def test_a_stuck_row_out_of_attempts_fails(smtp, monkeypatch):
    _queue_only(monkeypatch)
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    with engine.begin() as conn:
        conn.execute(update(T).values(status="sending", attempts=ob.MAX_ATTEMPTS, claimed_at=ob._now() - timedelta(hours=1)))
    ob.reclaim_stuck()
    assert rows()[0]["status"] == "failed"


def test_concurrent_claimers_never_get_the_same_row(smtp, monkeypatch):
    _queue_only(monkeypatch)
    for i in range(30):
        es.send_approval_email(f"user{i}@example.com", "registration_received.html", CTX)
    got, errors = {}, []
    barrier = threading.Barrier(4)

    def claimer(name):
        barrier.wait()
        mine = []
        try:
            while True:
                batch = ob.claim(2, claimer=name)
                if not batch:
                    break
                mine += [r["id"] for r in batch]
        except Exception as exc:
            errors.append(exc)
        got[name] = mine

    threads = [threading.Thread(target=claimer, args=(f"p{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    claimed = [i for ids in got.values() for i in ids]
    assert len(claimed) == len(set(claimed)), "a row was claimed twice"
    by_row = {r["id"]: r for r in rows()}
    for name, ids in got.items():
        for i in ids:
            assert by_row[i]["claimed_by"] == name and by_row[i]["status"] == "sending" and by_row[i]["attempts"] == 1
    assert not errors, errors
    assert len(claimed) == 30, "every row was claimed by someone"


def test_claim_is_compare_and_set(smtp, monkeypatch):
    """A claimer that read a row as pending but lost the race does not get it."""
    _queue_only(monkeypatch)
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    assert len(ob.claim(5, claimer="first")) == 1
    assert ob.claim(5, claimer="second") == []
    assert rows()[0]["claimed_by"] == "first"


def test_pending_rows_survive_a_restart(smtp, monkeypatch):
    _queue_only(monkeypatch)
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    es.send_approval_email("b@example.com", "registration_received.html", CTX)
    # "restart": nothing in memory is left, a new process's sweep picks the rows up from the table
    monkeypatch.setattr(ob, "PROCESS_ID", "new-process")
    result = ob.sweep()
    assert result["sent_or_tried"] == 2
    assert [to for to, _ in smtp["sent"]] == ["a@example.com", "b@example.com"]
    assert {r["status"] for r in rows()} == {"sent"}


def test_sweep_purges_old_rows(smtp, monkeypatch):
    _queue_only(monkeypatch)
    for who in ("old@example.com", "new@example.com", "oldfail@example.com", "waiting@example.com"):
        es.send_approval_email(who, "registration_received.html", CTX)
    long_ago = ob._now() - timedelta(days=ob.RETENTION_DAYS + 1)
    with engine.begin() as conn:
        conn.execute(update(T).where(T.c.to_address == "old@example.com").values(status="sent", sent_at=long_ago))
        conn.execute(update(T).where(T.c.to_address == "new@example.com").values(status="sent", sent_at=ob._now()))
        conn.execute(update(T).where(T.c.to_address == "oldfail@example.com").values(status="failed", created_at=long_ago))
        conn.execute(update(T).where(T.c.to_address == "waiting@example.com").values(
            created_at=long_ago, next_attempt_at=ob._now() + timedelta(hours=1)))
    assert ob.purge_old() == 2
    assert sorted(r["to_address"] for r in rows()) == ["new@example.com", "waiting@example.com"], "pending mail is never purged"


def test_flush_waits_for_the_worker(smtp):
    smtp["gate"].clear()
    es.send_approval_email("a@example.com", "registration_received.html", CTX)
    assert es.flush_email_queue(0.3) is False, "still sending"
    smtp["gate"].set()
    assert es.flush_email_queue(5) is True
    assert rows()[0]["status"] == "sent"


def test_if_the_outbox_cannot_be_written_the_mail_still_goes(smtp, monkeypatch):
    def broken(**k):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(ob, "enqueue", broken)
    assert es.send_approval_email("a@example.com", "registration_received.html", CTX) is True
    es.flush_email_queue(5)
    assert [to for to, _ in smtp["sent"]] == ["a@example.com"]


def test_a_template_that_does_not_render_is_not_queued(smtp):
    assert es.send_approval_email("a@example.com", "no_such_template.html", CTX) is False
    assert rows() == []
    assert smtp["logs"][0]["status"] == "failed"


def test_the_sweep_is_registered_with_the_leaders_scheduler():
    pytest.importorskip("apscheduler")
    from app.modules.billing import scheduler

    sched = scheduler._ensure_scheduler()
    try:
        job = sched.get_job("email_outbox_sweep")
        assert job is not None and job.max_instances == 1
    finally:
        if not sched.running:
            scheduler._scheduler = None


def test_model_and_migration_match():
    """The migration builds the same table and indexes as the model (what `alembic check` compares)."""
    import importlib.util
    import pathlib

    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import MetaData, create_engine

    path = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "f1a2b3c4d5e6_email_outbox.py"
    spec = importlib.util.spec_from_file_location("mig_email_outbox", path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.revision == "f1a2b3c4d5e6" and mig.down_revision == "e3a5c7d9f1b2"

    eng = create_engine("sqlite://")
    with eng.begin() as conn:
        ctx = MigrationContext.configure(conn)
        mig.op = Operations(ctx)
        mig.upgrade()
        mig.upgrade()                                   # idempotent
        md = MetaData()
        T.to_metadata(md)
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), md)
        assert diff == [], diff
        mig.downgrade()
        from sqlalchemy import inspect
        assert not inspect(conn).has_table("email_outbox")
