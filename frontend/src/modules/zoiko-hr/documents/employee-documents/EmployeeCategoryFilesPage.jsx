import { useState } from "react";
import { useParams } from "react-router-dom";
import { BellRing, Download, Eye, FileText, Trash2, Undo2 } from "lucide-react";
import { OrganizationDocumentsLayout } from "../ui";
import SectionState from "../components/SectionState";
import StatusChip from "../components/StatusChip";
import DocsBreadcrumb from "../components/DocsBreadcrumb";
import FilePreviewDrawer from "../components/FilePreviewDrawer";
import ReminderDialog from "../components/ReminderDialog";
import DecisionDialog from "../components/DecisionDialog";
import { useEmployeeCategoryFiles, useRemoveDocument, useRevokeApproval, useSendReminder } from "../hooks/useEmployeeDocuments";
import { getDocumentFile } from "../../../../service/hrService";
import { saveBlobAs } from "../../../../utils/documents";
import { formatDate } from "../../../../utils/dateTime";
import { EXPIRY_SOON_DAYS, reminderNotice } from "../constants";

const LINK_TO_QUEUE = new Set(["pending_approval", "rejected", "reupload_requested"]);
// BUG-28: an approval can be taken back when issues are found later (an expired or re-upload-requested file still has its
// approved copy); any file can be deleted. Both ask for a reason and a confirmation and are recorded in the Audit Log.
export const CAN_REVOKE = new Set(["approved", "expired", "reupload_requested"]);

function expiryTone(iso) {
  if (!iso) return "";
  const days = (new Date(iso) - new Date()) / 86400000;
  if (days < 0) return "text-rose-700 font-semibold";
  if (days <= EXPIRY_SOON_DAYS) return "text-amber-700 font-semibold";
  return "";
}

/**
 * Admin → Employee Documents, level 3 (docs/new_docs/ZHR-DOCS-ARCH-001 §17 A2): the files in one container. Preview,
 * download and remind. A pending or rejected file links to its item in Approval Workflow, where new uploads are decided.
 * BUG-28: an approved file can have its approval revoked, and any file can be deleted (reason + confirmation, audited).
 */
