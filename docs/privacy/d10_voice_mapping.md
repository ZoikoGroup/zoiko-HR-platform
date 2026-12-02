# D10 voice: mapping to the code and evidence

Controlling documents: Engineering Directive ZHR-AI-DEC-009-010 v1.0 (pp. 2-4), Implementation spec ZHR-AI-IMP-002
(IMP-02, 03, 04, 08), Assurance ZHR-AI-QA-003 (V-01 to V-16). These are a build baseline, not a release authorization.
Owner sign-offs (Legal/Privacy for the wording and processing path, Security, QA browser matrix) are still pending.

## Decisions as built

| Directive | Code | Status |
|---|---|---|
| D10(a) notice wording, per mode, versioned | `backend/app/modules/assistant/voice_policy.py` `NOTICES` (`voice-input-local-en-1`, `read-aloud-local-en-1`), shown by `VoiceConsentPanel.jsx` from the server copy | Built. Remote-speech notice not built (remote mode does not exist). |
| Acknowledgment, not blanket consent | `voice_policy.record()`: `voice_acknowledgment_recorded` audit event with mode, notice version, locale, choice (accepted / declined / revoked), processing mode. No audio, no transcript. Stale version refused (409); a new version requires a new acknowledgment; M4 yes/no consents do not carry over. | Built |
| D10(b) on-device speech only, no remote fallback | `useVoice.js`: `SpeechRecognition.available({langs, processLocally: true})` must say `available`; `rec.processLocally = true` must stick, otherwise dictation is refused. `downloadable` packs install only after the person chooses Install. Read aloud uses only a `localService === true` voice; none means no read aloud. | Built. Needs the browser/OS/locale matrix (V-02 to V-06). |
| D10(c) off by default, separate opt-ins | `ControlType.VOICE_INPUT_ENABLED` / `VOICE_PLAYBACK_ENABLED` (migration `f2b4d6e8a0c3`), organization-level only; no row = off. `VOICE_KILL_SWITCH` (organization or platform-wide) overrides both. Admin: Copilot controls page. | Built |
| D10(d) capability-based support | Mic shown only when the organization enabled input AND the browser offers the on-device API; read aloud only with an on-device voice. No browser is named or promised. | Built |
| Session: one dictation, `continuous = false`, no auto-send, 60 s cap | `useVoiceInput`: states idle / checking / needs-download / downloading / starting / listening / stopping; "listening" only after the browser's `audiostart`; Stop keeps words, Cancel restores the text typed before; late callbacks ignored (session counter); aborted on tab hide, page hide, unmount, Send, policy switch-off. | Built |
| Read aloud: explicit per answer, no autoplay, restricted answers silent | Auto read-aloud of voice turns removed. `TurnResponse.read_aloud_allowed` (server): allow list of general intents only; personal records, team/people data, uploaded documents, restricted requests and the pay and benefits policy domain are never read aloud. Mic and playback never run together. | Built |
| Policy propagation | Capabilities re-fetched on window focus and every 60 s while a mode is enabled; a switch-off stops dictation and playback at once. Accepting is refused server-side (403) when the mode is off. | Built (lease is the 60 s refresh, not a signed lease) |

## Not built / open

- Remote speech (STT or TTS): deliberately absent. Needs a separate approved provider decision.
- Locales other than English for the notices: Wave 0 English only; notice `locale` is `en`.
- Browser/OS/locale certification records (V-02 to V-06, V-16): QA to produce; until then pilot tenants only.
- Cross-tab lock for the microphone (V-14): not built; each tab is independent.
- Network-level proof of no audio egress (V-04): needs QA's instrumented run; the code never requests or uploads audio.

## Tests
- `backend/tests/test_copilot_voice.py`: defaults off, per-mode enablement, switch overrides, platform row cannot enable,
  acknowledgment evidence and revocation, stale/new notice versions, M4 consent not carried over, notice wording,
  read-aloud allow list, personal answers marked silent, no audio column anywhere.
- `frontend/__tests__/assistantVoice.test.mjs`: on-device requirement and refusal, no recognizer without on-device
  support, install only on choice, Cancel discards and ignores late results, 60 s cap, on-device voice selection,
  mic indicator states.
