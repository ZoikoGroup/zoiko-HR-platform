"""LibreOffice keeps its profile between conversions (a new one on every preview made each of them seconds slower)."""
import os
import subprocess
from types import SimpleNamespace

import pytest

from app.modules.hr import onboarding_docx_master as DM


@pytest.fixture
def office(monkeypatch):
    calls, plan = [], []

    def run(cmd, **_kw):
        calls.append(cmd[1])
        what = plan.pop(0) if plan else "ok"
        if what == "timeout":
            raise subprocess.TimeoutExpired(cmd, 1)
        if what == "failed":
            raise subprocess.CalledProcessError(1, cmd)
        with open(os.path.join(cmd[cmd.index("--outdir") + 1], "document.pdf"), "wb") as fh:
            fh.write(b"%PDF-fake")
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(DM.subprocess, "run", run)
    monkeypatch.setattr(DM, "soffice_path", lambda: "soffice")
    monkeypatch.setattr(DM, "_profiles", [])
    return calls, plan


def test_the_profile_is_used_again(office):
    calls, _plan = office
    assert [DM.to_pdf(b"x") for _ in range(3)] == [b"%PDF-fake"] * 3
    assert len(set(calls)) == 1


def test_a_damaged_profile_is_replaced_and_the_document_still_made(office):
    calls, plan = office
    DM.to_pdf(b"x")
    plan.append("failed")
    assert DM.to_pdf(b"x") == b"%PDF-fake"
    assert calls[1] == calls[0] != calls[2]


@pytest.mark.parametrize("problem", ["failed", "timeout"])
def test_a_document_that_cannot_be_converted_is_not_tried_for_ever(office, problem):
    calls, plan = office
    plan.append(problem)
    assert DM.to_pdf(b"x") is None and len(calls) == 1 and DM._profiles == []
