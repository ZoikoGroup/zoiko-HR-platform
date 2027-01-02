/*
 * Company Profile › Company structure, and the people the profile names. Both are read live from the Organization Chart and the
 * employee records, so there is nothing to keep in step by hand.
 */
import { Link } from "react-router-dom";
import { ArrowRight, Network } from "lucide-react";
import SearchableSelect from "../../../components/SearchableSelect";
import { peopleText } from "../../../utils/orgStructure";
import { SettingsCard } from "./settingsUi";

const CHART = "/zoiko-hr/organization";
const SHOWN = 12;

export function CompanyStructureCard({ structure }) {
  if (!structure) return null;
  const { departments = [], managers = [] } = structure;
  const tiles = [["Departments", departments.length, "departments"], ["Teams", structure.teams, "departments"],
    ["Positions", structure.positions, "positions"], ["Managers", managers.length, "people"], ["People", structure.people, "people"]];
  const names = (list, text) => (
    <p className="text-sm text-gray-700">{list.slice(0, SHOWN).map(text).join(", ")}{list.length > SHOWN ? ` and ${list.length - SHOWN} more` : ""}</p>
  );
  return (
    <SettingsCard id="company-profile-structure" icon={Network} title="Company structure"
      help="Taken from your Organization Chart. Change it there and it updates here and on every form."
      action={<Link to={CHART} className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50">Open Organization Chart<ArrowRight className="h-4 w-4" aria-hidden="true" /></Link>}>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {tiles.map(([label, n, tab]) => (
          <li key={label}>
            <Link to={`${CHART}#${tab}`} className="block rounded-xl border border-gray-200 px-3 py-2 hover:border-blue-300 hover:bg-blue-50/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
              <span className="block text-lg font-semibold text-gray-900">{n ?? 0}</span><span className="block text-xs text-gray-600">{label}</span>
            </Link>
          </li>
        ))}
      </ul>
      {departments.length > 0 ? (
        <div><h3 className="text-xs font-semibold text-gray-600">Departments</h3>{names(departments, (d) => `${d.name} (${d.people})`)}</div>
      ) : <p className="text-sm text-gray-600">No departments yet. Add them on the Organization Chart.</p>}
      {managers.length > 0 && <div><h3 className="text-xs font-semibold text-gray-600">Managers</h3>{names(managers, (m) => `${m.name} (${peopleText(m.reports)})`)}</div>}
    </SettingsCard>
  );
}

// the profile's people: the field holding the chosen employee -> what is read from their record
export const PERSON_LINKS = {
  hr_contact_employee_id: { label: "HR contact", typed: ["hr_contact_name", "hr_contact_email"], detail: (p) => p.email, says: "Their name and e-mail come from their employee record." },
  signatory_employee_id: { label: "Signatory", typed: ["signatory_name", "signatory_title"], detail: (p) => p.job_title, says: "Their name and job title come from their employee record." },
};

/** Choose an employee, or "someone else" and type their details (the typed fields are then shown by the form). */
export function PersonLink({ field, value, savedName, choices = [], left, error, onChange }) {
  const { label, says, detail } = PERSON_LINKS[field];
  const id = `cp-${field}`;
  const person = choices.find((p) => p.id === Number(value));
  const gone = value && !person;
  return (
    <div className="sm:col-span-2">
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-gray-700">{label}</label>
      <SearchableSelect id={id} value={value ? String(value) : ""} onChange={(v) => onChange(v ? Number(v) : null)} invalid={!!error} describedBy={error ? `${id}-err` : `${id}-note`}
        allowEmpty emptyLabel="Someone who is not an employee" listLabel={label} searchPlaceholder="Type a name or job title"
        options={[...(gone ? [{ value: String(value), label: savedName || "Previous employee" }] : []),
          ...choices.map((p) => ({ value: String(p.id), label: p.job_title ? `${p.name} (${p.job_title})` : p.name, keywords: [p.email].filter(Boolean) }))]}
        className={`w-full rounded-xl border bg-white px-3 py-2 text-sm text-gray-900 focus:outline-none focus:ring-2 focus:ring-blue-100 ${error || (gone && left) ? "border-amber-400" : "border-gray-200"}`} />
      {error ? <p id={`${id}-err`} className="mt-1 text-xs text-rose-600">{error}</p>
        : gone && left ? <p id={`${id}-note`} role="status" className="mt-1 text-xs text-amber-800">{savedName || "This person"} no longer works here. Choose someone else.</p>
        : <p id={`${id}-note`} className="mt-1 text-xs text-gray-500">{person ? [detail(person), says].filter(Boolean).join(". ") : "Type their details below."}</p>}
    </div>
  );
}
