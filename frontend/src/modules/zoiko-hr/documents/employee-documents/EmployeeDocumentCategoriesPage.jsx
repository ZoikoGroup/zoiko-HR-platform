import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { BellRing, ChevronDown, ChevronRight, ChevronUp, Download, FilePlus2, FolderOpen, Loader2 } from "lucide-react";
import { OrganizationDocumentsLayout } from "../ui";
import SectionState from "../components/SectionState";
import StatusChip from "../components/StatusChip";
import RoleBadge from "../components/RoleBadge";
import CompletionBadge from "../components/CompletionBadge";
import DocsBreadcrumb from "../components/DocsBreadcrumb";
import ReminderDialog from "../components/ReminderDialog";
import RequestDocumentDialog from "../components/RequestDocumentDialog";
import { useCancelScheduledReminder, useDocumentEmployee, useRequestDocument, useSendReminder } from "../hooks/useEmployeeDocuments";
import { downloadEmployeeZip } from "../../../../service/documentsService";
import { saveBlobAs } from "../../../../utils/documents";
import { formatDateTime } from "../../../../utils/dateTime";
import { reminderNotice, employeeStatusHint } from "../constants";

/**
 * Admin → Employee Documents, level 2 (docs/new_docs/ZHR-DOCS-ARCH-001 §17 A2): one employee's category containers.
 * A missing required container shows "Not uploaded" and a reminder button. Read-only: no upload, no approve.
 * Only the categories that matter for this person are shown (required for them, or holding files); empty optional ones
 * fold behind "Show N more" so a record with nothing asked of it is not a wall of "Not uploaded" cards (BUG-21).
 */
