# D9 controlled drafting: mapping to the code and evidence

Controlling documents: Engineering Directive ZHR-AI-DEC-009-010 v1.0 (pp. 5-7), Implementation spec ZHR-AI-IMP-002
(IMP-02, 05-10, 12), Assurance ZHR-AI-QA-003 (D-01 to D-17). These are a build baseline, not a release authorization.
Category A only. Category B and C are not drafted. Owner sign-offs (HR/Legal on the type list, wording and templates,
Privacy/Security on the data flow, QA) are still pending.

## How it is switched on

Drafting is off unless all of the following hold:
1. `HR_COPILOT_DRAFTING_RELEASED=true` in the environment (default false).
2. The organization has turned on "Allow AI-assisted drafts" in Copilot → Operational controls (`DRAFTING_ENABLED`; no row means off).
3. "Disable AI-assisted drafts" (`DRAFTING_KILL_SWITCH`) is not on, either for the organization or platform-wide. This switch overrides 1 and 2.
4. The plan includes `hr.ai.draft_summary`.
5. The user is an HR admin or organization admin of that organization.

Text chat is not affected by any of these switches.

## Decisions as built

| Spec | Code | Status |
|---|---|---|
| Type allowlist; Category B off; Category C denied; unregistered types denied; requests classified by content (catches disguised labels); denial happens before any retrieval or model call (D-01 to D-03, IMP-05) | `backend/app/modules/assistant/drafting/registry.py` `classify()` | Built. The deny-word lists need HR/Legal review. |
| Effective policy: deny overrides allow, HR only (IMP-02) | `drafting/policy.py` | Built |
| Jurisdiction comes from the employing entity plus work country on the employee record. A missing, incomplete or cross-border record returns `JURISDICTION_UNRESOLVED`. UI locale and IP are never used (D-04) | `drafting/facts.py` `resolve_jurisdiction()` | Built. Cross-border is always blocked, not resolved. |
| Verified facts only, from the employee, offboarding case and employer entity. Pay is never read. A missing fact blocks before the model (D-05) | `drafting/facts.py` `for_subject()` | Built |
| Bounded generation: the model writes named slots only and never receives the employee's facts. Fixed JSON schema. Rejects unknown fields and slots, invented citations, markup, money amounts, dates the requester did not give, Category B/C content, and protected traits in job descriptions. Policy summaries and FAQs must cite approved excerpts (D-07, IMP-06) | `drafting/content.py` `build_messages()`, `validate()`, `check_text()` | Built |
| Deterministic, escaped renderer. The label is at the top and bottom of every preview. The preview is served with a sandbox CSP and no-store (D-08) | `content.render()`, `GET /assistant/drafts/{id}/preview`, `SandboxedHtmlPreview` | Built |
| State machine owned by the server (D-09, IMP-07) | `drafting/states.py`; every change goes through `service._move()` | Built |
| Independent review: neither the requester nor the editor of the current revision can approve. Approval is bound to the revision id and the content hash (D-10) | `service.decide()` | Built. Single reviewer; no extra Legal step is configurable yet. |
| Immutable revisions: an edit adds a revision and supersedes earlier decisions, including approvals. Facts cannot be edited. Manifest hash and preview hash are stored separately and re-verified on every read for review or handoff (D-11) | `service.edit()`, `_add_revision()`, `revision_manifest()` | Built |
| ETag / If-Match: 428 when missing, 412 when stale. Idempotency-Key scoped to tenant + requester with a request hash: the same request returns the same draft; different content returns 409. A late model answer after cancel, expiry or switch-off is not committed (D-12, D-13) | `service.create()`, `_generate()`, `router.py` | Built |
| Handoff creates a request in the existing document workflow and never issues, sends or signs. It re-checks the policy, hashes, approval and current facts (a change invalidates the approval). One receipt per draft. Handoff is disabled when the type has no template in the engine (D-14) | `service.handoff()`; adapter `backend/app/modules/doc_templates/copilot_drafts.py`, which calls `doc_templates.service.generate` (full preflight, stops before ISSUED) | Built for the welcome letter (HR-ONB-007) and onboarding checklist (HR-ONB-004). HR-POST-001/002 are mapped but have no implemented template, so handoff stays disabled. Policy summary, FAQ, communication and job description have no handoff. |
| API: strict schemas (unknown fields → 422), size limits, RFC 9457 problem details with no content, no-store, non-enumerating 404 (D-15) | `drafting/router.py` | Built. Rate limits rely on the pilot concurrency limit, not a per-minute limiter. |
| Audit: metadata only (type, state, revision number, hashes, reason codes). No document text (D-16) | `service._audit()` → `chat_audit_events` | Built in the same transaction as the change. There is no separate outbox; the audit service is the transactional record. |
| Content encrypted at rest: the requester's text, every revision and reviewer notes | `core.crypto.fernet_for(b"zoiko-hr-copilot-draft-v1")` | Built |
| Tenant isolation | `chat_drafts`, `chat_draft_revisions`, `chat_draft_decisions` carry the same RLS policy as other tenant tables (migration `a3c5e7f9b1d4`) | Built |
| Pilot limits: 1 draft generating per user, 5 per organization, 429 with Retry-After. Drafts expire after 30 days (IMP-12) | `HR_COPILOT_DRAFT_CONCURRENT_PER_USER/_ORG`, `HR_COPILOT_DRAFT_EXPIRY_DAYS` | Built. Expiry is applied when a draft is read; `service.expire_due()` exists for a scheduler but is not yet scheduled. |

## Not built / open

- **Category B (offers, contracts, pay letters, statutory notices):** off by design. It needs a type-specific Legal/HR clearance, approved templates and jurisdiction packs.
- **Reviewed AI text in the issued document:** the handoff passes the reviewed text as `ai_draft.<slot>` fields. A template shows it only after Legal releases a variant that uses those fields. Until then the engine's approved template text is used, and the receipt says `narrative_included: false`.
- **Templates for experience letters and employment verification** (HR-POST-001/002): not implemented in the engine, so handoff is disabled for them.
- **Locales:** English (Wave 0) only.
- **Configurable Legal review step and reviewer policy per type:** single independent HR reviewer for now.
- **Legal sign-off dataset** (type × jurisdiction × language): HR/Legal to supply.
- **Load/soak targets and cost ceiling (IMP-12):** QA/SRE.
- **Expiry scheduler job:** not wired (expiry is lazy on read).

## Tests

- `backend/tests/test_copilot_drafting.py`: registry (A/B/C, unknown types, disguised requests, ordinary wording), state machine, policy defaults, switches and roles.
- `backend/tests/test_copilot_drafting_workflow.py`: facts and jurisdiction, minimal model input, bad-output cases, citations, prompt injection, full path, separation of duties, revisions and approval invalidation, locked fields, ETags, idempotency, late answer after cancel or switch-off, concurrency, expiry, handoff disabled, fact change at handoff, tamper detection, deterministic rendering, API (problem details, no-store, sandboxed preview, input validation, non-enumerating 404, role and switch refusals).
- `backend/tests/doc_templates/test_dt_copilot_drafts.py`: handoff into the real document engine (an unissued document, linked to the draft, created once; disabled without a template).
- `frontend/__tests__/aiDrafts.test.mjs`: off state, label, requester cannot approve, reviewer approves the exact revision, handoff only when available.
