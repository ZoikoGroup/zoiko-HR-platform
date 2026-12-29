/** HR Admin bugs 25, 27, 29, 30, 31, 34 and 36: what the screens do. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, waitFor, within } from "@testing-library/react";
import { validateCandidateForm, candidatePayload } from "../src/utils/candidateForm.js";
import { experienceText } from "../src/utils/candidateDisplay.js";
import { sendPortalInvite } from "../src/utils/portalInvite.js";

afterEach(() => cleanup());
const settle = (ms = 80) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const el = React.createElement;
const realHr = { ...(await import("../src/service/hrService.js")) };
const fresh = (path) => import(`${path}?t=${Math.random()}`);

test("BUG-25: experience takes years and months", () => {
  const f = { name: "Ann Lee", email: "ann@x.com", position: "Dev", experience: "", experience_months: "6" };
  assert.deepEqual(validateCandidateForm(f), {});
  assert.match(validateCandidateForm({ ...f, experience_months: "12" }).experience, /0 to 11/);
  const p = candidatePayload(f);
  assert.deepEqual([p.experience, p.experience_months], [0, 6]);
  assert.deepEqual([experienceText(0, "-", 6), experienceText(1, "-", 6), experienceText(5), experienceText(0), experienceText(null)],
    ["6 months", "1 year 6 months", "5 years", "0 years", "-"]);
});

test("BUG-27: a past start date is confirmed before the link is sent", async () => {
  const calls = [];
  const send = async (id, opts) => {
    calls.push(opts || null);
    if (!opts?.confirmPastStart) throw Object.assign(new Error("Nina's start date (23 December 2026) has passed."), { code: "start_date_passed", status: 409 });
    return { email_sent: true };
  };
  const real = window.confirm;
  let asked = "";
  try {
    window.confirm = (m) => { asked = m; return false; };
    assert.equal(await sendPortalInvite(send, 4), null);
    assert.match(asked, /23 December 2026/);
    assert.equal(calls.length, 1, "nothing is sent when HR says no");
    window.confirm = () => true;
    assert.deepEqual(await sendPortalInvite(send, 4), { email_sent: true });
  } finally { window.confirm = real; }
  await assert.rejects(sendPortalInvite(async () => { throw new Error("offline"); }, 4), /offline/);
});

const DOC = (id, name) => ({ id, filename: name, role: "source", label: "", scan_status: "clean", extract_status: "done", warnings: [] });

test("BUG-29: files over the limit are named, and those that fit are uploaded", async (t) => {
  const uploaded = [];
  const session = { id: 3, status: "uploading", file_types: ["docx"], limits: { files: 20, file_mb: 20, total_mb: 100 },
    files: Array.from({ length: 19 }, (_, i) => DOC(i + 1, `f${i + 1}.docx`)) };
  t.mock.module("../src/service/docsSetupService.js", { exports: {
    uploadDocsSetupFile: async (id, file) => { uploaded.push(file.name); return session; },
    deleteDocsSetupFile: async () => session, setDocsSetupFileLabel: async () => session,
  } });
  const { default: UploadStep } = await fresh("../src/modules/zoiko-hr/onboarding/docs-setup/UploadStep.jsx");
  const view = render(el(UploadStep, { session, onSession: () => {}, locked: false }));
  const pick = async (...names) => {
    const input = screen.getByRole("region", { name: "Other documents" }).querySelector('input[type="file"]');
    fireEvent.change(input, { target: { files: names.map((n) => new File(["PK"], n)) } });
    await settle();
  };
  await pick("a.docx", "b.docx");
  assert.deepEqual(uploaded, ["a.docx"]);
  assert.ok(screen.getByText("You can upload up to 20 files. Not added: b.docx. Remove a file to add another."));
  const full = { ...session, files: [...session.files, DOC(20, "a.docx")] };
  view.rerender(el(UploadStep, { session: full, onSession: () => {}, locked: false }));
  assert.ok(screen.getByText(/You have uploaded 20 of 20 files/));
  await pick("c.docx", "f1.docx");
  assert.deepEqual(uploaded, ["a.docx", "f1.docx"], "a file of the same name replaces the one already here");
  view.rerender(el(UploadStep, { session, onSession: () => {}, locked: false }));
  await settle();
  assert.equal(screen.queryByText(/Not added/), null, "removing a file clears the message");
});

test("BUG-30/31: a Word source is shown as a PDF at its paragraph; Download saves the uploaded file", async (t) => {
  const opened = [];
  t.mock.module("../src/utils/fileViewer.js", { exports: { openFile: (blob, name, mode, opts) => opened.push({ blob, name, mode, ...opts }) } });
  t.mock.module("../src/service/api.js", { exports: { API_BASE_URL: "http://api", getAccessToken: () => "",
    api: { get: async () => ({ url: "/hr/onboarding/docs-setup/file/tok#page=2" }) } } });
  const real = globalThis.fetch;
  let previewOk = true;
  globalThis.fetch = async (url) => (String(url).includes("/preview")
    ? (previewOk ? new Response("%PDF", { headers: { "X-Preview-Page": "3" } }) : new Response("", { status: 422 }))
    : new Response("original bytes"));
  try {
    const { openDocsSetupSource } = await fresh("../src/service/docsSetupService.js");
    await openDocsSetupSource(1, 2, { page: 2, chunk: "c1", filename: "07_handbook.docx" });
    assert.deepEqual([opened[0].name, opened[0].page, await opened[0].blob.text()], ["07_handbook.docx", 3, "%PDF"]);
    assert.equal(await (await opened[0].download()).text(), "original bytes");
    previewOk = false;
    await openDocsSetupSource(1, 2, { filename: "x.docx" });
    assert.equal(await opened[1].blob.text(), "original bytes", "no preview: the file itself can still be downloaded");
  } finally { globalThis.fetch = real; }
});

const REQ = { id: 5, title: "QA Lead", status: "pending", priority: "medium", openings: 1, department: "Eng", created_at: "2026-12-20T10:00:00" };

async function requisitions(t, getById) {
  t.mock.module("react-router-dom", { exports: {
    NavLink: ({ children }) => el("a", null, typeof children === "function" ? children({ isActive: false }) : children),
    Link: ({ children }) => el("a", null, children),
    useParams: () => ({}), useSearchParams: () => [new URLSearchParams(), () => {}], useNavigate: () => () => {}, useLocation: () => ({ pathname: "/", search: "" }),
  } });
  t.mock.module("../src/components/HRPage.jsx", { exports: { default: ({ children }) => el("div", null, children) } });
  const none = async () => ({});
  t.mock.module("../src/service/hrService.js", { exports: {
    ...realHr,
    getRequisitions: async () => ({ items: [{ ...REQ, status: "draft" }] }), getRequisitionById: getById, submitRequisition: none, createRequisition: none,
    updateRequisition: none, deleteRequisition: none, approveRequisition: none, rejectRequisition: none, holdRequisition: none, resumeRequisition: none,
    closeRequisition: none, getCandidates: async () => ({ items: [] }), getRecruitmentInsights: none, getDepartments: async () => [], getRegions: none,
  } });
  const { default: Page } = await fresh("../src/modules/zoiko-hr/recruitment/job-requisitions.jsx");
  render(el(Page));
  await settle();
  fireEvent.click(document.querySelector('[data-req-row="5"]'));
  await settle();
  fireEvent.click(screen.getAllByRole("button", { name: /^Submit$/ })[0]);
  await settle();
  fireEvent.click(screen.getByRole("button", { name: /View approval status/ }));
  await settle(200);
}

test("BUG-34: View approval status opens the approval itself", async (t) => {
  await requisitions(t, async () => REQ);
  const box = await screen.findByRole("region", { name: "Approval status" }, { timeout: 3000 });
  assert.ok(within(box).getByText("Awaiting an organization admin's decision"));
  await waitFor(() => assert.ok(document.activeElement === box, "the approval has the focus"), { timeout: 3000 });
});

test("BUG-34: a missing approval and a refused one are explained", async (t) => {
  await requisitions(t, async () => { throw Object.assign(new Error("Not found"), { status: 404 }); });
  assert.match((await screen.findByRole("alert", {}, { timeout: 3000 })).textContent, /No approval exists for this requisition/);
});

test("BUG-34: no access says so", async (t) => {
  await requisitions(t, async () => { throw Object.assign(new Error("Forbidden"), { status: 403 }); });
  assert.match((await screen.findByRole("alert", {}, { timeout: 3000 })).textContent, /don.t have access/);
});

async function response(t, { search, iv, post }) {
  const posts = [];
  t.mock.module("react-router-dom", { exports: { useParams: () => ({ token: "tok" }), useSearchParams: () => [new URLSearchParams(search)] } });
  t.mock.module("../src/service/api.js", { exports: { api: {
    get: async () => iv,
    post: async (url, body) => { posts.push([url, body.answer]); if (post) return post(body); return { ...iv, answer: body.answer }; },
  } } });
  const { default: Page } = await fresh("../src/pages/public/InterviewResponsePage.jsx");
  render(el(Page));
  await settle();
  return posts;
}
const IV = { organization_name: "Acme", position: "Dev", date_display: "Sat, Dec 26, 2026", time_display: "10:00", interview_type_label: "Video call", answer: null, closed: "" };

test("BUG-36: the e-mail's Yes is saved and confirmed, and can be changed", async (t) => {
  const posts = await response(t, { search: "answer=accepted", iv: IV });
  assert.ok(screen.getByText("Thank you. You accepted the interview."));
  fireEvent.click(screen.getByRole("button", { name: "No" }));
  await settle();
  assert.ok(screen.getByText("Thank you. You declined the interview."));
  assert.deepEqual(posts.map((p) => p[1]), ["accepted", "declined"]);
});

test("BUG-36: a cancelled interview takes no answer; a failed save is not confirmed", async (t) => {
  const posts = await response(t, { search: "answer=accepted", iv: { ...IV, closed: "This interview was cancelled, so no answer is needed." } });
  assert.deepEqual(posts, []);
  assert.ok(screen.getByText(/was cancelled/));
});

test("BUG-36: a failed save says so", async (t) => {
  await response(t, { search: "answer=maybe", iv: IV, post: () => { throw new Error("Please try again."); } });
  assert.match(screen.getByRole("alert").textContent, /try again/);
  assert.equal(screen.queryByText(/Thank you/), null);
});

test("BUG-36: HR sees the answer on the interview", async () => {
  const { StatusCell } = await import("../src/modules/zoiko-hr/recruitment/interviews.jsx");
  render(el(StatusCell, { iv: { status: "scheduled", rsvp_status: "maybe" } }));
  assert.match(document.body.textContent, /Candidate: Maybe/);
});
