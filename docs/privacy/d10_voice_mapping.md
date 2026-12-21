# D10 voice: mapping to the code and evidence

Controlling documents: Engineering Directive ZHR-AI-DEC-009-010 v1.0 (pp. 2-4), Implementation spec ZHR-AI-IMP-002
(IMP-02, 03, 04, 08), Assurance ZHR-AI-QA-003 (V-01 to V-16). These are a build baseline, not a release authorization.
Owner sign-offs (Legal/Privacy for the wording and processing path, Security, QA browser matrix) are still pending.

**Change 2026-12-11 (product decision): speech input moved from on-device recognition to cloud transcription.**
The browser's on-device recognizer was too inaccurate and too unevenly available. Speech input now records one
dictation in the browser and sends it to the speech-to-text provider (Groq Whisper, `HR_STT_MODEL`, default
`whisper-large-v3`) through `POST /assistant/voice/transcriptions`. This replaces D10(b) for input only; read aloud
stays on-device. The new notice (`voice-input-cloud-en-1`) and this processing path need Legal/Privacy sign-off
before it is enabled for customer organizations. Everyone who accepted the old on-device notice must accept again.

## Decisions as built

| Directive | Code | Status |
|---|---|---|
| D10(a) notice wording, per mode, versioned | `backend/app/modules/assistant/voice_policy.py` `NOTICES` (`voice-input-cloud-en-1`, `read-aloud-local-en-1`), shown by `VoiceConsentPanel.jsx` from the server copy. The input notice says the recording is sent to the speech recognition service, is not stored by Zoiko HR, is capped at two minutes, and that Cancel discards it unsent. | Built. Wording needs Legal/Privacy sign-off. |
| Acknowledgment, not blanket consent | `voice_policy.record()`: `voice_acknowledgment_recorded` audit event with mode, notice version, locale, choice (accepted / declined / revoked), processing mode. No audio, no transcript. Stale version refused (409); a new version requires a new acknowledgment; M4 yes/no consents do not carry over. | Built |
| Speech input: cloud transcription (replaces D10(b) for input) | `useVoice.js` `useVoiceInput`: `getUserMedia` (echo cancellation, noise suppression, auto gain) + `MediaRecorder` (Opus/WebM, else MP4/OGG). Live dictation: the recording is cut at natural pauses (0.55 s of quiet, or a short dip after 8 s, at most 25 s per phrase) and each phrase is uploaded once, in order, with at most the last 200 characters already dictated in this message as the model's context (`voice_policy.prompt_for`); its words go into the box straight away. Audio is held in memory only; a phrase with no speech in it is never uploaded; Cancel removes the dictated words and drops anything still in flight. Server: `voice_policy.transcribe()` refuses when input is off (403), the notice is not accepted (409), the format is not audio (415), the recording is too long/large (413, `HR_STT_MAX_BYTES`); provider errors give 503. `llm_providers.transcribe()` is the only place the provider SDK is called. Silence hallucinations are dropped (`clean_transcript`). The audio is not written to disk or the database; the audit row (`voice_transcribed`) holds only size, seconds, model, language, latency and whether text came back, never audio or words. | Built |
| Read aloud: on-device voice only | Read aloud uses only a `localService === true` voice; none means no read aloud. | Built. Needs the browser/OS/locale matrix. |
| D10(c) off by default, separate opt-ins | `ControlType.VOICE_INPUT_ENABLED` / `VOICE_PLAYBACK_ENABLED` (migration `f2b4d6e8a0c3`), organization-level only; no row = off. `VOICE_KILL_SWITCH` (organization or platform-wide) overrides both. Admin: Copilot controls page. | Built |
| D10(d) capability-based support | Mic shown only when the organization enabled input AND the browser offers `MediaRecorder` + `getUserMedia` in a secure context; read aloud only with an on-device voice. No browser is named or promised. | Built |
| Session: one dictation, no auto-send, 120 s cap | `useVoiceInput`: states idle / starting / listening / transcribing (finishing the last phrase); "listening" only after the recorder's `start`; the words land in the box after what was typed and are never sent on their own; Cancel discards the recording (or aborts the upload) and restores the text typed before; late results ignored (session counter); aborted on tab hide, page hide, unmount, Send, policy switch-off. Cap = `min(120, HR_STT_MAX_SECONDS)` from capabilities. Rate limit 90 per minute per person (one request per phrase) plus the organization limit. | Built |
| Read aloud: explicit per answer, no autoplay, restricted answers silent | Auto read-aloud of voice turns removed. `TurnResponse.read_aloud_allowed` (server): allow list of general intents only; personal records, team/people data, uploaded documents, restricted requests and the pay and benefits policy domain are never read aloud. Mic and playback never run together. | Built |
| Policy propagation and capability lease (IMP-02, V-13) | The capabilities answer is a signed lease (HMAC over organization, person, usable modes, policy revision and expiry; `voice_policy.issue_lease`), valid 60 s, with a `policy_revision` fingerprint. The client renews it on window focus and every 30 s, and treats both modes as off once it runs out without a fresh answer (`useVoiceLease`, timed from arrival so a wrong computer clock does not matter). The transcription route refuses a missing, expired, tampered or someone else's lease (403 `LEASE_EXPIRED`) before reading the audio, on top of re-checking the live policy. A switch-off stops dictation and playback at once. Accepting is refused server-side (403) when the mode is off. | Built |
| One dictation across tabs (V-14) | `micLock.js`: Web Locks when available, otherwise a localStorage lease renewed every 2 s that lapses 6 s after a tab closes; with neither, voice is refused and typing carries on. Released by Stop, Cancel, a blocked microphone, page hide and unmount. Within one browser profile only, not system-wide. | Built |

## Not built / open

- Remote read aloud (TTS): deliberately absent.
- Provider retention for audio: to confirm in the provider account and record in `llm_dataflow.md`.
- Locales other than English for the notices: Wave 0 English only; notice `locale` is `en`.
- Browser/OS/locale certification records (V-02 to V-06, V-16): QA to produce; until then pilot tenants only.
- V-04 (no audio egress) no longer applies to input; QA should instead confirm audio goes only to the transcription route and nowhere on Cancel.

## Tests
- `backend/tests/test_copilot_voice.py`: defaults off, per-mode enablement, switch overrides, platform row cannot enable,
  acknowledgment evidence and revocation, stale/new notice versions, M4 consent not carried over, notice wording,
  read-aloud allow list, personal answers marked silent, no audio column anywhere, transcription success and audit row
  without words, refusals (off, notice, format, size), provider outage, silence clean-up, the route.
- `frontend/__tests__/assistantVoice.test.mjs`: one upload per dictation with the typed prefix kept, Cancel uploads
  nothing, silent recordings not uploaded, late results ignored, server reason shown, blocked microphone, session cap,
  Opus preference, on-device read-aloud voice selection, mic indicator states (starting, timer, transcribing).
