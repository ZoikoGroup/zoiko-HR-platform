/** D10 voice: live dictation. Each phrase (cut at a pause) is transcribed on its own and its words appear in the box
 * while the person is still talking; phrases keep their order and carry the words before them as context. Nothing is
 * sent to the chat on its own, Cancel removes the dictated words and restores what was typed, silent stretches are not
 * uploaded, late results are ignored, the session limit stops recording, read aloud uses an on-device voice only, and
 * the mic is absent when speech input is not offered. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const h = React.createElement;
afterEach(() => cleanup());

// A microphone and recorder stand-in: the test sets whether access is allowed and how loud the room is right now.
const mic = { allow: true, level: 0.2, tracksStopped: 0 };
class FakeRecorder {
  static isTypeSupported(t) { return t === "audio/webm;codecs=opus"; }
  constructor(stream, opts) { this.stream = stream; this.mimeType = opts?.mimeType || ""; this.state = "inactive"; }
  start() { this.state = "recording"; this.onstart?.(); this.ondataavailable?.({ data: new Blob(["voice-bytes"], { type: this.mimeType }) }); }
  stop() { if (this.state === "inactive") return; this.state = "inactive"; Promise.resolve().then(() => this.onstop?.()); }
}
class FakeAudioContext {
  createAnalyser() { return { fftSize: 1024, getFloatTimeDomainData(buf) { buf.fill(mic.level); } }; }
  createMediaStreamSource() { return { connect() {} }; }
  close() {}
}
window.MediaRecorder = FakeRecorder;
window.AudioContext = FakeAudioContext;
window.isSecureContext = true;
Object.defineProperty(navigator, "mediaDevices", {
  configurable: true,
  value: {
    async getUserMedia() {
      if (!mic.allow) { const e = new Error("blocked"); e.name = "NotAllowedError"; throw e; }
      return { getTracks: () => [{ stop: () => { mic.tracksStopped += 1; } }] };
    },
  },
});

const { speakableText, useVoiceInput, localVoiceFor, recordingType } = await import("../src/modules/shared-layers/assistant/useVoice.js");
const { default: Composer } = await import("../src/modules/shared-layers/assistant/Composer.jsx");

function Harness({ onText, transcribe, sessionLimitSeconds = 120, lockMic }) {
  const voice = useVoiceInput({ onText, transcribe, sessionLimitSeconds, ...(lockMic ? { lockMic } : {}) });
  return h("div", null,
    h("button", { onClick: () => voice.start("Book") }, "mic"),
    h("button", { onClick: voice.stop }, "stop"),
    h("button", { onClick: voice.cancel }, "cancel"),
    h("span", { "data-testid": "state" }, voice.status),
    h("span", { "data-testid": "error" }, voice.error || ""));
}

const wait = (ms) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const state = () => screen.getByTestId("state").textContent;
const error = () => screen.getByTestId("error").textContent;

/** `replies` are returned in order, one per uploaded phrase (a function may throw). */
function setup({ replies = ["two days of sick leave"], slow = 0, sessionLimitSeconds = 120, lockMic } = {}) {
  mic.allow = true; mic.level = 0.2; mic.tracksStopped = 0;
  const seen = [];
  const uploads = [];
  const transcribe = async (blob, lang, signal, context) => {
    const i = uploads.length;
    uploads.push({ type: blob.type, context });
    if (slow) await new Promise((r) => setTimeout(r, slow));
    const reply = replies[Math.min(i, replies.length - 1)];
    if (typeof reply === "function") return reply();
    return { text: reply };
  };
  render(h(Harness, { onText: (t, info) => seen.push([t, info.cancelled]), transcribe, sessionLimitSeconds, lockMic }));
  return { seen, uploads };
}

test("answers are read as plain words, not markdown", () => {
  assert.equal(
    speakableText("**Onboarding**: 2 new hires\n- Open [Onboarding](/x) → Cases"),
    "Onboarding: 2 new hires\nOpen Onboarding, then Cases",
  );
});

