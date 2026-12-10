/**
 * ZHR-24/25/26 frontend: Connect, Hub and Workflow pages render only real
 * (server-provided) state, keep the honest empty states, and work the buttons.
 */
import "./support/setup-jsdom.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, waitFor } from "@testing-library/react";

const service = {};
const auth = { user: { role: "super_admin" } };
const mocked = new WeakSet();

const CHANNELS = {
  channels: [
    { key: "smtp", name: "SMTP Email Server", status: "Not configured", details: {}, editable: false, note: "env" },
    { key: "slack", name: "Slack Notifications", status: "Not configured", details: {}, editable: true },
    { key: "twilio", name: "Twilio SMS Gateway", status: "Not configured", details: {}, editable: true },
  ],
};

function setup(t, overrides = {}, role = "super_admin") {
  auth.user = { role };
  for (const k of Object.keys(service)) delete service[k];
  Object.assign(service, {
    getChannels: async () => CHANNELS,
    saveChannel: async () => ({}),
    removeChannel: async () => ({}),
    testChannel: async () => ({ success: true, message: "Test message sent to Slack." }),
    getApplications: async () => ({ applications: [] }),
    getEvents: async () => ({ events: [{ key: "user.created", description: "A user was created." }] }),
    getWebhooks: async () => ({ webhooks: [] }),
    createWebhook: async () => ({ id: 1, signing_secret: "whsec_ABCDEF" }),
    getWorkspaces: async () => ({ workspaces: [] }),
    getWorkflowOverview: async () => ({ organizations: [], totals: { workspaces: 0, workflows: 0, active_workflows: 0, runs_7d: 0, failed_7d: 0 } }),
    getWorkflows: async () => ({ workflows: [] }),
    getExecutions: async () => ({ executions: [], total: 0 }),
    getWorkflowMeta: async () => ({ triggers: [{ key: "user.created", description: "d" }], step_types: [] }),
    createWorkspace: async () => ({ id: 1 }),
    ...overrides,
  });
  if (mocked.has(t)) return;
  mocked.add(t);
  t.mock.module("../src/service/integrationsService.js", { exports: { integrationsService: service } });
  t.mock.module("../src/service/activityService.js", { exports: { activityService: { list: async () => ({ total: 0, events: [] }), filters: async () => ({ organizations: [], action_groups: [] }), get: async () => ({}) } } });
  t.mock.module("../src/context/AuthContext.jsx", { exports: { useAuth: () => auth } });
  t.mock.module("../src/service/superAdminService.js", { exports: { superAdminService: { getOrganizations: async () => ({ organizations: [] }) } } });
  t.mock.module("react-router-dom", {
    exports: { Link: ({ to, children }) => React.createElement("a", { href: to }, children) },
  });
}

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 80)); });

test("BUG-21/29: an unconfigured channel says to configure first, and Send Test opens Configure", async (t) => {
  setup(t);
  const { default: Page } = await import("../src/modules/shared-layers/ZoikoConnectPage.jsx");
  render(React.createElement(Page));
  await settle();
  assert.equal(screen.getAllByText("Not configured").length, 3);
  assert.equal(screen.queryByText(/zoiko-alerts/), null);
  assert.equal(screen.getAllByTestId("configure-first").length, 2);
  const [slackTest] = screen.getAllByRole("button", { name: "Send Test Message" });
  assert.equal(slackTest.disabled, false);
  fireEvent.click(slackTest);
  assert.ok(screen.getByText(/isn't configured yet/));
  cleanup();
});

test("BUG-21/29: a failed test says Not sent with the provider's reason; an SMS number is checked first", async (t) => {
  let calls = 0;
  setup(t, {
    getChannels: async () => ({ channels: [{ key: "twilio", name: "Twilio SMS Gateway", status: "Configured (untested)", details: {}, editable: true }] }),
    testChannel: async () => { calls += 1; throw new Error("Twilio rejected the number"); },
  });
  const { default: Page } = await import("../src/modules/shared-layers/ZoikoConnectPage.jsx");
  render(React.createElement(Page));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Send Test Message" }));
  fireEvent.change(screen.getByLabelText(/Recipient phone/), { target: { value: "12345" } });
  fireEvent.click(screen.getByRole("button", { name: /Send test/ }));
  await settle();
  assert.equal(calls, 0);
  assert.ok(screen.getByText(/international format/));
  fireEvent.change(screen.getByLabelText(/Recipient phone/), { target: { value: "+14155550100" } });
  fireEvent.click(screen.getByRole("button", { name: /Send test/ }));
  await settle();
  assert.equal(calls, 1);
  assert.ok(screen.getByText("Not sent."));
  assert.ok(screen.getByText(/Twilio rejected the number/));
  cleanup();
});

test("BUG-23/31: Register checks every field at once and refuses a junk name", async (t) => {
  let created = 0;
  setup(t, { createWebhook: async () => { created += 1; return { id: 1, signing_secret: "whsec_X" }; } });
  const { default: Page } = await import("../src/modules/shared-layers/ZoikoHubPage.jsx");
  render(React.createElement(Page));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Register New Webhook" }));
  fireEvent.click(screen.getByRole("button", { name: "Register" }));
  assert.ok(screen.getByTestId("name-error"));
  assert.ok(screen.getByTestId("url-error"));
  assert.ok(screen.getByText("Choose at least one event."));
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "2823728#@" } });
  fireEvent.change(screen.getByLabelText(/Endpoint URL/), { target: { value: "http://example.com/h" } });
  fireEvent.click(screen.getByRole("button", { name: "Register" }));
  assert.match(screen.getByTestId("name-error").textContent, /only letters, numbers/);
  assert.match(screen.getByTestId("url-error").textContent, /https/);
  assert.equal(created, 0);
  cleanup();
});

