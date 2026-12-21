/**
 * The public careers page (no sign-in):
 *   /careers/:slug                  the company's open jobs
 *   /careers/:slug/jobs/:jobSlug    one job and its apply form
 *   /careers/:slug/privacy          the standard candidate privacy notice (when the company has not linked its own)
 * The company's logo and brand colour head every page.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Briefcase, Building2, CalendarDays, Check, CheckCircle2, Clock, Globe, Link as LinkIcon, Loader2, MapPin, Paperclip, Search,
  Wallet } from "lucide-react";
import { applyForJob, apiAsset, arrivalSource, getPublicCareers, getPublicJob, linkedinShareUrl } from "../../service/careersService";
import { LinkedinMark } from "../../modules/zoiko-hr/recruitment/ShareJobLinks";

const field = "mt-1 w-full rounded-lg border border-gray-300 px-3 py-2.5 text-sm text-gray-900 focus:outline-none focus:ring-2";
const ACCEPT = ".pdf,.doc,.docx,.rtf,.odt,.txt";

function useTitle(title) {
  useEffect(() => { if (title) document.title = title; }, [title]);
}

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

const MODE_TONE = { remote: "bg-emerald-50 text-emerald-700 ring-emerald-200", hybrid: "bg-violet-50 text-violet-700 ring-violet-200",
  onsite: "bg-sky-50 text-sky-700 ring-sky-200" };

function isNew(iso) {
  if (!iso) return false;
  const d = new Date(`${iso}T00:00:00`);
  return !Number.isNaN(d.getTime()) && Date.now() - d.getTime() < 7 * 86400000;
}

function Pill({ className = "", children }) {
  return <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${className}`}>{children}</span>;
}

/** The company's brand band (logo, name, link to all jobs) with the page's own hero inside it. */
function Shell({ site, hero, children }) {
  const primary = site?.brand?.primary || "#0B3D91";
  const accent = site?.brand?.accent || primary;
  const logo = apiAsset(site?.logo_path);
  return (
    <div className="min-h-screen bg-slate-50" style={{ "--brand": primary, "--brand-accent": accent }}>
      <header className="relative overflow-hidden text-white" style={{ background: `linear-gradient(135deg, ${primary} 0%, ${accent} 100%)` }}>
        <div aria-hidden="true" className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-white/10 blur-2xl" />
        <div aria-hidden="true" className="pointer-events-none absolute -bottom-32 left-1/3 h-72 w-72 rounded-full bg-black/10 blur-3xl" />
        <div className="relative mx-auto max-w-6xl px-4 sm:px-6">
          <nav className="flex items-center justify-between gap-4 py-5" aria-label="Careers">
            <Link to={site ? `/careers/${site.slug}` : "#"} className="flex min-w-0 items-center gap-3">
              {logo ? (
                <span className="grid h-11 w-11 shrink-0 place-items-center overflow-hidden rounded-xl bg-white p-1.5 shadow-sm">
                  <img src={logo} alt="" className="max-h-full max-w-full object-contain" />
                </span>
              ) : (
                <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-white/15 ring-1 ring-white/25" aria-hidden="true"><Building2 className="h-5 w-5" /></span>
              )}
              <span className="truncate text-base font-semibold sm:text-lg">{site?.organization_name || "Careers"}</span>
            </Link>
            <div className="flex shrink-0 items-center gap-2 text-sm">
              {site?.website && (
                <a href={site.website} target="_blank" rel="noopener noreferrer"
                  className="hidden items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium text-white/90 hover:bg-white/10 sm:inline-flex">
                  <Globe className="h-4 w-4" aria-hidden="true" /> Website
                </a>
              )}
              <Link to={site ? `/careers/${site.slug}` : "#"} className="rounded-lg bg-white/15 px-3 py-1.5 font-semibold ring-1 ring-white/25 hover:bg-white/25">
                All jobs
              </Link>
            </div>
          </nav>
          {hero}
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 pb-16 sm:px-6">{children}</main>
      <footer className="border-t border-gray-200 bg-white py-8 text-center text-xs text-gray-500">
        <div>
          © {new Date().getFullYear()} {site?.organization_name}
          {site?.website ? <> · <a className="underline hover:text-gray-700" href={site.website} target="_blank" rel="noopener noreferrer">Company website</a></> : null}
          {" · "}<Link className="underline hover:text-gray-700" to={site ? `/careers/${site.slug}/privacy` : "#"}>Candidate privacy notice</Link>
        </div>
        <div className="mt-1.5 text-gray-400">Careers page powered by Zoiko HR</div>
      </footer>
    </div>
  );
}

