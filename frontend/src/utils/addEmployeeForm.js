// "Add Employee" on the dashboard: the same rules as the server (employee/schema.EmployeeCreate), so the message is the same
// whether the browser or the server catches the problem. No password is asked for: the server makes a one-time temporary
// one, e-mails it, and shows it once to whoever added the person.
import { fieldProblem } from "./fieldRules";

const clean = (v) => String(v ?? "").trim().replace(/\s+/g, " ");

// HR Admin BUG-8/9: the same limits as the server (employee/service._employment_problems)
export const EARLIEST_JOINING_YEAR = 1950;
const pad = (n) => String(n).padStart(2, "0");
/** { min, max } for the date pickers: 1 Jan 1950 to 31 Dec next year. */
export function joiningDateLimits(today = new Date()) {
  return { min: `${EARLIEST_JOINING_YEAR}-01-01`, max: `${today.getFullYear() + 1}-12-31` };
}
const showDate = (iso) => {
  const [y, m, d] = iso.split("-");
  return `${d} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(m) - 1]} ${y}`;
};
/** A message when a yyyy-mm-dd date is not a real date or falls outside the limits, else "". */
export function dateProblem(value, label, today = new Date()) {
  if (!value) return "";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || Number.isNaN(new Date(`${value}T00:00:00`).getTime())) return `Enter a valid ${label.toLowerCase()}.`;
  const { min, max } = joiningDateLimits(today);
  if (value < min) return `${label} cannot be before ${EARLIEST_JOINING_YEAR}.`;
  if (value > max) return `${label} cannot be after ${showDate(max)}.`;
  return "";
}
/** Basic salary is per month and CTC per year (offboarding settles a day as basic / 30 or CTC / 12 / 30). */
export function payProblems(basicRaw, ctcRaw) {
  const e = {};
  const basic = String(basicRaw ?? "").trim();
  const ctc = String(ctcRaw ?? "").trim();
  const num = (v) => (/^\d+(\.\d{1,2})?$/.test(v) ? Number(v) : NaN);
  if (basic) {
    if (basic.startsWith("-")) e.basic_salary = "Basic salary cannot be negative.";
    else if (Number.isNaN(num(basic))) e.basic_salary = "Enter the monthly basic salary as a number, e.g. 25000.";
  }
  if (ctc) {
    if (ctc.startsWith("-")) e.ctc = "CTC cannot be negative.";
    else if (Number.isNaN(num(ctc))) e.ctc = "Enter the yearly CTC as a number, e.g. 360000.";
  }
  if (!e.basic_salary && !e.ctc && basic && ctc && num(ctc) < num(basic) * 12) {
    e.ctc = "The yearly CTC cannot be less than 12 months of basic salary.";
  }
  return e;
}

/** { field: message } for everything wrong with the form. */
export function validateAddEmployee(form) {
  const e = {};
  // B16–B19 / B8: the shared field rules (utils/fieldRules.js), the same as the server
  for (const [key, label] of [["first_name", "First name"], ["last_name", "Last name"]]) {
    const v = clean(form[key]);
    if (!v) e[key] = `${label} is required`;
    else if (fieldProblem("person_name", v)) e[key] = fieldProblem("person_name", v);
  }
  const email = clean(form.email);
  if (!email) e.email = "Email is required";
  else if (fieldProblem("email", email)) e.email = fieldProblem("email", email);

  if (clean(form.phone) && fieldProblem("phone", form.phone, { country: form.country })) e.phone = fieldProblem("phone", form.phone, { country: form.country });

  if (!clean(form.job_title)) e.job_title = "Job title is required";
  else if (fieldProblem("job_title", form.job_title)) e.job_title = fieldProblem("job_title", form.job_title);

  if (!form.date_of_joining) e.date_of_joining = "Date of joining is required";
  else if (dateProblem(form.date_of_joining, "Date of joining")) e.date_of_joining = dateProblem(form.date_of_joining, "Date of joining");

  Object.assign(e, payProblems(form.basic_salary, form.ctc));
  return e;
}

/** Every field of the Employees page's Add / Edit Employee form (HR Admin BUG-9), with the server's rules.
 *  `editing` relaxes only what an edit may leave as it was (the joining date of an old record). */