test("Connect shows real status, last error and enables test when configured", async (t) => {
  setup(t, {
    getChannels: async () => ({
      channels: [{ key: "slack", name: "Slack Notifications", status: "Error", details: { webhook_url: "••••abcd" },
        editable: true, last_tested_at: "2026-09-30T10:00:00Z", last_error: "Slack rejected the message: revoked" }],
    }),
  });
  const { default: Page } = await import("../src/modules/shared-layers/ZoikoConnectPage.jsx");
  render(React.createElement(Page));
  await settle();
  assert.ok(screen.getByText("Error"));
  assert.ok(screen.getByText(/revoked/));
  assert.ok(screen.getByText(/••••abcd/));
  assert.equal(screen.getByRole("button", { name: "Send Test Message" }).disabled, false);
  cleanup();
});

test("Connect test dialog shows the provider result", async (t) => {
  let sent;
  setup(t, {
    getChannels: async () => ({ channels: [{ key: "slack", name: "Slack Notifications", status: "Configured (untested)", details: {}, editable: true }] }),
    testChannel: async (key, body) => { sent = { key, body }; return { success: true, message: "Test message sent to Slack." }; },
  });
  const { default: Page } = await import("../src/modules/shared-layers/ZoikoConnectPage.jsx");
  render(React.createElement(Page));
  await settle();
  fireEvent.click(screen.getByRole("button", { name: "Send Test Message" }));
  fireEvent.click(screen.getByRole("button", { name: /Send test/ }));
  await settle();
  assert.equal(sent.key, "slack");
  assert.ok(screen.getByText("Sent."));
  assert.ok(screen.getAllByText(/Test message sent to Slack/).length >= 1);
  cleanup();
});

test("Hub lists only server-provided apps and shows the one-time secret", async (t) => {
  setup(t, {
    getApplications: async () => ({ applications: [{ key: "slack", name: "Slack Notifications", status: "Not connected", href: "/shared/connect" }] }),
  });
  const { default: Page } = await import("../src/modules/shared-layers/ZoikoHubPage.jsx");
  render(React.createElement(Page));
  await settle();
  assert.ok(screen.getByText("Not connected"));
  assert.equal(screen.queryByText("QuickBooks Online"), null);
  assert.ok(screen.getByText(/No webhooks registered yet/));

  fireEvent.click(screen.getByRole("button", { name: "Register New Webhook" }));
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "CRM" } });
  fireEvent.change(screen.getByLabelText(/Endpoint URL/), { target: { value: "https://example.com/h" } });
  fireEvent.click(screen.getByLabelText(/user\.created/));
  fireEvent.click(screen.getByRole("button", { name: "Register" }));
  await waitFor(() => screen.getByText("whsec_ABCDEF"));
  assert.ok(screen.getByText(/will not be shown again/));
  cleanup();
});

test("pages are super-admin only", async (t) => {
  setup(t, {}, "admin");
  const { default: Page } = await import("../src/modules/shared-layers/ZoikoHubPage.jsx");
  render(React.createElement(Page));
  await settle();
  assert.ok(screen.getByText(/super admins only/));
  cleanup();
});
