import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Briefcase, ExternalLink, Eye, Globe, ImageIcon, Inbox, Loader2, Pencil, Send, Sparkles, Trash2, Upload } from "lucide-react";
import { apiAsset, getCareersOverview, linkedinShareUrl, saveCareersSite } from "../../../service/careersService";
import { deleteOfferPackageLogo, uploadOfferPackageLogo } from "../../../service/hrService";
import { Card, EmptyState, KpiCard, KpiGrid, RecruitmentLayout, StatusPill, Table, td } from "./ui";
import ApplicationFormEditor, { SAVED_NOTICE_MS } from "./ApplicationFormEditor";
import CareersPostingDialog from "./CareersPostingDialog";
import ShareJobLinks, { CopyButton, LinkedinMark } from "./ShareJobLinks";

const input = "mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100";
const label = "block text-sm font-medium text-gray-700";

function jobState(job) {
  if (job.live) return { tone: "green", text: "Live" };
  if (!job.published) return { tone: "gray", text: "Not published" };
  if (job.requisition_status === "on_hold") return { tone: "amber", text: "Hidden (on hold)" };
  return { tone: "gray", text: "Off (closed)" };
}

const LOGO_TYPES = ["image/png", "image/jpeg", "image/webp"];
const LOGO_MAX_BYTES = 2 * 1024 * 1024;

/** The company logo shown at the top of the careers page. It is the same logo the company's emails and documents use. */
function CareersLogo({ logoPath, companyName, onChanged }) {
  const fileRef = useRef(null);
  const [state, setState] = useState({ busy: "", error: "", done: "" });
  useEffect(() => {                                       // HR Admin BUG-22: success messages close themselves
    if (!state.done) return undefined;
    const t = setTimeout(() => setState((st) => (st.done ? { ...st, done: "" } : st)), SAVED_NOTICE_MS);
    return () => clearTimeout(t);
  }, [state.done]);
  const src = apiAsset(logoPath);

  const pick = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!LOGO_TYPES.includes(file.type)) {
      setState({ busy: "", error: "Choose a PNG, JPG or WebP image.", done: "" });
      return;
    }
    if (file.size > LOGO_MAX_BYTES) {
      setState({ busy: "", error: "The logo must be 2 MB or smaller.", done: "" });
      return;
    }
    setState({ busy: "upload", error: "", done: "" });
    try {
      await uploadOfferPackageLogo(file);
      await onChanged();
      setState({ busy: "", error: "", done: "Logo saved. It now shows on the careers page." });
    } catch (err) {
      setState({ busy: "", error: err.message || "The logo could not be uploaded.", done: "" });
    }
  };

  const remove = async () => {
    if (!window.confirm("Remove the company logo? It is also removed from the company's emails and documents.")) return;
    setState({ busy: "remove", error: "", done: "" });
    try {
      await deleteOfferPackageLogo();
      await onChanged();
      setState({ busy: "", error: "", done: "Logo removed." });
    } catch (err) {
      setState({ busy: "", error: err.message || "The logo could not be removed.", done: "" });
    }
  };

  return (
    <div>
      <span className={label}>Company logo</span>
      <div className="mt-1 flex items-center gap-4 rounded-lg border border-gray-200 p-3">
        <div className="grid h-16 w-28 shrink-0 place-items-center overflow-hidden rounded-md border border-gray-100 bg-gray-50 p-1.5">
          {src
            ? <img src={src} alt={`${companyName} logo`} className="max-h-full max-w-full object-contain" />
            : <ImageIcon className="h-6 w-6 text-gray-300" aria-hidden="true" />}
        </div>
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => fileRef.current?.click()} disabled={!!state.busy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50">
              {state.busy === "upload" ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Upload className="h-4 w-4" aria-hidden="true" />}
              {src ? "Replace logo" : "Upload logo"}
            </button>
            {src && (
              <button type="button" onClick={remove} disabled={!!state.busy}
                className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-sm font-medium text-red-600 hover:bg-red-50 disabled:opacity-50">
                {state.busy === "remove" ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Trash2 className="h-4 w-4" aria-hidden="true" />}
                Remove
              </button>
            )}
          </div>
          <p className="text-xs text-gray-500">PNG, JPG or WebP, up to 2 MB. A wide logo on a transparent background looks best. The same logo heads your emails and documents.</p>
        </div>
        <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={pick} aria-label="Company logo file" />
      </div>
      {state.error && <p role="alert" className="mt-1 text-sm text-red-600">{state.error}</p>}
      {state.done && <p role="status" className="mt-1 text-sm text-emerald-700">{state.done}</p>}
    </div>
  );
}

