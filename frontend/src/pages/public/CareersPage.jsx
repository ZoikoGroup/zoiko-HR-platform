/**
 * The public careers page (no sign-in):
 *   /careers/:slug                  the company's open jobs
 *   /careers/:slug/jobs/:jobSlug    one job and its apply form
 *   /careers/:slug/privacy          the standard candidate privacy notice (when the company has not linked its own)
 * The company's logo and brand colour head every page.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { ArrowLeft, ArrowLeftRight, ArrowRight, Briefcase, Building2, CalendarDays, Check, CheckCircle2, ChevronRight, ClipboardCheck, Clock, FileText,
  Globe, Handshake, Laptop, Link as LinkIcon, ListChecks, Loader2, Lock, MapPin, MessageSquare, Route, Search, Send, Share2, Sparkles, Timer,
  UploadCloud, Users, Wallet } from "lucide-react";
import { applyForJob, apiAsset, arrivalSource, getPublicCareers, getPublicJob, linkedinShareUrl } from "../../service/careersService";
import { LinkedinMark } from "../../modules/zoiko-hr/recruitment/ShareJobLinks";
import { fieldProblem } from "../../utils/fieldRules";

const field = "mt-1.5 w-full rounded-xl border border-gray-300 bg-white px-3.5 py-2.5 text-sm text-gray-900 shadow-sm placeholder:text-gray-400 focus:border-[var(--brand)] focus:outline-none focus:ring-4 aria-[invalid=true]:border-red-400";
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
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 opacity-[0.15]"
          style={{ backgroundImage: "radial-gradient(rgba(255,255,255,0.9) 1px, transparent 1px)", backgroundSize: "22px 22px",
            maskImage: "linear-gradient(to bottom left, black 0%, transparent 65%)", WebkitMaskImage: "linear-gradient(to bottom left, black 0%, transparent 65%)" }} />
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
const DEFAULT_FORM = { standard: { phone: "optional", resume: "required", cover_letter: "off", linkedin: "off" }, questions: [] };
const URL_RE = /^https?:\/\/[^\s/$.?#][^\s]*$/i;
const blank = (v) => v === undefined || v === null || (Array.isArray(v) ? v.length === 0 : String(v).trim() === "");
const optionalTag = <span className="font-normal text-gray-500">(optional)</span>;

/** One of the organization's own questions, drawn for its answer type. */
function QuestionField({ q, value, onChange, error, ring }) {
  const id = `apply-${q.id}`;
  const describedBy = [q.help ? `${id}-help` : "", error ? `${id}-error` : ""].filter(Boolean).join(" ") || undefined;
  const common = { id, "aria-invalid": !!error, "aria-describedby": describedBy, "aria-required": q.required || undefined };
  const title = <>{q.label} {!q.required && optionalTag}</>;
  let control;
  if (q.type === "long_text") {
    control = <textarea {...common} rows={4} maxLength={5000} value={value || ""} onChange={(e) => onChange(e.target.value)} className={field} style={ring} />;
  } else if (q.type === "yes_no" || q.type === "single_choice") {
    const opts = q.type === "yes_no" ? ["Yes", "No"] : q.options;
    if (q.type === "single_choice" && opts.length > 5) {
      control = (
        <select {...common} value={value || ""} onChange={(e) => onChange(e.target.value)} className={`${field} bg-white`} style={ring}>
          <option value="">Choose…</option>
          {opts.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      );
    } else {
      return (
        <fieldset aria-describedby={describedBy} aria-invalid={!!error}>
          <legend className="block text-sm font-medium text-gray-700">{title}</legend>
          {q.help && <p id={`${id}-help`} className="text-xs text-gray-500">{q.help}</p>}
          <div className={`mt-1.5 flex flex-wrap gap-2 ${q.type === "single_choice" && opts.some((o) => o.length > 24) ? "flex-col" : ""}`}>
            {opts.map((o) => (
              <label key={o} className={`inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm ${value === o ? "border-[var(--brand)] bg-[color:color-mix(in_srgb,var(--brand)_6%,white)]" : "border-gray-300"}`}>
                <input type="radio" name={id} checked={value === o} onChange={() => onChange(o)} className="h-4 w-4" style={{ accentColor: "var(--brand)" }} />
                {o}
              </label>
            ))}
          </div>
          {error && <p id={`${id}-error`} role="alert" className="mt-1 text-xs text-red-600">{error}</p>}
        </fieldset>
      );
    }
  } else if (q.type === "multi_choice") {
    const picked = Array.isArray(value) ? value : [];
    return (
      <fieldset aria-describedby={describedBy} aria-invalid={!!error}>
        <legend className="block text-sm font-medium text-gray-700">{title}</legend>
        <p id={`${id}-help`} className="text-xs text-gray-500">{q.help || "Choose all that apply."}</p>
        <div className="mt-1.5 space-y-1.5">
          {q.options.map((o) => (
            <label key={o} className="flex cursor-pointer items-center gap-2 text-sm text-gray-700">
              <input type="checkbox" checked={picked.includes(o)} className="h-4 w-4 rounded" style={{ accentColor: "var(--brand)" }}
                onChange={(e) => onChange(e.target.checked ? [...picked, o] : picked.filter((x) => x !== o))} />
              {o}
            </label>
          ))}
        </div>
        {error && <p id={`${id}-error`} role="alert" className="mt-1 text-xs text-red-600">{error}</p>}
      </fieldset>
    );
  } else {
    const type = { number: "number", date: "date", url: "url" }[q.type] || "text";
    control = <input {...common} type={type} inputMode={q.type === "number" ? "decimal" : undefined} maxLength={q.type === "short_text" ? 300 : undefined}
      placeholder={q.type === "url" ? "https://" : undefined} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={field} style={ring} />;
  }
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-gray-700">{title}</label>
      {q.help && <p id={`${id}-help`} className="text-xs text-gray-500">{q.help}</p>}
      {control}
      {error && <p id={`${id}-error`} role="alert" className="mt-1 text-xs text-red-600">{error}</p>}
    </div>
  );
}