export default function EmployeeDocumentCategoriesPage() {
  const { employeeId } = useParams();
  const query = useDocumentEmployee(employeeId);
  const remind = useSendReminder();
  const cancelScheduled = useCancelScheduledReminder();
  const [dialog, setDialog] = useState(null);          // { categoryIds?, what }
  const [asking, setAsking] = useState(null);          // BUG-32: { categoryId? } while requesting a document
  const requestDoc = useRequestDocument();
  const [notice, setNotice] = useState(null);
  const [zipping, setZipping] = useState(false);
  const [showAll, setShowAll] = useState(false);       // BUG-21: empty optional categories stay folded away
  const name = query.data?.employee?.name || "Employee";

  const zip = async () => {
    setZipping(true);
    setNotice(null);
    try {
      const { blob, filename } = await downloadEmployeeZip(employeeId, true);
      saveBlobAs(blob, filename);
    } catch (e) {
      setNotice(e?.message || "The download failed.");
    } finally {
      setZipping(false);
    }
  };

  return (
    <OrganizationDocumentsLayout title="Employee Documents" subtitle="Each container holds one kind of document. Employees upload; HR reviews in Approval Workflow.">
      <div className="space-y-5">
        <DocsBreadcrumb items={[{ label: "Documents", to: "/zoiko-hr/documents" }, { label: "Employee Documents", to: "/zoiko-hr/documents/employees" }, { label: name }]} />
        <SectionState query={query} skeleton="cards" label="Loading documents" isEmpty={() => false}>
          {(data) => (
            <>
              <div className="flex flex-wrap items-center gap-4 rounded-2xl border border-gray-200/80 bg-white p-5 shadow-sm dark:border-[#334155] dark:bg-[#1e293b]">
                <div className="min-w-0 flex-1">
                  <p className="text-lg font-semibold text-slate-900 dark:text-[#f1f5f9]">{data.employee.name}
                    <span className="ml-2 font-mono text-xs text-slate-500">{data.employee.employee_id_str}</span>
                    <span className="ml-2 align-middle"><RoleBadge role={data.employee.role} label={data.employee.role_label} /></span></p>
                  <p className="text-xs text-slate-500">
                    {data.last_reminder_at ? `Last reminded ${formatDateTime(data.last_reminder_at)}` : "No reminders sent yet"}
                    {!data.employee.is_active && " · No longer active"}
                  </p>
                </div>
                <CompletionBadge approved={data.employee.completion.approved} required={data.employee.completion.required} />
                <StatusChip status={data.employee.status} size="md" title={employeeStatusHint(data.employee)} />
                <button type="button" disabled={!data.employee.is_active || data.employee.can_remind === false} onClick={() => setDialog({})}
                  title={data.employee.is_me ? "This is you. You can't send a document reminder to yourself."
                    : data.employee.can_remind === false && data.employee.is_active ? "Nothing to upload or fix right now." : undefined}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                  <BellRing size={16} aria-hidden="true" /> Remind about missing
                </button>
                {!data.employee.is_me && data.employee.is_active && (
                  <button type="button" onClick={() => setAsking({})}
                    className="inline-flex items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-100">
                    <FilePlus2 size={16} aria-hidden="true" /> Request document
                  </button>
                )}
                <button type="button" onClick={zip} disabled={zipping}
                  className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60">
                  {zipping ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Download size={16} aria-hidden="true" />} Download all (ZIP)
                </button>
              </div>
              {notice && <p role="status" className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm">{notice}</p>}
              {(data.scheduled_reminders || []).length > 0 && (
                <ul aria-label="Scheduled reminders" className="space-y-2">
                  {data.scheduled_reminders.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-200 bg-blue-50 px-4 py-2 text-sm text-blue-900">
                      <span>Reminder scheduled for {formatDateTime(r.scheduled_for)}{r.category_ids?.length
                        ? ` (${data.categories.filter((c) => r.category_ids.includes(c.id)).map((c) => c.name).join(", ")})` : ""}</span>
                      <button type="button" disabled={cancelScheduled.isPending}
                        onClick={() => cancelScheduled.mutateAsync(r.id).then(() => setNotice("Scheduled reminder cancelled."), (e) => setNotice(e?.message || "That didn't work."))}
                        className="text-xs font-semibold text-blue-800 underline disabled:opacity-60">Cancel</button>
                    </li>
                  ))}
                </ul>
              )}
              {(() => {
                const matters = (c) => c.is_required || (c.file_count || 0) > 0 || c.status !== "not_uploaded";
                const shown = data.categories.filter(matters);
                const folded = data.categories.filter((c) => !matters(c));
                const list = showAll ? data.categories : shown;
                return (
                  <>
                    {shown.length === 0 && !showAll && (
                      <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-8 text-center dark:border-[#334155] dark:bg-[#1e293b]">
                        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">No documents needed from {data.employee.name}</p>
                        <p className="mt-1 text-xs text-slate-500">No category is required for them and nothing has been uploaded yet.</p>
                      </div>
                    )}
                    {list.length > 0 && (
              <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {list.map((c) => (
                  // BUG-22: the whole card opens the container. The title's link stretches over the card (keyboard, middle-click
                  // and "open in new tab" all work); the reminder button sits above it.
                  <li key={c.id} title={`Open ${c.name}`}
                    className="group relative flex cursor-pointer flex-col gap-3 rounded-2xl border border-gray-200/80 bg-white p-4 shadow-sm transition duration-200 focus-within:ring-2 focus-within:ring-blue-400 hover:-translate-y-0.5 hover:border-blue-300 hover:shadow-md dark:border-[#334155] dark:bg-[#1e293b] dark:hover:border-blue-500/60">
                    <div className="flex items-start gap-3">
                      <span className="rounded-xl bg-blue-50 p-2 text-blue-700 transition group-hover:bg-blue-600 group-hover:text-white"><FolderOpen size={18} aria-hidden="true" /></span>
                      <div className="min-w-0 flex-1">
                        <Link to={`/zoiko-hr/documents/employees/${employeeId}/${c.id}`}
                          className="font-semibold text-slate-900 outline-none after:absolute after:inset-0 after:rounded-2xl after:content-[''] group-hover:text-blue-700 dark:text-[#f1f5f9]">{c.name}</Link>
                        <p className="text-xs text-slate-500">{c.file_count} file{c.file_count === 1 ? "" : "s"} · {c.is_required ? "Required" : "Optional"}
                          {c.uploader !== "employee" && " · Issued by HR"}</p>
                      </div>
                      <StatusChip status={c.status} />
                    </div>
                    <span aria-hidden="true" className="pointer-events-none -mt-1 inline-flex items-center gap-1 self-end text-xs font-semibold text-blue-700 opacity-0 transition group-hover:opacity-100 dark:text-blue-300">
                      Open <ChevronRight size={14} />
                    </span>
                    {c.request && (
                      <p className={`text-xs font-medium ${c.request.state === "overdue" ? "text-rose-700" : c.request.state === "uploaded" ? "text-emerald-700" : "text-blue-700"}`}>
                        {c.request.state === "uploaded" ? "Requested, now uploaded"
                          : c.request.state === "cancelled" ? "Request closed"
                          : `Requested ${formatDateTime(c.request.requested_at)}${c.request.due_at ? ` · due ${formatDateTime(c.request.due_at)}` : ""}${c.request.state === "overdue" ? " · overdue" : ""}`}
                        {c.request.message && <span className="block font-normal text-slate-500">“{c.request.message}”</span>}
                      </p>
                    )}
                    {c.can_upload && data.employee.is_active && !data.employee.is_me && c.status !== "pending_approval"
                      && !["waiting", "overdue"].includes(c.request?.state) && (
                      <button type="button" onClick={(ev) => { ev.stopPropagation(); setAsking({ categoryId: c.id }); }}
                        className="relative z-10 inline-flex items-center gap-1.5 self-start text-xs font-semibold text-blue-700 hover:underline">
                        <FilePlus2 size={14} aria-hidden="true" /> {c.status === "not_uploaded" ? "Request this document" : "Request a new copy"}
                      </button>
                    )}
                    {c.is_required && c.can_upload && c.status === "not_uploaded" && data.employee.is_active && !data.employee.is_me && c.reminded_at && (
                      <p className="text-xs text-slate-500">Reminded {formatDateTime(c.reminded_at)}. The next reminder about this document can go 24 hours later.</p>
                    )}
                    {c.is_required && c.can_upload && c.status === "not_uploaded" && data.employee.is_active && !data.employee.is_me && !c.reminded_at && (
                      <button type="button" onClick={(ev) => { ev.stopPropagation(); setDialog({ categoryIds: [c.id], what: `They will be asked to upload their ${c.name}.` }); }}
                        className="relative z-10 inline-flex items-center gap-1.5 self-start text-xs font-semibold text-blue-700 hover:underline">
                        <BellRing size={14} aria-hidden="true" /> Send reminder
                      </button>
                    )}
                  </li>
                ))}
              </ul>
                    )}
                    {folded.length > 0 && (
                      <button type="button" onClick={() => setShowAll((v) => !v)} aria-expanded={showAll}
                        className="inline-flex items-center gap-1.5 text-sm font-semibold text-blue-700 hover:underline">
                        {showAll ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
                        {showAll ? "Hide optional categories with no files"
                          : `Show ${folded.length} optional categor${folded.length === 1 ? "y" : "ies"} with no files`}
                      </button>
                    )}
                  </>
                );
              })()}
            </>
          )}
        </SectionState>
      </div>
      <RequestDocumentDialog open={Boolean(asking)} who={name} categories={query.data?.categories || []} initialCategoryId={asking?.categoryId}
        onClose={() => setAsking(null)}
        onSubmit={async ({ categoryId, message, dueInDays }) => {
          const r = await requestDoc.mutateAsync({ employeeId: Number(employeeId), categoryId, message, dueInDays });
          setNotice(`${r?.category || "The document"} requested from ${name}${r?.notified === false ? " (shown in their Documents to Action; notifications are paused)" : ". They have been notified"}.`);
        }} />
      <ReminderDialog open={Boolean(dialog)} who={name} what={dialog?.what} onClose={() => setDialog(null)}
        onSubmit={async ({ message, scheduledFor }) => {
          const r = await remind.mutateAsync({ employeeId: Number(employeeId), categoryIds: dialog?.categoryIds, message, scheduledFor });
          setNotice(reminderNotice(r));
        }} />
    </OrganizationDocumentsLayout>
  );
}
