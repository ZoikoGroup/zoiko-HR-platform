import { useEffect, useState } from "react";
import { Globe, Loader2, X } from "lucide-react";
import { getCareersPosting, saveCareersPosting, PAY_PERIODS, WORK_MODES } from "../../../service/careersService";
import ShareJobLinks from "./ShareJobLinks";

const input = "mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100";
const label = "block text-sm font-medium text-gray-700";

const fieldOf = (err) => err?.detail?.field || null;

/** Publish a requisition on the careers page, change what applicants see, or take it off. */
export default function CareersPostingDialog({ requisition, onClose, onSaved }) {
  const [form, setForm] = useState(null);
  const [state, setState] = useState({ loading: true, saving: false, error: "", field: null, done: "" });

  useEffect(() => {
    let alive = true;
    getCareersPosting(requisition.id)
      .then((p) => alive && (setForm({ ...p, range_min: p.range_min ?? "", range_max: p.range_max ?? "" }), setState((s) => ({ ...s, loading: false }))))
      .catch((e) => alive && setState((s) => ({ ...s, loading: false, error: e.message || "The careers posting could not be loaded." })));
    return () => { alive = false; };
  }, [requisition.id]);

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && !state.saving && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, state.saving]);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const save = async (published) => {
    setState((s) => ({ ...s, saving: true, error: "", field: null, done: "" }));
    try {
      const out = await saveCareersPosting(requisition.id, {
        published, description: form.description, location: form.location, work_mode: form.work_mode || null,
        range_min: form.range_min === "" ? null : form.range_min, range_max: form.range_max === "" ? null : form.range_max,
        range_currency: form.range_currency || null, range_period: form.range_period || "year",
      });
      setForm({ ...out, range_min: out.range_min ?? "", range_max: out.range_max ?? "" });
      setState((s) => ({ ...s, saving: false, done: published ? (form.published ? "Changes saved. The job page shows them now." : "Published. The job is on your careers page now.") : "Taken off the careers page." }));
      onSaved?.(out);
    } catch (e) {
      setState((s) => ({ ...s, saving: false, error: e.message || "The posting could not be saved.", field: fieldOf(e) }));
    }
  };

  const err = (k) => state.field === k ? <p className="mt-1 text-xs text-red-600" role="alert">{state.error}</p> : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <section role="dialog" aria-modal="true" aria-labelledby="careers-posting-title"
        className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-5 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="careers-posting-title" className="flex items-center gap-2 text-lg font-semibold text-gray-900">
              <Globe className="h-5 w-5 text-blue-600" aria-hidden="true" /> Careers page
            </h2>
            <p className="mt-1 text-sm text-gray-500">{requisition.title} · {requisition.department}</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close careers page settings" className="-m-1.5 p-1.5"><X className="h-5 w-5 text-gray-400" /></button>
        </div>

        {state.loading && <p role="status" className="py-8 text-center text-sm text-gray-500">Loading…</p>}
        {!state.loading && !form && state.error && <p role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{state.error}</p>}

        {form && (
          <form className="mt-4 space-y-4" onSubmit={(e) => { e.preventDefault(); save(true); }}>
            <div className={`rounded-xl border p-3 text-sm ${form.live ? "border-emerald-200 bg-emerald-50 text-emerald-800" : form.off_reason ? "border-amber-200 bg-amber-50 text-amber-800" : "border-gray-200 bg-gray-50 text-gray-700"}`} role="status">
              {form.live ? `Live on your careers page · ${form.views} view${form.views === 1 ? "" : "s"} · ${form.applications} application${form.applications === 1 ? "" : "s"}`
                : form.off_reason || (form.can_publish ? "Not on the careers page yet. Check the details below, then publish. Publishing does not post the job on LinkedIn; you get the links to do that once it is live." : "Only an open requisition can be published. Approve it first.")}
            </div>

            {form.live && <ShareJobLinks jobUrl={form.job_url} shareUrl={form.share_url} />}

            <div>
              <label className={label} htmlFor="cp-description">Job description for applicants</label>
              <textarea id="cp-description" rows={8} value={form.description} onChange={set("description")} className={input}
                aria-invalid={state.field === "description"} placeholder="What the role is, what the person will do, and what you're looking for." />
              {err("description")}
              <p className="mt-1 text-xs text-gray-500">Shown on the public job page. The requisition's requirements are shown below it.</p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className={label} htmlFor="cp-location">Location</label>
                <input id="cp-location" value={form.location} onChange={set("location")} className={input} placeholder="e.g. Pune, India" />
              </div>
              <div>
                <label className={label} htmlFor="cp-mode">Work arrangement</label>
                <select id="cp-mode" value={form.work_mode || ""} onChange={set("work_mode")} className={input} aria-invalid={state.field === "work_mode"}>
                  <option value="">Not stated</option>
                  {WORK_MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
                </select>
                {err("work_mode")}
              </div>
            </div>
            <fieldset>
              <legend className={label}>Pay range <span className="font-normal text-gray-500">(optional; leave blank to not show pay)</span></legend>
              <div className="mt-1 grid gap-2 sm:grid-cols-4">
                <input aria-label="Currency" value={form.range_currency || ""} maxLength={3} onChange={(e) => setForm((f) => ({ ...f, range_currency: e.target.value.toUpperCase() }))}
                  className={input} placeholder="INR" aria-invalid={state.field === "range_currency"} />
                <input aria-label="From" inputMode="decimal" value={form.range_min} onChange={set("range_min")} className={input} placeholder="From" />
                <input aria-label="To" inputMode="decimal" value={form.range_max} onChange={set("range_max")} className={input} placeholder="To" aria-invalid={state.field === "range_max"} />
                <select aria-label="Pay period" value={form.range_period || "year"} onChange={set("range_period")} className={input}>
                  {PAY_PERIODS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
                </select>
              </div>
              {err("range_currency")}{err("range_max")}
            </fieldset>

            {state.error && !state.field && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{state.error}</p>}
            {state.done && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{state.done}</p>}

            <div className="flex flex-wrap justify-end gap-2 border-t border-gray-100 pt-4">
              {form.published && (
                <button type="button" disabled={state.saving} onClick={() => save(false)}
                  className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50">
                  Take off careers page
                </button>
              )}
              <button type="button" onClick={onClose} className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50">Close</button>
              <button type="submit" disabled={state.saving || !form.can_publish}
                className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                {state.saving && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {form.published ? "Save changes" : "Publish to careers page"}
              </button>
            </div>
          </form>
        )}
      </section>
    </div>
  );
}
