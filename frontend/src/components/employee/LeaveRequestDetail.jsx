/**
 * components/employee/LeaveRequestDetail.jsx
 * ------------------------------------------
 * One of my leave requests in full (BUG-37 / BUG-38): dates, days, my reason, who decided and when, and, for a refused
 * request, the reason the approver gave. Opened from a card in My Leave, a row in Leave History, or the "Leave not
 * approved" notification (/employee/leaves?request=<id>).
 */
import { useEffect, useId, useRef } from "react";
import { Calendar, CheckCircle2, Clock, MessageSquareText, X, XCircle } from "lucide-react";
import EmployeeStatusBadge from "./EmployeeStatusBadge";
import { formatDate, formatDateTime } from "../../utils/dateTime";
import { formatLeaveType } from "../../utils/leaveTypeUtils";

/** The approver's reason (new requests keep it in decision_reason; older ones in approval_comments). */
export const decisionReason = (r) => (r?.decision_reason || r?.approval_comments || "").trim();
export const deciderName = (r) => r?.reviewer_name || (r?.approved_by && r.approved_by !== "-" ? r.approved_by : "");

export default function LeaveRequestDetail({ request, onClose }) {
  const titleId = useId();
  const closeBtn = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!request) return undefined;
    const back = document.activeElement;
    closeBtn.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") closeRef.current?.(); };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); back?.focus?.(); };
  }, [request]);

  if (!request) return null;
  const status = String(request.status || "").toLowerCase();
  const reason = decisionReason(request);
  const who = deciderName(request);
  const decidedOn = request.decided_at || request.reviewed_at || request.approval_date;

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} onClick={(e) => e.stopPropagation()}
        className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-t-2xl bg-white p-6 shadow-xl dark:bg-slate-900 sm:rounded-2xl">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Leave request #{request.id}</p>
            <h2 id={titleId} className="mt-0.5 text-lg font-bold text-slate-900 dark:text-slate-100">{formatLeaveType(request.leave_type || request.type)}</h2>
          </div>
          <button ref={closeBtn} type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800">
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="mt-3"><EmployeeStatusBadge status={request.status} /></div>

        {status === "rejected" && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4 dark:border-rose-900 dark:bg-rose-950/40" data-testid="leave-rejection-reason">
            <p className="flex items-center gap-2 text-sm font-semibold text-rose-800 dark:text-rose-300">
              <XCircle size={16} aria-hidden="true" /> Why it was not approved
            </p>
            <p className="mt-1.5 whitespace-pre-line text-sm text-rose-900 dark:text-rose-200">
              {reason || "No reason was recorded. Ask your manager or HR if you need one."}
            </p>
          </div>
        )}
        {status === "approved" && reason && (
          <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
            <p className="flex items-center gap-2 font-semibold"><CheckCircle2 size={16} aria-hidden="true" /> Note from the approver</p>
            <p className="mt-1.5 whitespace-pre-line">{reason}</p>
          </div>
        )}

        <dl className="mt-5 grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Dates</dt>
            <dd className="mt-1 flex items-center gap-1.5 text-slate-800 dark:text-slate-200">
              <Calendar size={14} className="text-blue-600" aria-hidden="true" />
              {formatDate(request.start_date)} → {formatDate(request.end_date)}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Days</dt>
            <dd className="mt-1 text-slate-800 dark:text-slate-200">{request.days || 1} day{(request.days || 1) === 1 ? "" : "s"}</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Applied</dt>
            <dd className="mt-1 text-slate-800 dark:text-slate-200">{request.created_at ? formatDateTime(request.created_at) : "—"}</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{status === "pending" ? "Waiting for" : "Decided"}</dt>
            <dd className="mt-1 flex items-center gap-1.5 text-slate-800 dark:text-slate-200">
              {status === "pending"
                ? <><Clock size={14} className="text-amber-500" aria-hidden="true" /> A decision from your manager or HR</>
                : `${who ? `${who}` : "HR team"}${decidedOn ? ` · ${formatDateTime(decidedOn)}` : ""}`}
            </dd>
          </div>
          {request.alternative_dates && (
            <div className="sm:col-span-2">
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Suggested other dates</dt>
              <dd className="mt-1 text-slate-800 dark:text-slate-200">{request.alternative_dates}</dd>
            </div>
          )}
          {request.reason && (
            <div className="sm:col-span-2">
              <dt className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500"><MessageSquareText size={13} aria-hidden="true" /> Your reason</dt>
              <dd className="mt-1 whitespace-pre-line text-slate-800 dark:text-slate-200">{request.reason}</dd>
            </div>
          )}
        </dl>

        <div className="mt-6 flex justify-end">
          <button type="button" onClick={onClose} className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">Close</button>
        </div>
      </div>
    </div>
  );
}
