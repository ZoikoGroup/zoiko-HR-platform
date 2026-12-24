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

Text chat is not affected by any of these switches. AI Drafts names the reason drafting is off (not released on this server, switched off, not turned on for the organization, role).

## Drafting from the Copilot chat

HR can ask Mira to prepare a registered draft type ("Prepare a welcome letter for Ada", "Prepare the onboarding documents for
Jane"). `backend/app/modules/assistant/draft_intents.py` recognizes only requests to prepare a registered type; approving,
issuing, sending, signing or reading a document is still refused by `document_intents.py`. The request then goes through:
- the same policy check as AI Drafts, first, so a person without drafting access learns nothing, not even whether a name exists;
- the same drafting service (`service.create`), so Category B/C refusals, verified facts and jurisdiction checks are identical;
- name or employee ID resolution within the requester's own organization only (an unknown or ambiguous name asks again).

The chat answer never shows the draft text. It links to the draft in AI Drafts, where it is reviewed and approved by
someone else. A chat turn creates each draft at most once (idempotency key per turn and type).

## Decisions as built

| Spec | Code | Status |
|---|---|---|
| Type allowlist; Category B off; Category C denied; unregistered types denied; requests classified by content (catches disguised labels); denial happens before any retrieval or model call (D-01 to D-03, IMP-05) | `backend/app/modules/assistant/drafting/registry.py` `classify()` | Built. The deny-word lists need HR/Legal review. |
| Effective policy: deny overrides allow, HR only (IMP-02) | `drafting/policy.py` | Built |
| Jurisdiction comes from the employing entity plus work country on the employee record. A missing, incomplete or cross-border record returns `JURISDICTION_UNRESOLVED`. UI locale and IP are never used (D-04) | `adapters/zoiko_hr/draft_facts.py` `resolve_jurisdiction()` (re-exported by `drafting/facts.py`) | Built. Cross-border is always blocked, not resolved. |
| Verified facts only, from the employee, offboarding case and employer entity. Pay is never read. A missing fact blocks before the model (D-05) | `adapters/zoiko_hr/draft_facts.py` `for_subject()` | Built |
| Bounded generation: the model writes named slots only and never receives the employee's facts. Fixed JSON schema. Rejects unknown fields and slots, invented citations, markup, money amounts, dates the requester did not give, Category B/C content, and protected traits in job descriptions. Policy summaries and FAQs must cite approved excerpts (D-07, IMP-06) | `drafting/content.py` `build_messages()`, `validate()`, `check_text()` | Built |
| Deterministic, escaped renderer. The label is at the top and bottom of every preview. The preview is served with a sandbox CSP and no-store (D-08) | `content.render()`, `GET /assistant/drafts/{id}/preview`, `SandboxedHtmlPreview` | Built |
| State machine owned by the server (D-09, IMP-07) | `drafting/states.py`; every change goes through `service._move()` | Built |
| Independent review: neither the requester nor the editor of the current revision can approve. Approval is bound to the revision id and the content hash (D-10) | `service.decide()` | Built |
| Optional Legal review step (IMP-07 "required Legal/HR approval chain", D-10): an organization admin picks the Category A types that need it and names the Legal reviewers (active HR admins or organization admins). Such a draft is approved only after two approvals of the same revision by two different people, one of them a Legal reviewer; the requester and last editor still cannot approve; a rejection ends it; an edit supersedes both approvals; the handoff re-checks it (Legal review added after approval blocks the handoff). With no reviewer named, it cannot complete. Each decision records its stage (`review` / `legal`). | `drafting/legal_review.py`, `service.decide()`, `GET/PUT /assistant/drafts/review-settings`, AI Drafts page "Review settings" (organization admins); settings in `organization_configs` (`copilot.legal_review_types`, `copilot.legal_reviewers`); column `chat_draft_decisions.review_stage` (migration `f5b7d9e1a3c6`) | Built. Which types need it, and who reviews, is the organization's decision. |
| Immutable revisions: an edit adds a revision and supersedes earlier decisions, including approvals. Facts cannot be edited. Manifest hash and preview hash are stored separately and re-verified on every read for review or handoff (D-11) | `service.edit()`, `_add_revision()`, `revision_manifest()` | Built |
| ETag / If-Match: 428 when missing, 412 when stale. Idempotency-Key scoped to tenant + requester with a request hash: the same request returns the same draft; different content returns 409. A late model answer after cancel, expiry or switch-off is not committed (D-12, D-13) | `service.create()`, `_generate()`, `router.py` | Built |
| Handoff creates a request in the existing document workflow and never issues, sends or signs. It re-checks the policy, hashes, approval and current facts (a change invalidates the approval). One receipt per draft. Handoff is disabled when the type has no template in the engine (D-14) | `service.handoff()`; adapter `backend/app/modules/doc_templates/copilot_drafts.py`, which calls `doc_templates.service.generate` (full preflight, stops before ISSUED) | Built for the welcome letter (HR-ONB-007) and onboarding checklist (HR-ONB-004). HR-POST-001/002 are mapped but have no implemented template, so handoff stays disabled. Policy summary, FAQ, communication and job description have no handoff. When HR-ONB-007/-004 are not released for the employee's country, an organization admin can release the unchanged starters from the draft ("Set up onboarding documents": typed-name attestation, same records as "Set up offer letters"; `backend/app/modules/hr/onboarding_letter_setup.py`). |
| API: strict schemas (unknown fields → 422), size limits, RFC 9457 problem details with no content, no-store, non-enumerating 404 (D-15) | `drafting/router.py` | Built. Rate limits rely on the pilot concurrency limit, not a per-minute limiter. |
| Audit: metadata only (type, state, revision number, hashes, reason codes). No document text (D-16) | `service._audit()` → `chat_audit_events` | Built in the same transaction as the change. |
| Events through a transactional outbox (IMP-10, D-16): DraftRequested, DraftGenerated, DraftFailed, DraftRevisionCreated, DraftReviewSubmitted, DraftDecisionRecorded, DraftApprovalInvalidated, DraftHandoffCreated, DraftCanceled, DraftExpired, plus VoicePreferenceChanged and PolicyRevoked (a kill switch on or an opt-in off). Envelope: event_id (unique, the de-duplication key), schema_version, tenant_id, resource_ref, actor_ref or service ref, correlation_id, occurred_at UTC, resource_version, policy_decision_id (the audited decision), outcome, allow-listed attributes. No text, names or audio. Consumers read their own organization's events in order after a cursor and can replay; no consumer issues, sends or signs. Platform staff cannot read them. | `assistant/outbox.py`, `ChatOutboxEvent` (`chat_outbox_events`, migration `f5b7d9e1a3c6`, re-runnable, tenant isolation policy), `GET /assistant/admin/controls/events?after=` | Built. The existing integrations webhooks are platform-wide, so Copilot events are not sent to them (that would mix organizations). |
| Content encrypted at rest: the requester's text, every revision and reviewer notes | `core.crypto.fernet_for(b"zoiko-hr-copilot-draft-v1")` | Built |
| Tenant isolation | `chat_drafts`, `chat_draft_revisions`, `chat_draft_decisions` carry the same RLS policy as other tenant tables (migration `a3c5e7f9b1d4`) | Built |
| Pilot limits: 1 draft generating per user, 5 per organization, 429 with Retry-After. Drafts expire after 30 days (IMP-12) | `HR_COPILOT_DRAFT_CONCURRENT_PER_USER/_ORG`, `HR_COPILOT_DRAFT_EXPIRY_DAYS` | Built. Expiry is applied when a draft is read, and the background leader runs `drafting/jobs.py` every hour (each organization in its own tenant context). |

## Not built / open

- **Category B (offers, contracts, pay letters, statutory notices):** off by design. It needs a type-specific Legal/HR clearance, approved templates and jurisdiction packs.
- **Reviewed AI text in the issued document:** the handoff passes the reviewed text as `ai_draft.<slot>` fields. A template shows it only after Legal releases a variant that uses those fields. Until then the engine's approved template text is used, and the receipt says `narrative_included: false`.
- **Templates for experience letters and employment verification** (HR-POST-001/002): not implemented in the engine, so handoff is disabled for them.
- **Locales:** English (Wave 0) only.
- **Configurable Legal review step and reviewer policy per type:** single independent HR reviewer for now.
- **Legal sign-off dataset** (type × jurisdiction × language): HR/Legal to supply.
- **Load/soak targets and cost ceiling (IMP-12):** QA/SRE.

## Tests

- `backend/tests/test_copilot_drafting.py`: registry (A/B/C, unknown types, disguised requests, ordinary wording), state machine, policy defaults, switches and roles.
- `backend/tests/test_copilot_drafting_workflow.py`: facts and jurisdiction, minimal model input, bad-output cases, citations, prompt injection, full path, separation of duties, revisions and approval invalidation, locked fields, ETags, idempotency, late answer after cancel or switch-off, concurrency, expiry, handoff disabled, fact change at handoff, tamper detection, deterministic rendering, API (problem details, no-store, sandboxed preview, input validation, non-enumerating 404, role and switch refusals).
- `backend/tests/test_copilot_legal_review.py`: two approvals by two people with one Legal reviewer, either order, requester cannot be the Legal reviewer, no reviewer named blocks, rejection and edits, handoff re-check, settings admin-only and validated, a reviewer who lost the HR role no longer counts.
- `backend/tests/test_copilot_outbox.py`: every draft change, voice choice and revocation publishes one event in the same transaction (none on rollback), the envelope, metadata only, unknown events refused, cursor reads and replay per organization, own admins only (not employees, not platform staff).
- `backend/tests/doc_templates/test_dt_copilot_drafts.py`: handoff into the real document engine (an unissued document, linked to the draft, created once; disabled without a template).
- `backend/tests/test_copilot_chat_drafting.py`: chat routing, HR prepares from chat (link only, no text), employees and organizations with drafting off refused, Category B and pay refused before the model, missing facts named, unknown / ambiguous / other-organization names, idempotent per turn.
- `backend/tests/test_copilot_drafting_jobs.py`: the expiry job expires overdue drafts in every organization and nothing else; it is registered with the scheduler.
- `backend/tests/doc_templates/test_dt_onboarding_setup.py`: onboarding setup is organization-admin only with the typed name, needs a legal entity, releases both templates, after which the handoff check passes; other organizations untouched.
- `frontend/__tests__/aiDrafts.test.mjs`: off state and each off reason, label, requester cannot approve, reviewer approves the exact revision, handoff only when available, deep link, onboarding setup for admins and HR admins.
- `frontend/__tests__/assistantRouteActions.test.mjs`: the chat link to a draft.
