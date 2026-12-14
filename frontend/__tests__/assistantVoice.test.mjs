/** D10 voice: speech input records one dictation and has it transcribed (cloud, no stored audio); the words land in the
 * box (never sent on their own), Cancel uploads nothing and restores what was typed, a silent recording is not
 * uploaded, late results are ignored, the session limit stops recording, read aloud uses an on-device voice only, and
 * the mic is absent when speech input is not offered. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const h = React.createElement;
afterEach(() => cleanup());

// A microphone and recorder stand-in: the test says whether access is allowed and how loud the room is.
const mic = { allow: true, level: 0.2, tracksStopped: 0 };
class FakeRecorder {
  static last = null;
  static isTypeSupported(t) { return t === "audio/webm;codecs=opus"; }
  constructor(stream, opts) { FakeRecorder.last = this; this.stream = stream; this.mimeType = opts?.mimeType || ""; this.state = "inactive"; }
  start() { this.state = "recording"; this.onstart?.(); this.ondataavailable?.({ data: new Blob(["voice-bytes"], { type: this.mimeType }) }); }
  stop() { this.state = "inactive"; Promise.resolve().then(() => this.onstop?.()); }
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

function Harness({ onText, transcribe, sessionLimitSeconds = 120 }) {
  const voice = useVoiceInput({ onText, transcribe, sessionLimitSeconds });
  return h("div", null,
    h("button", { onClick: () => voice.start("Book") }, "mic"),
    h("button", { onClick: voice.stop }, "stop"),
    h("button", { onClick: voice.cancel }, "cancel"),
    h("span", { "data-testid": "state" }, voice.status),
    h("span", { "data-testid": "error" }, voice.error || ""));
}

const wait = (ms) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const state = () => screen.getByTestId("state").textContent;

function setup({ text = "two days of sick leave", fail = null, slow = 0 } = {}) {
  mic.allow = true; mic.level = 0.2; mic.tracksStopped = 0; FakeRecorder.last = null;
  const seen = [];
  const uploads = [];
  const transcribe = async (blob, lang) => {
    uploads.push({ type: blob.type, lang });
    if (slow) await new Promise((r) => setTimeout(r, slow));
    if (fail) throw fail;
    return { text };
  };
  render(h(Harness, { onText: (t, info) => seen.push([t, info.cancelled]), transcribe }));
  return { seen, uploads };
}

test("answers are read as plain words, not markdown", () => {
  assert.equal(
    speakableText("**Onboarding**: 2 new hires\n- Open [Onboarding](/x) → Cases"),
    "Onboarding: 2 new hires\nOpen Onboarding, then Cases",
  );
});

test("a dictation is recorded, transcribed once and put in the box after what was typed; nothing is sent", async () => {
  const { seen, uploads } = setup();
  fireEvent.click(screen.getByText("mic"));
  await wait(700);
  assert.equal(state(), "listening");                                     // only once the recorder started
  fireEvent.click(screen.getByText("stop"));
  await wait(20);
  assert.equal(screen.getByTestId("error").textContent, "");
  assert.equal(uploads.length, 1);
  assert.equal(uploads[0].type, "audio/webm;codecs=opus");
  assert.deepEqual(seen, [["Book two days of sick leave", false]]);
  assert.equal(state(), "idle");
  assert.ok(mic.tracksStopped >= 1);                                       // the microphone is released
});

test("Cancel uploads nothing and restores what was typed before", async () => {
  const { seen, uploads } = setup();
  fireEvent.click(screen.getByText("mic"));
  await wait(300);
  fireEvent.click(screen.getByText("cancel"));
  await wait(20);
  assert.equal(uploads.length, 0);
  assert.deepEqual(seen, [["Book", true]]);
  assert.equal(state(), "idle");
  assert.ok(mic.tracksStopped >= 1);
});

test("a silent recording is not uploaded and the person is told", async () => {
  const { seen, uploads } = setup();
  mic.level = 0;
  fireEvent.click(screen.getByText("mic"));
  await wait(500);
  fireEvent.click(screen.getByText("stop"));
  await wait(20);
  assert.equal(uploads.length, 0);
  assert.deepEqual(seen, []);
  assert.match(screen.getByTestId("error").textContent, /didn't hear anything/);
});

test("text that arrives after Cancel is ignored", async () => {
  const { seen, uploads } = setup({ slow: 80 });
  fireEvent.click(screen.getByText("mic"));
  await wait(700);
  fireEvent.click(screen.getByText("stop"));
  await wait(10);
  assert.equal(state(), "transcribing");
  fireEvent.click(screen.getByText("cancel"));
  await wait(120);
  assert.equal(uploads.length, 1);
  assert.deepEqual(seen, [["Book", true]]);                               // the late words never reach the box
});

test("the server's reason is shown when transcription fails, and the typed text stays", async () => {
  const { seen } = setup({ fail: Object.assign(new Error("Speech recognition is not available right now. Please try again or type."), { status: 503 }) });
  fireEvent.click(screen.getByText("mic"));
  await wait(700);
  fireEvent.click(screen.getByText("stop"));
  await wait(20);
  assert.deepEqual(seen, []);
  assert.match(screen.getByTestId("error").textContent, /not available right now/);
});

test("a blocked microphone says how to allow it", async () => {
  setup();
  mic.allow = false;
  fireEvent.click(screen.getByText("mic"));
  await wait(20);
  assert.match(screen.getByTestId("error").textContent, /Microphone access is blocked/);
  assert.equal(state(), "idle");
});

test("a dictation stops at the session limit and is transcribed", async () => {
  mic.allow = true; mic.level = 0.2;
  const seen = [];
  render(h(Harness, { onText: (t) => seen.push(t), transcribe: async () => ({ text: "hello" }), sessionLimitSeconds: 0.8 }));
  fireEvent.click(screen.getByText("mic"));
  await wait(1100);
  assert.deepEqual(seen, ["Book hello"]);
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

test("the mic shows only when speech input is offered, with a timer while recording and a spinner while transcribing", () => {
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
  assert.match(screen.getByRole("status").textContent, /Recording 1:15/);
  fireEvent.click(screen.getByText("Cancel"));
  assert.equal(cancelled, 1);
  assert.ok(screen.getByLabelText("Stop dictation"));
  rerender(h(Composer, { ...base, voice: { ...voice, status: "transcribing", active: true } }));
  assert.match(screen.getByRole("status").textContent, /Turning your speech into text/);
  assert.equal(screen.getByLabelText("Stop dictation").disabled, true);
});