function Problem({ text }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
      <div className="max-w-md rounded-2xl border border-gray-200 bg-white p-8 text-center shadow-sm">
        <Briefcase className="mx-auto h-10 w-10 text-gray-300" aria-hidden="true" />
        <h1 className="mt-3 text-lg font-semibold text-gray-900">{text}</h1>
        <p className="mt-2 text-sm text-gray-500">Check the link, or ask the company for its careers page address.</p>
      </div>
    </div>
  );
}

function Loading() {
  return <div className="flex min-h-screen items-center justify-center text-sm text-gray-500" role="status"><Loader2 className="mr-2 h-5 w-5 animate-spin" aria-hidden="true" /> Loading…</div>;
}

const titleCase = (t) => String(t || "").replace(/\b\w/g, (c) => c.toUpperCase());

/** The job's facts as small labelled rows (location, type, pay, posted). */
function Facts({ job, light = false }) {
  const items = [
    job.department && { icon: Building2, text: job.department },
    job.location && { icon: MapPin, text: job.location },
    job.employment_type && { icon: Clock, text: titleCase(job.employment_type) },
    job.pay_range && { icon: Wallet, text: job.pay_range },
    job.posted_at && { icon: CalendarDays, text: `Posted ${formatDate(job.posted_at)}` },
  ].filter(Boolean);
  return (
    <ul className={`flex flex-wrap gap-x-4 gap-y-1.5 text-sm ${light ? "text-white/85" : "text-gray-600"}`}>
      {items.map((it) => (
        <li key={it.text} className="inline-flex items-center gap-1.5">
          <it.icon className={`h-4 w-4 ${light ? "text-white/60" : "text-gray-400"}`} aria-hidden="true" />{it.text}
        </li>
      ))}
    </ul>
  );
}

// ── the company's jobs ──────────────────────────────────────────────────────────────────────────────────────────────────
const selectCls = "w-full rounded-lg border border-gray-200 bg-white px-3 py-2.5 text-sm text-gray-800 focus:border-[var(--brand)] focus:outline-none focus:ring-2 focus:ring-[color:color-mix(in_srgb,var(--brand)_20%,transparent)]";

function JobCard({ site, job }) {
  return (
    <li>
      <Link to={`/careers/${site.slug}/jobs/${job.slug}`}
        className="group flex items-center gap-4 rounded-2xl border border-gray-200 bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:border-[var(--brand)] hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--brand)]">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold text-gray-900 group-hover:text-[var(--brand)] sm:text-lg">{job.title}</h3>
            {isNew(job.posted_at) && <Pill className="bg-amber-50 text-amber-700 ring-amber-200">New</Pill>}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {job.work_mode_label && <Pill className={MODE_TONE[job.work_mode] || "bg-gray-50 text-gray-700 ring-gray-200"}>{job.work_mode_label}</Pill>}
            {job.employment_type && <Pill className="bg-gray-50 text-gray-700 ring-gray-200">{titleCase(job.employment_type)}</Pill>}
          </div>
          <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-gray-600">
            {job.location && <li className="inline-flex items-center gap-1.5"><MapPin className="h-4 w-4 text-gray-400" aria-hidden="true" />{job.location}</li>}
            {job.pay_range && <li className="inline-flex items-center gap-1.5"><Wallet className="h-4 w-4 text-gray-400" aria-hidden="true" />{job.pay_range}</li>}
            {job.posted_at && <li className="inline-flex items-center gap-1.5"><CalendarDays className="h-4 w-4 text-gray-400" aria-hidden="true" />Posted {formatDate(job.posted_at)}</li>}
          </ul>
        </div>
        <span className="hidden h-10 w-10 shrink-0 place-items-center rounded-full bg-gray-50 text-gray-400 transition group-hover:bg-[var(--brand)] group-hover:text-white sm:grid" aria-hidden="true">
          <ArrowRight className="h-5 w-5" />
        </span>
      </Link>
    </li>
  );
}

