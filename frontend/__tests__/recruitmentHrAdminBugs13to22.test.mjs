/** HR Admin BUG-14 … BUG-22: Recruitment dashboard, tabs, careers page and candidates (BUG-13/20/21 are server-side and
 *  covered in backend/tests; the name rule the careers form applies in the browser is checked here too). */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = async (n = 8) => { for (let i = 0; i < n; i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)); }); };
const ok = async () => ({});
const kpi = (value) => ({ value, series: [] });
const DAY = 86400000;

const PIPELINE = [
  { key: "sourced", label: "Sourced", count: 4, pct: 100 }, { key: "applied", label: "Applied", count: 1, pct: 25 },
  { key: "screening", label: "Screening", count: 0, pct: 0 }, { key: "interview", label: "Interview", count: 0, pct: 0 },
  { key: "offer", label: "Offer", count: 1, pct: 25 }, { key: "hired", label: "Hired", count: 2, pct: 50 },
];
const CANDS = [
  { id: 1, name: "Nia New", email: "nia@example.com", status: "applied", source: "Careers page", applied_at: new Date(Date.now() - 2 * DAY).toISOString() },
  { id: 2, name: "Otto Old", email: "otto@example.com", status: "applied", source: "Careers page", applied_at: new Date(Date.now() - 30 * DAY).toISOString() },
];

function mockHr(t) {
  t.mock.module("../src/service/hrService.js", { exports: {
    getRecruitmentInsights: async () => ({ kpis: { open_requisitions: kpi(4), active_candidates: kpi(1), interviews_this_week: kpi(1),
      offers_in_progress: kpi(1), time_to_hire: kpi(0.2), offer_acceptance_rate: kpi(100) }, pipeline: PIPELINE }),
    getRequisitions: async () => ({ items: [], total: 0 }),
    createRequisition: ok, updateRequisition: ok, deleteRequisition: ok, approveRequisition: ok, rejectRequisition: ok,
    submitRequisition: ok, holdRequisition: ok, resumeRequisition: ok, closeRequisition: ok,
    getCandidates: async () => ({ items: structuredClone(CANDS), total: CANDS.length }), getCandidateById: ok, createCandidate: ok,
    updateCandidate: ok, deleteCandidate: ok, updateCandidateStatus: ok, parseCV: ok, uploadCandidateResume: async () => ({}),
    getCandidateResumeFile: async () => new Blob([]),
    getDepartments: async () => ({ data: [] }), getRegions: async () => ({ countries: [], currencies: [] }),
    getBusinessFormats: async () => ({ countries: {}, default: null }), lookupBusiness: ok,
    uploadOfferPackageLogo: ok, deleteOfferPackageLogo: ok,
  } });
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: {
    getRequisitionAuthorization: ok, bulkRejectCandidates: ok, getCandidateDocumentsStatus: async () => ({}), sendCandidatePrivacyNotice: ok } });
  t.mock.module("../src/service/employee.js", { exports: { getEmployees: async () => ({ items: [] }) } });
}

const FORM_META = (form) => ({ form, standard_fields: { phone: { label: "Phone", modes: ["required", "optional", "off"] } },
  types: { short_text: "Short answer" }, jobs: [] });

function mockCareers(t, saved) {
  t.mock.module("../src/service/careersService.js", { exports: {
    getCareersOverview: async () => ({
      site: { exists: true, enabled: true, organization_name: "Zoiko Group", public_url: "https://app.example.com/careers/zoiko",
        slug: "zoiko", headline: "Careers at Zoiko", intro: "Zoiko Group is a multinational holding company.\n".repeat(12), privacy_url: "" },
      jobs: [{ requisition_id: 7, title: "Google mapping", live: true, views: 7, applications: 0, slug: "google-mapping-7" }],
      open_unpublished: [], applications_total: 3, applications_recent: 1,
    }),
    saveCareersSite: ok,
    getCareersApplicationForm: async () => FORM_META({ standard: { phone: "optional" }, questions: [] }),
    saveCareersApplicationForm: async (form) => { saved.push(form); return FORM_META(form); },
    getCareersPosting: ok, saveCareersPosting: ok, PAY_PERIODS: [], WORK_MODES: [],
    apiAsset: (p) => p || "", linkedinShareUrl: (u) => u, linkedinApplyLink: (u) => u,
  } });
}

function Where() { const l = useLocation(); return h("output", { "data-testid": "where" }, l.pathname + l.search); }
const at = (path, element) => h(MemoryRouter, { initialEntries: [path] },
  h(Routes, null, h(Route, { path: path.split("?")[0], element }), h(Route, { path: "*", element: h(Where) })));

test("BUG-14: dashboard card titles are never cut, and six cards share a row only on a very wide screen", async (t) => {
  mockHr(t);
  const { default: Dashboard } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  render(at("/zoiko-hr/recruitment", h(Dashboard)));
  await settle();
  for (const label of ["Open Requisitions", "Offer Acceptance Rate"]) {
    const title = screen.getByTitle(label);
    assert.match(title.className, /line-clamp-none/, `${label} wraps instead of being cut`);
    assert.match(title.className, /break-words/);
  }
  const grid = screen.getByRole("button", { name: /^Open Requisitions:/ }).parentElement;
  assert.match(grid.className, /lg:grid-cols-3/);
  assert.doesNotMatch(grid.className, /(^|\s)2xl:grid-cols-6/, "not squeezed into six columns at 1536px any more");
});

