import { useState, useMemo, useRef } from "react";
import { TableSkeleton } from "../../components/LoadingSkeletons";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { keys } from "../../service/queryKeys";
import { meaningfulTextProblem } from "../../utils/meaningfulText";
import PageHeader from "../../components/PageHeader";
import OrgPicker from "../../components/OrgPicker";
import NotificationDetailDialog from "../../components/notifications/NotificationDetailDialog";
import {
  Bell, Mail, MailOpen, Check, Trash2, Send, ChevronLeft, ChevronRight, Info, AlertTriangle, AlertCircle, X,
} from "lucide-react";
import { superAdminService } from "../../service/superAdminService";
import { formatDateTimeWithZone, formatUtc } from "../../utils/dateTime";

const ROLE_OPTIONS = [
  { value: "admin", label: "Organization Admin" },
  { value: "hr_admin", label: "HR Admin" },
  { value: "billing_admin", label: "Billing Admin" },
  { value: "manager", label: "Manager" },
  { value: "employee", label: "Employee" },
];

const EMPTY_FORM = {
  title: "", message: "", notification_type: "info", priority: "normal",
  target_type: "all", audience: "org_admins", plan: "core", roles: [],
};

const fieldCls = "w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm focus:border-[#3B82F6] focus:outline-none";
const looksLikeHtml = (text) => /<[a-z][\s\S]*>/i.test(text);