function JobList({ slug }) {
  const [state, setState] = useState({ loading: true });
  const [q, setQ] = useState("");
  const [dept, setDept] = useState("");
  const [mode, setMode] = useState("");
  const [place, setPlace] = useState("");
  useEffect(() => {
    getPublicCareers(slug).then((d) => setState({ data: d }), (e) => setState({ error: e.status === 404 ? "This careers page doesn't exist or isn't public." : (e.message || "The careers page could not be loaded.") }));
  }, [slug]);
  useTitle(state.data ? `${state.data.headline}` : "Careers");
  const jobs = state.data?.jobs || [];
  const options = useMemo(() => {
    const uniq = (xs) => [...new Set(xs.filter(Boolean))].sort((a, b) => a.localeCompare(b));
    return { depts: uniq(jobs.map((j) => j.department)), places: uniq(jobs.map((j) => j.location)),
      modes: uniq(jobs.map((j) => j.work_mode)).map((m) => ({ value: m, label: jobs.find((j) => j.work_mode === m)?.work_mode_label || m })) };
  }, [jobs]);
  const shown = useMemo(() => {
    const term = q.trim().toLowerCase();
    return jobs.filter((j) => (!term || [j.title, j.department, j.location].some((v) => String(v || "").toLowerCase().includes(term)))
      && (!dept || j.department === dept) && (!mode || j.work_mode === mode) && (!place || j.location === place));
  }, [jobs, q, dept, mode, place]);
  const groups = useMemo(() => {
    const by = new Map();
    for (const j of shown) {
      const k = j.department || "Other roles";
      by.set(k, [...(by.get(k) || []), j]);
    }
    return [...by.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [shown]);
  if (state.loading) return <Loading />;
  if (state.error) return <Problem text={state.error} />;
  const site = state.data;
  const filtering = q || dept || mode || place;
  const teams = options.depts.length;
  const hero = (
    <section className="pb-14 pt-8 sm:pb-20 sm:pt-12">
      <p className="text-sm font-semibold uppercase tracking-wider text-white/75">Careers at {site.organization_name}</p>
      <h1 className="mt-3 max-w-3xl text-3xl font-bold tracking-tight sm:text-5xl">{site.headline}</h1>
      {site.intro && <p className="mt-5 max-w-2xl whitespace-pre-line text-base leading-relaxed text-white/85 sm:text-lg">{site.intro}</p>}
      <div className="mt-8 flex flex-wrap items-center gap-3">
        <a href="#open-roles" className="rounded-xl bg-white px-5 py-3 text-sm font-semibold text-gray-900 shadow-sm hover:bg-white/90">
          See open roles
        </a>
        <span className="text-sm text-white/80">
          {jobs.length} open role{jobs.length === 1 ? "" : "s"}{teams > 1 ? ` across ${teams} teams` : ""}
        </span>
      </div>
    </section>
  );
  return (
    <Shell site={site} hero={hero}>
      <section id="open-roles" aria-labelledby="open-roles-title" className="scroll-mt-6">
        {jobs.length > 0 && (
          <div className="relative -mt-8 rounded-2xl border border-gray-200 bg-white p-3 shadow-lg sm:p-4">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))]">
              <label className="relative block">
                <span className="sr-only">Search jobs</span>
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" aria-hidden="true" />
                <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by job title, team or location"
                  className={`${selectCls} pl-9`} />
              </label>
              <label className="block"><span className="sr-only">Team</span>
                <select value={dept} onChange={(e) => setDept(e.target.value)} className={selectCls}>
                  <option value="">All teams</option>
                  {options.depts.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </label>
              <label className="block"><span className="sr-only">Location</span>
                <select value={place} onChange={(e) => setPlace(e.target.value)} className={selectCls}>
                  <option value="">All locations</option>
                  {options.places.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </label>
              <label className="block"><span className="sr-only">Work arrangement</span>
                <select value={mode} onChange={(e) => setMode(e.target.value)} className={selectCls}>
                  <option value="">Any arrangement</option>
                  {options.modes.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
                </select>
              </label>
            </div>
          </div>
        )}
        <div className="mt-8 flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="open-roles-title" className="text-xl font-semibold text-gray-900">Open roles</h2>
          {jobs.length > 0 && (
            <p className="text-sm text-gray-500" aria-live="polite">
              {filtering ? `${shown.length} of ${jobs.length} roles` : `${jobs.length} role${jobs.length === 1 ? "" : "s"}`}
              {filtering && <button type="button" onClick={() => { setQ(""); setDept(""); setMode(""); setPlace(""); }}
                className="ml-3 font-semibold underline" style={{ color: "var(--brand)" }}>Clear filters</button>}
            </p>
          )}
        </div>
        {jobs.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-gray-300 bg-white p-10 text-center">
            <Briefcase className="mx-auto h-10 w-10 text-gray-300" aria-hidden="true" />
            <p className="mt-3 font-medium text-gray-900">There are no open roles right now</p>
            <p className="mt-1 text-sm text-gray-500">New roles appear here as soon as they open. Check back soon.</p>
          </div>
        ) : shown.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-gray-300 bg-white p-10 text-center">
            <p className="font-medium text-gray-900">No roles match your search</p>
            <p className="mt-1 text-sm text-gray-500">Try another word, or clear the filters to see every open role.</p>
          </div>
        ) : (
          <div className="mt-4 space-y-8">
            {groups.map(([team, list]) => (
              <section key={team} aria-label={team}>
                {groups.length > 1 && (
                  <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-gray-500">
                    {team} <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-600">{list.length}</span>
                  </h3>
                )}
                <ul className="space-y-3">{list.map((j) => <JobCard key={j.slug} site={site} job={j} />)}</ul>
              </section>
            ))}
          </div>
        )}
      </section>
    </Shell>
  );
}

