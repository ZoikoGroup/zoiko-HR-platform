/** HR Admin BUG-27: the duties link under "Missing details" opens the role editor at its own, highlighted box. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, waitFor } from "@testing-library/react";

afterEach(() => { cleanup(); window.location.hash = ""; });
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 400)); });

async function load(t, hash, role_profiles) {
  const names = ["deleteEngagementProfile", "deleteRoleProfile", "saveEngagementProfile", "saveRoleProfile", "saveCompanySectors",
    "addProfilesForEmploymentTypes", "addSuggestedRoles"];
  t.mock.module("../src/service/hrService.js", { exports: {
    ...Object.fromEntries(names.map((n) => [n, async () => ({})])),
    getOnboardingProfiles: async () => ({ engagement_profiles: [], role_profiles, employment_categories: [], suggested_roles: [], sectors: [] }),
  } });
  window.location.hash = hash;
  const { default: Page } = await import(`../src/modules/zoiko-hr/onboarding/OnboardingProfilesSettings.jsx?t=${Math.random()}`);
  render(React.createElement(Page));
  await settle();
}

test("the role without duties opens at the highlighted duties box", async (t) => {
  await load(t, "#onboarding-profiles-rp-offer", [
    { slug: "qa", title: "QA Engineer", offer_responsibilities: ["Test: tests the product."] },
    { slug: "ui", title: "UI Developer", offer_responsibilities: [] },
  ]);
  assert.ok(screen.getByRole("dialog", { name: "Edit role profile" }));
  assert.equal(document.getElementById("rp-title").value, "UI Developer");
  const box = document.getElementById("rp-offer");
  await waitFor(() => assert.equal(document.activeElement?.id, "rp-offer"), { timeout: 5000 });
  assert.match(box.className, /ring-amber-200/);
});

test("with no role yet a new one opens; the section link alone opens no editor", async (t) => {
  await load(t, "#onboarding-profiles-rp-duties", []);
  assert.ok(screen.getByRole("dialog", { name: "New role profile" }));
  await waitFor(() => assert.equal(document.activeElement?.id, "rp-duties"), { timeout: 5000 });
});

test("the plain section link opens no editor", async (t) => {
  await load(t, "#onboarding-profiles", []);
  assert.equal(screen.queryByRole("dialog"), null);
});
