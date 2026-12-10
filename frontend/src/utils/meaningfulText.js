/**
 * Super Admin BUG-11/17/23: a title, name or message must read as text, not a run of symbols.
 * Mirrors app.core.identity_formats.meaningful_text_problem on the server.
 * HTML tags and links are ignored; what is left needs a word of two or more letters,
 * and letters/digits must make up most of it. Returns "" when the value is fine.
 */
export function meaningfulTextProblem(value, label, minLen = 1, maxLen = 2000) {
  let text = String(value ?? "");
  text = text.replace(/<[^>]*>/g, " ").replace(/&[a-zA-Z#0-9]+;/g, " ");
  text = text.replace(/https?:\/\/\S+|www\.\S+/g, " ").replace(/\s+/g, " ").trim();
  if (text.length < minLen) return `${label} must be at least ${minLen} characters.`;
  if (text.length > maxLen) return `${label} can be at most ${maxLen} characters.`;
  if (!/\p{L}{2,}/u.test(text)) return `Enter a valid ${label.toLowerCase()}: use words, not only numbers or symbols.`;
  const chars = [...text].filter((c) => !/\s/.test(c));
  const alnum = chars.filter((c) => /[\p{L}\p{N}]/u.test(c)).length;
  if (chars.length && alnum / chars.length < 0.6) return `Enter a valid ${label.toLowerCase()}: it is mostly symbols.`;
  return "";
}

/** A person's name: letters (any script), spaces and . ' - only, starting with a letter. */
export function personNameProblem(value, label, maxLen = 60) {
  const t = String(value ?? "").trim().replace(/\s+/g, " ");
  if (!t) return `${label} is required.`;
  if (t.length > maxLen) return `${label} can be at most ${maxLen} characters.`;
  if (!/^\p{L}[\p{L} .'-]*$/u.test(t)) return `${label} can contain only letters, spaces and . ' - and must start with a letter.`;
  return "";
}