function ApplyForm({ site, job, captchaKey, source }) {
  const form = job.form || DEFAULT_FORM;
  const std = { ...DEFAULT_FORM.standard, ...(form.standard || {}) };
  const questions = form.questions || [];
  const [values, setValues] = useState({ name: "", email: "", phone: "", cover_letter: "", linkedin: "", consent: false, website: "" });
  const [answers, setAnswers] = useState({});
  const [drag, setDrag] = useState(false);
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
    else {
      // HR Admin BUG-21: no digits or symbols in a name ("29 Yaswanth"); the same rule the server applies
      const bad = fieldProblem("person_full_name", values.name, { label: "Full name" });
      if (bad) errors.name = bad;
    }
    if (!/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(values.email.trim())) errors.email = "Enter a valid email address, like name@example.com.";
    if (std.phone === "required" && !values.phone.trim()) errors.phone = "Enter your phone number.";
    if (!file && std.resume === "required") errors.resume = "Attach your CV (PDF or Word).";
    else if (file && file.size > 10 * 1024 * 1024) errors.resume = "The CV is larger than 10 MB. Attach a smaller file.";
    if (std.cover_letter === "required" && !values.cover_letter.trim()) errors.cover_letter = "Write a short cover letter.";
    const link = values.linkedin.trim();
    if (std.linkedin === "required" && !link) errors.linkedin = "Add the address of your LinkedIn profile.";
    else if (link && !(URL_RE.test(link) && link.toLowerCase().includes("linkedin."))) errors.linkedin = "Enter your LinkedIn profile address, like https://www.linkedin.com/in/your-name.";
    for (const q of questions) {
      const v = answers[q.id];
      if (q.required && blank(v)) errors[q.id] = ["yes_no", "single_choice", "multi_choice"].includes(q.type) ? "Choose an answer." : "Answer this question.";
      else if (!blank(v) && q.type === "url" && !URL_RE.test(String(v).trim())) errors[q.id] = "Enter a full web address, starting with https://.";
    }
    if (!values.consent) errors.consent = "Tick the box to agree to the privacy notice.";
    if (captchaKey && !token) errors.captcha = "Complete the check that you're not a robot.";
    if (Object.keys(errors).length) {
      setState({ busy: false, errors, error: "Some details need attention.", done: "" });
      return;
    }
    const fd = new FormData();
    fd.append("name", values.name.trim());
    fd.append("email", values.email.trim());
    fd.append("phone", std.phone === "off" ? "" : values.phone.trim());
    if (std.cover_letter !== "off") fd.append("cover_letter", values.cover_letter.trim());
    if (std.linkedin !== "off") fd.append("linkedin", link);
    fd.append("answers", JSON.stringify(Object.fromEntries(questions.filter((q) => !blank(answers[q.id])).map((q) => [q.id, answers[q.id]]))));
    fd.append("consent", "true");
    fd.append("website", values.website);
    fd.append("source", source || "careers page");
    fd.append("captcha_token", token);
    if (file) fd.append("resume", file);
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
      <div className="px-2 py-6 text-center" role="status">
        <span className="mx-auto grid h-14 w-14 place-items-center rounded-full bg-emerald-50 ring-8 ring-emerald-50/50">
          <CheckCircle2 className="h-8 w-8 text-emerald-600" aria-hidden="true" />
        </span>
        <h2 className="mt-4 text-lg font-semibold text-gray-900">Application sent</h2>
        <p className="mt-2 text-sm leading-relaxed text-gray-600">{state.done}</p>
        <div className="mt-5 rounded-xl bg-gray-50 p-4 text-left text-sm text-gray-600">
          <p className="font-medium text-gray-800">What happens next</p>
          <p className="mt-1">The hiring team reviews every application and will contact you by email if your profile is a match.</p>
        </div>
        <Link to={`/careers/${site.slug}`} className="mt-5 inline-flex items-center gap-1.5 text-sm font-semibold" style={{ color: "var(--brand)" }}>
          See other open roles <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </Link>
      </div>
    );
  }
  const err = (k) => state.errors[k] ? <p id={`apply-${k}-error`} role="alert" className="mt-1.5 text-xs font-medium text-red-600">{state.errors[k]}</p> : null;
  const ring = { "--tw-ring-color": "color-mix(in srgb, var(--brand) 25%, transparent)" };
  const lbl = "block text-sm font-medium text-gray-800";
  const extras = std.linkedin !== "off" || std.cover_letter !== "off" || questions.length > 0;
  const pickFile = (f) => { if (f) setFile(f); };

  return (
    <form onSubmit={submit} noValidate className="space-y-6" aria-labelledby="apply-title">
      <div>
        <h2 id="apply-title" className="text-xl font-semibold text-gray-900">Apply for this job</h2>
        <p className="mt-1 flex items-center gap-1.5 text-sm text-gray-500">
          <Timer className="h-4 w-4" aria-hidden="true" /> Takes about 2 minutes
        </p>
      </div>

      <FormGroup step={1} title="Your details">
        <div>
          <label htmlFor="apply-name" className={lbl}>Full name</label>
          <input id="apply-name" autoComplete="name" value={values.name} onChange={set("name")} className={field} style={ring}
            placeholder="Your first and last name" aria-required="true"
            aria-invalid={!!state.errors.name} aria-describedby={state.errors.name ? "apply-name-error" : undefined} />
          {err("name")}
        </div>
        <div>
          <label htmlFor="apply-email" className={lbl}>Email</label>
          <input id="apply-email" type="email" autoComplete="email" value={values.email} onChange={set("email")} className={field} style={ring}
            placeholder="name@example.com" aria-required="true"
            aria-invalid={!!state.errors.email} aria-describedby={state.errors.email ? "apply-email-error" : undefined} />
          {err("email")}
        </div>
        {std.phone !== "off" && (
          <div>
            <label htmlFor="apply-phone" className={lbl}>Phone {std.phone === "optional" && optionalTag}</label>
            <input id="apply-phone" type="tel" autoComplete="tel" value={values.phone} onChange={set("phone")} className={field} style={ring}
              placeholder="+91 98765 43210" aria-required={std.phone === "required" || undefined}
              aria-invalid={!!state.errors.phone} aria-describedby={state.errors.phone ? "apply-phone-error" : undefined} />
            {err("phone")}
          </div>
        )}
      </FormGroup>

      <FormGroup step={2} title={<>CV / résumé {std.resume === "optional" && optionalTag}</>}>
        <div>
          <label id="apply-resume-label"
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); pickFile(e.dataTransfer.files?.[0]); }}
            className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-4 py-6 text-center transition ${
              state.errors.resume ? "border-red-300 bg-red-50/40" : drag ? "border-[var(--brand)] bg-[color:color-mix(in_srgb,var(--brand)_6%,white)]" : file ? "border-emerald-300 bg-emerald-50/40" : "border-gray-300 bg-gray-50/60 hover:border-gray-400 hover:bg-gray-50"}`}>
            {file ? (
              <>
                <span className="grid h-10 w-10 place-items-center rounded-full bg-emerald-100"><FileText className="h-5 w-5 text-emerald-700" aria-hidden="true" /></span>
                <span className="max-w-full truncate text-sm font-medium text-gray-900">{file.name}</span>
                <span className="text-xs text-gray-500">{Math.max(1, Math.round(file.size / 1024))} KB · click to choose another file</span>
              </>
            ) : (
              <>
                <span className="grid h-10 w-10 place-items-center rounded-full bg-white shadow-sm ring-1 ring-gray-200"><UploadCloud className="h-5 w-5 text-gray-500" aria-hidden="true" /></span>
                <span className="text-sm text-gray-700"><span className="font-semibold" style={{ color: "var(--brand)" }}>Click to upload</span> or drag and drop</span>
                <span className="text-xs text-gray-500">PDF, Word, RTF, ODT or text · up to 10 MB</span>
              </>
            )}
            <input type="file" accept={ACCEPT} className="sr-only" aria-label="CV or résumé file"
              aria-invalid={!!state.errors.resume} onChange={(e) => pickFile(e.target.files?.[0])} />
          </label>
          {err("resume")}
          {file && std.resume === "optional" && (
            <button type="button" onClick={() => setFile(null)} className="mt-1.5 text-xs font-medium underline" style={{ color: "var(--brand)" }}>Remove file</button>
          )}
        </div>
      </FormGroup>

      {extras && (
        <FormGroup step={3} title="A little more about you">
          {std.linkedin !== "off" && (
            <div>
              <label htmlFor="apply-linkedin" className={lbl}>LinkedIn profile {std.linkedin === "optional" && optionalTag}</label>
              <input id="apply-linkedin" type="url" inputMode="url" value={values.linkedin} onChange={set("linkedin")} className={field} style={ring}
                placeholder="https://www.linkedin.com/in/your-name" aria-required={std.linkedin === "required" || undefined}
                aria-invalid={!!state.errors.linkedin} aria-describedby={state.errors.linkedin ? "apply-linkedin-error" : undefined} />
              {err("linkedin")}
            </div>
          )}
          {std.cover_letter !== "off" && (
            <div>
              <label htmlFor="apply-cover_letter" className={lbl}>Cover letter {std.cover_letter === "optional" && optionalTag}</label>
              <textarea id="apply-cover_letter" rows={5} maxLength={5000} value={values.cover_letter} onChange={set("cover_letter")} className={field} style={ring}
                placeholder="Why you're interested in this role and what you'd bring to it." aria-required={std.cover_letter === "required" || undefined}
                aria-invalid={!!state.errors.cover_letter} aria-describedby={state.errors.cover_letter ? "apply-cover_letter-error" : undefined} />
              {err("cover_letter")}
            </div>
          )}
          {questions.map((q) => (
            <QuestionField key={q.id} q={q} value={answers[q.id]} error={state.errors[q.id]} ring={ring}
              onChange={(v) => setAnswers((a) => ({ ...a, [q.id]: v }))} />
          ))}
        </FormGroup>
      )}

      {/* honeypot: hidden from people, filled in only by bots */}
      <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
        <label htmlFor="apply-website">Website</label>
        <input id="apply-website" tabIndex={-1} autoComplete="off" value={values.website} onChange={set("website")} />
      </div>
      <div className="border-t border-gray-100 pt-5">
        <label className={`flex items-start gap-3 rounded-xl p-3 text-sm text-gray-700 ring-1 ring-inset ${state.errors.consent ? "bg-red-50/50 ring-red-200" : "bg-gray-50 ring-gray-200"}`}>
          <input type="checkbox" checked={values.consent} onChange={set("consent")} className="mt-0.5 h-4 w-4 shrink-0 rounded border-gray-300"
            style={{ accentColor: "var(--brand)" }} aria-invalid={!!state.errors.consent} />
          <span className="leading-relaxed">I agree that {site.organization_name} may use my details and CV to consider me for this and similar roles, as described in the{" "}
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
      {state.error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
        {Object.keys(state.errors).length ? "Some details need attention. Check the highlighted fields." : state.error}</p>}
      <div>
        <button type="submit" disabled={state.busy}
          className="inline-flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3.5 text-sm font-semibold text-white shadow-md transition hover:brightness-110 focus:outline-none focus-visible:ring-4 disabled:opacity-60"
          style={{ background: "linear-gradient(135deg, var(--brand) 0%, var(--brand-accent) 100%)", ...ring }}>
          {state.busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Send className="h-4 w-4" aria-hidden="true" />}
          {state.busy ? "Sending…" : "Send application"}
        </button>
        <p className="mt-3 flex items-center justify-center gap-1.5 text-xs text-gray-500">
          <Lock className="h-3.5 w-3.5" aria-hidden="true" /> Your details go only to {site.organization_name}'s hiring team.
        </p>
      </div>
    </form>
  );
}

/** A numbered group of fields in the apply form. */
function FormGroup({ step, title, children }) {
  return (
    <fieldset className="space-y-4">
      <legend className="mb-3 flex items-center gap-2.5 text-sm font-semibold text-gray-900">
        <span className="grid h-6 w-6 place-items-center rounded-full text-xs font-bold text-white" style={{ background: "var(--brand)" }} aria-hidden="true">{step}</span>
        <span>{title}</span>
      </legend>
      {children}
    </fieldset>
  );
}

/** A white card with an icon heading, used for each part of the job page. */
function Section({ icon: Icon, title, children, className = "" }) {
  return (
    <section className={`rounded-2xl border border-gray-200/80 bg-white p-6 shadow-[0_1px_3px_rgba(16,24,40,0.04)] sm:p-8 ${className}`}>
      <h2 className="flex items-center gap-3 text-lg font-semibold text-gray-900">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl" style={{ background: "color-mix(in srgb, var(--brand) 10%, white)", color: "var(--brand)" }}>
          <Icon className="h-[18px] w-[18px]" aria-hidden="true" />
        </span>
        {title}
      </h2>
      <div className="mt-5">{children}</div>
    </section>
  );
}

/** Plain text written by HR, shown as paragraphs and bullet lists (lines starting with -, • or *). */
function RichText({ text }) {
  const blocks = String(text || "").replace(/\r\n/g, "\n").split(/\n\s*\n/).map((b) => b.split("\n").map((l) => l.trim()).filter(Boolean)).filter((b) => b.length);
  return (
    <div className="space-y-4 text-[15px] leading-7 text-gray-700">
      {blocks.map((lines, i) => {
        const bullets = lines.every((l) => /^[-•*]\s+/.test(l));
        if (bullets) {
          return (
            <ul key={i} className="space-y-2.5">
              {lines.map((l) => (
                <li key={l} className="flex gap-3">
                  <span className="mt-[11px] h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: "var(--brand)" }} aria-hidden="true" />
                  <span>{l.replace(/^[-•*]\s+/, "")}</span>
                </li>
              ))}
            </ul>
          );
        }
        return <p key={i} className="whitespace-pre-line">{lines.join("\n")}</p>;
      })}
    </div>
  );
}

/** The job's key facts as tiles. */
function Overview({ job }) {
  const ModeIcon = { remote: Laptop, hybrid: ArrowLeftRight, onsite: Building2 }[job.work_mode] || Laptop;
  const items = [
    job.location && { icon: MapPin, label: "Location", value: job.location },
    job.work_mode_label && { icon: ModeIcon, label: "Work mode", value: job.work_mode_label },
    job.employment_type && { icon: Clock, label: "Job type", value: titleCase(job.employment_type) },
    job.department && { icon: Users, label: "Team", value: job.department },
    job.pay_range && { icon: Wallet, label: "Salary", value: job.pay_range },
    job.posted_at && { icon: CalendarDays, label: "Posted", value: formatDate(job.posted_at) },
  ].filter(Boolean);
  if (!items.length) return null;
  return (
    <section aria-label="Job overview" className="rounded-2xl border border-gray-200/80 bg-white p-2 shadow-[0_1px_3px_rgba(16,24,40,0.04)]">
      <dl className="grid grid-cols-2 sm:grid-cols-3">
        {items.map((it) => (
          <div key={it.label} className="flex items-center gap-3 rounded-xl p-3 sm:p-4">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl" style={{ background: "color-mix(in srgb, var(--brand) 9%, white)", color: "var(--brand)" }}>
              <it.icon className="h-5 w-5" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <dt className="text-xs font-medium uppercase tracking-wide text-gray-400">{it.label}</dt>
              <dd className="break-words text-sm font-semibold leading-snug text-gray-900">{it.value}</dd>
            </div>
          </div>
        ))}
      </dl>
    </section>
  );
}

const STEPS = [
  { icon: Send, title: "Apply", text: "Send your details and CV. It takes about two minutes." },
  { icon: ClipboardCheck, title: "Review", text: "The hiring team reads your application." },
  { icon: MessageSquare, title: "Interviews", text: "If it's a match, we'll invite you to meet the team." },
  { icon: Handshake, title: "Offer", text: "We'll let you know the outcome either way." },
];

function HiringSteps() {
  return (
    <ol className="grid gap-5 sm:grid-cols-4 sm:gap-3">
      {STEPS.map((s, i) => (
        <li key={s.title} className="relative flex gap-4 sm:flex-col sm:gap-3">
          {i < STEPS.length - 1 && (
            <span aria-hidden="true" className="absolute left-5 top-11 h-[calc(100%-1rem)] w-px bg-gray-200 sm:left-12 sm:top-5 sm:h-px sm:w-[calc(100%-2.5rem)]" />
          )}
          <span className="relative z-10 grid h-10 w-10 shrink-0 place-items-center rounded-full bg-white ring-2" style={{ color: "var(--brand)", "--tw-ring-color": "color-mix(in srgb, var(--brand) 30%, white)" }}>
            <s.icon className="h-[18px] w-[18px]" aria-hidden="true" />
          </span>
          <div>
            <p className="text-sm font-semibold text-gray-900"><span className="text-gray-400">{i + 1}.</span> {s.title}</p>
            <p className="mt-1 text-sm leading-relaxed text-gray-500">{s.text}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}

function JobPage({ slug, jobSlug }) {
  const location = useLocation();
  const [state, setState] = useState({ loading: true });
  const [applyInView, setApplyInView] = useState(false);
  const applyRef = useRef(null);
  useEffect(() => {
    getPublicJob(slug, jobSlug).then((d) => setState({ data: d }), (e) => setState({ error: e.status === 404 ? "This job is no longer open." : (e.message || "The job could not be loaded."), slug }));
  }, [slug, jobSlug]);
  useEffect(() => {
    const el = applyRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return undefined;
    const io = new IntersectionObserver(([e]) => setApplyInView(e.isIntersecting), { threshold: 0.05 });
    io.observe(el);
    return () => io.disconnect();
  }, [state.data]);
  useTitle(state.data ? `${state.data.job.title} · ${state.data.site.organization_name}` : "Careers");
  if (state.loading) return <Loading />;
  if (state.error) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
        <div className="max-w-md rounded-2xl border border-gray-200 bg-white p-8 text-center shadow-sm">
          <Briefcase className="mx-auto h-10 w-10 text-gray-300" aria-hidden="true" />
          <h1 className="mt-3 text-lg font-semibold text-gray-900">{state.error}</h1>
          <Link to={`/careers/${slug}`} className="mt-4 inline-block text-sm font-semibold text-blue-700 underline">See the open roles</Link>
        </div>
      </div>
    );
  }
  const { site, job, captcha_site_key: captchaKey } = state.data;
  const logo = apiAsset(site.logo_path);
  const requirements = (job.requirements || "").split(/\n+/).map((line) => line.replace(/^\s*[-•*]\s*/, "").trim()).filter(Boolean);
  const hero = (
    <section className="pb-14 pt-2 sm:pb-20">
      <nav aria-label="Breadcrumb">
        <ol className="flex flex-wrap items-center gap-1.5 text-sm text-white/70">
          <li><Link to={`/careers/${site.slug}`} className="inline-flex items-center gap-1.5 font-medium hover:text-white"><ArrowLeft className="h-4 w-4" aria-hidden="true" /> All open roles</Link></li>
          {job.department && <><li aria-hidden="true"><ChevronRight className="h-4 w-4 text-white/40" /></li><li>{job.department}</li></>}
        </ol>
      </nav>
      <div className="mt-6 flex flex-wrap items-center gap-2">
        {job.work_mode_label && <Pill className="bg-white/15 text-white ring-white/30 backdrop-blur">{job.work_mode_label}</Pill>}
        {job.employment_type && <Pill className="bg-white/15 text-white ring-white/30 backdrop-blur">{titleCase(job.employment_type)}</Pill>}
        {isNew(job.posted_at) && <Pill className="bg-amber-300 text-amber-950 ring-amber-200"><Sparkles className="mr-1 h-3 w-3" aria-hidden="true" />New</Pill>}
      </div>
      <h1 className="mt-4 max-w-3xl text-3xl font-bold leading-tight tracking-tight sm:text-5xl">{job.title}</h1>
      <p className="mt-3 text-lg text-white/80">at <span className="font-semibold text-white">{site.organization_name}</span>
        {job.location ? <span className="text-white/70"> · {job.location}</span> : null}</p>
      <div className="mt-8 flex flex-wrap items-center gap-3 lg:hidden">
        <a href="#apply" className="inline-flex items-center gap-2 rounded-xl bg-white px-6 py-3 text-sm font-semibold text-gray-900 shadow-lg hover:bg-white/90">
          Apply now <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </a>
      </div>
    </section>
  );
  return (
    <Shell site={site} hero={hero}>
      <div className="-mt-8 grid grid-cols-1 gap-8 pb-24 lg:grid-cols-[minmax(0,1fr)_420px] lg:pb-0">
        <article className="relative min-w-0 space-y-6">
          <Overview job={job} />
          <Section icon={FileText} title="About the role">
            <RichText text={job.description} />
          </Section>
          {requirements.length > 0 && (
            <Section icon={ListChecks} title="What we're looking for">
              <ul className="space-y-3">
                {requirements.map((line) => (
                  <li key={line} className="flex gap-3 text-[15px] leading-7 text-gray-700">
                    <CheckCircle2 className="mt-1 h-5 w-5 shrink-0" style={{ color: "var(--brand)" }} aria-hidden="true" />{line}
                  </li>
                ))}
              </ul>
            </Section>
          )}
          <Section icon={Route} title="What happens next">
            <HiringSteps />
          </Section>
          <section className="overflow-hidden rounded-2xl border border-gray-200/80 bg-white shadow-[0_1px_3px_rgba(16,24,40,0.04)]">
            <div className="h-20" style={{ background: "linear-gradient(135deg, var(--brand) 0%, var(--brand-accent) 100%)" }} aria-hidden="true" />
            <div className="px-6 pb-6 sm:px-8 sm:pb-8">
              <div className="-mt-9 grid h-[72px] w-[72px] place-items-center overflow-hidden rounded-2xl border-4 border-white bg-white shadow-md">
                {logo ? <img src={logo} alt={`${site.organization_name} logo`} className="max-h-full max-w-full object-contain p-1" />
                  : <Building2 className="h-7 w-7 text-gray-400" aria-hidden="true" />}
              </div>
              <h2 className="mt-3 text-lg font-semibold text-gray-900">About {site.organization_name}</h2>
              {site.intro
                ? <p className="mt-2 whitespace-pre-line text-[15px] leading-7 text-gray-700">{site.intro}</p>
                : <p className="mt-2 text-[15px] leading-7 text-gray-600">See every open role at {site.organization_name} on our careers page.</p>}
              <div className="mt-4 flex flex-wrap gap-2">
                <Link to={`/careers/${site.slug}`} className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3.5 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50">
                  <Briefcase className="h-4 w-4 text-gray-400" aria-hidden="true" /> All open roles
                </Link>
                {site.website && (
                  <a href={site.website} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3.5 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50">
                    <Globe className="h-4 w-4 text-gray-400" aria-hidden="true" /> Company website
                  </a>
                )}
              </div>
            </div>
          </section>
          <section className="flex flex-col gap-4 rounded-2xl border border-dashed border-gray-300 bg-white/60 p-6 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="flex items-center gap-2 text-base font-semibold text-gray-900"><Share2 className="h-4 w-4 text-gray-400" aria-hidden="true" /> Know someone who'd be great?</h2>
              <p className="mt-1 text-sm text-gray-500">Share this job with your network.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <a href={linkedinShareUrl(job.share_url || job.url)} target="_blank" rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#0A66C2] px-3.5 py-2 text-sm font-semibold text-white hover:bg-[#004182]">
                <LinkedinMark /> Share on LinkedIn
              </a>
              <CopyLink url={job.url} variant="light" />
            </div>
          </section>
        </article>
        <aside id="apply" ref={applyRef} aria-label="Application form"
          className="h-fit min-w-0 scroll-mt-6 overflow-hidden rounded-2xl border border-gray-200/80 bg-white shadow-[0_20px_50px_-12px_rgba(16,24,40,0.18)] lg:sticky lg:top-6 lg:-mt-40">
          <div className="h-1.5" style={{ background: "linear-gradient(90deg, var(--brand) 0%, var(--brand-accent) 100%)" }} aria-hidden="true" />
          <div className="p-6 sm:p-7">
            <ApplyForm site={site} job={job} captchaKey={captchaKey} source={arrivalSource(location.search)} />
          </div>
        </aside>
      </div>
      {!applyInView && (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t border-gray-200 bg-white/95 px-4 py-3 shadow-[0_-8px_24px_rgba(16,24,40,0.08)] backdrop-blur lg:hidden">
          <div className="mx-auto flex max-w-6xl items-center justify-between gap-3">
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-gray-900">{job.title}</p>
              <p className="truncate text-xs text-gray-500">{site.organization_name}</p>
            </div>
            <a href="#apply" className="shrink-0 rounded-xl px-5 py-2.5 text-sm font-semibold text-white shadow-sm" style={{ background: "var(--brand)" }}>Apply now</a>
          </div>
        </div>
      )}
    </Shell>
  );
}

function CopyLink({ url, variant = "dark" }) {
  const [done, setDone] = useState(false);
  if (!url) return null;
  const cls = variant === "light"
    ? "inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3.5 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50"
    : "inline-flex items-center gap-1.5 rounded-xl bg-white/15 px-4 py-2.5 text-sm font-semibold text-white ring-1 ring-white/25 hover:bg-white/25";
  return (
    <button type="button" onClick={async () => { try { await navigator.clipboard.writeText(url); setDone(true); setTimeout(() => setDone(false), 2000); } catch { /* the address bar still has it */ } }}
      className={cls}>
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
