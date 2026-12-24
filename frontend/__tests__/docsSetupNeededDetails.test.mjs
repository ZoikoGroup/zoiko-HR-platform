/** Details found: every required company detail the documents lack is asked for in one form, before the release. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

test("missing required details are filled in once; a value that was worked out is marked for checking", async (t) => {
  const added = [];
  let needed = [{ key: "country", label: "Country", kind: "country" }, { key: "employee_notice", label: "Notice period (employee)", kind: "notice" }];
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    getDocsSetupProposals: async () => ({ needed, items: [{ id: 1, target: "company_profile", target_key: "jurisdiction_city", label: "Jurisdiction city", area: "Company details",
      proposed_value: "Pune", decision: "accepted", sources: [{ file_id: null, quote: "Not stated in your documents: taken from your company address" }] }] }),
    getDocsSetupMappingOptions: async () => ({ company_fields: [] }),
    addDocsSetupChange: async (_id, c) => { added.push(c); needed = needed.filter((n) => n.key !== c.target_key); },
    bulkDocsSetupProposals: async () => ({}), decideDocsSetupProposal: async () => ({}), openDocsSetupSource: async () => {},
  } });
  const { default: ReviewStep } = await import("../src/modules/zoiko-hr/onboarding/docs-setup/ReviewStep.jsx");
  render(React.createElement(ReviewStep, { session: { id: 7 }, onSession: () => {} }));
  await settle();
  assert.ok(screen.getByText("2 required details are not in your documents"));
  assert.ok(screen.getByText(/taken from your company address\. Please check it\./));
  assert.equal(screen.queryByText(/Open the file/), null, "there is no file to open for it");
  fireEvent.change(screen.getByLabelText("Country"), { target: { value: "India" } });
  fireEvent.change(screen.getByLabelText("Notice period (employee)"), { target: { value: "60" } });
  fireEvent.click(screen.getByRole("button", { name: "Save details" }));
  await settle();
  assert.deepEqual(added, [{ target: "company_profile", target_key: "country", value: "India" },
    { target: "company_profile", target_key: "employee_notice", value: { value: 60, unit: "calendar_days" } }]);
  assert.ok(screen.getByText("Every required company detail is filled in."));
});