export default function EmployeeCategoryFilesPage() {
  const { employeeId, categoryId } = useParams();
  const query = useEmployeeCategoryFiles(employeeId, categoryId);
  const remind = useSendReminder();
  const [previewing, setPreviewing] = useState(null);
  const [reminding, setReminding] = useState(false);
  const [notice, setNotice] = useState(null);
  const [acting, setActing] = useState(null);           // { mode: "revoke" | "delete", file }
  const revoke = useRevokeApproval();
  const removeDoc = useRemoveDocument();
  const employeeName = query.data?.employee?.name || "Employee";
  const categoryName = query.data?.category?.name || "Documents";

  const download = async (f) => {
    try {
      const { blob, filename } = await getDocumentFile(f.id);
      saveBlobAs(blob, filename || f.file_name);
    } catch (e) {
      setNotice(e?.message || "The download failed.");
    }
  };

  return (
    <OrganizationDocumentsLayout title="Employee Documents" subtitle="Preview and download files. Revoke an approval or delete a file if issues are found later; new uploads are decided in Approval Workflow.">
      <div className="space-y-5">
        <DocsBreadcrumb items={[{ label: "Documents", to: "/zoiko-hr/documents" }, { label: "Employee Documents", to: "/zoiko-hr/documents/employees" },
          { label: employeeName, to: `/zoiko-hr/documents/employees/${employeeId}` }, { label: categoryName }]} />
        {notice && <p role="status" className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm">{notice}</p>}
        <SectionState query={query} label="Loading files" isEmpty={() => false}>
          {(data) => (data.files.length === 0 ? (
            <div className="flex flex-col items-center gap-3 rounded-2xl border border-dashed border-slate-300 bg-white py-14 text-center dark:bg-[#1e293b]">
              <StatusChip status="not_uploaded" />
              <p className="text-sm text-slate-600">{employeeName} hasn't uploaded their {categoryName} yet.</p>
              {data.category.can_upload && data.employee.is_active && !data.employee.is_me && (
                <button type="button" onClick={() => setReminding(true)}
                  className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700">
                  <BellRing size={16} aria-hidden="true" /> Send reminder
                </button>
              )}
            </div>
          ) : (
            <div className="overflow-x-auto rounded-2xl border border-gray-200/80 bg-white shadow-sm dark:border-[#334155] dark:bg-[#1e293b]">
              <table className="min-w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr><th className="px-4 py-3">File</th><th className="px-4 py-3">Uploaded</th><th className="px-4 py-3">Expires</th>
                    <th className="px-4 py-3">Version</th><th className="px-4 py-3">Status</th><th className="px-4 py-3"><span className="sr-only">Actions</span></th></tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {data.files.map((f) => (
                    <tr key={f.id}>
                      <td className="px-4 py-3">
                        <span className="inline-flex items-center gap-2 font-medium text-slate-900 dark:text-[#f1f5f9]"><FileText size={16} className="text-slate-400" aria-hidden="true" />{f.title}</span>
                        {f.rejection_reason && <p className="mt-1 text-xs text-slate-500">Reason: {f.rejection_reason}</p>}
                      </td>
                      <td className="px-4 py-3 text-slate-600">{f.uploaded_at ? formatDate(f.uploaded_at) : "—"}</td>
                      <td className={`px-4 py-3 ${expiryTone(f.expiry_date)}`}>{f.expiry_date ? formatDate(f.expiry_date) : "—"}</td>
                      <td className="px-4 py-3 text-slate-600">v{f.version}</td>
                      <td className="px-4 py-3">
                        <StatusChip status={f.status} href={LINK_TO_QUEUE.has(f.status) ? `/zoiko-hr/documents/approvals?tab=${f.status === "pending_approval" ? "pending" : "all"}&item=${f.id}` : undefined} />
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap justify-end gap-2">
                          <button type="button" onClick={() => setPreviewing(f)} aria-label={`Preview ${f.title}`} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">
                            <Eye size={14} aria-hidden="true" /> Preview
                          </button>
                          <button type="button" onClick={() => download(f)} aria-label={`Download ${f.title}`} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">
                            <Download size={14} aria-hidden="true" /> Download
                          </button>
                          {CAN_REVOKE.has(f.status) && (
                            <button type="button" onClick={() => setActing({ mode: "revoke", file: f })} aria-label={`Revoke approval of ${f.title}`}
                              title="Issues found after approving? Take the approval back; the employee is asked for a new copy."
                              className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100">
                              <Undo2 size={14} aria-hidden="true" /> Revoke approval
                            </button>
                          )}
                          <button type="button" onClick={() => setActing({ mode: "delete", file: f })} aria-label={`Delete ${f.title}`}
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50">
                            <Trash2 size={14} aria-hidden="true" /> Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </SectionState>
      </div>
      <DecisionDialog open={Boolean(acting)} mode={acting?.mode} item={acting ? { title: acting.file.title, employee: { name: employeeName } } : null}
        onClose={() => setActing(null)}
        onSubmit={async ({ reasonCode, note }) => {
          const f = acting.file;
          if (acting.mode === "revoke") {
            await revoke.mutateAsync({ documentId: f.id, versionId: f.version_id, reasonCode, note });
            setNotice(`Approval of ${f.title} revoked. ${employeeName} is told the reason and can upload a new copy.`);
          } else {
            await removeDoc.mutateAsync({ documentId: f.id, reasonCode, note });
            setNotice(`${f.title} was deleted. The reason is recorded in the Audit Log.`);
          }
        }} />
      <FilePreviewDrawer open={Boolean(previewing)} documentId={previewing?.id} title={previewing?.title} onClose={() => setPreviewing(null)} />
      <ReminderDialog open={reminding} who={employeeName} what={`They will be asked to upload their ${categoryName}.`} onClose={() => setReminding(false)}
        onSubmit={async ({ message, scheduledFor }) => {
          const r = await remind.mutateAsync({ employeeId: Number(employeeId), categoryIds: [Number(categoryId)], message, scheduledFor });
          setNotice(reminderNotice(r));
        }} />
    </OrganizationDocumentsLayout>
  );
}