test("words appear in the box at each pause while still listening, in order, with the earlier words as context", async () => {
  const { seen, uploads } = setup({ replies: ["Book two days", "of sick leave."] });
  fireEvent.click(screen.getByText("mic"));
  await wait(700);                                   // speaking
  mic.level = 0;
  await wait(1000);                                  // a pause: the first phrase is sent
  assert.equal(state(), "listening");                // still listening
  assert.equal(uploads.length, 1);
  assert.deepEqual(seen, [["Book Book two days", false]]);
  mic.level = 0.2;
  await wait(700);                                   // speaking again
  fireEvent.click(screen.getByText("stop"));
  await wait(50);
  assert.equal(uploads.length, 2);
  assert.equal(uploads[0].type, "audio/webm;codecs=opus");
  assert.equal(uploads[1].context, "Book two days");
  assert.deepEqual(seen.at(-1), ["Book Book two days of sick leave.", false]);
  assert.equal(state(), "idle");
  assert.equal(error(), "");
  assert.ok(mic.tracksStopped >= 1);                 // the microphone is released
});

test("Cancel removes the dictated words, restores what was typed and ignores later results", async () => {
  const { seen, uploads } = setup({ replies: ["first phrase", "second phrase"], slow: 80 });
  fireEvent.click(screen.getByText("mic"));
  await wait(700);
  mic.level = 0;
  await wait(1000);                                  // first phrase arrives
  mic.level = 0.2;
  await wait(700);
  fireEvent.click(screen.getByText("stop"));         // second phrase is in flight...
  await wait(10);
  assert.equal(state(), "transcribing");
  fireEvent.click(screen.getByText("cancel"));
  await wait(150);
  assert.equal(uploads.length, 2);
  assert.deepEqual(seen, [["Book first phrase", false], ["Book", true]]);   // ...and never reaches the box
  assert.equal(state(), "idle");
});

