/** HR Admin BUG-12/13: the candidate profile keeps the CV file (view / download / upload) and no longer shows the privacy-notice box. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { render, screen, fireEvent, act, cleanup } from "@testing-library/react";
afterEach(cleanup);

const settle = () => act(() => new Promise((r) => setTimeout(r, 30)));

async function renderProfile(t, candidate, calls) {
  t.mock.module("react-router-dom", { exports: {
    MemoryRouter: ({ children }) => children,
    useLocation: () => ({ pathname: "/", search: "", hash: "", state: null }),
    NavLink: ({ children }) => React.createElement("a", null, typeof children === "function" ? children({ isActive: false }) : children),
    Link: ({ children }) => React.createElement("a", null, children),
    useParams: () => ({ id: String(candidate.id) }), useSearchParams: () => [new URLSearchParams()], useNavigate: () => () => {},
  } });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => React.createElement("div", null, children) } });
  t.mock.module("../src/service/hrService.js", { exports: {
    getCandidates: async () => ({ items: [candidate] }), getCandidateById: async () => candidate, getRequisitions: async () => ({ items: [] }),
    createCandidate: async () => ({}), updateCandidate: async () => ({}), deleteCandidate: async () => ({}), updateCandidateStatus: async () => ({}), parseCV: async () => ({}),
    uploadCandidateResume: async (id, file) => { calls.upload.push([id, file.name]); return { ...candidate, resume_file_name: file.name, resume_file_size: 2048 }; },
    getCandidateResumeFile: async (id, opts) => { calls.file.push([id, opts]); return new Blob(["cv"]); },
    getRegions: async () => ({ countries: [], currencies: [] }), getBusinessFormats: async () => ({ countries: {}, default: null }), lookupBusiness: async () => ({}),
  } });
  t.mock.module("../src/service/recruitmentDocumentsService.js", { exports: { bulkRejectCandidates: async () => ({}) } });
  t.mock.module("../src/modules/zoiko-hr/recruitment/PrivacySettings.jsx", { exports: { default: () => null } });
  const { default: Candidates } = await import(`../src/modules/zoiko-hr/recruitment/candidates.jsx?t=${Math.random()}`);
  render(React.createElement(Candidates));
  await settle();
}

test("BUG-12: a stored CV can be viewed and downloaded; BUG-13: no privacy-notice box", async (t) => {
  const calls = { upload: [], file: [] };
  URL.createObjectURL = () => "blob:cv"; URL.revokeObjectURL = () => {};
  window.open = () => null;
  await renderProfile(t, { id: 11, name: "Ari Applicant", email: "ari@northwind-traders.com", position: "Designer", status: "screening", source: "referral", resume_file_name: "ari-cv.pdf", resume_file_size: 4096 }, calls);
  const card = screen.getByTestId("candidate-resume");
  assert.match(card.textContent, /ari-cv\.pdf/);
  assert.equal(screen.queryByText(/Candidate privacy notice|Issue \/ resend notice|NO_ACTIVE_VARIANT/), null);
  fireEvent.click(screen.getByRole("button", { name: "View" }));
  await settle();
  // View shows the CV inside the page (a browser tab can't show a Word CV): the viewer opens with the file's name
  const viewer = screen.getByRole("dialog", { name: "Preview of ari-cv.pdf" });
  assert.ok(viewer);
  fireEvent.click(screen.getByRole("button", { name: "Close preview" }));
  await settle();
  assert.equal(screen.queryByRole("dialog", { name: "Preview of ari-cv.pdf" }), null);
  fireEvent.click(screen.getByRole("button", { name: "Download" }));
  await settle();
  assert.deepEqual(calls.file, [[11, { download: false }], [11, { download: true }]]);
  assert.ok(screen.getByRole("button", { name: "Replace CV" }));
});

test("BUG-12: with no stored CV the profile says so and offers an upload", async (t) => {
  const calls = { upload: [], file: [] };
  await renderProfile(t, { id: 12, name: "Bo Brown", email: "bo@northwind-traders.com", position: "Analyst", status: "applied", source: "referral" }, calls);
  assert.match(screen.getByTestId("candidate-resume").textContent, /No CV file is stored/);
  assert.equal(screen.queryByRole("button", { name: "View" }), null);
  const input = screen.getByLabelText("Upload CV file");
  fireEvent.change(input, { target: { files: [new File(["cv"], "bo-cv.pdf", { type: "application/pdf" })] } });
  await settle();
  assert.deepEqual(calls.upload, [[12, "bo-cv.pdf"]]);
  assert.match(screen.getByTestId("candidate-resume").textContent, /bo-cv\.pdf/);
  assert.ok(screen.getByRole("button", { name: "View" }));
});
