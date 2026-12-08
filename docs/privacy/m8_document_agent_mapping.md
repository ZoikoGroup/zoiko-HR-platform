# Workflow Agent, documents: "Prepare the onboarding documents for <hire>" (AI-005, AI-006; brief s.3C)

Requirement: product brief s.3C (identify the approved template, populate it from authorised records, identify missing mandatory
fields, detect unresolved placeholders, explain missing information, prepare for review, keep versions and audit evidence), tested
with Job Description, NDA, Affidavit of Employment Exclusivity and Daily Key Performance Indicators for Zoiko Industries.
A build baseline, not a release authorization.

## Finding: the four templates already exist
They are the organization's onboarding package (`onboarding_package_content.py`; starters `seeds/content/HR-PKG/`), with
approved wording, a placeholder dictionary, clause settings, jurisdiction handling and a readiness check:

| Document | Category | Mode |
|---|---|---|
| Job Description | `job_description` | acknowledge |
| Daily Key Performance Indicators | `daily_kpi` | acknowledge |
| Non-Disclosure Agreement | `nda` | sign |
| Affidavit of Employment Exclusivity | `exclusivity_affidavit` | sign |

What was missing was the Copilot's way to *use* them. D9 drafting (AI-written text slots) is the wrong tool here: these
documents carry approved wording, so the agent writes none of it.

## What it does
An HR admin or organization admin asks ("Prepare the onboarding documents for Jane HR", "Prepare the NDA and the affidavit for
Jane HR"). The agent:

1. finds the new hire (own organization only; no match or several asks again) and what was asked for. "The onboarding documents"
   means every package document for this hire that has not been sent;
2. runs the package's own readiness check per document (`onboarding_package.package_view` / `readiness`): a value with no source,
   clause wording nobody approved, nobody to countersign, an unresolved placeholder. Every gap is named with who provides it and
   where to set it. Documents not in this hire's package, already prepared, or already sent are said so, not redone;
3. shows the plan: prepare these, and "can't prepare these yet, missing …";
4. does nothing until the person approves that exact plan (stale-proof confirmation token);
5. puts the ready documents in the hire's prepared queue and holds the rest with what is missing
   (`onboarding_doc_automation.prepare_for_review`). Asking again after the gap is filled prepares the rest.

## Limits by design
- Never writes, edits or paraphrases document wording; never sends, issues, signs or countersigns, whatever the organization's
  automation mode. HR sends from the new hire's Documents panel (`send_queued`).
- HR and organization admins only (update right on `onboarding_new_hires`); employees and managers are refused before anything is
  drafted. Own organization only.
- A lone "job description for <role>" and "welcome letter" / "onboarding checklist" keep the D9 drafting route.
- Behaviour change: "Prepare the onboarding documents for <name>" used to start two D9 AI drafts (welcome letter and checklist).
  It now prepares the approved package. The two drafts remain available by asking for them by name.

## Code
| Part | Where |
|---|---|
| Action (find, inspect, plan, prepare) | `backend/app/modules/assistant/adapters/zoiko_hr/documents_action.py` |
| Engine: queue ready documents, hold the rest, never send | `backend/app/modules/hr/onboarding_doc_automation.py` `prepare_for_review` |
| Routing | `orchestration_service.classify_intent` (`prepare_documents`, before the D9 check) |
| Tests | `backend/tests/doc_templates/test_dt_copilot_documents.py`, eval cases `agent-hr-prepare-*` |

## Not built / open
- HR/Legal sign-off on the wording of the NDA and Affidavit for each jurisdiction (the catalogue copies are
  `BLOCKED_PENDING_JURISDICTION_COUNSEL_SIGNOFF`; the package versions follow the organization's clause approval flow).
- Supplying a missing value from chat ("her address is …"): today the agent says where to enter it.
- Documents outside the onboarding package (experience letter, employment verification: no template yet, see the D9 doc).
- Not yet exercised against the Zoiko Industries tenant.