test("a dictation with no speech uploads nothing and says so", async () => {
  const { seen, uploads } = setup();
  mic.level = 0;
  fireEvent.click(screen.getByText("mic"));
  await wait(800);
  fireEvent.click(screen.getByText("stop"));
  await wait(30);
  assert.equal(uploads.length, 0);
  assert.deepEqual(seen, []);
  assert.match(error(), /didn't hear anything/);
});

test("a phrase with no words is skipped and dictation carries on", async () => {
  const noSpeech = () => { throw Object.assign(new Error("no speech"), { data: { code: "NO_SPEECH" } }); };
  const { seen } = setup({ replies: [noSpeech, "hello"] });
  fireEvent.click(screen.getByText("mic"));
  await wait(700);
  mic.level = 0;
  await wait(1000);
  assert.equal(state(), "listening");
  mic.level = 0.2;
  await wait(700);
  fireEvent.click(screen.getByText("stop"));
  await wait(50);
  assert.deepEqual(seen, [["Book hello", false]]);
  assert.equal(error(), "");
});

test("a server refusal ends the dictation with its reason and keeps the words already in the box", async () => {
  const outage = () => { throw Object.assign(new Error("Speech recognition is not available right now. Please try again or type."), { status: 503 }); };
  const { seen } = setup({ replies: ["first phrase", outage] });
  fireEvent.click(screen.getByText("mic"));
  await wait(700);
  mic.level = 0;
  await wait(1000);
  mic.level = 0.2;
  await wait(700);
  mic.level = 0;
  await wait(1000);
  assert.equal(state(), "idle");
  assert.deepEqual(seen, [["Book first phrase", false]]);
  assert.match(error(), /not available right now/);
});

test("a blocked microphone says how to allow it", async () => {
  setup();
  mic.allow = false;
  fireEvent.click(screen.getByText("mic"));
  await wait(20);
  assert.match(error(), /Microphone access is blocked/);
  assert.equal(state(), "idle");
});

test("a dictation stops at the session limit and its last phrase is added", async () => {
  const { seen } = setup({ replies: ["hello"], sessionLimitSeconds: 0.8 });
  fireEvent.click(screen.getByText("mic"));
  await wait(1100);
  assert.deepEqual(seen, [["Book hello", false]]);
  assert.equal(state(), "idle");
});

test("the recorder uses Opus in WebM when the browser offers it", () => {
  assert.equal(recordingType(), "audio/webm;codecs=opus");
});

test("read aloud picks an on-device voice only, never a remote one", () => {
  const remote = { lang: "en-GB", localService: false, name: "Cloud" };
  const localUs = { lang: "en-US", localService: true, name: "Device US" };
  const localGb = { lang: "en-GB", localService: true, name: "Device GB" };
  assert.equal(localVoiceFor([remote, localUs, localGb], "en-GB"), localGb);
  assert.equal(localVoiceFor([remote, localUs], "en-GB"), localUs);
  assert.equal(localVoiceFor([remote], "en-GB"), null);
});

test("the mic shows only when speech input is offered, with a timer while listening and a spinner at the end", () => {
  const base = { value: "", onChange: () => {}, onSubmit: () => {} };
  const { rerender } = render(h(Composer, base));
  assert.equal(screen.queryByLabelText("Dictate your question"), null);

  let toggled = 0;
  let cancelled = 0;
  const voice = { status: "idle", listening: false, active: false, onToggle: () => { toggled += 1; }, onCancel: () => { cancelled += 1; } };
  rerender(h(Composer, { ...base, voice }));
  fireEvent.click(screen.getByLabelText("Dictate your question"));
  assert.equal(toggled, 1);

  rerender(h(Composer, { ...base, voice: { ...voice, status: "starting", active: true } }));
  assert.match(screen.getByRole("status").textContent, /Starting the microphone/);
  rerender(h(Composer, { ...base, voice: { ...voice, status: "listening", listening: true, active: true, level: 0.5, elapsed: 75 } }));
  assert.match(screen.getByRole("status").textContent, /Listening 1:15/);
  fireEvent.click(screen.getByText("Cancel"));
  assert.equal(cancelled, 1);
  assert.ok(screen.getByLabelText("Stop dictation"));
  rerender(h(Composer, { ...base, voice: { ...voice, status: "transcribing", active: true } }));
  assert.match(screen.getByRole("status").textContent, /Adding your last words/);
  assert.equal(screen.getByLabelText("Stop dictation").disabled, true);
});

// ── V-14: one dictation at a time across tabs ──────────────────────────────────────────────────────────────────────
const { acquireMicLock, LOCK_NAME } = await import("../src/modules/shared-layers/assistant/micLock.js");

function countingLock({ free = true } = {}) {
  const lock = { held: 0, taken: 0 };
  lock.fn = async () => {
    if (!free || lock.held) return null;
    lock.held += 1; lock.taken += 1;
    let done = false;
    return () => { if (!done) { done = true; lock.held -= 1; } };
  };
  return lock;
}

test("V-14: when another tab is dictating, the mic says so, records nothing and typing goes on", async () => {
  const lock = countingLock({ free: false });
  const { uploads } = setup({ lockMic: lock.fn });
  fireEvent.click(screen.getByText("mic"));
  await wait(50);
  assert.match(error(), /already on in another Zoiko HR tab/);
  assert.equal(state(), "idle");
  assert.equal(mic.tracksStopped, 0);                 // the microphone was never opened
  assert.equal(uploads.length, 0);
});

test("V-14: the lock is held while dictating and released by Stop, Cancel and a blocked microphone", async () => {
  const lock = countingLock();
  setup({ replies: ["hello"], lockMic: lock.fn });
  fireEvent.click(screen.getByText("mic"));
  await wait(700);
  assert.equal(lock.held, 1);
  fireEvent.click(screen.getByText("stop"));
  await wait(100);
  assert.equal(state(), "idle");
  assert.equal(lock.held, 0);

  fireEvent.click(screen.getByText("mic"));
  await wait(300);
  assert.equal(lock.held, 1);
  fireEvent.click(screen.getByText("cancel"));
  await wait(20);
  assert.equal(lock.held, 0);

  mic.allow = false;
  fireEvent.click(screen.getByText("mic"));
  await wait(20);
  assert.match(error(), /Microphone access is blocked/);
  assert.equal(lock.held, 0);
  assert.equal(lock.taken, 3);
});

test("V-14: unmounting the assistant mid-dictation releases the lock", async () => {
  const lock = countingLock();
  setup({ lockMic: lock.fn });
  fireEvent.click(screen.getByText("mic"));
  await wait(300);
  assert.equal(lock.held, 1);
  cleanup();
  assert.equal(lock.held, 0);
});

function memoryStorage() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
}

