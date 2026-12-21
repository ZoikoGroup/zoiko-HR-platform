import React, { useState, useEffect, useCallback } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { billingService } from "../../service/billingService";
import {
  ArrowLeft, CreditCard, Loader2, CheckCircle2, XCircle, FileText, Building2,
} from "lucide-react";
import zoikoIcon from "../../assets/zoikohr-icon-svg.svg";

const BLUE = "#3B82F6";
const EMERALD = "#10B981";
const RED = "#EF4444";
const INK = "#0A1128";
const INK_SOFT = "#475569";
const LINE = "rgba(10,17,40,0.08)";

export default function PayInvoicePage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const invoiceNumber = searchParams.get("invoice");

  const [invoice, setInvoice] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [paying, setPaying] = useState(false);
  const [toast, setToast] = useState(null);

  const notify = (message, type = "error") => {
    setToast({ message, type });
    setTimeout(() => setToast(null), 5000);
  };

  const load = useCallback(() => {
    if (!invoiceNumber) {
      setError("No invoice number was provided.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    billingService.getQuotationInvoice(invoiceNumber)
      .then((res) => setInvoice(res))
      .catch((err) => setError(err?.message || "Unable to load this invoice."))
      .finally(() => setLoading(false));
  }, [invoiceNumber]);

  useEffect(() => {
    load();
  }, [load]);

  // Back from Stripe: confirm the Checkout Session with the server. Stripe's webhook may never reach the
  // server, and without this call the payment was never recorded, so a paying organization stayed on the free
  // evaluation. The endpoint is idempotent, so a webhook that also arrives changes nothing.
  const [confirming, setConfirming] = useState(false);
  const [paid, setPaid] = useState(false);
  const confirmPayment = useCallback((sessionId, organizationId, attempt = 0) => {
    setConfirming(true);
    billingService.confirmCheckoutSession({ organization_id: organizationId, checkout_session_id: sessionId })
      .then((res) => {
        if (res?.status === "confirmed") {
          setConfirming(false);
          setPaid(true);
          notify(res?.message || "Payment confirmed. Your plan is now active.", "success");
          load();
        } else if (res?.status === "pending" && attempt < 8) {
          setTimeout(() => confirmPayment(sessionId, organizationId, attempt + 1), 1500);
        } else {
          setConfirming(false);
          notify(res?.message || "Your payment is still being processed. Refresh this page in a minute.",
            res?.status === "pending" ? "success" : "error");
          load();
        }
      })
      .catch((err) => {
        setConfirming(false);
        notify(err?.message || "We could not confirm your payment yet. Refresh this page in a minute.", "error");
      });
  }, [load]);

  const returnSessionId = searchParams.get("payment") === "success" ? searchParams.get("session_id") : null;
  const returnOrgId = invoice?.organization_id;
  useEffect(() => {
    if (!returnSessionId || !returnOrgId) return;
    const next = new URLSearchParams(searchParams);
    next.delete("payment");
    next.delete("session_id");
    setSearchParams(next, { replace: true });
    confirmPayment(returnSessionId, returnOrgId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [returnSessionId, returnOrgId]);

  useEffect(() => {
    const paymentStatus = searchParams.get("payment");
    if (paymentStatus === "success" && !searchParams.get("session_id")) {
      notify("Payment received. Your plan will update in a moment.", "success");
      searchParams.delete("payment");
      setSearchParams(searchParams, { replace: true });
    } else if (paymentStatus === "cancelled") {
      notify("Stripe checkout was cancelled.", "error");
      searchParams.delete("payment");
      setSearchParams(searchParams, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handlePay = () => {
    if (!invoice) return;
    setPaying(true);
    const origin = window.location.origin;
    const payload = {
      plan_id: invoice.plan_id,
      organization_id: invoice.organization_id,
      billing_cycle: invoice.billing_cycle,
      success_url: `${origin}/organization-admin/pay-invoice?invoice=${invoiceNumber}&payment=success`,
      cancel_url: `${origin}/organization-admin/pay-invoice?invoice=${invoiceNumber}&payment=cancelled`,
    };
    billingService.createCheckoutSession(payload)
      .then((res) => {
        if (res?.checkout_url) {
          notify("Redirecting to Stripe secure checkout...", "success");
          window.location.href = res.checkout_url;
        } else {
          load();
        }
      })
      .catch((err) => notify(err?.message || "Stripe checkout session failed.", "error"))
      .finally(() => setPaying(false));
  };

  if (loading || confirming) {
    return (
      <div className="font-['Inter',system-ui,sans-serif] space-y-6">
        <div className="text-center py-20 text-[13px] flex items-center justify-center gap-2" style={{ color: INK_SOFT }}>
          <Loader2 className="w-4 h-4 animate-spin" /> {confirming ? "Confirming your payment..." : "Loading invoice..."}
        </div>
      </div>
    );
  }

  if (error || !invoice) {
    return (
      <div className="font-['Inter',system-ui,sans-serif] space-y-6">
        <div className="max-w-md mx-auto mt-16 rounded-2xl bg-white border border-slate-200 p-8 text-center shadow-sm">
          <XCircle className="w-10 h-10 mx-auto mb-3" style={{ color: RED }} />
          <p className="text-[14px] font-semibold" style={{ color: INK }}>Unable to load invoice</p>
          <p className="text-[12.5px] mt-1" style={{ color: INK_SOFT }}>{error || "This invoice could not be found."}</p>
          <button onClick={() => navigate("/organization-admin/billing-and-plan")} className="mt-5 text-[12.5px] font-semibold cursor-pointer text-blue-600 hover:text-blue-700">
            Back to Billing &amp; Plan
          </button>
        </div>
      </div>
    );
  }

  const alreadyAccepted = invoice.status === "accepted" || invoice.status === "ACCEPTED";

  return (
    <div className="font-['Inter',system-ui,sans-serif] space-y-6">
      {toast ? (
        <div className="fixed top-4 right-4 z-50 rounded-xl px-4 py-3 text-[12.5px] font-semibold shadow-lg transition-all"
          style={{ background: toast.type === "error" ? RED : EMERALD, color: "#fff" }}>
          {toast.message}
        </div>
      ) : null}

      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <button onClick={() => navigate("/organization-admin/billing-and-plan")} className="flex items-center gap-1.5 text-xs font-semibold mb-4 cursor-pointer text-blue-600 hover:text-blue-700">
          <ArrowLeft className="w-3.5 h-3.5" strokeWidth={2.5} />
          Back to Billing &amp; Plan
        </button>
        <div className="flex items-center gap-3.5">
          <div className="w-11 h-11 rounded-2xl bg-blue-50 border border-blue-100 flex items-center justify-center flex-shrink-0">
            <img src={zoikoIcon} className="w-7 h-7" alt="ZoikoHR" />
          </div>
          <div>
            <h1 className="font-['Sora',system-ui,sans-serif] text-2xl sm:text-[26px] font-bold tracking-tight text-slate-900">Pay Invoice</h1>
            <p className="text-xs sm:text-[13px] text-slate-500 mt-1">Complete your payment securely via Stripe</p>
          </div>
        </div>
      </header>

      <div className="max-w-lg mx-auto rounded-2xl border bg-white p-6 shadow-[0_1px_2px_rgba(10,17,40,0.04),0_8px_24px_-12px_rgba(10,17,40,0.10)]" style={{ borderColor: LINE }}>
        <div className="flex items-center gap-2 mb-5">
          <FileText className="w-5 h-5" style={{ color: BLUE }} />
          <span className="text-[15px] font-bold" style={{ color: INK }}>Invoice {invoice.invoice_number}</span>
        </div>

        <div className="rounded-xl p-4 mb-5" style={{ background: "#F8FAFC", border: `1px solid ${LINE}` }}>
          <div className="flex items-center gap-2 mb-3">
            <Building2 className="w-4 h-4" style={{ color: INK_SOFT }} />
            <span className="text-[13px] font-semibold" style={{ color: INK }}>{invoice.organization_name}</span>
          </div>
          <div className="grid grid-cols-2 gap-3 text-[12.5px]">
            <div>
              <p style={{ color: INK_SOFT }}>Plan</p>
              <p className="font-semibold" style={{ color: INK }}>{invoice.plan_name} ({invoice.billing_cycle})</p>
            </div>
            <div>
              <p style={{ color: INK_SOFT }}>Quote #</p>
              <p className="font-semibold" style={{ color: INK }}>{invoice.quote_number}</p>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between mb-6 px-1">
          <span className="text-[13px]" style={{ color: INK_SOFT }}>Amount Due</span>
          <span className="text-2xl font-extrabold" style={{ color: INK }}>{invoice.amount_display}</span>
        </div>

        {paid ? (
          <div className="space-y-3">
            <div className="flex items-center gap-2 text-[12.5px] rounded-xl p-3" style={{ background: "#ECFDF5", color: "#065F46" }}>
              <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
              Paid. Your plan is active and the free evaluation has ended.
            </div>
            <button
              onClick={() => navigate("/organization-admin/billing-and-plan")}
              className="w-full py-3 px-4 rounded-xl text-[13.5px] font-bold cursor-pointer bg-blue-600 hover:bg-blue-700 text-white shadow-sm"
            >
              View your plan
            </button>
          </div>
        ) : alreadyAccepted ? (
          <button
            onClick={handlePay}
            disabled={paying}
            className="w-full py-3 px-4 rounded-xl text-[13.5px] font-bold flex items-center justify-center gap-2 cursor-pointer transition-all disabled:opacity-60 bg-blue-600 hover:bg-blue-700 text-white shadow-sm hover:shadow"
          >
            {paying ? <Loader2 className="w-4 h-4 animate-spin" /> : <CreditCard className="w-4 h-4" />}
            {paying ? "Redirecting to Stripe..." : "Pay with Stripe"}
          </button>
        ) : (
          <div className="flex items-center gap-2 text-[12.5px] rounded-xl p-3" style={{ background: "#FEF3C7", color: "#92400E" }}>
            <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
            This quotation must be accepted before payment can be made.
          </div>
        )}
      </div>
    </div>
  );
}
