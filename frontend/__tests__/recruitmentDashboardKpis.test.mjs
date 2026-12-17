/** BUG-61: every Recruitment Dashboard KPI card opens the tab behind its number, already filtered. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = async (n = 8) => { for (let i = 0; i < n; i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)); }); };
const ok = async () => ({});

const REQS = [
  { id: 1, title: "QA Tester", status: "open", department: "QA", location: "x", openings: 1, priority: "high", created_at: "2026-11-23T10:00:00Z" },
  { id: 2, title: "Draft Role", status: "draft", department: "QA", location: "x", openings: 1, priority: "high", created_at: "2026-11-23T10:00:00Z" },
];
const CANDS = [
  { id: 1, name: "Asha Active", email: "a@x.io", status: "screening" },
  { id: 2, name: "Hari Hired", email: "h@x.io", status: "hired" },
  { id: 3, name: "Remy Rejected", email: "r@x.io", status: "rejected" },
];
const kpi = (value) => ({ value, series: [] });

function mockServices(t) {
  t.mock.module("../src/service/hrService.js", { exports: {
    getRecruitmentInsights: async () => ({ kpis: { open_requisitions: kpi(1), active_candidates: kpi(1), interviews_this_week: kpi(0),
      offers_in_progress: kpi(0), time_to_hire: kpi(12), offer_acceptance_rate: kpi(50) } }),
    getRequisitions: async () => ({ items: structuredClone(REQS), total: REQS.length }),
    createRequisition: ok, updateRequisition: ok, deleteRequisition: ok, approveRequisition: ok, rejectRequisition: ok,
    submitRequisition: ok, holdRequisition: ok, resumeRequisition: ok, closeRequisition: ok,
    getCandidates: async () => ({ items: structuredClone(CANDS), total: CANDS.length }), getCandidateById: ok, createCandidate: ok,
    updateCandidate: ok, deleteCandidate: ok, updateCandidateStatus: ok, parseCV: ok, uploadCandidateResume: async () => ({}), getCandidateResumeFile: async () => new Blob([]),
    getDepartments: async () => ({ data: [] }), getRegions: async () => ({ countries: [], currencies: [] }),
    getBusinessFormats: async () => ({ countries: {}, default: null }), lookupBusiness: ok,
  } });
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: {
    getRequisitionAuthorization: ok, bulkRejectCandidates: ok, getCandidateDocumentsStatus: async () => ({}), sendCandidatePrivacyNotice: ok } });
  t.mock.module("../src/service/employee.js", { exports: { getEmployees: async () => ({ items: [] }) } });
}

function Where() { const l = useLocation(); return h("output", { "data-testid": "where" }, l.pathname + l.search); }

test("each card is a button that opens its tab", async (t) => {
  mockServices(t);
  const { default: Dashboard, KPI_LINKS } = await import(`../src/modules/zoiko-hr/recruitment/dashboard.jsx?t=${Math.random()}`);
  const cards = [
    ["Open Requisitions", KPI_LINKS.open_requisitions, "/zoiko-hr/recruitment/job-requisitions?status=open"],
    ["Active Candidates", KPI_LINKS.active_candidates, "/zoiko-hr/recruitment/candidates?status=active"],
    ["Interviews This Week", KPI_LINKS.interviews_this_week, "/zoiko-hr/recruitment/interviews"],
    ["Offers In Progress", KPI_LINKS.offers_in_progress, "/zoiko-hr/recruitment/offers?status=in_progress"],
    ["Time to Hire", KPI_LINKS.time_to_hire, "/zoiko-hr/recruitment/candidates?status=hired"],
    ["Offer Acceptance Rate", KPI_LINKS.offer_acceptance_rate, "/zoiko-hr/recruitment/offers-issued"],
  ];
  for (const [label, link, expected] of cards) {
    assert.equal(link, expected);
    render(h(MemoryRouter, { initialEntries: ["/zoiko-hr/recruitment"] },
      h(Routes, null, h(Route, { path: "/zoiko-hr/recruitment", element: h(Dashboard) }), h(Route, { path: "*", element: h(Where) }))));
    await settle();
    fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${label}:`) }));
    await settle(2);
    assert.equal(screen.getByTestId("where").textContent, expected, label);
    cleanup();
  }
});

test("Job Requisitions opened with ?status=open lists only open ones", async (t) => {
  mockServices(t);
  const { default: Page } = await import(`../src/modules/zoiko-hr/recruitment/job-requisitions.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, { initialEntries: ["/zoiko-hr/recruitment/job-requisitions?status=open"] }, h(Page)));
  await settle();
  assert.ok(screen.getAllByText("QA Tester").length);
  assert.equal(screen.queryByText("Draft Role"), null);
});

test("Candidates opened with ?status=active hides hired and rejected; ?status=hired shows only hired", async (t) => {
  mockServices(t);
  const { default: Page } = await import(`../src/modules/zoiko-hr/recruitment/candidates.jsx?t=${Math.random()}`);
  render(h(MemoryRouter, { initialEntries: ["/zoiko-hr/recruitment/candidates?status=active"] }, h(Page)));
  await settle();
  assert.ok(screen.getAllByText("Asha Active").length);
  assert.equal(screen.queryByText("Hari Hired"), null);
  assert.equal(screen.queryByText("Remy Rejected"), null);
  assert.equal(screen.getByDisplayValue("Active (not hired or rejected)").tagName, "SELECT");
  cleanup();
  render(h(MemoryRouter, { initialEntries: ["/zoiko-hr/recruitment/candidates?status=hired"] }, h(Page)));
  await settle();
  assert.ok(screen.getAllByText("Hari Hired").length);
  assert.equal(screen.queryByText("Asha Active"), null);
});