test("V-14 lock: without Web Locks a renewed lease in storage lets only one tab dictate", async () => {
  const storage = memoryStorage();
  const first = await acquireMicLock({ locks: null, storage });
  assert.equal(typeof first, "function");
  assert.equal(await acquireMicLock({ locks: null, storage }), null);   // a second tab is refused
  first();
  assert.equal(storage.getItem(LOCK_NAME), null);
  const again = await acquireMicLock({ locks: null, storage });
  assert.equal(typeof again, "function");
  again();
});

test("V-14 lock: a lease left by a closed tab lapses and can be taken", async () => {
  const storage = memoryStorage();
  storage.setItem(LOCK_NAME, JSON.stringify({ owner: "closed-tab", until: Date.now() - 1 }));
  const release = await acquireMicLock({ locks: null, storage });
  assert.equal(typeof release, "function");
  release();
});

test("V-14 lock: Web Locks are used when present, and with no way to coordinate voice is refused", async () => {
  let held = false;
  const locks = {
    request(name, opts, cb) {
      assert.equal(name, LOCK_NAME);
      assert.equal(opts.ifAvailable, true);
      if (held) return Promise.resolve(cb(null));
      held = true;
      return Promise.resolve(cb({ name })).then(() => { held = false; });
    },
  };
  const first = await acquireMicLock({ locks, storage: null });
  assert.equal(typeof first, "function");
  assert.equal(await acquireMicLock({ locks, storage: null }), null);
  first();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(held, false);
  assert.equal(await acquireMicLock({ locks: null, storage: null }), null);
});

// ── V-13: the voice lease ────────────────────────────────────────────────────────────────────────────────────────
const { useVoiceLease } = await import("../src/modules/shared-layers/assistant/useVoice.js");

function LeaseProbe({ caps }) {
  const c = useVoiceLease(caps);
  return h("span", { "data-testid": "lease" }, `${Boolean(c?.input?.enabled)}/${Boolean(c?.playback?.enabled)}`);
}
const leaseState = () => screen.getByTestId("lease").textContent;
const caps = (lease, seconds = 0.2) => ({ lease, lease_seconds: seconds, input: { enabled: true }, playback: { enabled: true } });

test("V-13: voice is on while the lease is current and switches off when it runs out without a refresh", async () => {
  const { rerender } = render(h(LeaseProbe, { caps: caps("lease-1") }));
  await wait(20);
  assert.equal(leaseState(), "true/true");
  await wait(250);                                     // no fresh answer within the lease
  assert.equal(leaseState(), "false/false");
  rerender(h(LeaseProbe, { caps: caps("lease-2") }));   // the server answers again
  await wait(20);
  assert.equal(leaseState(), "true/true");
});

test("V-13: a refresh before the lease runs out keeps voice on", async () => {
  const { rerender } = render(h(LeaseProbe, { caps: caps("a", 0.3) }));
  await wait(200);
  rerender(h(LeaseProbe, { caps: caps("b", 0.3) }));
  await wait(200);                                     // 400 ms after the first lease, 200 ms into the second
  assert.equal(leaseState(), "true/true");
});

test("V-13: an answer without a lease is treated as lapsed (deny by default)", async () => {
  render(h(LeaseProbe, { caps: { input: { enabled: true }, playback: { enabled: true } } }));
  await wait(20);
  assert.equal(leaseState(), "false/false");
});