export default function NotificationCenter() {
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [actionError, setActionError] = useState(null);
  const [filter, setFilter] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [orgs, setOrgs] = useState([]); // [{id, name}]
  const [pickerKey, setPickerKey] = useState(0);
  const [sending, setSending] = useState(false);
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const sendInFlight = useRef(false);

  // The list is a query keyed by the page and the read/unread filter: a recent view needs no request, and changing the
  // page or filter keeps the previous rows on screen until the new ones arrive.
  const qc = useQueryClient();
  const params = useMemo(() => {
    const p = { page, page_size: pageSize };
    if (filter === "read") p.is_read = true;
    if (filter === "unread") p.is_read = false;
    return p;
  }, [page, pageSize, filter]);
  const listQuery = useQuery({
    queryKey: keys.superAdmin.notifications.list(params),
    queryFn: ({ signal }) => superAdminService.getNotifications(params, { signal }),
    placeholderData: keepPreviousData,
  });
  // BUG-27: the Unread tab shows how many are unread (shares the cache with the list's keys).
  const unreadParams = useMemo(() => ({ page: 1, page_size: 1, is_read: false }), []);
  const unreadQuery = useQuery({
    queryKey: keys.superAdmin.notifications.list(unreadParams),
    queryFn: ({ signal }) => superAdminService.getNotifications(unreadParams, { signal }),
  });
  const unreadCount = unreadQuery.data?.total ?? null;
  const notifications = listQuery.data?.notifications || [];
  const total = listQuery.data?.total || 0;
  const loading = listQuery.isPending;                                  // first load only; refreshes keep the rows
  const error = listQuery.isError ? (listQuery.error?.message || "Failed to load notifications.") : null;
  // After reading, deleting or sending a notification the lists (every page and filter) are stale.
  const load = () => qc.invalidateQueries({ queryKey: keys.superAdmin.notifications.all });

  const handleMarkRead = async (id) => {
    setActionError(null);
    try {
      await superAdminService.markNotificationRead(id);
      load();
    } catch (e) { setActionError(e.message || "Could not mark the notification as read."); }
  };

  const handleDelete = async (id) => {
    if (!confirm("Delete this notification? It will also disappear from recipients' inboxes.")) return;
    setActionError(null);
    try {
      await superAdminService.deleteNotification(id);
      load();
    } catch (e) { setActionError(e.message || "Could not delete the notification."); }
  };

  const buildPayload = () => {
    const payload = {
      title: form.title.trim(),
      notification_type: form.notification_type,
      priority: form.priority,
      target_type: form.target_type,
    };
    if (looksLikeHtml(form.message)) payload.body_html = form.message;
    else payload.message = form.message;
    if (form.target_type === "organization") {
      payload.target_org_ids = orgs.map((o) => o.id);
      payload.audience = form.audience;
    }
    if (form.target_type === "plan") {
      // organizations on a plan: the server works out who receives it; the platform never gets or sends a list of people
      payload.target_type = "organization";
      payload.target_plans = [form.plan];
      payload.audience = form.audience;
    }
    if (form.target_type === "role") payload.target_roles = form.roles;
    return payload;
  };

  const validateFields = (f = form) => {
    const errs = {};
    const t = meaningfulTextProblem(f.title, "Title", 3, 120);
    if (t) errs.title = t;
    const m = meaningfulTextProblem(f.message, "Message", 5, 5000);
    if (m) errs.message = m;
    return errs;
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    if (sendInFlight.current) return;
    setFormError(null);
    const errs = validateFields();
    setFieldErrors(errs);
    if (Object.keys(errs).length) {
      document.getElementById(errs.title ? "nc-title" : "nc-message")?.focus();
      return;
    }
    if (form.target_type === "organization" && orgs.length === 0) { setFormError("Select at least one organization."); return; }
    if (form.target_type === "role" && form.roles.length === 0) { setFormError("Select at least one role."); return; }
    sendInFlight.current = true;
    setSending(true);
    try {
      await superAdminService.createNotification(buildPayload());
      setShowCreate(false);
      setForm(EMPTY_FORM);
      setOrgs([]);
      setPage(1);
      load();
    } catch (err) {
      const field = err?.response?.data?.detail?.field || err?.detail?.field;
      if (field === "title" || field === "message") setFieldErrors({ [field]: err.message });
      else setFormError(err.message || "Could not send the notification.");
    } finally {
      sendInFlight.current = false;
      setSending(false);
    }
  };

  const priorityIcon = (p) => {
    if (p === "critical") return <AlertCircle className="h-4 w-4 text-red-500" />;
    if (p === "high") return <AlertTriangle className="h-4 w-4 text-orange-500" />;
    return <Info className="h-4 w-4 text-blue-500" />;
  };

  const toggleRole = (value) =>
    setForm((f) => ({ ...f, roles: f.roles.includes(value) ? f.roles.filter((r) => r !== value) : [...f.roles, value] }));

  const totalPages = Math.ceil(total / pageSize);

  return (
    <div>
      <PageHeader
        title="Notification Center"
        description="Send and manage platform-wide notifications"
        icon={Bell}
        className="mb-6"
        action={
          <button
            type="button"
            onClick={() => { setShowCreate(!showCreate); setFieldErrors({}); setFormError(null); }}
            className="inline-flex items-center gap-2 rounded-xl bg-[#3B82F6] px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700"
          >
            <Send className="h-4 w-4" /> New Notification
          </button>
        }
      />

      {error && (
        <div role="alert" className="mb-4 flex items-center gap-3 rounded-3xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <span>{error}</span>
          <button onClick={load} className="ml-auto text-xs font-semibold text-red-600 underline hover:text-red-800">Retry</button>
        </div>
      )}
      {actionError && (
        <div role="alert" className="mb-4 flex items-center gap-3 rounded-3xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <span>{actionError}</span>
          <button onClick={() => setActionError(null)} className="ml-auto text-xs font-semibold underline">Dismiss</button>
        </div>
      )}

      {/* BUG-19: the filter tabs sit in their own row, spaced from the header and the list. */}
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="Filter notifications" className="inline-flex gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-sm">
          {["", "read", "unread"].map((f) => (
            <button
              key={f}
              type="button"
              role="tab"
              aria-selected={filter === f}
              onClick={() => { setFilter(f); setPage(1); }}
              className={`rounded-lg px-4 py-1.5 text-sm font-medium transition ${
                filter === f
                  ? "bg-[#3B82F6] text-white shadow-sm"
                  : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {f === "" ? "All" : f === "read" ? "Read" : "Unread"}
              {f === "unread" && unreadCount > 0 && (
                <span className={`ml-1.5 rounded-full px-1.5 py-px text-[11px] font-semibold ${filter === f ? "bg-white/25 text-white" : "bg-blue-100 text-blue-700"}`}>{unreadCount}</span>
              )}
            </button>
          ))}
        </div>
      </div>

      {showCreate ? (
        <form noValidate onSubmit={handleCreate} className="mb-6 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 text-lg font-semibold text-slate-800">Create Notification</h3>
          {formError && (
            <div role="alert" className="mb-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> {formError}
            </div>
          )}
          <div className="grid gap-4 md:grid-cols-2">
            <div className="md:col-span-2">
              <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-title">Title *</label>
              <input id="nc-title" required value={form.title} maxLength={120}
                aria-invalid={!!fieldErrors.title} aria-describedby={fieldErrors.title ? "nc-title-error" : undefined}
                onChange={(e) => { setForm({ ...form, title: e.target.value }); if (fieldErrors.title) setFieldErrors((x) => ({ ...x, title: undefined })); }}
                onBlur={() => form.title && setFieldErrors((x) => ({ ...x, title: validateFields().title }))}
                className={`${fieldCls} ${fieldErrors.title ? "border-red-400 ring-2 ring-red-100" : ""}`} placeholder="Notification title (3–120 characters)" />
              {fieldErrors.title && <p id="nc-title-error" className="mt-1 text-xs text-red-600">{fieldErrors.title}</p>}
            </div>
            <div className="md:col-span-2">
              <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-message">Message * <span className="font-normal text-slate-400">(plain text or simple HTML)</span></label>
              <textarea id="nc-message" required rows={4} value={form.message} maxLength={50000}
                aria-invalid={!!fieldErrors.message} aria-describedby={fieldErrors.message ? "nc-message-error" : undefined}
                onChange={(e) => { setForm({ ...form, message: e.target.value }); if (fieldErrors.message) setFieldErrors((x) => ({ ...x, message: undefined })); }}
                onBlur={() => form.message && setFieldErrors((x) => ({ ...x, message: validateFields().message }))}
                className={`${fieldCls} ${fieldErrors.message ? "border-red-400 ring-2 ring-red-100" : ""}`} placeholder="Notification message (5–5000 characters)" />
              {fieldErrors.message && <p id="nc-message-error" className="mt-1 text-xs text-red-600">{fieldErrors.message}</p>}
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-type">Type</label>
              <select id="nc-type" value={form.notification_type}
                onChange={(e) => setForm({ ...form, notification_type: e.target.value })} className={fieldCls}>
                <option value="info">Info</option>
                <option value="warning">Warning</option>
                <option value="error">Error</option>
                <option value="announcement">Announcement</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-priority">Priority</label>
              <select id="nc-priority" value={form.priority}
                onChange={(e) => setForm({ ...form, priority: e.target.value })} className={fieldCls}>
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
            </div>

            <div className="md:col-span-2">
              <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-target">Send to</label>
              <select id="nc-target" value={form.target_type}
                onChange={(e) => setForm({ ...form, target_type: e.target.value })} className={fieldCls}>
                <option value="all">Everyone (all organizations and users)</option>
                <option value="organization">Specific organizations</option>
                <option value="plan">All organizations on a plan</option>
                <option value="role">A role across all organizations</option>
              </select>
            </div>

            {form.target_type === "organization" && (
              <>
                <div className="md:col-span-2">
                  <label className="mb-1 block text-sm font-medium text-slate-700">Organizations *</label>
                  <OrgPicker
                    key={pickerKey}
                    selectedOrg={null}
                    onSelect={(o) => {
                      if (o && !orgs.some((x) => x.id === o.id)) setOrgs([...orgs, { id: o.id, name: o.name }]);
                      setPickerKey((k) => k + 1);
                    }}
                    placeholder="Search and add organizations..."
                  />
                  {orgs.length > 0 && (
                    <ul className="mt-2 flex flex-wrap gap-2">
                      {orgs.map((o) => (
                        <li key={o.id} className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-3 py-1 text-xs font-medium text-blue-700">
                          {o.name}
                          <button type="button" aria-label={`Remove ${o.name}`} onClick={() => setOrgs(orgs.filter((x) => x.id !== o.id))}>
                            <X className="h-3 w-3" />
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="md:col-span-2">
                  <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-audience">Who in those organizations</label>
                  <select id="nc-audience" value={form.audience}
                    onChange={(e) => setForm({ ...form, audience: e.target.value })} className={fieldCls}>
                    <option value="org_admins">Organization admins only</option>
                    <option value="all_members">All members</option>
                  </select>
                </div>
              </>
            )}

            {form.target_type === "plan" && (
              <>
                <div>
                  <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-plan">Plan *</label>
                  <select id="nc-plan" value={form.plan} onChange={(e) => setForm({ ...form, plan: e.target.value })} className={fieldCls}>
                    <option value="core">Core</option>
                    <option value="advanced">Advanced</option>
                    <option value="enterprise">Enterprise</option>
                    <option value="evaluation">Free evaluation</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="nc-plan-audience">Who in those organizations</label>
                  <select id="nc-plan-audience" value={form.audience} onChange={(e) => setForm({ ...form, audience: e.target.value })} className={fieldCls}>
                    <option value="org_admins">Organization admins only</option>
                    <option value="all_members">All members</option>
                  </select>
                </div>
              </>
            )}

            {form.target_type === "role" && (
              <fieldset className="md:col-span-2">
                <legend className="mb-1 block text-sm font-medium text-slate-700">Roles *</legend>
                <div className="flex flex-wrap gap-3">
                  {ROLE_OPTIONS.map((r) => (
                    <label key={r.value} className="inline-flex items-center gap-2 text-sm text-slate-700">
                      <input type="checkbox" checked={form.roles.includes(r.value)} onChange={() => toggleRole(r.value)} />
                      {r.label}
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
          </div>
          <div className="mt-4 flex gap-2">
            <button type="submit" disabled={sending}
              className="rounded-xl bg-[#3B82F6] px-6 py-2.5 text-sm font-medium text-white transition hover:bg-blue-700 disabled:opacity-50">
              {sending ? "Sending..." : "Send"}
            </button>
            <button type="button" disabled={sending} onClick={() => setShowCreate(false)}
              className="rounded-xl border border-slate-200 px-6 py-2.5 text-sm font-medium text-slate-600 transition hover:bg-slate-50 disabled:opacity-50">Cancel</button>
          </div>
        </form>
      ) : null}

      <div className="rounded-3xl border border-slate-200 bg-white shadow-sm">
        {loading ? (
          <TableSkeleton rows={6} label="Loading notifications" />
        ) : notifications.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-slate-400">
            <Bell className="mb-3 h-12 w-12" />
            <p className="text-lg font-medium">No notifications</p>
            <p className="text-sm">Create a notification to get started</p>
          </div>
        ) : (
          <div className="space-y-3 p-4">
            {notifications.map((n) => (
              <div key={n.id} className={`flex items-start gap-4 rounded-2xl border px-5 py-4 transition hover:bg-slate-50 ${!n.is_read ? "border-blue-100 bg-blue-50/40 border-l-4 border-l-[#3B82F6]" : "border-slate-200 bg-white"}`}>
                <div className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100">
                  {priorityIcon(n.priority)}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`text-sm font-semibold ${!n.is_read ? "text-slate-900" : "text-slate-600"}`}>{n.title}</span>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-500">{n.notification_type}</span>
                    <span className={`rounded-full px-2 py-0.5 text-xs ${
                      n.priority === "critical" ? "bg-red-100 text-red-700" :
                      n.priority === "high" ? "bg-orange-100 text-orange-700" :
                      "bg-blue-100 text-blue-700"
                    }`}>{n.priority}</span>
                  </div>
                  <p className="mt-1 text-sm text-slate-500 line-clamp-2">
                    {n.content_available === false ? "Content not available for this notification" : n.message}
                  </p>
                  <p className="mt-1 text-xs text-slate-400">
                    {n.target_summary && <span>To: {n.target_summary} · </span>}
                    <time dateTime={n.sent_at || n.created_at} title={formatUtc(n.sent_at || n.created_at)}>
                      {formatDateTimeWithZone(n.sent_at || n.created_at)}
                    </time>
                  </p>
                </div>
                <div className="flex gap-1">
                  {/* ZHR-19: a real, labelled, keyboard-operable button that opens the full content. */}
                  <button
                    type="button"
                    onClick={() => setSelectedId(n.id)}
                    aria-label={`View notification: ${n.title}`}
                    title="View notification"
                    className="rounded-lg p-2 text-slate-400 transition hover:bg-slate-100 hover:text-[#3B82F6] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]"
                  >
                    {n.is_read ? <Mail className="h-4 w-4" /> : <MailOpen className="h-4 w-4" />}
                  </button>
                  {!n.is_read && (
                    <button type="button" onClick={() => handleMarkRead(n.id)} aria-label={`Mark as read: ${n.title}`} title="Mark as read"
                      className="rounded-lg p-2 text-slate-400 transition hover:bg-slate-100 hover:text-emerald-600 focus:outline-none focus:ring-2 focus:ring-[#3B82F6]">
                      <Check className="h-4 w-4" />
                    </button>
                  )}
                  <button type="button" onClick={() => handleDelete(n.id)} aria-label={`Delete notification: ${n.title}`} title="Delete"
                    className="rounded-lg p-2 text-slate-400 transition hover:bg-red-50 hover:text-red-500 focus:outline-none focus:ring-2 focus:ring-red-400">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {totalPages > 1 ? (
        <div className="mt-4 flex items-center justify-between text-sm text-slate-500">
          <span>Page {page} of {totalPages}</span>
          <div className="flex gap-2">
            <button disabled={page <= 1} onClick={() => setPage(page - 1)} className="flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-sm disabled:opacity-40 hover:bg-slate-50 transition">
              <ChevronLeft className="h-4 w-4" /> Prev
            </button>
            <button disabled={page >= totalPages} onClick={() => setPage(page + 1)} className="flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-sm disabled:opacity-40 hover:bg-slate-50 transition">
              Next <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      ) : null}

      {selectedId !== null && (
        <NotificationDetailDialog
          key={selectedId}
          isAdmin
          load={() => superAdminService.getNotification(selectedId)}
          onClose={() => setSelectedId(null)}
        />
      )}
    </div>
  );
}
