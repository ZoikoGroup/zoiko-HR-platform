/*
 * The organisation's own employment types (Company Profile › Employment types): [{ id, name, basis, active }].
 * `basis` is the platform's fixed employment type one counts as. Mirrors backend hr/employment_types.py.
 */
export const activeTypes = (types) => (types || []).filter((t) => t.active !== false && String(t.name || "").trim());

/** The types to offer in a dropdown: the active ones, and a deactivated one only where it is already saved. */
export const typeChoices = (types, currentId) => (types || [])
  .filter((t) => String(t.name || "").trim() && (t.active !== false || t.id === currentId))
  .map((t) => ({ value: t.id, label: t.active === false ? `${t.name} (inactive)` : t.name }));

export const findType = (types, id) => (types || []).find((t) => id && t.id === id) || null;

/** The id of the only active type with this basis; "" when there is none or more than one. */
export const onlyTypeFor = (types, basis) => {
  const same = activeTypes(types).filter((t) => t.basis === basis);
  return same.length === 1 ? same[0].id : "";
};

// what the employee record stores for each basis (backend employment_types.RECORD_TYPE)
const RECORD_TYPE = { full_time: "full_time", part_time: "part_time", contract: "contract", internship: "intern", freelance: "contract" };

/** What an employee form keeps for a choice in its employment type dropdown: one of the organisation's types, "probation"
 * (a stage, without a type yet), or "" for none. */
export function typeChoice(types, value, current = "full_time") {
  if (value === "probation") return { employment_type_key: "", employment_type: "probation" };
  const t = findType(types, value);
  return { employment_type_key: t ? t.id : "", employment_type: t ? RECORD_TYPE[t.basis] : current === "probation" ? "full_time" : current };
}

/** An id for a type typed by hand. It never changes, so renaming the type keeps its rules and people. */
export const newTypeId = () => `et_c_${Math.random().toString(36).slice(2, 10).padEnd(8, "0")}`;
