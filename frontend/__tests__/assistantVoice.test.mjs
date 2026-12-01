/** M4 voice: speech lands in the message box to check (never sent on its own), the mic shows when it is listening,
 * answers are read aloud as plain words, and voice is absent when the organization turned it off. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

const h = React.createElement;
afterEach(() => cleanup());

// A browser speech service stand-in: the test says what was "heard".
class FakeRecognition {
  static last = null;
  constructor() { FakeRecognition.last = this; }
  start() { this.started = true; }
  stop() { this.onend?.(); }
  abort() { this.onend?.(); }
  hear(...phrases) {
    this.onresult?.({ results: phrases.map((p) => [{ transcript: p }]) });
  }
}
window.webkitSpeechRecognition = FakeRecognition;

const { speakableText, useVoiceInput } = await import("../src/modules/shared-layers/assistant/useVoice.js");
const { default: Composer } = await import("../src/modules/shared-layers/assistant/Composer.jsx");

test("answers are read as plain words, not markdown", () => {
  assert.equal(
    speakableText("**Onboarding**: 2 new hires\n- Open [Onboarding](/x) → Cases"),
    "Onboarding: 2 new hires\nOpen Onboarding, then Cases",
  );
});

test("what is heard goes into the box after what was typed, and nothing is sent", async () => {
  let text = "";
  let sent = false;
  function Harness() {
    const voice = useVoiceInput({ onText: (t) => { text = t; } });
    return h("div", null,
      h("button", { onClick: () => voice.start("Book") }, "mic"),
      h("span", { "data-testid": "state" }, voice.listening ? "listening" : "idle"),
      h("button", { onClick: () => { sent = true; } }, "send"));
  }
  render(h(Harness));
  fireEvent.click(screen.getByText("mic"));
  assert.equal(screen.getByTestId("state").textContent, "listening");
  await act(async () => FakeRecognition.last.hear("annual leave ", "on 5 December"));
  assert.equal(text, "Book annual leave on 5 December");
  await act(async () => FakeRecognition.last.stop());
  assert.equal(screen.getByTestId("state").textContent, "idle");
  assert.equal(sent, false);
});

test("the mic shows only when voice is offered, and says when it is listening", () => {
  const base = { value: "", onChange: () => {}, onSubmit: () => {} };
  const { rerender } = render(h(Composer, base));
  assert.equal(screen.queryByLabelText("Speak your question"), null);

  let toggled = 0;
  rerender(h(Composer, { ...base, voice: { listening: false, onToggle: () => { toggled += 1; } } }));
  fireEvent.click(screen.getByLabelText("Speak your question"));
  assert.equal(toggled, 1);

  rerender(h(Composer, { ...base, voice: { listening: true, onToggle: () => {} } }));
  assert.ok(screen.getByLabelText("Stop listening"));
  assert.match(screen.getByRole("status").textContent, /Listening/);
});
