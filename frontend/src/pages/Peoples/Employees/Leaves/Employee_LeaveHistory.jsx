import { useState } from "react";
import LeaveRequestDetail, { decisionReason } from "../../../../components/employee/LeaveRequestDetail";
import EmployeePageShell from "../../../../components/employee/EmployeePageShell";
import { TableSkeleton } from "../../../../components/LoadingSkeletons";
import EmployeeStatusBadge from "../../../../components/employee/EmployeeStatusBadge";
import EmployeeDataTable from "../../../../components/employee/EmployeeDataTable";
import { formatDate } from "../../../../utils/dateTime";
import { useMyLeaveRequests } from "../../../../hooks/useMyLeave";
import { formatLeaveType, leaveTypeColor } from "../../../../utils/leaveTypeUtils";

/** Who decided the request: their name once decided, "Awaiting approval" while open, never a bare dash. */
function approverLabel(row) {
  const status = String(row.status || "").toLowerCase();
  const name = row.reviewer_name || row.approver || (row.approved_by && row.approved_by !== "-" ? row.approved_by : "");
  if (name) return name;
  if (status === "approved" || status === "rejected") return "HR team";
  if (status === "cancelled") return "Withdrawn";
  return "Awaiting approval";
}

function formatLeaveDate(dateStr) {
  if (!dateStr) return "-";
  return formatDate(dateStr);
}

export default function LeaveHistory() {
  // cached and refreshed in the background (every 30 s while visible, and on focus): see useMyLeave
  const { query, records, missingUser } = useMyLeaveRequests();
  // BUG-37: any request opens in full, with the approver's reason for a refused one
  const [openId, setOpenId] = useState(null);
  const opened = openId != null ? records.find((r) => r.id === openId) : null;
  const loading = !missingUser && query.isPending;
  const error = missingUser ? "User not found. Please log in again." : query.isError && !query.data ? (query.error?.message || "Failed to load leave history") : null;

  if (loading) {
    return (
      <EmployeePageShell title="Leave History" subtitle="Complete record of all your leave requests.">
        <div className="rounded-2xl border border-slate-200 dark:border-slate-700"><TableSkeleton rows={6} label="Loading leave history" /></div>
      </EmployeePageShell>
    );
  }

  if (error) {
    return (
      <EmployeePageShell title="Leave History" subtitle="Complete record of all your leave requests.">
        <div className="bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 px-4 py-3 rounded-lg text-sm font-medium">
          {error}
        </div>
      </EmployeePageShell>
    );
  }

  return (
    <EmployeePageShell title="Leave History" subtitle="Complete record of all your leave requests.">
      <EmployeeDataTable
        columns={[
          {key:"id", label:"ID"},
          {key:"type", label:"Type"},
          {key:"from", label:"From"},
          {key:"to", label:"To"},
          {key:"days", label:"Days"},
          {key:"appliedOn", label:"Applied On"},
          {key:"approver", label:"Approver"},
          {key:"status", label:"Status"},
        ]}
        rows={records}
        renderCell={(row, col) => {
          if (col.key === "status") {
            const why = String(row.status || "").toLowerCase() === "rejected" ? decisionReason(row) : "";
            return (
              <div className="min-w-0">
                <EmployeeStatusBadge status={row.status} />
                {why && <p className="mt-1 max-w-[14rem] truncate text-[11px] font-medium text-rose-700 dark:text-rose-300" title={why}>Reason: {why}</p>}
              </div>
            );
          }
          if (col.key === "id") return <span className="text-xs font-semibold text-gray-400 dark:text-[#94a3b8]">{row.id || row.leaveId || "-"}</span>;
          if (col.key === "type") return (
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-gray-900 dark:text-[#f1f5f9]">
              <span className="h-2 w-2 rounded-full shrink-0" style={{ backgroundColor: leaveTypeColor(row.leave_type || row.type) }} />
              {formatLeaveType(row.leave_type || row.type)}
            </span>
          );
          if (col.key === "from") return <span className="text-xs text-gray-700 dark:text-[#cbd5e1]">{formatLeaveDate(row.start_date)}</span>;
          if (col.key === "to") return <span className="text-xs text-gray-700 dark:text-[#cbd5e1]">{formatLeaveDate(row.end_date)}</span>;
          if (col.key === "days") return <span className="text-xs text-gray-700 dark:text-[#cbd5e1]">{row.days || 1}</span>;
          if (col.key === "appliedOn") return <span className="text-xs text-gray-700 dark:text-[#cbd5e1]">{formatLeaveDate(row.created_at || row.appliedOn)}</span>;
          if (col.key === "approver") return <span className="text-xs text-gray-700 dark:text-[#cbd5e1]">{approverLabel(row)}</span>;
          return row[col.key];
        }}
        actions={(row) => (
          <button type="button" onClick={() => setOpenId(row.id)} aria-label={`View leave request ${row.id}`}
            className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50 dark:border-slate-700 dark:text-blue-300 dark:hover:bg-slate-800">
            View
          </button>
        )}
        emptyMessage="No leave history found"
      />
      <LeaveRequestDetail request={opened} onClose={() => setOpenId(null)} />
    </EmployeePageShell>
  );
}
