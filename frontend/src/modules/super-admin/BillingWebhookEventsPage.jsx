import { useState, useCallback, useEffect } from "react";
import { Webhook, AlertTriangle, CheckCircle, XCircle, Search, RefreshCw, Eye, X, Play, Copy, Check, Building2 } from "lucide-react";
import PageHeader from "../../components/PageHeader";
import { billingService } from "../../service/billingService";
import { formatDateTime } from "../../utils/dateTime";

const PAGE_SIZE = 50;

// Super Admin BUG-15: plain-language names for the Stripe event codes the platform receives.
const EVENT_LABELS = {
  "checkout.session.completed": ["Checkout completed", "A customer finished paying on the Stripe checkout page."],
  "checkout.session.expired": ["Checkout abandoned", "A checkout page expired before the customer paid."],
  "invoice.paid": ["Invoice paid", "Stripe collected an invoice payment."],
  "invoice.payment_succeeded": ["Invoice payment succeeded", "Stripe collected an invoice payment."],
  "invoice.payment_failed": ["Invoice payment failed", "Stripe could not collect an invoice payment."],
  "invoice.finalized": ["Invoice issued", "Stripe finalised an invoice and sent it to the customer."],
  "invoice.created": ["Invoice drafted", "Stripe created a draft invoice."],
  "customer.subscription.created": ["Subscription started", "A new Stripe subscription was created."],
  "customer.subscription.updated": ["Subscription changed", "A subscription's plan, quantity or status changed."],
  "customer.subscription.deleted": ["Subscription cancelled", "A subscription ended in Stripe."],
  "charge.refunded": ["Payment refunded", "A payment was refunded in Stripe."],
  "charge.dispute.created": ["Payment disputed", "The customer's bank opened a dispute on a payment."],
  "payment_intent.succeeded": ["Payment succeeded", "A one-off payment went through."],
  "payment_intent.payment_failed": ["Payment failed", "A one-off payment did not go through."],
};
export function eventLabel(type) {
  const hit = EVENT_LABELS[type];
  if (hit) return hit[0];
  const t = String(type || "Event").replace(/^customer\./, "").replace(/[._]/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}
const eventHelp = (type) => EVENT_LABELS[type]?.[1] || `Stripe event "${type}".`;
export const shortId = (id) => (id && id.length > 16 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id || "—");
const money = (cents, cur) => {
  if (typeof cents !== "number") return null;
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency: cur || "USD" }).format(cents / 100); }
  catch { return `${(cents / 100).toFixed(2)} ${cur || ""}`.trim(); }
};

function CopyId({ id }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" title={`Copy the full event ID: ${id}`} aria-label={`Copy event ID ${id}`}
      onClick={() => { navigator.clipboard?.writeText(id).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }).catch(() => {}); }}
      className="ml-1 inline-flex rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
      {done ? <Check size={12} className="text-emerald-600" /> : <Copy size={12} />}
    </button>
  );
}

