/**
 * Public demo / pricing requests: a name, company or country must read as one ("99", "@@@", "aaaa" are refused).
 * Same rules as the server (backend/app/modules/sales_leads/schema.py lead_text_problem).
 */
const L = "\\p{L}\\p{M}";
const PERSON = new RegExp(`^[${L}]+(?:[ .'\\-]+[${L}]+)*\\.?$`, "u");
const COUNTRY = new RegExp(`^[${L}](?:[${L}]|[ .'\\-()&,])*$`, "u");
const COMPANY = /^[\p{L}\p{M}\p{N}_ &.,'()/+-]+$/u;

export function leadTextProblem(field, value) {
  const v = String(value ?? "").replace(/\s+/g, " ").trim();
  if (v.length < 2) {
    return { fullName: "Enter your full name.", company: "Enter your company name.", country: "Choose your country." }[field];
  }
  const letters = [...v].filter((c) => /\p{L}/u.test(c));
  const distinct = (arr) => new Set(arr.map((c) => c.toLowerCase())).size;
  if (field === "fullName") {
    if (!PERSON.test(v)) return "Enter your name using letters (spaces, apostrophes, dots and hyphens are fine).";
    if (letters.length < 2 || distinct(letters) < 2) return "Enter your real name.";
  } else if (field === "country") {
    if (!COUNTRY.test(v) || letters.length < 2) return "Enter the country using letters.";
  } else {
    if (!COMPANY.test(v) || letters.length === 0) return "Enter your company name (it needs at least one letter).";
    if (distinct([...v].filter((c) => /[\p{L}\p{N}]/u.test(c))) < 2) return "Enter your real company name.";
  }
  return "";
}