test("BUG-15: the Recruitment tabs stay in one row and scroll sideways when the window is narrow", async (t) => {
  mockHr(t);
  const { default: Dashboard } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  render(at("/zoiko-hr/recruitment", h(Dashboard)));
  await settle();
  const nav = screen.getByRole("navigation", { name: "Recruitment sections" });
  assert.match(nav.className, /flex-nowrap/);
  assert.match(nav.className, /overflow-x-auto/);
  assert.doesNotMatch(nav.className, /flex-wrap(\s|$)/);
});

test("BUG-16: “Dashboard refreshed” shows in the page (never over the header) and closes itself", async (t) => {
  mockHr(t);
  const { default: Dashboard } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  render(at("/zoiko-hr/recruitment", h(Dashboard)));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await settle();
  const msg = screen.getByTestId("dashboard-refresh-result");
  assert.match(msg.textContent, /Dashboard refreshed at/);
  assert.doesNotMatch(msg.className, /(^|\s)fixed(\s|$)/, "not pinned over the header");
  await act(async () => { await new Promise((r) => setTimeout(r, 4200)); });
  assert.equal(screen.queryByTestId("dashboard-refresh-result"), null);
});

test("BUG-17: each Hiring Pipeline stage opens the Candidates list at that stage", async (t) => {
  mockHr(t);
  const { default: Dashboard, stageLink } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  assert.equal(stageLink("sourced"), "/zoiko-hr/recruitment/candidates");
  assert.equal(stageLink("offer"), "/zoiko-hr/recruitment/candidates?status=offer");
  render(at("/zoiko-hr/recruitment", h(Dashboard)));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: /^Offer: 1 candidate\. Show them/ }));
  await settle(2);
  assert.equal(screen.getByTestId("where").textContent, "/zoiko-hr/recruitment/candidates?status=offer");
});

test("BUG-18 + BUG-19: careers summary titles show in full, every card opens something, and About grows with its text", async (t) => {
  mockHr(t);
  mockCareers(t, []);
  const { default: Careers, AutoGrowTextarea } = await import(`../src/modules/zoiko-hr/recruitment/careers-page.jsx?t=${Math.random()}`);
  assert.equal(typeof AutoGrowTextarea, "function");
  render(at("/zoiko-hr/recruitment/careers-page", h(Careers)));
  await settle(12);
  for (const name of [/^Jobs live:/, /^Job page views:/, /^Applications:/, /^Applications in the last 7 days:/]) {
    const card = screen.getByRole("button", { name });
    assert.match(card.parentElement.className, /grid-cols-2/, "two cards a row in the narrow column");
    assert.doesNotMatch(card.parentElement.className, /grid-cols-4/);
  }
  const about = screen.getByLabelText("About the company");
  assert.equal(about.tagName, "TEXTAREA");
  assert.equal(about.getAttribute("rows"), "6", "starts taller than before (5) and grows with the text");
  assert.equal(about.style.resize, "vertical");

  fireEvent.click(screen.getByRole("button", { name: /^Jobs live:/ }));
  await settle(2);
  assert.ok(document.activeElement && within(document.activeElement).getByText("Jobs on the careers page"), "the jobs list is brought into view");

  fireEvent.click(screen.getByRole("button", { name: /^Applications in the last 7 days:/ }));
  await settle(2);
  assert.equal(screen.getByTestId("where").textContent, "/zoiko-hr/recruitment/candidates?source=careers&since=7");
});

test("BUG-18: the candidates list opened with ?since=7 shows only applications from the last 7 days, and the filter can be cleared", async (t) => {
  mockHr(t);
  const { default: Candidates } = await import(`../src/modules/zoiko-hr/recruitment/candidates.jsx?t=${Math.random()}`);
  render(at("/zoiko-hr/recruitment/candidates?source=careers&since=7", h(Candidates)));
  await settle(12);
  assert.ok(screen.getAllByText("Nia New").length >= 1);
  assert.equal(screen.queryAllByText("Otto Old").length, 0);
  assert.ok(screen.getByText(/Applied in the last 7 days/));
  fireEvent.click(screen.getByRole("button", { name: "Show candidates from any date" }));
  await settle(2);
  assert.ok(screen.getAllByText("Otto Old").length >= 1);
});

test("BUG-22: “Saved. Applicants see the new form now.” closes itself", async (t) => {
  const saved = [];
  mockCareers(t, saved);
  const { default: Editor, SAVED_NOTICE_MS } = await import(`../src/modules/zoiko-hr/recruitment/ApplicationFormEditor.jsx?t=${Math.random()}`);
  assert.ok(SAVED_NOTICE_MS >= 3000 && SAVED_NOTICE_MS <= 5000);
  render(h(Editor));
  await settle();
  fireEvent.click(within(screen.getByRole("radiogroup", { name: "Phone" })).getByRole("radio", { name: "Required" }));
  fireEvent.click(screen.getByRole("button", { name: /Save form/ }));
  await settle();
  assert.equal(saved.length, 1);
  assert.ok(screen.getByText("Saved. Applicants see the new form now."));
  await act(async () => { await new Promise((r) => setTimeout(r, SAVED_NOTICE_MS + 200)); });
  assert.equal(screen.queryByText("Saved. Applicants see the new form now."), null);
});

test("BUG-21: the careers form refuses a name with digits, as the server does", async () => {
  const { fieldProblem } = await import("../src/utils/fieldRules.js");
  assert.match(fieldProblem("person_full_name", "29 Yaswanth", { label: "Full name" }), /letters/i);
  assert.equal(fieldProblem("person_full_name", "Yaswanth Babu", { label: "Full name" }), "");
  assert.equal(fieldProblem("person_full_name", "Anne-Marie O'Neil", { label: "Full name" }), "");
});
