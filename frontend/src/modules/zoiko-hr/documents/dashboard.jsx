import { useState, useEffect } from "react";
import {
  FileText, Clock, AlertTriangle, CheckCircle, XCircle, TrendingUp,
  RefreshCw, CalendarClock, Users, Ban, Settings2, FolderCog
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer } from "recharts";
import { OrganizationDocumentsLayout } from "./ui";
import FilePreviewDrawer from "./components/FilePreviewDrawer";
import ActionMenu from "./components/ActionMenu";
import { fmtDateTime, toDate } from "./generated/docUi";
import { getDocuments, getDocumentDashboardStats } from "../../../service/hrService";
import { formatDate } from "../../../utils/dateTime";

const STATUS_META = {
  pending:  { label: "Pending",  bg: "bg-amber-50",   text: "text-amber-700",  border: "border-amber-200",  dot: "bg-amber-500"  },
  approved: { label: "Approved", bg: "bg-emerald-50",  text: "text-emerald-700", border: "border-emerald-200", dot: "bg-emerald-500" },
  rejected: { label: "Rejected", bg: "bg-rose-50",    text: "text-rose-700",   border: "border-rose-200",   dot: "bg-rose-500"   },
  expired:  { label: "Expired",  bg: "bg-slate-100",  text: "text-slate-500",  border: "border-slate-200",  dot: "bg-slate-400"  },
  reupload_requested: { label: "Re-upload requested", bg: "bg-violet-50", text: "text-violet-700", border: "border-violet-200", dot: "bg-violet-500" },
};
// BUG-27: a status the badge does not know is shown as itself, never disguised as "Pending".
const statusMeta = (status) => STATUS_META[status] || {
  label: String(status || "Unknown").replace(/_/g, " ").replace(/^\w/, (ch) => ch.toUpperCase()),
  bg: "bg-slate-50", text: "text-slate-600", border: "border-slate-200", dot: "bg-slate-400",
};
const StatusBadge = ({ status }) => {
  const m = statusMeta(status);
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border ${m.bg} ${m.text} ${m.border}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${m.dot}`} />
      {m.label}
    </span>
  );
};
const CAT_COLORS = {
  company:  "bg-blue-50 text-blue-700 border-blue-200",
  employee: "bg-emerald-50 text-emerald-700 border-emerald-200",
  contract: "bg-cyan-50 text-cyan-700 border-cyan-200",
  policy:   "bg-teal-50 text-teal-700 border-teal-200",
};
const CategoryPill = ({ category }) => {
  const cls = CAT_COLORS[category?.toLowerCase()] || "bg-slate-100 text-slate-600 border-slate-200";
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium border capitalize ${cls}`}>
      {category || "other"}
    </span>
  );
};
const fmtDate = (iso) => {
  if (!iso) return "—";
  return formatDate(iso);
};

const APPROVALS = "/zoiko-hr/documents/approvals";
const RECENT_STEP = 6;
// Where each card / row opens: the Approval Workflow lists every document and filters by status in the URL.
const approvalsLink = (patch) => `${APPROVALS}?${new URLSearchParams(patch).toString()}`;

// BUG-9: say what the number means instead of a bare "0d".
const expiryLabel = (days) => {
  if (days == null) return "No expiry date";
  if (days < 0) return `Expired ${-days} day${days === -1 ? "" : "s"} ago`;
  if (days === 0) return "Expires today";
  if (days === 1) return "Expires tomorrow";
  return `Expires in ${days} days`;
};

const PIE_COLORS = { pending: "#f59e0b", approved: "#10b981", rejected: "#f43f5e", reupload_requested: "#8b5cf6", expired: "#94a3b8" };