/** Recruitment › Careers Page: the public careers page's settings, the jobs on it and how they're doing, and sharing. */
/** HR Admin BUG-19: "About the company" grows with its text (from 6 lines up to about 24), so it can be read and edited. */
export function AutoGrowTextarea({ value, minRows = 6, maxPx = 520, ...props }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    const h = Math.min(el.scrollHeight, maxPx);
    if (h > 0) el.style.height = `${h}px`;
    el.style.overflowY = el.scrollHeight > maxPx ? "auto" : "hidden";
  }, [value, maxPx]);
  return <textarea ref={ref} rows={minRows} value={value} {...props} style={{ resize: "vertical", ...(props.style || {}) }} />;
}

export default function CareersPageSettings() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState(null);
  const [save, setSave] = useState({ busy: false, error: "", field: null, done: "" });
  useEffect(() => {                                       // HR Admin BUG-22: success messages close themselves
    if (!save.done) return undefined;
    const t = setTimeout(() => setSave((st) => (st.done ? { ...st, done: "" } : st)), SAVED_NOTICE_MS);
    return () => clearTimeout(t);
  }, [save.done]);
  const [editing, setEditing] = useState(null);
  const [sharing, setSharing] = useState(null);
  const jobsRef = useRef(null);
  const showJobs = () => {
    const el = jobsRef.current;
    el?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    el?.focus?.({ preventScroll: true });
  };

  const load = useCallback(async () => {
    try {
      const out = await getCareersOverview();
      setData(out);
      setForm((f) => f || { ...out.site });
      setError("");
    } catch (e) {
      setError(e.message || "The careers page could not be loaded.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    setSave({ busy: true, error: "", field: null, done: "" });
    try {
      const out = await saveCareersSite({ slug: form.slug, enabled: form.enabled, headline: form.headline, intro: form.intro,
        privacy_url: form.privacy_url });
      setData(out);
      setForm({ ...out.site });
      setSave({ busy: false, error: "", field: null, done: "Saved. Your careers page shows the changes now." });
    } catch (err) {
      setSave({ busy: false, error: err.message || "The settings could not be saved.", field: err?.detail?.field || null, done: "" });
    }
  };

  const site = data?.site;
  const live = (data?.jobs || []).filter((j) => j.live);
  const totalViews = (data?.jobs || []).reduce((n, j) => n + (j.views || 0), 0);
  const fieldErr = (k) => save.field === k ? <p role="alert" className="mt-1 text-xs text-red-600">{save.error}</p> : null;
  const origin = site?.public_url ? site.public_url.replace(/\/careers\/[^/]*$/, "") : "";

  return (
    <RecruitmentLayout title="Careers Page" subtitle="Publish open jobs on a public page, take applications online, and get links to share on LinkedIn."
      actions={site?.exists && site.enabled ? (
        <a href={site.public_url} target="_blank" rel="noopener noreferrer"
          className="inline-flex items-center gap-2 rounded-lg bg-white px-4 py-2 text-sm font-semibold text-gray-900 shadow-sm hover:bg-gray-50">
          <ExternalLink className="h-4 w-4" aria-hidden="true" /> Open careers page
        </a>
      ) : null}>
      {error && <p role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}
        <button type="button" onClick={load} className="ml-2 font-semibold underline">Try again</button></p>}
      {!data && !error && <p role="status" className="py-10 text-center text-sm text-gray-500">Loading careers page…</p>}

      {data && (
        <div className="grid gap-6 2xl:grid-cols-[minmax(0,1fr)_420px]">
          <div className="space-y-6">
            <section className="relative overflow-hidden rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
              <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-blue-50" />
              <div className="relative flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-semibold text-gray-900">Your careers page</h2>
                    {!site.exists ? <StatusPill tone="gray">Not set up yet</StatusPill>
                      : site.enabled ? <StatusPill tone="green">Public</StatusPill> : <StatusPill tone="amber">Hidden</StatusPill>}
                  </div>
                  <a href={site.public_url} target="_blank" rel="noopener noreferrer" className="mt-1 block break-all font-mono text-sm text-blue-700 hover:underline">
                    {site.public_url}
                  </a>
                  <p className="mt-1 text-xs text-gray-500">
                    {!site.exists ? "It goes live when you publish your first job or save the page settings."
                      : site.enabled ? "Anyone with the link can see your open jobs and apply. Jobs are not posted on LinkedIn automatically: use Share next to a job."
                        : "The page and every job on it are hidden. Turn on \"Careers page is public\" to show them again."}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <CopyButton value={site.public_url} label="Copy link" />
                  {site.exists && site.enabled && (
                    <>
                      <a href={linkedinShareUrl(site.public_url)} target="_blank" rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg bg-[#0A66C2] px-3 py-1.5 text-sm font-semibold text-white hover:bg-[#004182]">
                        <LinkedinMark /> Share page on LinkedIn
                      </a>
                      <a href={site.public_url} target="_blank" rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50">
                        <ExternalLink className="h-4 w-4" aria-hidden="true" /> Preview
                      </a>
                    </>
                  )}
                </div>
              </div>
            </section>

            <KpiGrid cols={2}>
              <KpiCard label="Jobs live" icon={Globe} tone="green" kpi={{ value: live.length }}
                onClick={() => showJobs()} title="Show the jobs on the careers page" />
              <KpiCard label="Job page views" icon={Eye} tone="violet" kpi={{ value: totalViews }}
                onClick={() => showJobs()} title="Show views for each job" />
              <KpiCard label="Applications" icon={Inbox} tone="blue" kpi={{ value: data.applications_total }}
                onClick={() => navigate("/zoiko-hr/recruitment/candidates?source=careers")} title="Review applications from the careers page" />
              <KpiCard label="Applications in the last 7 days" icon={Sparkles} tone="amber" kpi={{ value: data.applications_recent }}
                onClick={() => navigate("/zoiko-hr/recruitment/candidates?source=careers&since=7")} title="Review applications from the last 7 days" />
            </KpiGrid>

            <div ref={jobsRef} tabIndex={-1} className="scroll-mt-4 rounded-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
            <Card title="Jobs on the careers page" bodyClass="p-0"
              action={data.applications_total > 0 && (
                <Link to="/zoiko-hr/recruitment/candidates?source=careers" className="text-sm font-semibold text-blue-700 hover:underline">
                  Review applications
                </Link>
              )}>
              {data.jobs.length === 0 ? (
                <div className="p-5"><EmptyState icon={Briefcase} title="No jobs published yet">
                  Publish an open requisition below (or from Job Requisitions › ⋯ › Careers page) to put it on your careers page.
                </EmptyState></div>
              ) : (
                <Table columns={[{ label: "Job" }, { label: "Status" }, { label: "Views" }, { label: "Applications" }, { label: "Actions", className: "text-right" }]}>
                  {data.jobs.map((j) => {
                    const st = jobState(j);
                    return [
                      <tr key={j.requisition_id} className="border-t border-gray-100">
                        <td className={td}>
                          <div className="font-medium text-gray-900">{j.title}</div>
                          <div className="text-xs text-gray-500">{j.department}{j.location ? ` · ${j.location}` : ""}</div>
                          {j.off_reason && <div className="mt-1 text-xs text-amber-700">{j.off_reason}</div>}
                        </td>
                        <td className={`${td} whitespace-nowrap`}><StatusPill tone={st.tone}>{st.text}</StatusPill></td>
                        <td className={td}><span className="inline-flex items-center gap-1"><Eye className="h-4 w-4 text-gray-400" aria-hidden="true" />{j.views}</span></td>
                        <td className={`${td} whitespace-nowrap`}>{j.applications}{j.new_applications > 0 && <span className="ml-2 rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-700">+{j.new_applications} this week</span>}</td>
                        <td className={`${td} whitespace-nowrap text-right`}>
                          {j.live && (
                            <button type="button" onClick={() => setSharing(sharing === j.requisition_id ? null : j.requisition_id)}
                              aria-expanded={sharing === j.requisition_id}
                              className="mr-2 inline-flex items-center gap-1 rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50">
                              <Send className="h-3.5 w-3.5" aria-hidden="true" /> Share
                            </button>
                          )}
                          <button type="button" onClick={() => setEditing({ id: j.requisition_id, title: j.title, department: j.department })}
                            className="inline-flex items-center gap-1 rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50">
                            <Pencil className="h-3.5 w-3.5" aria-hidden="true" /> Edit
                          </button>
                        </td>
                      </tr>,
                      sharing === j.requisition_id && (
                        <tr key={`${j.requisition_id}-share`} className="bg-gray-50/60">
                          <td colSpan={5} className="px-4 py-3"><ShareJobLinks jobUrl={j.job_url} shareUrl={j.share_url} compact /></td>
                        </tr>
                      ),
                    ];
                  })}
                </Table>
              )}
            </Card>

            </div>

            <Card title="Open jobs not on the careers page">
              {data.open_unpublished.length === 0 ? (
                <p className="text-sm text-gray-500">Every open requisition is published. New ones appear here once they're approved.</p>
              ) : (
                <ul className="divide-y divide-gray-100">
                  {data.open_unpublished.map((r) => (
                    <li key={r.requisition_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                      <div>
                        <div className="font-medium text-gray-900">{r.title}</div>
                        <div className="text-xs text-gray-500">{r.department}{r.location ? ` · ${r.location}` : ""}</div>
                      </div>
                      <button type="button" onClick={() => setEditing({ id: r.requisition_id, title: r.title, department: r.department })}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-blue-700">
                        <Globe className="h-4 w-4" aria-hidden="true" /> Publish
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <ApplicationFormEditor />
          </div>

          {form && (
            <Card title="Page settings">
              <form className="space-y-4" onSubmit={submit}>
                <label className="flex items-start gap-3">
                  <input type="checkbox" checked={!!form.enabled} onChange={set("enabled")} className="mt-1 h-4 w-4 rounded border-gray-300" />
                  <span><span className="text-sm font-medium text-gray-800">Careers page is public</span>
                    <span className="block text-xs text-gray-500">Turn off to hide the page and every job on it at once.</span></span>
                </label>
                <div>
                  <label className={label} htmlFor="cs-slug">Web address</label>
                  <div className="mt-1 flex items-center rounded-lg border border-gray-300 focus-within:border-blue-500 focus-within:ring-2 focus-within:ring-blue-100">
                    <span className="truncate pl-3 text-sm text-gray-400" title={`${origin}/careers/`}>…/careers/</span>
                    <input id="cs-slug" value={form.slug} onChange={(e) => setForm((f) => ({ ...f, slug: e.target.value.toLowerCase() }))}
                      aria-invalid={save.field === "slug"} className="min-w-0 flex-1 rounded-r-lg border-0 px-1 py-2 text-sm focus:outline-none" />
                  </div>
                  {fieldErr("slug")}
                  <p className="mt-1 text-xs text-gray-500">Lowercase letters, numbers and hyphens. Changing it breaks links you've already shared.</p>
                </div>
                <CareersLogo logoPath={site.logo_path} companyName={site.organization_name} onChanged={load} />
                <div>
                  <label className={label} htmlFor="cs-headline">Headline</label>
                  <input id="cs-headline" value={form.headline} onChange={set("headline")} maxLength={200} className={input}
                    placeholder={`Careers at ${site.organization_name}`} />
                </div>
                <div>
                  <label className={label} htmlFor="cs-intro">About the company</label>
                  <AutoGrowTextarea id="cs-intro" value={form.intro} onChange={set("intro")} className={input} aria-invalid={save.field === "intro"}
                    placeholder="A few lines about who you are and what it's like to work with you." />
                  {fieldErr("intro")}
                </div>
                <div>
                  <label className={label} htmlFor="cs-privacy">Privacy notice link <span className="font-normal text-gray-500">(optional)</span></label>
                  <input id="cs-privacy" type="url" value={form.privacy_url} onChange={set("privacy_url")} className={input}
                    aria-invalid={save.field === "privacy_url"} placeholder="https://yourcompany.com/candidate-privacy" />
                  {fieldErr("privacy_url")}
                  <p className="mt-1 text-xs text-gray-500">Applicants agree to this notice when they apply. Leave blank to use the standard candidate privacy notice.</p>
                </div>
                <p className="text-xs text-gray-500">The page uses the brand colours set in Onboarding Settings.</p>
                {save.error && !save.field && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{save.error}</p>}
                {save.done && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{save.done}</p>}
                <button type="submit" disabled={save.busy}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                  {save.busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />} Save settings
                </button>
              </form>
            </Card>
          )}
        </div>
      )}

      {editing && <CareersPostingDialog requisition={editing} onClose={() => setEditing(null)} onSaved={() => load()} />}
    </RecruitmentLayout>
  );
}