export function validateEmployeeRecord(form, { editing = false } = {}) {
  const e = {};
  const country = clean(form.country) || "India";
  for (const [key, label] of [["first_name", "First name"], ["last_name", "Last name"]]) {
    const v = clean(form[key]);
    if (!v) e[key] = `${label} is required`;
    else if (fieldProblem("person_name", v)) e[key] = fieldProblem("person_name", v);
  }
  const email = clean(form.email);
  if (!email) e.email = "Email is required";
  else if (fieldProblem("email", email)) e.email = fieldProblem("email", email);
  for (const key of ["work_email", "personal_email"]) {
    if (clean(form[key]) && fieldProblem("email", clean(form[key]))) e[key] = fieldProblem("email", clean(form[key]));
  }
  if (clean(form.phone) && fieldProblem("phone", form.phone, { country })) e.phone = fieldProblem("phone", form.phone, { country });
  if (!clean(form.job_title)) e.job_title = "Job title is required";
  else if (fieldProblem("job_title", form.job_title)) e.job_title = fieldProblem("job_title", form.job_title);

  if (!form.date_of_joining) { if (!editing) e.date_of_joining = "Joining date is required"; }
  else if (dateProblem(form.date_of_joining, "Joining date")) e.date_of_joining = dateProblem(form.date_of_joining, "Joining date");
  if (form.confirmation_date) {
    const p = dateProblem(form.confirmation_date, "Confirmation date");
    if (p) e.confirmation_date = p;
    else if (form.date_of_joining && !e.date_of_joining && form.confirmation_date < form.date_of_joining) {
      e.confirmation_date = "Confirmation date cannot be before the joining date.";
    }
  }
  const textRules = [["company", "org_name"], ["business_unit", "org_unit"], ["division", "org_unit"], ["team", "org_unit"],
    ["current_address", "address"], ["permanent_address", "address"], ["city", "place_name"]];
  for (const [key, rule] of textRules) {
    if (clean(form[key]) && fieldProblem(rule, form[key])) e[key] = fieldProblem(rule, form[key]);
  }
  if (clean(form.country) && fieldProblem("country", form.country)) e.country = fieldProblem("country", form.country);
  if (clean(form.state) && !e.country && fieldProblem("state", form.state, { country })) e.state = fieldProblem("state", form.state, { country });
  if (clean(form.pincode) && !e.country && fieldProblem("postal_code", form.pincode, { country })) e.pincode = fieldProblem("postal_code", form.pincode, { country });
  Object.assign(e, payProblems(form.basic_salary, form.ctc));
  return e;
}

/** The body the server expects (no password: the server generates one). */
export function addEmployeePayload(form) {
  return {
    first_name: clean(form.first_name),
    last_name: clean(form.last_name),
    email: clean(form.email).toLowerCase(),
    phone: clean(form.phone) || null,
    job_title: clean(form.job_title),
    employment_type: form.employment_type,
    department_id: form.department_id ? Number(form.department_id) : null,
    ...(form.employment_type_key ? { employment_type_key: form.employment_type_key } : {}),      // the server links the job title to its position
    date_of_joining: form.date_of_joining,
    basic_salary: String(form.basic_salary ?? "").trim() ? Number(form.basic_salary) : null,
    ctc: String(form.ctc ?? "").trim() ? Number(form.ctc) : null,
  };
}

export const DUPLICATE_EMAIL_MESSAGE = "An employee with this email already exists in this organization.";

/** Maps a refusal from the server onto the form: { fieldErrors, message }. */
export function serverAddEmployeeErrors(err) {
  const fieldErrors = {};
  if (Array.isArray(err?.validation)) {
    for (const item of err.validation) {
      const key = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : null;
      let msg = typeof item?.msg === "string" ? item.msg.replace(/^value error,\s*/i, "") : "";
      if (/^field required$/i.test(msg)) msg = "This is required";
      if (typeof key === "string" && key !== "body" && msg && !fieldErrors[key]) fieldErrors[key] = msg;
    }
  }
  const message = err?.message || "";
  // An address must be unique only inside the organization (the same person may work in another one): say so.
  if (!Object.keys(fieldErrors).length && /already exists|already.*email|email.*already/i.test(message)) fieldErrors.email = DUPLICATE_EMAIL_MESSAGE;
  return { fieldErrors, message: Object.keys(fieldErrors).length ? "" : message || "The employee could not be added." };
}