// ── Cloudflare Turnstile (only when the server has it set up) ───────────────────────────────────────────────────────────
let turnstileScript;
function loadTurnstile() {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (!turnstileScript) {
    turnstileScript = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      s.async = true;
      s.onload = () => resolve(window.turnstile);
      s.onerror = () => { turnstileScript = null; reject(new Error("The security check could not load.")); };
      document.head.appendChild(s);
    });
  }
  return turnstileScript;
}

function Captcha({ siteKey, onToken, resetKey }) {
  const box = useRef(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let widget, alive = true;
    loadTurnstile().then((ts) => {
      if (!alive || !box.current) return;
      widget = ts.render(box.current, { sitekey: siteKey, callback: onToken, "expired-callback": () => onToken(""), "error-callback": () => onToken("") });
    }, (e) => setError(e.message));
    return () => { alive = false; try { if (widget !== undefined) window.turnstile?.remove(widget); } catch { /* already gone */ } };
  }, [siteKey, onToken, resetKey]);
  return <div><div ref={box} />{error && <p role="alert" className="mt-1 text-xs text-red-600">{error} Reload the page to try again.</p>}</div>;
}

// ── one job and the apply form ──────────────────────────────────────────────────────────────────────────────────────────
function ApplyForm({ site, job, captchaKey, source }) {
  const [values, setValues] = useState({ name: "", email: "", phone: "", consent: false, website: "" });
  const [file, setFile] = useState(null);
  const [token, setToken] = useState("");
  const [captchaReset, setCaptchaReset] = useState(0);
  const [state, setState] = useState({ busy: false, errors: {}, error: "", done: "" });
  const set = (k) => (e) => setValues((v) => ({ ...v, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const privacy = site.privacy_url || `/careers/${site.slug}/privacy`;

  const submit = async (e) => {
    e.preventDefault();
    const errors = {};
    if (values.name.trim().length < 2) errors.name = "Enter your full name.";
    if (!/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(values.email.trim())) errors.email = "Enter a valid email address, like name@example.com.";
    if (!file) errors.resume = "Attach your CV (PDF or Word).";
    else if (file.size > 10 * 1024 * 1024) errors.resume = "The CV is larger than 10 MB. Attach a smaller file.";
    if (!values.consent) errors.consent = "Tick the box to agree to the privacy notice.";
    if (captchaKey && !token) errors.captcha = "Complete the check that you're not a robot.";
    if (Object.keys(errors).length) {
      setState({ busy: false, errors, error: "Some details need attention.", done: "" });
      return;
    }
    const fd = new FormData();
    fd.append("name", values.name.trim());
    fd.append("email", values.email.trim());
    fd.append("phone", values.phone.trim());
    fd.append("consent", "true");
    fd.append("website", values.website);
    fd.append("source", source || "careers page");
    fd.append("captcha_token", token);
    fd.append("resume", file);
    setState({ busy: true, errors: {}, error: "", done: "" });
    try {
      const out = await applyForJob(site.slug, job.slug, fd);
      setState({ busy: false, errors: {}, error: "", done: out.message });
    } catch (err) {
      const detail = err?.detail || {};
      setState({ busy: false, errors: detail.errors || {}, error: err.message || "Your application could not be sent. Try again.", done: "" });
      if (captchaKey) { setToken(""); setCaptchaReset((n) => n + 1); }
    }
  };

  if (state.done) {
    return (
      <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-6 text-center" role="status">
        <CheckCircle2 className="mx-auto h-10 w-10 text-emerald-600" aria-hidden="true" />
        <h2 className="mt-3 text-lg font-semibold text-emerald-900">Application sent</h2>
        <p className="mt-2 text-sm text-emerald-800">{state.done}</p>
        <Link to={`/careers/${site.slug}`} className="mt-4 inline-block text-sm font-semibold text-emerald-900 underline">See other open roles</Link>
      </div>
    );
  }
  const err = (k) => state.errors[k] ? <p id={`apply-${k}-error`} role="alert" className="mt-1 text-xs text-red-600">{state.errors[k]}</p> : null;
  const ring = { "--tw-ring-color": "color-mix(in srgb, var(--brand) 25%, transparent)" };

  return (
    <form onSubmit={submit} noValidate className="space-y-4" aria-labelledby="apply-title">
      <h2 id="apply-title" className="text-lg font-semibold text-gray-900">Apply for this job</h2>
      <div>
        <label htmlFor="apply-name" className="block text-sm font-medium text-gray-700">Full name</label>
        <input id="apply-name" autoComplete="name" value={values.name} onChange={set("name")} className={field} style={ring}
          aria-invalid={!!state.errors.name} aria-describedby={state.errors.name ? "apply-name-error" : undefined} />
        {err("name")}
      </div>
      <div>
        <label htmlFor="apply-email" className="block text-sm font-medium text-gray-700">Email</label>
        <input id="apply-email" type="email" autoComplete="email" value={values.email} onChange={set("email")} className={field} style={ring}
          aria-invalid={!!state.errors.email} aria-describedby={state.errors.email ? "apply-email-error" : undefined} />
        {err("email")}
      </div>
      <div>
        <label htmlFor="apply-phone" className="block text-sm font-medium text-gray-700">Phone <span className="font-normal text-gray-500">(optional)</span></label>
        <input id="apply-phone" type="tel" autoComplete="tel" value={values.phone} onChange={set("phone")} className={field} style={ring}
          aria-invalid={!!state.errors.phone} aria-describedby={state.errors.phone ? "apply-phone-error" : undefined} />
        {err("phone")}
      </div>
      <div>
        <span className="block text-sm font-medium text-gray-700" id="apply-resume-label">CV / résumé</span>
        <label className={`mt-1 flex cursor-pointer items-center gap-3 rounded-lg border border-dashed px-3 py-3 text-sm ${state.errors.resume ? "border-red-400" : "border-gray-300"} hover:bg-gray-50`}>
          <Paperclip className="h-4 w-4 text-gray-400" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate text-gray-700">{file ? file.name : "Choose a file (PDF, Word, RTF, ODT or text, up to 10 MB)"}</span>
          <input type="file" accept={ACCEPT} className="sr-only" aria-labelledby="apply-resume-label"
            aria-invalid={!!state.errors.resume} onChange={(e) => setFile(e.target.files?.[0] || null)} />
        </label>
        {err("resume")}
      </div>
      {/* honeypot: hidden from people, filled in only by bots */}
      <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
        <label htmlFor="apply-website">Website</label>
        <input id="apply-website" tabIndex={-1} autoComplete="off" value={values.website} onChange={set("website")} />
      </div>
      <div>
        <label className="flex items-start gap-3 text-sm text-gray-700">
          <input type="checkbox" checked={values.consent} onChange={set("consent")} className="mt-0.5 h-4 w-4 rounded border-gray-300"
            aria-invalid={!!state.errors.consent} />
          <span>I agree that {site.organization_name} may use my details and CV to consider me for this and similar roles, as described in the{" "}
            <a href={privacy} target="_blank" rel="noopener noreferrer" className="font-medium underline" style={{ color: "var(--brand)" }}>candidate privacy notice</a>.</span>
        </label>
        {err("consent")}
      </div>
      {captchaKey && (
        <div>
          <Captcha siteKey={captchaKey} onToken={setToken} resetKey={captchaReset} />
          {err("captcha")}
        </div>
      )}
      {state.error && !Object.keys(state.errors).length && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{state.error}</p>}
      <button type="submit" disabled={state.busy}
        className="inline-flex w-full items-center justify-center gap-2 rounded-lg px-4 py-3 text-sm font-semibold text-white shadow-sm disabled:opacity-60"
        style={{ background: "var(--brand)" }}>
        {state.busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />} {state.busy ? "Sending…" : "Send application"}
      </button>
    </form>
  );
}

function JobPage({ slug, jobSlug }) {
  const location = useLocation();
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    getPublicJob(slug, jobSlug).then((d) => setState({ data: d }), (e) => setState({ error: e.status === 404 ? "This job is no longer open." : (e.message || "The job could not be loaded."), slug }));
  }, [slug, jobSlug]);
  useTitle(state.data ? `${state.data.job.title} · ${state.data.site.organization_name}` : "Careers");
  if (state.loading) return <Loading />;
  if (state.error) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
        <div className="max-w-md rounded-2xl border border-gray-200 bg-white p-8 text-center shadow-sm">
          <h1 className="text-lg font-semibold text-gray-900">{state.error}</h1>
          <Link to={`/careers/${slug}`} className="mt-4 inline-block text-sm font-semibold text-blue-700 underline">See the open roles</Link>
        </div>
      </div>
    );
  }
  const { site, job, captcha_site_key: captchaKey } = state.data;
  const hero = (
    <section className="pb-10 pt-4 sm:pb-14">
      <Link to={`/careers/${site.slug}`} className="inline-flex items-center gap-1.5 text-sm font-medium text-white/80 hover:text-white">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" /> All open roles
      </Link>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {job.work_mode_label && <Pill className="bg-white/15 text-white ring-white/30">{job.work_mode_label}</Pill>}
        {job.employment_type && <Pill className="bg-white/15 text-white ring-white/30">{titleCase(job.employment_type)}</Pill>}
        {isNew(job.posted_at) && <Pill className="bg-amber-300/90 text-amber-950 ring-amber-200">New</Pill>}
      </div>
      <h1 className="mt-3 max-w-3xl text-3xl font-bold tracking-tight sm:text-4xl">{job.title}</h1>
      <div className="mt-4"><Facts job={job} light /></div>
      <div className="mt-6 flex flex-wrap gap-2">
        <a href="#apply" className="rounded-xl bg-white px-5 py-2.5 text-sm font-semibold text-gray-900 shadow-sm hover:bg-white/90">Apply now</a>
        <a href={linkedinShareUrl(job.share_url || job.url)} target="_blank" rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 rounded-xl bg-white/15 px-4 py-2.5 text-sm font-semibold text-white ring-1 ring-white/25 hover:bg-white/25">
          <LinkedinMark /> Share on LinkedIn
        </a>
        <CopyLink url={job.url} />
      </div>
    </section>
  );
  return (
    <Shell site={site} hero={hero}>
      <div className="mt-8 grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,1fr)_400px]">
        <article className="min-w-0 space-y-6">
          <section className="rounded-2xl border border-gray-200 bg-white p-6 shadow-sm">
            <h2 className="text-lg font-semibold text-gray-900">About the role</h2>
            <div className="mt-3 whitespace-pre-line text-base leading-relaxed text-gray-700">{job.description}</div>
          </section>
          {job.requirements && (
            <section className="rounded-2xl border border-gray-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-semibold text-gray-900">What we're looking for</h2>
              <ul className="mt-3 space-y-2">
                {job.requirements.split(/\n+/).map((line) => line.replace(/^\s*[-•*]\s*/, "").trim()).filter(Boolean).map((line) => (
                  <li key={line} className="flex gap-3 text-base leading-relaxed text-gray-700">
                    <CheckCircle2 className="mt-1 h-4 w-4 shrink-0" style={{ color: "var(--brand)" }} aria-hidden="true" />{line}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {site.intro && (
            <section className="rounded-2xl p-6 ring-1 ring-inset ring-gray-200" style={{ background: "color-mix(in srgb, var(--brand) 6%, white)" }}>
              <h2 className="text-base font-semibold text-gray-900">About {site.organization_name}</h2>
              <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-gray-700">{site.intro}</p>
            </section>
          )}
        </article>
        <aside id="apply" className="h-fit min-w-0 scroll-mt-6 rounded-2xl border border-gray-200 bg-white p-6 shadow-lg lg:sticky lg:top-6 lg:-mt-24">
          <ApplyForm site={site} job={job} captchaKey={captchaKey} source={arrivalSource(location.search)} />
        </aside>
      </div>
    </Shell>
  );
}

function CopyLink({ url }) {
  const [done, setDone] = useState(false);
  if (!url) return null;
  return (
    <button type="button" onClick={async () => { try { await navigator.clipboard.writeText(url); setDone(true); setTimeout(() => setDone(false), 2000); } catch { /* the address bar still has it */ } }}
      className="inline-flex items-center gap-1.5 rounded-xl bg-white/15 px-4 py-2.5 text-sm font-semibold text-white ring-1 ring-white/25 hover:bg-white/25">
      {done ? <Check className="h-4 w-4" aria-hidden="true" /> : <LinkIcon className="h-4 w-4" aria-hidden="true" />}
      <span aria-live="polite">{done ? "Link copied" : "Copy link"}</span>
    </button>
  );
}

// ── the standard candidate privacy notice ───────────────────────────────────────────────────────────────────────────────
function PrivacyNotice({ slug }) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => { getPublicCareers(slug).then((d) => setState({ data: d }), () => setState({ error: true })); }, [slug]);
  useTitle("Candidate privacy notice");
  if (state.loading) return <Loading />;
  if (state.error) return <Problem text="This careers page doesn't exist or isn't public." />;
  const site = state.data;
  const org = site.organization_name;
  if (site.privacy_url) {
    window.location.replace(site.privacy_url);
    return <Loading />;
  }
  return (
    <Shell site={site}>
      <article className="prose max-w-3xl py-10 text-gray-700">
        <h1 className="text-2xl font-bold text-gray-900">Candidate privacy notice</h1>
        <p className="mt-4">This notice explains how {org} uses the personal information you give when you apply for a job through this careers page.</p>
        <h2 className="mt-6 text-lg font-semibold text-gray-900">What we collect</h2>
        <p className="mt-2">Your name, email address, phone number, your CV and anything in it, and the date and time you applied. We may also record notes from interviews if you go on to the next stage.</p>
        <h2 className="mt-6 text-lg font-semibold text-gray-900">Why we use it</h2>
        <p className="mt-2">To consider you for the role you applied for (and, if you agree, similar roles), to contact you about your application, and to keep a record of our hiring decisions. We rely on the steps you take before entering into a contract with us, and on our legitimate interest in recruiting.</p>
        <h2 className="mt-6 text-lg font-semibold text-gray-900">Who sees it</h2>
        <p className="mt-2">Only the people involved in hiring at {org}, and the service providers that run our hiring systems for us (including Zoiko HR, which hosts this page). We don't sell your information.</p>
        <h2 className="mt-6 text-lg font-semibold text-gray-900">How long we keep it</h2>
        <p className="mt-2">Only as long as we need it for recruiting and to meet our legal obligations. You can ask us to delete it at any time. If you are hired, it becomes part of your employee record.</p>
        <h2 className="mt-6 text-lg font-semibold text-gray-900">Your rights</h2>
        <p className="mt-2">You can ask to see, correct or delete your information, or withdraw your application, at any time. Reply to the confirmation email you received when you applied, and the hiring team will help.</p>
        <p className="mt-8"><Link to={`/careers/${site.slug}`} className="font-semibold underline" style={{ color: "var(--brand)" }}>Back to open roles</Link></p>
      </article>
    </Shell>
  );
}

export default function CareersPage({ view }) {
  const { slug, jobSlug } = useParams();
  if (view === "privacy") return <PrivacyNotice slug={slug} />;
  if (jobSlug) return <JobPage slug={slug} jobSlug={jobSlug} />;
  return <JobList slug={slug} />;
}