export default function DocumentsDashboard() {
  const [docs, setDocs]       = useState([]);
  const [stats, setStats]     = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);
  const [notice, setNotice]   = useState(null);
  const [previewing, setPreviewing] = useState(null);
  const [recentShown, setRecentShown] = useState(RECENT_STEP);   // { id, title } of the document open in the preview drawer
  const navigate = useNavigate();

  const load = () => {
    setLoading(true);
    setError(null);
    Promise.all([
      getDocuments().then(res => { const raw = res?.data; setDocs(Array.isArray(raw) ? raw : (raw?.items || raw?.data || [])); }),
      getDocumentDashboardStats().then(res => setStats(res?.data)),
    ])
      .catch(() => setError("Could not load document stats. Check your connection."))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  // Card numbers come from the server and count exactly what the Approval Workflow list shows for that status,
  // so a card and the list it opens always agree (BUG-7). Older servers without `cards` fall back to the document list.
  const c        = stats?.cards;
  const total    = c ? c.total          : docs.length;
  const pending  = c ? c.pending_review : docs.filter(d => d.status === "pending").length;
  const approved = c ? c.approved       : docs.filter(d => d.status === "approved").length;
  const rejected = c ? c.rejected       : docs.filter(d => d.status === "rejected").length;
  const expired  = c ? c.expired        : docs.filter(d => d.status === "expired").length;
  const reupload = c ? (c.reupload_requested || 0) : docs.filter(d => d.status === "reupload_requested").length;
  const rate     = c ? c.completion_rate : (total ? Math.round((approved / total) * 100) : 0);

  // BUG-27: every status is a slice (re-upload requested included), with its count in the legend.
  const pieData = [
    { name: "Pending",             value: pending,  color: PIE_COLORS.pending  },
    { name: "Approved",            value: approved, color: PIE_COLORS.approved },
    { name: "Rejected",            value: rejected, color: PIE_COLORS.rejected },
    { name: "Re-upload requested", value: reupload, color: PIE_COLORS.reupload_requested },
    { name: "Expired",             value: expired,  color: PIE_COLORS.expired  },
  ].filter(d => d.value > 0);

  // "Documents by owner" (BUG-6): every group listed, 0 included, so the breakdown reads clearly.
  const owners     = stats?.by_owner || [];
  const ownerTotal = owners.reduce((n, o) => n + o.count, 0);
  const OWNER_LINKS = { company: "/zoiko-hr/documents/company-documents" };
  const OWNER_BARS  = { employee: "bg-emerald-500", manager: "bg-indigo-500", hr_admin: "bg-fuchsia-500", company: "bg-blue-500", unassigned: "bg-slate-400" };

  // Newest first (BUG-8): by the full timestamp (stored as UTC), the higher id breaking a same-second tie.
  const addedAt = (d) => toDate(d.created_at)?.getTime() || 0;
  // BUG-27: the server sends these from the same rows the chart counts, so their statuses always match its slices.
  // BUG-44: the server sends up to 30; 6 are shown and "View more" adds 6 at a time, then "View all documents" opens the list
  const recentAll = Array.isArray(stats?.recent) ? stats.recent : [...docs]
    .sort((a, b) => (addedAt(b) - addedAt(a)) || ((b.id || 0) - (a.id || 0)))
    .slice(0, 30);
  const recent = recentAll.slice(0, recentShown);
  const moreRecent = recentAll.length - recent.length;

  const expiring = stats?.expiring_soon || [];

  const statCards = [
    { label: "Total Documents", value: total, count: total, to: approvalsLink({ tab: "all" }), empty: "No documents have been added yet.",    Icon: FileText,      bg: "bg-blue-50",  text: "text-blue-600",  border: "border-l-4 border-blue-500"  },
    { label: "Pending Review",  value: pending, count: pending, to: approvalsLink({ tab: "pending" }), empty: "No documents are waiting for review.",  Icon: Clock,         bg: "bg-amber-50",   text: "text-amber-600",   border: "border-l-4 border-amber-500"   },
    { label: "Approved",        value: approved, count: approved, to: approvalsLink({ tab: "all", status: "approved" }), empty: "No documents have been approved yet.", Icon: CheckCircle,   bg: "bg-emerald-50", text: "text-emerald-600", border: "border-l-4 border-emerald-500" },
    { label: "Rejected",        value: rejected, count: rejected, to: approvalsLink({ tab: "all", status: "rejected" }), empty: "No documents have been rejected.", Icon: XCircle,       bg: "bg-rose-50",    text: "text-rose-600",    border: "border-l-4 border-rose-500"    },
    { label: "Expired",         value: expired, count: expired, to: approvalsLink({ tab: "all", status: "expired" }), empty: "No documents have expired.",  Icon: Ban,           bg: "bg-slate-100",  text: "text-slate-500",   border: "border-l-4 border-slate-400"   },
    { label: "Completion Rate",
      value: `${rate}%`, count: total, to: "/zoiko-hr/documents/employees", empty: "No documents yet, so there is no completion rate to show.",
      Icon: TrendingUp, bg: "bg-blue-50", text: "text-blue-600", border: "border-l-4 border-blue-500" },
  ];

  return (
    <OrganizationDocumentsLayout
      title="Dashboard"
      subtitle="Document readiness, review activity and expiry tracking across your organization."
      actions={
        <>
          <button onClick={load} className="flex items-center gap-2 rounded-xl bg-white/10 px-3 py-2 text-sm font-semibold text-white ring-1 ring-white/20 transition-colors hover:bg-white/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
            <RefreshCw className="h-4 w-4" /> Refresh
          </button>
          {/* BUG-5: Automation is a setting, not a dashboard action: it lives in the "⋯" menu, out of the way. */}
          <ActionMenu label="More actions"
            buttonClassName="flex items-center rounded-xl bg-white/10 p-2 text-white ring-1 ring-white/20 transition-colors hover:bg-white/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300"
            items={[
              { label: "Automation settings", icon: Settings2, onSelect: () => navigate("/zoiko-hr/documents/settings/automation") },
              { label: "Manage categories", icon: FolderCog, onSelect: () => navigate("/zoiko-hr/documents/settings/categories") },
            ]} />
        </>
      }
    >
      <div className="space-y-8 pb-10">
        {loading ? (
          <div className="flex flex-col items-center justify-center py-20 gap-3 text-slate-400">
            <svg className="animate-spin h-8 w-8 text-blue-500" viewBox="0 0 24 24" fill="none">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
            </svg>
            <span className="text-sm font-medium">Loading document stats…</span>
          </div>
        ) : error ? (
          <div className="text-center py-16 text-rose-500 text-sm font-medium bg-rose-50 rounded-xl border border-rose-100 p-6">{error}</div>
        ) : (
          <>
            {/* KPI Cards */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
              {statCards.map(s => (
                <button key={s.label} type="button"
                  onClick={() => { if (s.count > 0) navigate(s.to); else setNotice(s.empty); }}
                  aria-label={`${s.label}: ${s.value}. ${s.count > 0 ? "Open the list" : s.empty}`}
                  className={`text-left cursor-pointer bg-white rounded-xl border border-gray-100 shadow-sm p-4 hover:shadow-md hover:-translate-y-0.5 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${s.border}`}>
                  <div className={`p-2 rounded-lg ${s.bg} w-fit mb-3`}><s.Icon className={`w-4 h-4 ${s.text}`} /></div>
                  <p className="text-2xl font-bold text-slate-900">{s.value}</p>
                  <p className="text-xs text-slate-400 mt-0.5 font-medium">{s.label}</p>
                </button>
              ))}
            </div>
            {notice && (
              <div role="status" className="flex items-center justify-between gap-3 rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-blue-800">
                <span>{notice}</span>
                <button type="button" onClick={() => setNotice(null)} className="text-xs font-semibold text-blue-700 hover:underline">Dismiss</button>
              </div>
            )}

            {/* Expiring Soon Alert */}
            {expiring.length > 0 && (
              <div className="bg-rose-50 border border-rose-200 rounded-2xl p-5">
                <div className="flex items-center gap-2 mb-3">
                  <AlertTriangle className="w-5 h-5 text-rose-600" />
                  <h3 className="text-sm font-bold text-rose-800 uppercase tracking-wide">Expiring Soon — {expiring.length} document{expiring.length !== 1 ? "s" : ""}</h3>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                  {expiring.map(e => (
                    <button key={e.id} type="button" onClick={() => setPreviewing(e)} aria-label={`Open ${e.title}`}
                      className="text-left cursor-pointer bg-white rounded-xl border border-rose-100 p-4 flex items-center justify-between shadow-sm hover:shadow-md hover:border-rose-300 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-300">
                      <div>
                        <p className="text-sm font-semibold text-slate-800">{e.title}</p>
                        <p className="text-xs text-slate-500 mt-0.5">
                          {e.employee_name && <>{e.employee_name} · </>}
                          Expires {fmtDate(e.expiry_date)}
                        </p>
                      </div>
                      <span title={`${expiryLabel(e.days_remaining)} (${fmtDate(e.expiry_date)}). Click to open the document.`}
                        className={`ml-3 shrink-0 whitespace-nowrap text-xs font-bold px-2.5 py-1 rounded-full ${e.days_remaining <= 7 ? "bg-rose-100 text-rose-700" : "bg-amber-100 text-amber-700"}`}>
                        {expiryLabel(e.days_remaining)}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
              {/* Recent documents */}
              <div className="lg:col-span-2 bg-white rounded-2xl border border-gray-100 shadow-sm overflow-hidden">
                <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between">
                  <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wide">Recently Added</h3>
                  <Link to={approvalsLink({ tab: "all" })} className="text-xs font-semibold text-blue-600 hover:underline">
                    {total > recent.length ? `${recent.length} of ${total}` : `${recent.length} shown`} · View all
                  </Link>
                </div>
                {recent.length === 0 ? (
                  <div className="flex flex-col items-center justify-center py-16 text-center px-4">
                    <span className="text-4xl mb-3">📂</span>
                    <p className="text-sm font-semibold text-slate-600">No documents yet</p>
                    <p className="text-xs text-slate-400 mt-1">Upload a document to see it here.</p>
                  </div>
                ) : (
                  <table className="w-full text-sm">
                    <thead className="bg-gray-50 text-xs uppercase text-gray-400">
                      <tr>
                        <th className="text-left px-6 py-3 font-semibold">Name</th>
                        <th className="text-left px-6 py-3 font-semibold">Category</th>
                        <th className="text-left px-6 py-3 font-semibold">Status</th>
                        <th className="text-left px-6 py-3 font-semibold">Added</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {recent.map(d => (
                        <tr key={d.id} onClick={() => setPreviewing(d)} title={`Open ${d.title}`}
                          className="cursor-pointer hover:bg-blue-50/60 transition-colors">
                          <td className="px-6 py-3 font-medium text-slate-800 truncate max-w-[160px]">
                            <button type="button" onClick={(ev) => { ev.stopPropagation(); setPreviewing(d); }}
                              className="max-w-full truncate text-left hover:text-blue-700 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 rounded">{d.title}</button>
                          </td>
                          <td className="px-6 py-3"><CategoryPill category={d.category} /></td>
                          <td className="px-6 py-3"><StatusBadge status={d.status} /></td>
                          <td className="px-6 py-3 text-slate-500 text-xs whitespace-nowrap">{fmtDateTime(d.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {recent.length > 0 && (
                  <div className="flex flex-wrap items-center justify-center gap-3 border-t border-gray-100 px-6 py-3" data-testid="recent-more">
                    {moreRecent > 0 && (
                      <button type="button" onClick={() => setRecentShown((n) => n + RECENT_STEP)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50 px-4 py-2 text-xs font-semibold text-blue-700 hover:bg-blue-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400">
                        View more ({Math.min(RECENT_STEP, moreRecent)} of {moreRecent} more)
                      </button>
                    )}
                    <Link to={approvalsLink({ tab: "all" })}
                      className="inline-flex items-center gap-1 rounded-xl px-3 py-2 text-xs font-semibold text-blue-700 hover:bg-blue-50 hover:underline">
                      View all documents →
                    </Link>
                  </div>
                )}
              </div>

              {/* Right column: Pie chart + Categories */}
              <div className="space-y-6">
                {/* Status Pie Chart */}
                <div className="bg-white rounded-2xl border border-gray-100 shadow-sm p-6">
                  <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wide mb-3">Status Breakdown</h3>
                  {pieData.length === 0 ? (
                    <p className="text-sm text-slate-400 text-center py-6">No data</p>
                  ) : (
                    <ResponsiveContainer width="100%" height={200}>
                      <PieChart>
                        <Pie data={pieData} dataKey="value" nameKey="name" cx="50%" cy="50%" outerRadius={70} innerRadius={40}>
                          {pieData.map((entry, i) => (
                            <Cell key={i} fill={entry.color} />
                          ))}
                        </Pie>
                        <Tooltip formatter={(value, name) => [`${value} document${value === 1 ? "" : "s"}`, name]} />
                        <Legend iconType="circle" iconSize={8}
                          formatter={(name, entry) => <span className="text-xs text-slate-600">{name} ({entry?.payload?.value ?? 0})</span>} />
                      </PieChart>
                    </ResponsiveContainer>
                  )}
                </div>

                {/* Documents by owner */}
                <div className="bg-white rounded-2xl border border-gray-100 shadow-sm p-6">
                  <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wide">Documents by owner</h3>
                  <p className="text-xs text-slate-400 mt-1 mb-4">Whose documents these are, out of {ownerTotal} in total.</p>
                  <div className="space-y-3">
                    {owners.map((o) => {
                      const pct = ownerTotal ? Math.round((o.count / ownerTotal) * 100) : 0;
                      return (
                        <Link key={o.key} to={OWNER_LINKS[o.key] || "/zoiko-hr/documents/employees"} title={o.hint}
                          className="block -mx-2 rounded-lg px-2 py-1 cursor-pointer hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
                          <div className="flex justify-between text-sm mb-1">
                            <span className="font-medium text-slate-700">{o.label}</span>
                            <span className={o.count ? "text-slate-500" : "text-slate-300"}>
                              {o.count} document{o.count === 1 ? "" : "s"} ({pct}%)
                            </span>
                          </div>
                          <div className="w-full h-2 bg-gray-100 rounded-full overflow-hidden">
                            <div className={`h-full rounded-full ${OWNER_BARS[o.key] || "bg-blue-500"}`} style={{ width: `${pct}%` }} />
                          </div>
                        </Link>
                      );
                    })}
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
      <FilePreviewDrawer open={Boolean(previewing)} documentId={previewing?.id} title={previewing?.title}
        onClose={() => setPreviewing(null)} />
    </OrganizationDocumentsLayout>
  );
}
