/** Paying an emailed invoice must record the payment on return from Stripe: the page used to only show
 * "Your plan is now active" and never confirm the Checkout Session, so without the webhook the organization
 * stayed on the free evaluation. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const s = readFileSync(new URL("../src/modules/organization-admin/PayInvoicePage.jsx", import.meta.url), "utf8");

test("Pay Invoice confirms the Checkout Session it returns with", () => {
  assert.ok(s.includes("billingService.confirmCheckoutSession("));
  assert.ok(s.includes('searchParams.get("session_id")'));
  assert.ok(!s.includes("Payment completed successfully! Your plan is now active."));
});
