/** D10 voice: on-device only (no cloud fallback), dictation lands in the box (never sent on its own), Cancel discards
 * only this dictation, the session limit stops it, read aloud uses an on-device voice only, and the mic is absent when
 * speech input is not offered. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const h = React.createElement;
afterEach(() => cleanup());

// A browser speech service stand-in: the test says whether on-device recognition is available and what was "heard".
class FakeRecognition {
  static last = null;
  static local = "available";
  static acceptsLocal = true;
  static installed = false;
  static async available({ processLocally }) { return processLocally ? FakeRecognition.local : "available"; }
  static async install() { FakeRecognition.installed = true; FakeRecognition.local = "available"; return true; }
  constructor() { FakeRecognition.last = this; this._local = false; }
  get processLocally() { return this._local; }
  set processLocally(v) { this._local = FakeRecognition.acceptsLocal ? v : false; }
  start() { this.started = true; }
  stop() { this.stopped = true; this.onend?.(); }
  abort() { this.aborted = true; this.onend?.(); }
  audioStarts() { this.onaudiostart?.(); }
  hear(...phrases) { this.onresult?.({ results: phrases.map((p) => [{ transcript: p }]) }); }
}
window.webkitSpeechRecognition = FakeRecognition;
window.isSecureContext = true;

const { speakableText, useVoiceInput, localVoiceFor, checkLocalRecognition } = await import("../src/modules/shared-layers/assistant/useVoice.js");
const { default: Composer } = await import("../src/modules/shared-layers/assistant/Composer.jsx");

function reset() {
  FakeRecognition.last = null;
  FakeRecognition.local = "available";
  FakeRecognition.acceptsLocal = true;
  FakeRecognition.installed = false;
}

function Harness({ onText, sessionLimitSeconds }) {
  const voice = useVoiceInput({ onText, sessionLimitSeconds });
  return h("div", null,
    h("button", { onClick: () => voice.start("Book") }, "mic"),
    h("button", { onClick: voice.stop }, "stop"),
    h("button", { onClick: voice.cancel }, "cancel"),
    h("button", { onClick: voice.installAndStart }, "install"),
    h("span", { "data-testid": "state" }, voice.status),
    h("span", { "data-testid": "error" }, voice.error || ""));
}

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

test("answers are read as plain words, not markdown", () => {
  assert.equal(
    speakableText("**Onboarding**: 2 new hires\n- Open [Onboarding](/x) → Cases"),
    "Onboarding: 2 new hires\nOpen Onboarding, then Cases",
  );
});

test("recognition runs on the device; the mic shows as on only after the browser confirms capture; nothing is sent", async () => {
  reset();
  let text = "";
  render(h(Harness, { onText: (t) => { text = t; } }));
  fireEvent.click(screen.getByText("mic"));
  await flush();
  assert.equal(FakeRecognition.last.processLocally, true);
  assert.equal(FakeRecognition.last.continuous, false);
  assert.equal(screen.getByTestId("state").textContent, "starting");
  await act(async () => FakeRecognition.last.audioStarts());
  assert.equal(screen.getByTestId("state").textContent, "listening");
  await act(async () => FakeRecognition.last.hear("annual leave ", "on 5 December"));
  assert.equal(text, "Book annual leave on 5 December");
  fireEvent.click(screen.getByText("stop"));
  assert.equal(screen.getByTestId("state").textContent, "idle");
  assert.equal(text, "Book annual leave on 5 December");          // Stop keeps the words; the person presses Send
});

test("no on-device recognition means no dictation at all - never the browser's cloud service", async () => {
  reset();
  FakeRecognition.local = "unavailable";
  render(h(Harness, { onText: () => {} }));
  fireEvent.click(screen.getByText("mic"));
  await flush();
  assert.equal(FakeRecognition.last, null);                       // no recognizer was ever created
  assert.equal(screen.getByTestId("state").textContent, "idle");
  assert.match(screen.getByTestId("error").textContent, /keep typing/);
});

test("a browser that will not promise on-device processing is refused, not used", async () => {
  reset();
  FakeRecognition.acceptsLocal = false;
  render(h(Harness, { onText: () => {} }));
  fireEvent.click(screen.getByText("mic"));
  await flush();
  assert.equal(FakeRecognition.last.started, undefined);           // created to ask, never started
  assert.match(screen.getByTestId("error").textContent, /on-device/);
});

test("the language pack is installed only when the person chooses to", async () => {
  reset();
  FakeRecognition.local = "downloadable";
  render(h(Harness, { onText: () => {} }));
  fireEvent.click(screen.getByText("mic"));
  await flush();
  assert.equal(screen.getByTestId("state").textContent, "needs-download");
  assert.equal(FakeRecognition.installed, false);
  fireEvent.click(screen.getByText("install"));
  await flush();
  assert.equal(FakeRecognition.installed, true);
  assert.equal(FakeRecognition.last.processLocally, true);
});

test("Cancel discards this dictation and restores what was typed; late results are ignored", async () => {
  reset();
  let text = "";
  render(h(Harness, { onText: (t) => { text = t; } }));
  fireEvent.click(screen.getByText("mic"));
  await flush();
  const rec = FakeRecognition.last;
  await act(async () => rec.hear("sick leave tomorrow"));
  assert.equal(text, "Book sick leave tomorrow");
  fireEvent.click(screen.getByText("cancel"));
  assert.equal(text, "Book");
  await act(async () => rec.hear("late words"));
  assert.equal(text, "Book");
});

test("a dictation stops at the session limit", async () => {
  reset();
  render(h(Harness, { onText: () => {}, sessionLimitSeconds: 0.01 }));
  fireEvent.click(screen.getByText("mic"));
  await flush();
  await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
  assert.equal(FakeRecognition.last.stopped, true);
  assert.equal(screen.getByTestId("state").textContent, "idle");
});

test("read aloud picks an on-device voice only, never a remote one", () => {
  const remote = { lang: "en-GB", localService: false, name: "Cloud" };
  const localUs = { lang: "en-US", localService: true, name: "Device US" };
  const localGb = { lang: "en-GB", localService: true, name: "Device GB" };
  assert.equal(localVoiceFor([remote, localUs, localGb], "en-GB"), localGb);
  assert.equal(localVoiceFor([remote, localUs], "en-GB"), localUs);   // same language, on the device
  assert.equal(localVoiceFor([remote], "en-GB"), null);              // only a remote voice: no read aloud
});

test("without the on-device API, recognition reports unsupported", async () => {
  const saved = FakeRecognition.available;
  delete FakeRecognition.available;
  try {
    const mod = await import(`../src/modules/shared-layers/assistant/useVoice.js?nolocal=${Date.now()}`);
    assert.equal(await mod.checkLocalRecognition("en-GB"), "unsupported");
  } finally {
    FakeRecognition.available = saved;
  }
  assert.equal(await checkLocalRecognition("en-GB"), "available");
});

test("the mic shows only when speech input is offered, and says when it is actually on", () => {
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
  rerender(h(Composer, { ...base, voice: { ...voice, status: "listening", listening: true, active: true } }));
  assert.match(screen.getByRole("status").textContent, /Microphone on \(on-device\)/);
  fireEvent.click(screen.getByText("Cancel"));
  assert.equal(cancelled, 1);
  assert.ok(screen.getByLabelText("Stop dictation"));
});
