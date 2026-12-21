# Copilot release record (ZHR-AI-QA-003 gates G0 to G5)

This is the internal release record that the assurance specification asks for. It covers:
- D10 voice
- D9 controlled drafting
- the M6/M7 workflow agent
- the read-only HR reports

It is **not signed** and is **not** a release authorization. The default decision is **NOT AUTHORIZED** until every gate
below is signed by a named person.

**Where the evidence is:**
- **Automated evidence:** `backend/scripts/copilot_evidence.py` maps every test ID (V-, D-, S-, M-, O- and AI-001 to
  AI-015) to the tests that check it, runs them on a throwaway database, and writes
  `docs/privacy/evidence/copilot_evidence_<date>.json` and `.md`. That file is the evidence manifest: commit, config
  hash, JUnit SHA-256 values, and a result for every ID. Re-run it on the release commit.
- **How the code maps to the documents:**
  - [d10_voice_mapping.md](d10_voice_mapping.md)
  - [d9_drafting_mapping.md](d9_drafting_mapping.md)
  - [m6_workflow_agent_mapping.md](m6_workflow_agent_mapping.md)
  - [m7_offboarding_reports_mapping.md](m7_offboarding_reports_mapping.md)
- **Earlier sign-off sheets:** [d9_signoff.md](d9_signoff.md), [m6_signoff.md](m6_signoff.md), [m7_signoff.md](m7_signoff.md).

---

## Differences from the controlling documents (each needs explicit acceptance)

| # | Document says | As built | Who decides |
|---|---|---|---|
| 1 | D10(b): speech recognition on the device only; remote speech blocked | Speech input is cloud transcription (Groq Whisper). No audio is stored, and Cancel sends nothing. Read aloud stays on the device. This was a product decision on 2026-12-11 because on-device recognition was too inaccurate. An on-device default, with cloud as a separately approved mode, is planned once Product confirms. | Product, Legal/Privacy (G1) |
| 2 | 60 s dictation cap (proposed) | 120 s; will change together with #1 so people accept a new notice only once | Product |
| 3 | Jurisdiction resolved for cross-border and remote work | Always blocked (`JURISDICTION_UNRESOLVED`) until Legal supplies the rules | Legal (G2) |
| 4 | Language waves 1 to 4 | English only (wave 0); M-04 and M-05 are N/A until another language is enabled | Product (G0) |
| 5 | Copilot events sent through the existing integration outbox | A Copilot outbox in the same transaction, readable per organization. The existing webhooks are platform-wide and would mix organizations. | CTO (G0) |

---

## G0: Product / CTO

| Required evidence | Status | Where |
|---|---|---|
| Directive (Document 01) endorsed: D9 scope, D10 settings, language order, pilot scope | Pending | owner decision |
| IMP-01 to IMP-13 mapped to real services, endpoints and schemas, with no duplicate architecture | Done | mapping docs above |
| Feature flags and defaults: `HR_COPILOT_DRAFTING_RELEASED`, `HR_COPILOT_AGENT_RELEASED` (off by default); every organization switch off by default | Done | `backend/app/config.py`, `assistant/models.py` `ControlType` |
| The differences table above accepted | Pending | this page |

Signed (Product / Founder delegate): ______________________ Date: ________
Signed (CTO / Engineering): ______________________ Date: ________

## G1: Privacy / Security

| Required evidence | Status | Where |
|---|---|---|
| Current data-flow map: browser, speech provider, model gateway, storage, vendors and regions | Partly done (provider retention to confirm) | [llm_dataflow.md](llm_dataflow.md), [d10_voice_mapping.md](d10_voice_mapping.md) |
| DPIA, or a documented assessment that one is not needed; lawful basis; controller/processor roles | Pending | Legal/Privacy |
| Provider DPA, no-training and retention terms (Groq) recorded | Pending | provider account |
| Cloud speech notice wording approved (`voice-input-cloud-en-1`) | Pending | `voice_policy.NOTICES` |
| Remote read aloud off | Done | V-05, V-07 in the evidence file |

Signed (Security / Privacy): ______________________ Date: ________

## G2: HR / Legal

| Required evidence | Status | Where |
|---|---|---|
| Approved type registry (Category A list; B off; C denied) | Done (needs approval) | `drafting/registry.py`; D-01 to D-03 |
| Templates and wording per type, country and language (sign-off dataset) | Pending | D-05 |
| Which draft types need Legal review, and who the Legal reviewers are | Pending (set in AI Drafts → Review settings) | `drafting/legal_review.py` |
| Assessment of the actual intended use (EU AI Act Art. 5, 6 and Annex III where applicable); no profiling, emotion inference or autonomous decisions | Pending | Legal |

Signed (Global HR / Legal): ______________________ Date: ________

## G3: QA / Security

| Required evidence | Status | Where |
|---|---|---|
| V, D, S, M and O suites: automated part | Run `scripts/copilot_evidence.py` on the release commit | evidence file |
| Browser/OS/locale certification matrix (V-02 to V-06, V-15, V-16) | Pending | QA on real devices |
| Independent penetration test (S-06, S-09) | Pending | Security vendor or internal |
| Accessibility assessment, WCAG 2.2 AA (V-16) | Pending | QA / Accessibility |
| Accuracy evaluation: at least 100 held-out intents and 50 adversarial cases, scored by two reviewers (M-01, M-02); bias set (M-06); speech WER (M-03) | Pending | AI/ML + HR |
| No open P0/P1 defects; any P2 exceptions documented | Pending | defect register |

Signed (QA / AI-ML / Accessibility): ______________________ Date: ________

## G4: SRE / Product

| Required evidence | Status | Where |
|---|---|---|
| Pilot targets, cost cap, alert thresholds | Partly done (alert thresholds set) | `HR_COPILOT_ALERT_*`, `copilot_monitor.py` |
| Load test (30 min steady, 10 min 2x burst, 60 min soak) on staging (O-01) | Pending | SRE |
| Rollback exercise (O-05) and incident drill reaching a named on-call person (O-06) | Pending | SRE |
| Named pilot organizations, opt-in, enabled types and browsers | Pending | Product |

Signed (SRE / Release authority): ______________________ Date: ________

## G5: Release authority

| Item | Value |
|---|---|
| Release commit / RC hash | |
| Configuration hash (from the evidence file) | |
| Environment / change ticket | |
| Evidence manifest file and SHA-256 | |
| Scope (organizations, countries, types, browsers, modes) | |
| Results (PASS / FAIL / BLOCKED / NOT RUN / N/A) | |
| Open P0 / P1 / P2 | |
| Decision | **NOT AUTHORIZED** (default) / PILOT GO / GA GO / NO-GO |
| Date/time UTC | |
| Exceptions, expiry, rollback owner and ticket | |

A pilot approval does not authorize general availability. Any P0, any unresolved P1, an unexpected data route, an
unapproved provider or model, or an inability to switch a feature off means immediate containment and no-go.

Signed (Release authority): ______________________ Date: ________
