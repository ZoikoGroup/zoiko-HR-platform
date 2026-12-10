// My Profile: format rules for personal, banking and identity details. They mirror backend/app/core/identity_formats.py
// and EmployeeSelfUpdate / EmployeeProfileUpdate, so the same message appears whether the browser or the server catches
// the problem. Every check returns "" when the value is fine or blank (a blank box clears the stored value).
import { phoneError } from "./phone";
import { fieldProblem } from "./fieldRules";

const clean = (v) => String(v ?? "").trim();
const compact = (v) => clean(v).replace(/[\s-]/g, "");

export const FORMATS = {
  pan_number: (v) => {
    const t = compact(v).toUpperCase();
    if (!/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(t)) return "Enter a valid PAN: 5 letters, 4 digits and 1 letter, for example ABCPE1234F.";
    return t[3] === "P" ? "" : "That is not a personal PAN: the 4th letter of a person's PAN is P, for example ABCPE1234F.";
  },
  aadhar_number: (v) => {
    const t = compact(v);
    if (!/^[0-9]{12}$/.test(t)) return "Enter a valid Aadhar number: 12 digits, for example 2345 6789 0123.";
    return /^[01]/.test(t) ? "An Aadhar number cannot start with 0 or 1." : "";
  },
  bank_ifsc: (v) => (/^[A-Z]{4}0[A-Z0-9]{6}$/.test(compact(v).toUpperCase()) ? "" : "Enter a valid IFSC code: 4 letters, the digit 0, then 6 letters or digits, for example HDFC0001234."),
  bank_account: (v) => {
    const t = compact(v);
    if (!/^[0-9]{9,18}$/.test(t)) return "Enter a valid account number: 9 to 18 digits, with no letters or symbols.";
    return new Set(t).size === 1 ? "That account number is not valid." : "";
  },
  bank_name: (v) => {
    const t = clean(v).replace(/\s+/g, " ");
    if (t.length > 100) return "Bank name can be at most 100 characters.";
    return /^[A-Za-z][A-Za-z .,&'()-]*$/.test(t) ? "" : "Bank name can contain only letters, spaces and . , & ' ( ) - and must start with a letter.";
  },
  uan_number: (v) => {
    const t = compact(v);
    if (!/^[0-9]{12}$/.test(t)) return "Enter a valid UAN: 12 digits.";
    return t[0] === "1" ? "" : "Enter a valid UAN: 12 digits starting with 1, for example 100123456789.";
  },
  esic_number: (v) => (/^([0-9]{10}|[0-9]{17})$/.test(compact(v)) ? "" : "Enter a valid ESIC number: 10 or 17 digits."),
  pf_number: (v) => {
    const t = clean(v).replace(/\s/g, "").toUpperCase();
    return /^[A-Z0-9][A-Z0-9/-]{4,29}$/.test(t) && /^[A-Z]{5}[0-9]{3,17}$/.test(t.replace(/[/-]/g, "")) ? ""
      : "Enter a valid PF number: the 2-letter state and 3-letter office code, then the numbers, for example MH/BAN/1234567/000/0001234.";
  },
  passport_number: (v, f = {}) => {
    const t = compact(v).toUpperCase();
    // an Indian passport is one letter and seven digits; other countries vary, so only the general shape is checked
    if (/^(india|in|ind)$/i.test(clean(f.country)) && !/^[A-Z][0-9]{7}$/.test(t)) return "Enter a valid Indian passport number: 1 letter and 7 digits, for example K1234567.";
    return /^[A-Z0-9]{6,9}$/.test(t) && /[0-9]/.test(t) ? "" : "Enter a valid passport number: 6 to 9 letters and digits, for example K1234567.";
  },
  visa_number: (v) => (/^[A-Z]{0,3}[0-9]{5,12}$/.test(compact(v).toUpperCase()) ? "" : "Enter a valid visa number: up to 3 letters followed by 5 to 12 digits, for example R1234567."),
  phone: (v, f = {}) => fieldProblem("phone", v, { country: f.country }),
  emergency_contact_phone: (v) => phoneError(v),
  pincode: (v, f = {}) => fieldProblem("postal_code", v, { country: f.country }),
  personal_email: (v) => fieldProblem("email", v),
  emergency_contact_name: (v) => nameCheck(v, "Emergency contact name", 100),
  emergency_contact_relation: (v) => nameCheck(v, "Relation", 50),
  nationality: (v) => nameCheck(v, "Nationality", 50),
  skills: (v) => longText(v, "Skills"),
  certifications: (v) => longText(v, "Certifications"),
  projects: (v) => longText(v, "Projects"),
  achievements: (v) => longText(v, "Achievements"),
};

// Words that mix letters and digits in these shapes are real names (Python3, ES2015, Log4j, 3M, AZ900); others read as random text.
const MIXED_OK = [/^[A-Za-z]+[0-9]$/, /^[A-Za-z]+(19|20)[0-9]{2}$/, /^[A-Za-z]+[0-9][A-Za-z]+$/, /^[0-9][A-Za-z]{1,3}$/, /^[A-Za-z]{1,3}[0-9]{1,4}$/];

/** Free text must read as words (mirrors identity_formats.real_text_problem on the server). */
export function realTextProblem(v, label) {
  const t = clean(v);
  if (!t) return "";
  if ((t.match(/[A-Za-z]/g) || []).length < 2) return `${label}: please enter valid information, in words rather than only numbers or symbols.`;
  for (const raw of t.split(/[\s,;/()&+-]+/)) {
    const token = raw.replace(/^[.:'"!?]+|[.:'"!?]+$/g, "");
    if (/[A-Za-z]/.test(token) && /[0-9]/.test(token) && !MIXED_OK.some((re) => re.test(token))) {
      return `${label}: please enter valid information. "${token}" mixes letters and numbers like random text.`;
    }
  }
  return "";
}

function longText(v, label) {
  return clean(v).length > 2000 ? `${label} can be at most 2000 characters.` : realTextProblem(v, label);
}

const WORK_LABEL = { company: "Company", business_unit: "Business unit", team: "Team" };

function nameCheck(v, label, max) {
  const t = clean(v).replace(/\s+/g, " ");
  if (t.length > max) return `${label} can be at most ${max} characters.`;
  return /^[A-Za-z][A-Za-z .'-]*$/.test(t) ? "" : `${label} can contain only letters, spaces and . ' - and must start with a letter.`;
}

const DATE_RANGE = (label) => (v) => {
  const d = clean(v);
  if (!d) return "";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d) || Number.isNaN(Date.parse(d))) return `Enter a valid ${label.toLowerCase()}.`;
  const y = Number(d.slice(0, 4));
  return y < 2000 || y > 2100 ? `${label} must be between the years 2000 and 2100.` : "";
};

export const DATE_FORMATS = {
  passport_expiry: DATE_RANGE("Passport expiry"),
  visa_expiry: DATE_RANGE("Visa expiry"),
  work_permit_expiry: DATE_RANGE("Work permit expiry"),
};

/** Which tab (0 personal, 1 work, 2 banking) each field lives on, so a mistake can take the person to it. */
export const FIELD_TAB = {
  first_name: 0, last_name: 0, personal_email: 0, phone: 0, date_of_birth: 0, nationality: 0, emergency_contact_name: 0,
  emergency_contact_relation: 0, emergency_contact_phone: 0, current_address: 0, permanent_address: 0, city: 0, state: 0, country: 0, pincode: 0,
  company: 1, business_unit: 1, team: 1, skills: 2, certifications: 2, projects: 2, achievements: 2,
  bank_name: 2, bank_account: 2, bank_ifsc: 2, uan_number: 2, pf_number: 2, esic_number: 2, pan_number: 2, aadhar_number: 2,
  passport_number: 2, passport_expiry: 2, visa_number: 2, visa_expiry: 2, work_permit_expiry: 2,
};

/** Capital-letter fields are shown in capitals as they are typed. */
export const UPPERCASE_FIELDS = new Set(["pan_number", "bank_ifsc", "passport_number", "visa_number", "pf_number"]);

// Personal and work details follow the shared field rules (utils/fieldRules.js, B16–B38), the same as the server's self-update.
const PERSON_RULES = {
  current_address: "address", permanent_address: "address", company: "org_name", business_unit: "org_unit", team: "org_unit",
  city: "place_name", state: "state", country: "country",
};
const NAME_LABEL = { first_name: "First", last_name: "Last" };

/** { field: message } for everything wrong with the form (only boxes that have something in them are checked). With `original`
 *  (the saved profile), only values that were changed are checked, so a profile saved before these rules can still be edited. */
export function validateProfile(f, original = null) {
  const errors = {};
  const changed = (key) => !original || clean(f[key]) !== clean(original[key])
    || (original && clean(f.country) !== clean(original.country) && ["phone", "pincode", "state"].includes(key));
  for (const key of ["first_name", "last_name"]) {
    const t = clean(f[key]);
    if (!t) errors[key] = `${NAME_LABEL[key]} name is required.`;
    else if (changed(key)) {
      const msg = fieldProblem("person_name", t);
      if (msg) errors[key] = msg;
    }
  }
  for (const [key, check] of Object.entries(FORMATS)) {
    if (!clean(f[key]) || !changed(key)) continue;
    const msg = check(f[key], f);
    if (msg) errors[key] = msg;
  }
  for (const [key, rule] of Object.entries(PERSON_RULES)) {
    if (!clean(f[key]) || !changed(key)) continue;
    const msg = fieldProblem(rule, f[key], { country: f.country }) || (WORK_LABEL[key] ? realTextProblem(f[key], WORK_LABEL[key]) : "");
    if (msg) errors[key] = msg;
  }
  for (const [key, check] of Object.entries(DATE_FORMATS)) {
    const msg = check(f[key]);
    if (msg) errors[key] = msg;
  }
  const dob = clean(f.date_of_birth);
  if (dob) {
    const t = Date.parse(dob);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dob) || Number.isNaN(t)) errors.date_of_birth = "Enter a valid date of birth.";
    else if (t >= Date.now()) errors.date_of_birth = "Date of birth must be in the past.";
    else if (Number(dob.slice(0, 4)) < 1900) errors.date_of_birth = "Enter a valid date of birth.";
    else if (Date.now() - t < 14 * 365 * 86400000) errors.date_of_birth = "An employee must be at least 14 years old.";
  }
  return errors;
}

/** The problem with one field, or "" — used when the person leaves a box, so the mistake shows straight away. */
export function fieldError(key, f, original = null) {
  return validateProfile(f, original)[key] || "";
}

/** The value as it will be saved: formatted fields cleaned up, an emptied box becomes null so it really clears. */
export function cleanedValue(key, value) {
  const t = clean(value);
  if (!t) return null;
  if (["pan_number", "bank_ifsc", "passport_number", "visa_number"].includes(key)) return compact(t).toUpperCase();
  if (["aadhar_number", "bank_account", "uan_number", "esic_number"].includes(key)) return compact(t);
  if (key === "pf_number") return t.replace(/\s/g, "").toUpperCase();
  if (key === "pincode") return t.replace(/\s/g, "").toUpperCase();
  if (key === "personal_email") return t.toLowerCase();
  return t;
}

/** Only what changed is sent; a changed-to-empty box is sent as null. */
export function changedFields(keys, formData, original) {
  const out = {};
  for (const key of keys) {
    const now = cleanedValue(key, formData[key]);
    const before = cleanedValue(key, original[key]);
    if (now !== before) out[key] = now;
  }
  return out;
}

export function serverProfileErrors(detail) {
  const out = {};
  if (!Array.isArray(detail)) return out;
  for (const item of detail) {
    const key = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : null;
    if (typeof key !== "string" || key === "body" || out[key]) continue;
    const msg = typeof item?.msg === "string" ? item.msg : "";
    out[key] = /^value error,\s*/i.test(msg) ? msg.replace(/^value error,\s*/i, "") : "This value is not valid.";
  }
  return out;
}
