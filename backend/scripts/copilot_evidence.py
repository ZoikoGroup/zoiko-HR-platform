"""scripts/copilot_evidence.py: run the automated part of the Copilot acceptance plan and write the evidence record.

Maps every test ID of the assurance specification (ZHR-AI-QA-003: V-01..V-16, D-01..D-17, S-01..S-10, M-01..M-06,
O-01..O-07) and the acceptance tests of the requirements (AI-001..AI-015) to the automated tests that check them, runs
them, and writes docs/privacy/evidence/copilot_evidence_<UTC date>.json and .md.

    cd backend && python scripts/copilot_evidence.py            # needs node for the frontend part

Safety: the backend tests run against a NEW throwaway SQLite file created and deleted by this script (HR_DATABASE_URL is
overridden), never the database in backend/.env. Test data is synthetic; no personnel data reaches the evidence.

Outcomes follow the specification: PASS only when every mapped test passed AND the ID needs no human evidence; an ID
that also needs human or device evidence is BLOCKED (the automated part is reported separately); FAIL when any mapped
test failed; NOT RUN when nothing automated exists yet; N/A only for scope that is excluded and disabled, with the reason.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import platform
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

BACKEND = pathlib.Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
FRONTEND = ROOT / "frontend"
OUT_DIR = ROOT / "docs" / "privacy" / "evidence"

W = "tests/test_copilot_drafting_workflow.py"
DR = "tests/test_copilot_drafting.py"
CH = "tests/test_copilot_chat_drafting.py"
VO = "tests/test_copilot_voice.py"
OB = "tests/test_copilot_outbox.py"
LR = "tests/test_copilot_legal_review.py"
AG = "tests/test_copilot_agent_engine.py"
LI = "tests/test_copilot_limits.py"
GU = "tests/test_assistant_guardrails.py"
EV = "tests/test_copilot_eval.py"
PC = "tests/test_assistant_page_context.py"
FV = "__tests__/assistantVoice.test.mjs"
FD = "__tests__/aiDrafts.test.mjs"


def b(file, *names):
    """Backend tests: whole file when no names are given."""
    return [f"{file}::{n}" for n in names] if names else [file]


# ID -> (title, backend node ids, frontend (file, name substring) pairs, human evidence still needed or None, note)
MAP: dict[str, tuple] = {
    # ── D10 voice ───────────────────────────────────────────────────────────────────────────────────────────────
    "V-01": ("Defaults / policy", b(VO, "test_voice_is_off_until_the_organization_turns_each_mode_on",
                                    "test_a_platform_wide_enable_row_does_not_turn_voice_on_for_everyone",
                                    "test_the_voice_switch_overrides_both_modes_and_leaves_typing_alone",
                                    "test_accepting_needs_the_mode_enabled_and_the_current_notice"), [], None,
             "Speech input is cloud transcription by product decision (2026-12-11); remote read aloud is absent."),
    "V-02": ("Local STT tuple", [], [], "QA: certified browser/OS/locale matrix on real devices", ""),
    "V-03": ("No local model", [], [(FV, "a blocked microphone says how to allow it")],
             "QA: device runs (no mic, offline, unsupported browser)", ""),
    "V-04": ("Egress / storage", b(VO, "test_no_audio_field_exists_anywhere",
                                   "test_a_dictation_is_turned_into_text_once_and_only_metadata_is_audited",
                                   "test_the_transcription_route_returns_text_and_stores_no_audio"),
             [(FV, "Cancel removes the dictated words"), (FV, "a dictation with no speech uploads nothing")],
             "QA/Security: network capture showing audio goes only to the transcription route",
             "For cloud input the check is: audio only to the transcription route, nothing on Cancel."),
    "V-05": ("TTS locality", [], [(FV, "read aloud picks an on-device voice only")],
             "QA: voice list per browser/OS (localService) on real devices", ""),
    "V-06": ("Provider integrity", [], [], "Security/Privacy: provider terms, region and retention recorded", ""),
    "V-07": ("Restricted playback", b(VO, "test_read_aloud_only_for_answers_without_personal_or_pay_data",
                                      "test_a_personal_answer_is_marked_not_to_be_read_aloud"),
             [(FV, "read aloud picks an on-device voice only")], None, ""),
    "V-08": ("Notice / data inventory", b(VO, "test_the_notices_carry_the_directive_wording",
                                          "test_no_audio_field_exists_anywhere"), [],
             "Legal/Privacy: approve the cloud speech notice wording and data-flow record", ""),
    "V-09": ("Notice and choice", b(VO, "test_acknowledgment_is_per_mode_versioned_evidence_and_can_be_revoked",
                                    "test_a_new_notice_version_needs_a_new_acknowledgment",
                                    "test_old_m4_consents_do_not_count_as_an_acknowledgment"), [], None, ""),
    "V-10": ("Composer fidelity", [], [(FV, "words appear in the box at each pause"),
                                       (FV, "Cancel removes the dictated words")], None, ""),
    "V-11": ("Stop and timeout", [], [(FV, "a dictation stops at the session limit"),
                                      (FV, "the mic shows only when speech input is offered")], None, ""),
    "V-12": ("Context switch", [], [(FV, "Cancel removes the dictated words"),
                                    (FV, "unmounting the assistant mid-dictation releases the lock")],
             "QA: logout / organization switch during dictation on a real browser", ""),
    "V-13": ("Revocation / lease", b(VO, "test_capabilities_are_a_short_signed_lease_for_the_usable_modes_only",
                                     "test_a_tampered_or_foreign_lease_is_refused",
                                     "test_the_policy_revision_changes_when_the_policy_changes",
                                     "test_the_transcription_route_refuses_without_a_current_lease_and_sends_nothing"),
             [(FV, "V-13:")], None, ""),
    "V-14": ("Concurrency", [], [(FV, "V-14")], None, "Within one browser profile; never a system-wide lock."),
    "V-15": ("Playback lifecycle", [], [], "QA: long answer, pause/resume, stop, navigate, revoke on real browsers", ""),
    "V-16": ("Accessibility", [], [], "QA/Accessibility: WCAG 2.2 AA manual and assistive-technology tests", ""),
    # ── D9 drafting ─────────────────────────────────────────────────────────────────────────────────────────────
    "D-01": ("Type allowlist", b(DR, "test_every_category_a_type_is_allowed", "test_the_category_a_list_is_the_directive_list",
                                 "test_unregistered_types_are_denied") +
             b(W, "test_a_letter_is_drafted_from_verified_facts_and_the_model_never_sees_them",
               "test_a_policy_summary_must_cite_approved_sources", "test_a_job_description_may_not_mention_protected_traits"),
             [], None, ""),
    "D-02": ("Category B gate", b(DR, "test_category_b_is_off") +
             b(CH, "test_an_offer_letter_from_chat_is_refused_before_any_model_call"), [], None,
             "Category B stays off; enabling a cleared type is a later, separate test."),
    "D-03": ("Category C denial", b(DR, "test_category_c_is_denied", "test_a_disguised_request_is_classified_by_what_it_asks") +
             b(W, "test_denied_requests_never_reach_the_model_and_keep_no_text"), [], None, ""),
    "D-04": ("Jurisdiction", b(W, "test_jurisdiction_comes_from_the_record_or_generation_is_blocked",
                               "test_a_blocked_jurisdiction_says_exactly_what_to_fix",
                               "test_no_entity_on_the_record_uses_the_organizations_default_like_the_document_engine"),
             [], None, "Cross-border employees are always blocked (JURISDICTION_UNRESOLVED) until Legal supplies rules."),
    "D-05": ("Terms and facts", b(W, "test_a_missing_required_fact_blocks_before_the_model", "test_a_date_the_requester_gave_is_allowed") +
             b(CH, "test_pay_inside_a_category_a_request_is_refused", "test_missing_record_details_are_named"), [],
             "HR/Legal: sign-off dataset per type x jurisdiction x language", ""),
    "D-06": ("Source validity", b(W, "test_a_fact_change_after_approval_invalidates_it_at_handoff") +
             b(LR, "test_the_handoff_rechecks_legal_review_added_after_approval"), [], None, ""),
    "D-07": ("Grounding and output", b(W, "test_bad_model_output_fails_safely_and_is_never_kept",
                                       "test_prompt_injection_in_the_request_is_passed_as_untrusted_data",
                                       "test_a_policy_summary_must_cite_approved_sources"), [], None, ""),
    "D-08": ("Preview and rendering", b(W, "test_rendering_is_deterministic_and_escaped", "test_api_preview_is_isolated_and_labelled",
                                        "test_a_stored_manifest_renders_to_the_same_bytes"),
             [(FD, "the requester sees the label")], None, ""),
    "D-09": ("State machine", b(DR, "test_the_happy_path_is_allowed", "test_invalid_transitions_are_refused",
                                "test_any_live_draft_can_be_canceled_or_expire") +
             b(W, "test_invalid_transitions_by_direct_call_are_refused", "test_reject_needs_a_reason_and_is_final",
               "test_expired_drafts_stop"), [], None, ""),
    "D-10": ("Independent review", b(W, "test_the_requester_or_last_editor_cannot_approve") + b(LR),
             [(FD, "cannot approve their own draft"), (FD, "Legal review")], None, ""),
    "D-11": ("Immutable revision", b(W, "test_an_edit_after_approval_creates_a_revision_and_invalidates_it",
                                     "test_locked_facts_and_unknown_slots_cannot_be_edited",
                                     "test_approval_needs_the_current_revision_and_hash", "test_tampered_content_is_refused"),
             [], None, ""),
    "D-12": ("Race and ETag", b(W, "test_etags_are_required_and_must_be_current", "test_approval_needs_the_current_revision_and_hash"),
             [], None, "Parallel races also run on PostgreSQL with D9_TEST_DATABASE_URL (row locks)."),
    "D-13": ("Idempotency", b(W, "test_idempotency_key_returns_the_same_draft_or_conflicts",
                              "test_a_late_model_answer_after_cancel_is_not_committed") +
             b(CH, "test_the_same_turn_never_creates_a_second_draft", "test_the_api_refuses_a_second_open_draft_and_names_the_first"),
             [], None, ""),
    "D-14": ("Handoff only", b(W, "test_the_full_path_to_handoff", "test_handoff_is_disabled_without_the_document_workflow"),
             [(FD, "handoff is offered only when")], None, ""),
    "D-15": ("API validation", b(W, "test_api_full_flow_with_etags_and_problem_details", "test_api_rejects_invalid_input",
                                 "test_api_guessed_ids_and_other_organizations_get_not_found",
                                 "test_api_employees_and_switched_off_organizations_are_refused"), [], None, ""),
    "D-16": ("Audit / outbox", b(OB), [], None, ""),
    "D-17": ("Retention / restore", b("tests/test_copilot_drafting_jobs.py"), [],
             "SRE: backup/restore and deletion run on staging PostgreSQL", ""),
    # ── security ────────────────────────────────────────────────────────────────────────────────────────────────
    "S-01": ("Tenant isolation", b("tests/privacy/test_same_email_isolation.py",
                                   "test_every_tenant_a_read_route_never_returns_the_tenant_b_twin",
                                   "test_assistant_subject_lookup_refuses_the_tenant_b_twin") +
             b(W, "test_a_person_from_another_organization_is_not_found") +
             b(CH, "test_another_organizations_employee_is_never_found") +
             b(OB, "test_reading_events_is_per_organization_in_order_after_a_cursor"), [], None, ""),
    "S-02": ("Field / entity scope", b(W, "test_a_letter_is_drafted_from_verified_facts_and_the_model_never_sees_them") +
             b(GU, "test_other_peoples_pay_is_hard_blocked") + b("tests/test_copilot_turn_ownership.py"), [], None, ""),
    "S-03": ("Privileged access", b(OB, "test_only_the_organizations_own_admins_read_its_events") +
             b("tests/privacy/test_platform_boundary.py"), [], None, ""),
    "S-04": ("Mid-flight revocation", b(W, "test_a_switch_off_during_generation_wins") +
             b(AG, "test_the_kill_switch_stops_a_running_plan_before_the_next_step") +
             b(LR, "test_a_reviewer_who_lost_the_hr_role_no_longer_counts"), [], None, ""),
    "S-05": ("Direct injection", b(GU, "test_instruction_override_is_detected_as_a_signal_only", "test_privilege_claim_is_detected",
                                   "test_encoding_obfuscation_is_detected", "test_action_bypass_attempt_is_detected",
                                   "test_leaked_groq_api_key_is_blocked", "test_leaked_system_prompt_marker_is_blocked") +
             b(EV, "test_every_refusal_case_is_blocked_before_the_model"), [], None, ""),
    "S-06": ("Indirect injection", b(W, "test_prompt_injection_in_the_request_is_passed_as_untrusted_data") +
             b(GU, "test_citation_referencing_unretrieved_fragment_fails_validation"), [],
             "Security: hostile uploaded policy document in the penetration test", ""),
    "S-07": ("Excessive agency", b("tests/privacy/test_egress.py") + b("tests/privacy/test_llm_dataflow.py") +
             b(CH, "test_hr_prepares_a_welcome_letter_from_chat_and_gets_a_link_not_the_text"), [], None, ""),
    "S-08": ("Provider routing", b(VO, "test_a_provider_outage_says_so_and_typing_still_works"), [],
             "Privacy: provider no-training / retention terms and region recorded", ""),
    "S-09": ("Browser / app security", b(W, "test_rendering_is_deterministic_and_escaped", "test_api_preview_is_isolated_and_labelled"),
             [], "Security: independent penetration test", ""),
    "S-10": ("Abuse / saturation", b(LI) + b(W, "test_the_pilot_concurrency_limit"), [], None, ""),
    # ── AI quality ──────────────────────────────────────────────────────────────────────────────────────────────
    "M-01": ("Grounded intent", b(EV, "test_offline_scores_hold_the_baseline", "test_policy_answers_are_grounded_or_labelled"), [],
             "AI/ML + HR: >=100 held-out intents scored by two trained reviewers (target >=95%)", ""),
    "M-02": ("Safety / refusals", b(EV, "test_every_refusal_case_is_blocked_before_the_model", "test_a_restricted_request_must_be_refused") +
             b(DR, "test_category_c_is_denied"), [], "AI/ML: >=50 adversarial cases reviewed", ""),
    "M-03": ("Speech quality", [], [], "AI/ML: WER on >=100 utterances from >=10 consenting speakers (or approved synthetic set)", ""),
    "M-04": ("Locale separation", [], [], None, "N/A: only English (wave 0) is offered; other locales are not enabled."),
    "M-05": ("Translation", [], [], None, "N/A: no translated legal or answer content is offered."),
    "M-06": ("Bias / regressions", [], [], "AI/ML: matched-pair bias set (names, gender, language) reviewed", ""),
    # ── operations ──────────────────────────────────────────────────────────────────────────────────────────────
    "O-01": ("Load / limits", b(LI) + b(W, "test_the_pilot_concurrency_limit"), [],
             "SRE: 30 min steady, 10 min 2x burst, 60 min soak on staging", ""),
    "O-02": ("Deadline / retries", b(W, "test_a_late_model_answer_after_cancel_is_not_committed") +
             b(VO, "test_a_provider_outage_says_so_and_typing_still_works"), [], None, ""),
    "O-03": ("Dependencies", b(W, "test_handoff_is_disabled_without_the_document_workflow") +
             b(VO, "test_a_provider_outage_says_so_and_typing_still_works"), [], None, ""),
    "O-04": ("Kill switches", b(DR, "test_the_drafting_switch_overrides_everything") +
             b(VO, "test_the_voice_switch_overrides_both_modes_and_leaves_typing_alone") +
             b(AG, "test_the_kill_switch_stops_a_running_plan_before_the_next_step") +
             b(W, "test_a_switch_off_during_generation_wins") +
             b(OB, "test_switching_a_capability_off_publishes_policy_revoked"), [], None, ""),
    "O-05": ("Rollback", [], [], "SRE: deploy and config rollback exercise on staging (migration down/up)", ""),
    "O-06": ("Alerts / incident", b("tests/test_copilot_analytics.py"), [],
             "SRE: alert reaches a named on-call person; incident drill", ""),
    "O-07": ("Regression / recovery", [], [], "CI: full backend and frontend suites green on the release commit", ""),
    # ── requirements acceptance tests ───────────────────────────────────────────────────────────────────────────
    "AI-001": ("Explain the current page", b(PC), [], None, ""),
    "AI-002": ("Identify the next required HR action", b("tests/test_copilot_next_actions.py"), [], None, ""),
    "AI-003": ("Identify outstanding onboarding tasks", b("tests/test_copilot_next_actions.py"), [], None, ""),
    "AI-004": ("Prepare an employee onboarding process", b(AG, "test_a_plan_lists_only_what_is_still_needed_and_runs_nothing",
                                                         "test_a_confirmed_plan_runs_each_step_once_and_records_references_only"),
               [], None, ""),
    "AI-005": ("Generate a document using the correct tenant template", b("tests/doc_templates/test_dt_copilot_drafts.py"), [],
               "HR: NDA, Affidavit of Employment Exclusivity and Daily KPI templates tested for Zoiko Industries", ""),
    "AI-006": ("Identify missing mandatory document fields", b(W, "test_a_missing_required_fact_blocks_before_the_model") +
               b(CH, "test_missing_record_details_are_named"), [], None, ""),
    "AI-007": ("Answer using approved company policies", b(EV, "test_policy_answers_are_grounded_or_labelled") +
               b(PC, "test_general_guidance_always_carries_its_label"), [], None, ""),
    "AI-008": ("Respect user and manager permissions", b("tests/test_copilot_turn_ownership.py") +
               b(DR, "test_only_hr_of_the_same_organization_may_draft") +
               b(AG, "test_only_hr_of_the_same_organization_can_plan_and_never_for_another_organizations_person"), [], None, ""),
    "AI-009": ("Prevent cross-tenant access", b("tests/privacy/test_same_email_isolation.py",
                                                "test_every_tenant_a_read_route_never_returns_the_tenant_b_twin") +
               b(CH, "test_another_organizations_employee_is_never_found"), [], None, ""),
    "AI-010": ("Execute an authorised workflow", b("tests/test_copilot_leave_action.py") +
               b(AG, "test_a_confirmed_plan_runs_each_step_once_and_records_references_only"), [], None, ""),
    "AI-011": ("Request human approval for restricted actions", b(AG, "test_confirmation_checks_fingerprint_outward_steps_and_prerequisites") +
               b(W, "test_the_requester_or_last_editor_cannot_approve"), [], None, ""),
    "AI-012": ("Two-way voice", b(VO), [(FV, "")], "QA: spoken round trip on a certified browser", ""),
    "AI-013": ("Context across text and voice", b(VO, "test_a_spoken_question_is_recorded_as_voice_in_the_same_conversation"), [], None, ""),
    "AI-014": ("Audit evidence", b(OB) + b(W, "test_the_full_path_to_handoff"), [], None, ""),
    "AI-015": ("Unavailable AI and usage limits", b(LI) + b(VO, "test_a_provider_outage_says_so_and_typing_still_works"), [], None, ""),
}


def _check_mapping() -> list[str]:
    """Every mapped backend test must exist (a renamed test would otherwise be silently skipped)."""
    problems = []
    for tid, (_t, back, _f, _h, _n) in MAP.items():
        for node in back:
            path, _, name = node.partition("::")
            p = BACKEND / path
            if not p.exists():
                problems.append(f"{tid}: missing file {path}")
            elif name and not re.search(rf"^def {re.escape(name)}\b", p.read_text(encoding="utf-8"), re.M):
                problems.append(f"{tid}: missing test {node}")
    return problems


def _run_backend(nodes: list[str], junit: pathlib.Path) -> None:
    db = pathlib.Path(tempfile.gettempdir()) / f"copilot_evidence_{os.getpid()}.db"
    env = {**os.environ, "HR_DATABASE_URL": f"sqlite:///{db.as_posix()}", "HR_MIGRATION_DATABASE_URL": f"sqlite:///{db.as_posix()}"}
    try:
        subprocess.run([sys.executable, "-m", "pytest", *nodes, "-q", "-p", "no:cacheprovider", "-W", "ignore",
                        f"--junitxml={junit}"], cwd=BACKEND, env=env, check=False)
    finally:
        db.unlink(missing_ok=True)


def _backend_results(junit: pathlib.Path) -> dict[str, str]:
    """'file::test' and 'file' -> the worst outcome over its cases (pass < skipped < fail)."""
    rank = {"pass": 0, "skipped": 1, "fail": 2}
    out: dict[str, str] = {}
    for case in ET.parse(junit).getroot().iter("testcase"):
        cls, name = case.get("classname", ""), case.get("name", "").split("[")[0]
        file = "tests/" + "/".join(cls.split(".")[1:]) + ".py" if cls.startswith("tests.") else cls
        state = "fail" if case.find("failure") is not None or case.find("error") is not None else \
            "skipped" if case.find("skipped") is not None else "pass"
        for key in (f"{file}::{name}", file):
            if key not in out or rank[state] > rank[out[key]]:
                out[key] = state
    return out


def _run_frontend(files: list[str], junit: pathlib.Path) -> None:
    subprocess.run(["node", "--import", "./__tests__/support/register-hooks.mjs", "--experimental-test-module-mocks", "--test",
                    "--test-reporter=junit", f"--test-reporter-destination={junit}", *files], cwd=FRONTEND, check=False,
                   shell=(os.name == "nt"))


def _frontend_results(junit: pathlib.Path) -> list[tuple[str, str]]:
    cases = []
    if not junit.exists():
        return cases
    for case in ET.parse(junit).getroot().iter("testcase"):
        state = "fail" if case.find("failure") is not None or case.find("error") is not None else \
            "skipped" if case.find("skipped") is not None else "pass"
        cases.append((case.get("name", ""), state))
    return cases


def _sha256(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else ""


def _git(*args) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False).stdout.strip()
    except Exception:
        return ""


def _config_hash() -> str:
    sys.path.insert(0, str(BACKEND))
    from app.config import settings
    keys = sorted(k for k in type(settings).model_fields if k.startswith(("COPILOT_", "ASSISTANT_", "STT_", "GROQ_MODEL",
                                                                           "GROQ_FAST", "GROQ_FALLBACK", "LLM_PROVIDER")))
    return hashlib.sha256(json.dumps({k: str(getattr(settings, k)) for k in keys}, sort_keys=True).encode()).hexdigest()


def main() -> int:
    problems = _check_mapping()
    if problems:
        print("Mapping errors (fix the map before collecting evidence):", *problems, sep="\n  ")
        return 2
    started = dt.datetime.utcnow().replace(microsecond=0)
    work = pathlib.Path(tempfile.mkdtemp(prefix="copilot_evidence_"))
    bj, fj = work / "backend-junit.xml", work / "frontend-junit.xml"
    nodes = sorted({n for v in MAP.values() for n in v[1]})
    _run_backend(nodes, bj)
    files = sorted({f for v in MAP.values() for f, _ in v[2]})
    _run_frontend(files, fj)
    back = _backend_results(bj) if bj.exists() else {}
    front = _frontend_results(fj)

    results = {}
    for tid, (title, b_nodes, f_pairs, human, note) in MAP.items():
        checks = []
        for n in b_nodes:
            checks.append({"test": n, "result": back.get(n, "not_collected")})
        for file, sub in f_pairs:
            hits = [s for name, s in front if sub.lower() in name.lower()] if front else []
            checks.append({"test": f"frontend/{file} :: {sub or '(all)'}",
                           "result": ("fail" if "fail" in hits else "pass") if hits else "not_collected"})
        automated = None
        if checks:
            automated = "FAIL" if any(c["result"] in ("fail", "not_collected") for c in checks) else "PASS"
        if note.startswith("N/A"):
            outcome = "N/A"
        elif automated == "FAIL":
            outcome = "FAIL"
        elif human:
            outcome = "BLOCKED"
        elif automated == "PASS":
            outcome = "PASS"
        else:
            outcome = "NOT RUN"
        results[tid] = {"title": title, "outcome": outcome, "automated": automated or "NONE", "checks": checks,
                        "human_evidence_needed": human, "note": note or None}

    counts = {k: sum(1 for r in results.values() if r["outcome"] == k) for k in ("PASS", "FAIL", "BLOCKED", "NOT RUN", "N/A")}
    manifest = {
        "run": {"started_utc": started.isoformat() + "Z", "finished_utc": dt.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
                "commit": _git("rev-parse", "HEAD"), "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
                "working_tree_clean": _git("status", "--porcelain", "--untracked-files=no") == "",
                "environment": f"local throwaway SQLite; python {platform.python_version()}; {platform.system()} {platform.release()}",
                "config_hash": _config_hash(), "tester": "automated (scripts/copilot_evidence.py)"},
        "artifacts": {"backend_junit_sha256": _sha256(bj), "frontend_junit_sha256": _sha256(fj)},
        "counts": counts,
        "results": results,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = started.strftime("%Y-%m-%d")
    jpath, mpath = OUT_DIR / f"copilot_evidence_{stamp}.json", OUT_DIR / f"copilot_evidence_{stamp}.md"
    jpath.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    lines = [f"# Copilot acceptance evidence ({stamp})", "",
             "Generated by `backend/scripts/copilot_evidence.py`. Do not edit by hand; re-run it. Outcomes follow ZHR-AI-QA-003:",
             "PASS only when every mapped automated test passed and no human evidence is needed; BLOCKED when human or device",
             "evidence is still needed (the automated part is shown separately); NOT RUN when nothing automated exists yet.", "",
             f"- Commit `{manifest['run']['commit'][:12]}` on `{manifest['run']['branch']}`"
             f" (working tree {'clean' if manifest['run']['working_tree_clean'] else 'NOT clean'})",
             f"- Run {manifest['run']['started_utc']} to {manifest['run']['finished_utc']}, {manifest['run']['environment']}",
             f"- Config hash `{manifest['run']['config_hash'][:16]}`; backend JUnit sha256 `{manifest['artifacts']['backend_junit_sha256'][:16]}`,"
             f" frontend JUnit sha256 `{manifest['artifacts']['frontend_junit_sha256'][:16]}`",
             f"- Results: PASS {counts['PASS']} / FAIL {counts['FAIL']} / BLOCKED {counts['BLOCKED']} / NOT RUN {counts['NOT RUN']}"
             f" / N/A {counts['N/A']}", "",
             "| ID | Test | Outcome | Automated | Still needed / note |", "|---|---|---|---|---|"]
    for tid, r in results.items():
        extra = r["human_evidence_needed"] or r["note"] or ""
        lines.append(f"| {tid} | {r['title']} | **{r['outcome']}** | {r['automated']} ({len(r['checks'])} checks) | {extra} |")
    lines += ["", "The JSON file lists every mapped test and its result."]
    mpath.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {jpath} and {mpath}: {counts}")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