export default function BillingWebhookEventsPage() {
  const [events, setEvents] = useState([]);
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [successMsg, setSuccessMsg] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all"); // all, processed, failed
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedEvent, setSelectedEvent] = useState(null);
  const [replayingId, setReplayingId] = useState(null);
  const [confirmReplay, setConfirmReplay] = useState(null);
  useEffect(() => {
    if (!successMsg) return undefined;
    const t = setTimeout(() => setSuccessMsg(null), 5000);
    return () => clearTimeout(t);
  }, [successMsg]);

  // Super Admin BUG-3: a refresh keeps the list on screen, says when it last loaded, and a failure says so plainly
  // (the list it already had stays) instead of emptying the page.
  const [loadedAt, setLoadedAt] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const loadData = useCallback(async (currentLimit) => {
    setLoading(true);
    setError(null);
    try {
      const data = await billingService.listWebhookEvents(currentLimit);
      setEvents(Array.isArray(data) ? data : []);
      setLoadedAt(new Date());
      setLoadFailed(false);
    } catch (e) {
      setLoadFailed(true);
      setError(`Couldn't refresh the webhook events: ${e.message || "please try again."}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadData(limit); }, [limit, loadData]);

  const handleLoadMore = () => setLimit((l) => l + PAGE_SIZE);

  const handleReplay = async (ev) => {
    const stripeEventId = ev.stripe_event_id;
    setConfirmReplay(null);
    setReplayingId(stripeEventId);
    setError(null);
    setSuccessMsg(null);
    try {
      await billingService.replayWebhookEvent(stripeEventId);
      const who = ev.organization_name ? ` for ${ev.organization_name}` : "";
      setSuccessMsg(`"${eventLabel(ev.event_type)}"${who} was replayed successfully. Billing records are up to date.`);
      await loadData(limit);
      if (selectedEvent && selectedEvent.stripe_event_id === stripeEventId) {
        setSelectedEvent(null);
      }
    } catch (e) {
      setError(`Replay failed: ${e.message || "the event could not be processed again."}`);
    } finally {
      setReplayingId(null);
    }
  };

  const filteredEvents = events.filter((ev) => {
    if (statusFilter === "processed" && !ev.processed) return false;
    if (statusFilter === "failed" && ev.processed) return false;
    if (searchTerm) {
      const term = searchTerm.toLowerCase();
      const matchType = (ev.event_type || "").toLowerCase().includes(term);
      const matchId = (ev.stripe_event_id || "").toLowerCase().includes(term);
      const matchLabel = eventLabel(ev.event_type).toLowerCase().includes(term);
      const matchOrg = (ev.organization_name || "").toLowerCase().includes(term);
      if (!matchType && !matchId && !matchLabel && !matchOrg) return false;
    }
    return true;
  });

  return (
    <div className="space-y-6 font-sans">
      <PageHeader
        title="Webhook Events"
        description="Messages Stripe sends when something happens to a payment or subscription. Each one updates the matching organization's billing here."
      />

      {/* BUG-15: what this page is, in plain words */}
      <details className="group rounded-2xl border border-blue-100 bg-blue-50/60 px-4 py-3 text-sm text-slate-700" open data-testid="webhook-help">
        <summary className="cursor-pointer list-none font-semibold text-blue-900">
          How to read this page <span className="font-normal text-blue-700 group-open:hidden">(show)</span>
        </summary>
        <ul className="mt-2 grid gap-2 text-xs sm:grid-cols-2 lg:grid-cols-4">
          <li><b className="text-slate-900">Event</b> — something Stripe told us about, e.g. "Checkout completed" when an organization pays for a plan.</li>
          <li><b className="text-emerald-700">Processed</b> — the organization's plan, invoices and payments here were updated from it. Nothing to do.</li>
          <li><b className="text-red-700">Failed</b> — we could not apply it, so that organization's billing may be out of date. Hover the badge for why.</li>
          <li><b className="text-slate-900">Inspect</b> shows exactly what Stripe sent. <b className="text-slate-900">Replay</b> applies it again — safe to repeat; nothing is charged twice.</li>
        </ul>
      </details>

      {error && (
        <div className="rounded-3xl border border-red-200 bg-red-50 p-4 text-red-700 text-sm flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 shrink-0" />
          <span>{error}</span>
          <button onClick={() => setError(null)} className="ml-auto text-red-600 underline text-xs font-semibold">Dismiss</button>
        </div>
      )}

      {successMsg && (
        <div role="status" className="rounded-3xl border border-emerald-200 bg-emerald-50 p-4 text-emerald-800 text-sm flex items-center gap-3">
          <CheckCircle className="h-5 w-5 shrink-0 text-emerald-600" />
          <span>{successMsg}</span>
          <button onClick={() => setSuccessMsg(null)} className="ml-auto text-emerald-700 underline text-xs font-semibold">Dismiss</button>
        </div>
      )}

      <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-[0_4px_24px_rgba(0,0,0,0.03)]">
        {/* Header & Controls */}
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between mb-6">
          <div className="flex items-center gap-3">
            <h3 className="text-lg font-bold text-slate-800 flex items-center gap-2">
              <Webhook className="h-5 w-5 text-[#3B82F6]" /> Webhook Events ({filteredEvents.length})
            </h3>
            <button
              onClick={() => loadData(limit)}
              disabled={loading}
              className="p-1.5 rounded-lg border border-slate-200 text-slate-500 hover:bg-slate-50 transition-colors disabled:opacity-50"
              title="Refresh"
              aria-label="Refresh webhook events"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            </button>
            <span className="text-[11px] font-normal text-slate-400" aria-live="polite">
              {loading ? "Refreshing…" : loadedAt ? `Updated ${loadedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}
            </span>
          </div>

          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
            {/* Status Filter Tabs */}
            <div className="inline-flex rounded-xl bg-slate-100 p-1 text-xs font-semibold text-slate-600">
              <button
                onClick={() => setStatusFilter("all")}
                className={`px-3 py-1.5 rounded-lg transition-all ${statusFilter === "all" ? "bg-white text-slate-900 shadow-sm" : "hover:text-slate-900"}`}
              >
                All ({events.length})
              </button>
              <button
                onClick={() => setStatusFilter("processed")}
                className={`px-3 py-1.5 rounded-lg transition-all ${statusFilter === "processed" ? "bg-white text-emerald-700 shadow-sm" : "hover:text-slate-900"}`}
              >
                Processed ({events.filter((e) => e.processed).length})
              </button>
              <button
                onClick={() => setStatusFilter("failed")}
                className={`px-3 py-1.5 rounded-lg transition-all ${statusFilter === "failed" ? "bg-white text-red-700 shadow-sm" : "hover:text-slate-900"}`}
              >
                Failed ({events.filter((e) => !e.processed).length})
              </button>
            </div>

            {/* Search Input */}
            <div className="relative">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                type="text"
                placeholder="Search event, organization or ID..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="pl-9 pr-4 py-2 text-xs rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-[#3B82F6] w-full sm:w-56"
              />
            </div>
          </div>
        </div>

        {/* Table Content */}
        {loading && events.length === 0 ? (
          <div className="text-center py-12 text-slate-400">Loading webhook events...</div>
        ) : filteredEvents.length === 0 ? (
          <div className="text-center py-12 text-slate-400">
            <Webhook className="h-10 w-10 mx-auto mb-3 opacity-40" />
            {loadFailed && events.length === 0 ? (
              <>
                <p className="font-medium text-slate-600">The events could not be loaded.</p>
                <button type="button" onClick={() => loadData(limit)} className="mt-2 text-sm font-semibold text-[#3B82F6] hover:underline">Try again</button>
              </>
            ) : events.length === 0 ? (
              <>
                <p className="font-medium text-slate-600">No webhook events yet.</p>
                <p className="mt-1 text-xs">Stripe sends one each time a payment, invoice or subscription changes. They appear here as they arrive.</p>
              </>
            ) : (
              <p>No events match this filter or search.</p>
            )}
          </div>
        ) : (
          <>
            {/* BUG-14/15: fixed columns, readable names, short IDs, one-line dates; no sideways scrolling on a laptop. */}
            {/* The table fits its card: no minimum width, so no sideways scrollbar. Below laptop width the "Received" column
                folds under the event name instead of squeezing the others. */}
            <div>
              <table className="w-full table-fixed text-left border-collapse" data-testid="webhook-table">
                <thead>
                  <tr className="border-b border-slate-100 text-xs font-semibold uppercase tracking-wider text-slate-500">
                    <th className="py-3 px-4 w-[34%] lg:w-[30%]">Event</th>
                    <th className="py-3 px-4 w-[24%] lg:w-[20%]">Organization</th>
                    <th className="py-3 px-4 w-[16%] lg:w-[12%]" title="Processed: the platform applied it. Failed: it could not be applied; replay it after fixing the cause.">Status</th>
                    <th className="hidden lg:table-cell py-3 px-4 lg:w-[15%]">Received</th>
                    <th className="py-3 px-4 w-[26%] lg:w-[23%] text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredEvents.map((ev) => {
                    const amount = money(ev.amount_cents, ev.currency);
                    return (
                    <tr key={ev.id} className="text-sm align-middle hover:bg-slate-50/50 transition-colors">
                      <td className="py-3.5 px-4">
                        <span className="block font-semibold text-slate-800" title={eventHelp(ev.event_type)}>{eventLabel(ev.event_type)}</span>
                        <span className="mt-0.5 flex items-center text-[11px] text-slate-400">
                          <span className="font-mono" title={ev.stripe_event_id}>{shortId(ev.stripe_event_id)}</span>
                          <CopyId id={ev.stripe_event_id} />
                        </span>
                        <span className="mt-0.5 block text-[11px] text-slate-400 whitespace-nowrap lg:hidden">
                          {ev.created_at ? `Received ${formatDateTime(ev.created_at)}` : ""}
                        </span>
                      </td>
                      <td className="py-3.5 px-4">
                        {ev.organization_name || ev.organization_id ? (
                          <span className="flex items-center gap-1.5 font-medium text-slate-700 truncate" title={ev.organization_name || `Org #${ev.organization_id}`}>
                            <Building2 className="h-3.5 w-3.5 shrink-0 text-slate-400" /> <span className="truncate">{ev.organization_name || `Org #${ev.organization_id}`}</span>
                          </span>
                        ) : <span className="text-xs text-slate-400">Not linked</span>}
                        {amount && <span className="mt-0.5 block text-xs font-semibold text-slate-500">{amount}</span>}
                      </td>
                      <td className="py-3.5 px-4">
                        {ev.processed ? (
                          <span title="The platform applied this event." className="inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                            <CheckCircle size={12} /> Processed
                          </span>
                        ) : (
                          <span title={ev.error_message || "The platform could not apply this event."} className="inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-red-200 bg-red-50 px-2.5 py-0.5 text-xs font-semibold text-red-700">
                            <XCircle size={12} /> Failed
                          </span>
                        )}
                      </td>
                      <td className="hidden lg:table-cell py-3.5 px-4 text-xs text-slate-500 whitespace-nowrap" title={ev.processed_at ? `Processed ${formatDateTime(ev.processed_at)}` : undefined}>
                        {ev.created_at ? formatDateTime(ev.created_at) : "—"}
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="flex flex-wrap items-center justify-end gap-2">
                          <button type="button" onClick={() => setSelectedEvent(ev)} title="See everything Stripe sent for this event"
                            className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 transition-colors">
                            <Eye size={13} /> Inspect
                          </button>
                          <button type="button" onClick={() => setConfirmReplay(ev)} disabled={replayingId === ev.stripe_event_id}
                            title="Process this event again to bring the organization's billing up to date"
                            className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-100 transition-colors disabled:opacity-50">
                            <Play size={12} className={replayingId === ev.stripe_event_id ? "animate-spin" : ""} /> {replayingId === ev.stripe_event_id ? "Replaying…" : "Replay"}
                          </button>
                        </div>
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="mt-6 pt-4 border-t border-slate-100 flex items-center justify-between">
              <span className="text-xs text-slate-400">
                Showing {filteredEvents.length} of {events.length} loaded events.
              </span>
              {events.length >= limit && (
                <button
                  onClick={handleLoadMore}
                  disabled={loading}
                  className="rounded-full border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                >
                  {loading ? "Loading..." : `Load more (+${PAGE_SIZE})`}
                </button>
              )}
            </div>
          </>
        )}
      </div>

      {/* Event Details Drawer/Modal */}
      {selectedEvent && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm p-4">
          <div className="bg-white rounded-3xl max-w-3xl w-full p-6 shadow-2xl space-y-4 max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between border-b border-slate-100 pb-4">
              <div>
                <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
                  <Webhook className="h-5 w-5 text-[#3B82F6]" /> {eventLabel(selectedEvent.event_type)}
                </h3>
                <p className="mt-0.5 text-xs text-slate-500">{eventHelp(selectedEvent.event_type)}</p>
                <p className="mt-0.5 flex items-center text-xs text-slate-400 font-mono">{selectedEvent.stripe_event_id}<CopyId id={selectedEvent.stripe_event_id} /></p>
              </div>
              <button
                onClick={() => setSelectedEvent(null)}
                className="p-1 rounded-full text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
              >
                <X size={20} />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-4 text-xs">
              <div>
                <span className="text-slate-400 block">Organization</span>
                <span className="font-semibold text-slate-800">{selectedEvent.organization_name || (selectedEvent.organization_id ? `Org #${selectedEvent.organization_id}` : "Not linked")}{money(selectedEvent.amount_cents, selectedEvent.currency) ? ` · ${money(selectedEvent.amount_cents, selectedEvent.currency)}` : ""}</span>
              </div>
              <div>
                <span className="text-slate-400 block">Status</span>
                <span className={`font-semibold ${selectedEvent.processed ? "text-emerald-700" : "text-red-700"}`}>
                  {selectedEvent.processed ? "Processed Successfully" : "Failed / Pending"}
                </span>
              </div>
              <div>
                <span className="text-slate-400 block">Received At</span>
                <span className="text-slate-700">{selectedEvent.created_at ? formatDateTime(selectedEvent.created_at) : "—"}</span>
              </div>
              <div>
                <span className="text-slate-400 block">Processed At</span>
                <span className="text-slate-700">{selectedEvent.processed_at ? formatDateTime(selectedEvent.processed_at) : "—"}</span>
              </div>
            </div>

            {selectedEvent.error_message && (
              <div className="rounded-2xl border border-red-200 bg-red-50 p-3 text-xs text-red-700 font-mono">
                <span className="font-bold block mb-1">Error Trace:</span>
                {selectedEvent.error_message}
              </div>
            )}

            <div className="flex-1 overflow-y-auto min-h-[200px]">
              <span className="text-xs font-semibold text-slate-500 block mb-2">Raw JSON Payload</span>
              <pre className="rounded-2xl bg-slate-900 text-slate-200 p-4 text-xs font-mono overflow-x-auto whitespace-pre-wrap">
                {selectedEvent.payload ? JSON.stringify(selectedEvent.payload, null, 2) : "No payload recorded"}
              </pre>
            </div>

            <div className="flex items-center justify-end gap-3 pt-3 border-t border-slate-100">
              <button
                onClick={() => setSelectedEvent(null)}
                className="px-4 py-2 text-xs font-semibold rounded-full border border-slate-200 text-slate-600 hover:bg-slate-50"
              >
                Close
              </button>
              <button
                onClick={() => setConfirmReplay(selectedEvent)}
                disabled={replayingId === selectedEvent.stripe_event_id}
                className="flex items-center gap-2 px-5 py-2 text-xs font-semibold rounded-full bg-[#3B82F6] text-white hover:bg-[#2563EB] disabled:opacity-50"
              >
                <Play size={14} className={replayingId === selectedEvent.stripe_event_id ? "animate-spin" : ""} />
                {replayingId === selectedEvent.stripe_event_id ? "Replaying..." : "Replay Event"}
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmReplay && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/50 p-4">
          <div role="dialog" aria-modal="true" aria-labelledby="replay-title" className="w-full max-w-md rounded-3xl bg-white p-6 shadow-2xl">
            <h3 id="replay-title" className="text-base font-bold text-slate-900">Replay "{eventLabel(confirmReplay.event_type)}"?</h3>
            <p className="mt-2 text-sm text-slate-600">
              The platform processes this event again, as if Stripe had just sent it
              {confirmReplay.organization_name ? <> for <span className="font-semibold">{confirmReplay.organization_name}</span></> : null}.
              Use it when billing looks out of date or the event failed. Nothing is charged or refunded in Stripe, and
              applying the same event twice changes nothing.
            </p>
            <div className="mt-5 flex justify-end gap-3">
              <button type="button" onClick={() => setConfirmReplay(null)} className="rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50">Cancel</button>
              <button type="button" onClick={() => handleReplay(confirmReplay)} className="rounded-full bg-[#3B82F6] px-5 py-2 text-xs font-semibold text-white hover:bg-[#2563EB]">Replay event</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
