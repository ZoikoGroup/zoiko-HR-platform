/** Docs Setup BUG-11/12: the message under Next says the analysis is running; the running analysis shows its elapsed time
 *  and can be stopped; a stopped run offers Try again. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = async (n = 4) => { for (let i = 0; i < n; i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)); }); };

test("BUG-11: Next says the analysis is in progress (not 'Run the analysis first') and what to do after a stop", async (t) => {
  const { stepBlocker } = await import(`../src/modules/zoiko-hr/onboarding/docs-setup/DocsSetupWizard.jsx?t=${Math.random()}`);
  const files = [{ id: 1 }];
  assert.equal(stepBlocker(2, { files, status: "analysing" }), "Analysis in progress. Next will be enabled when it finishes.");
  assert.equal(stepBlocker(2, { files, status: "failed" }), "The analysis stopped. Select Try again.");
  assert.equal(stepBlocker(2, { files, status: "uploading" }), "Run the analysis first.");
  assert.equal(stepBlocker(2, { files, status: "review" }), "");
});

test("BUG-12: a running analysis shows how long it has run, and Stop analysis keeps the files", async (t) => {
  const stops = [];
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    analyseDocsSetup: async () => ({}), getDocsSetupSession: async () => ({ id: 7, status: "analysing", files: [] }),
    stopDocsSetupAnalysis: async (id) => { stops.push(id); return { id, status: "uploading", files: [{ id: 1, filename: "a.docx" }], progress: {} }; },
  } });
  const { default: AnalyseStep, elapsedText } = await import(`../src/modules/zoiko-hr/onboarding/docs-setup/AnalyseStep.jsx?t=${Math.random()}`);
  assert.equal(elapsedText("2026-12-24T10:00:00Z", Date.parse("2026-12-24T10:01:05Z")), "1 min 05 s");
  assert.equal(elapsedText("2026-12-24T10:00:00Z", Date.parse("2026-12-24T10:00:42Z")), "42 s");
  const started = new Date(Date.now() - 65000).toISOString();
  let session = { id: 7, status: "analysing", files: [{ id: 1, filename: "a.docx" }], ai: { on: true },
                  progress: { started_at: started, files: { 1: 50 }, message: "AI suggestions: 1 of 1 file(s) read." } };
  const seen = [];
  render(h(AnalyseStep, { session, onSession: (s) => { seen.push(s); }, onDone: () => {} }));
  await settle();
  const box = screen.getByTestId("analysis-running");
  assert.match(box.textContent, /Analysis in progress · 1 min 0[5-9] s/);
  assert.match(box.textContent, /usually takes 1–5 minutes/);
  fireEvent.click(screen.getByRole("button", { name: /Stop analysis/ }));
  await settle();
  assert.deepEqual(stops, [7]);
  assert.equal(seen.at(-1).status, "uploading");
});
