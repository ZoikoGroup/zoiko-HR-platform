/**
 * utils/timeZones.js
 * ------------------
 * Readable time zones for pickers (Recruitment QA BUG-9): instead of raw IANA ids such as "Indian/Maldives", each zone reads
 * "(UTC+05:00) Maldives Time – Maldives", sorted by UTC offset, and can be found by city, region, zone name, abbreviation,
 * IANA id or offset ("+5:30", "UTC+05:30", "IST"…). The stored value stays the IANA id.
 *
 * The offset is the one in force on `at` (today by default), so daylight-saving zones show their current offset.
 */

export const BROWSER_TZ = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; } })();

const REGION = {
  Africa: "Africa", America: "Americas", Antarctica: "Antarctica", Arctic: "Arctic", Asia: "Asia", Atlantic: "Atlantic Ocean",
  Australia: "Australia", Europe: "Europe", Indian: "Indian Ocean", Pacific: "Pacific Ocean", Etc: "", UTC: "",
};

// Common abbreviations the browser does not give in English (it writes "GMT+5:30" for India): searchable only.
const EXTRA_WORDS = {
  "Asia/Kolkata": "IST India Calcutta Delhi Mumbai Bangalore Bengaluru Chennai Hyderabad",
  "Asia/Calcutta": "IST India Kolkata",
  "Europe/London": "GMT BST UK Britain England",
  "Asia/Dubai": "GST UAE Gulf",
  "Asia/Singapore": "SGT",
  "Asia/Tokyo": "JST Japan",
  "Asia/Shanghai": "CST China Beijing",
  "Australia/Sydney": "AEST AEDT",
  "Europe/Paris": "CET CEST",
  "Europe/Berlin": "CET CEST Germany",
};

function part(zone, at, timeZoneName) {
  try {
    return new Intl.DateTimeFormat("en-US", { timeZone: zone, timeZoneName }).formatToParts(at).find((p) => p.type === "timeZoneName")?.value || "";
  } catch {
    return "";
  }
}

/** Minutes east of UTC for `zone` on `at`, or null when the browser does not know the zone. */
export function offsetMinutes(zone, at = new Date()) {
  const text = part(zone, at, "longOffset");                 // "GMT+05:30", "GMT-03:00" or "GMT"
  if (!text) return null;
  const m = text.match(/GMT([+-])(\d{1,2})(?::?(\d{2}))?/);
  if (!m) return /^GMT$|^UTC$/.test(text) ? 0 : null;
  const minutes = Number(m[2]) * 60 + Number(m[3] || 0);
  return m[1] === "-" ? -minutes : minutes;
}

/** "UTC+05:30", "UTC−03:00", "UTC+00:00". */
export function formatOffset(minutes) {
  if (minutes == null) return "";
  const sign = minutes < 0 ? "−" : "+";
  const abs = Math.abs(minutes);
  return `UTC${sign}${String(Math.floor(abs / 60)).padStart(2, "0")}:${String(abs % 60).padStart(2, "0")}`;
}

/** The place in an IANA id, readable: "America/Argentina/Buenos_Aires" → "Buenos Aires". */
export function zoneCity(zone) {
  if (!zone) return "";
  if (zone === "UTC" || zone === "Etc/UTC") return "UTC";
  return zone.split("/").pop().replace(/_/g, " ");
}

/** One zone as an option: { value, label, display, keywords, offset }. */
export function timeZoneOption(zone, { at = new Date(), mine = BROWSER_TZ } = {}) {
  const offset = offsetMinutes(zone, at);
  const off = formatOffset(offset);
  const longName = part(zone, at, "long");
  const named = longName && !/^GMT[+-]/.test(longName) ? longName : "";
  const city = zoneCity(zone);
  const [area, ...rest] = zone.split("/");
  const region = REGION[area] ?? area;
  const middle = rest.length > 1 ? rest.slice(0, -1).join(", ").replace(/_/g, " ") : "";
  const where = [city, middle, zone === city || !region ? "" : region].filter(Boolean).join(", ");
  const name = named && named !== city ? `${named} – ${city}` : where;       // the region stays searchable
  const label = `(${off || "UTC"}) ${name}${zone === mine ? " · your time zone" : ""}`;
  const short = part(zone, at, "short");
  const h = offset == null ? "" : `${offset < 0 ? "-" : "+"}${Math.floor(Math.abs(offset) / 60)}`;
  const mm = offset == null ? "" : String(Math.abs(offset) % 60).padStart(2, "0");
  const keywords = [zone, zone.replace(/[/_]/g, " "), region, city, middle, named, short, off, off.replace("−", "-"),
    h && `${h}:${mm}`, h && `utc${h}`, h && `gmt${h}`, EXTRA_WORDS[zone] || "", zone === mine ? "mine local my own" : ""]
    .filter(Boolean);
  return { value: zone, label, display: `(${off || "UTC"}) ${name}`, keywords, offset: offset ?? 0 };
}

/** True when the browser knows `zone` as an IANA time zone. */
export function isTimeZone(zone) {
  if (!zone || typeof zone !== "string") return false;
  try { new Intl.DateTimeFormat("en-US", { timeZone: zone }); return true; } catch { return false; }
}

export const DEFAULT_ZONE_PREFIX = "Default (organization time zone)";

/**
 * Every zone the browser knows (plus `extra` ids, e.g. one already saved). Order: the organization's standard zone
 * (labelled "Default (organization time zone)"), then the person's own, then the rest by offset.
 */
export function timeZoneOptions({ at = new Date(), mine = BROWSER_TZ, extra = [], standard = "" } = {}) {
  let zones;
  try { zones = Intl.supportedValuesOf("timeZone"); } catch { zones = []; }
  if (!zones.includes("UTC")) zones = [...zones, "UTC"];
  const std = isTimeZone(standard) ? standard : "";
  const all = [...new Set([...zones, ...extra.filter(Boolean), ...(mine ? [mine] : []), ...(std ? [std] : [])])];
  const opts = all.map((z) => {
    const o = timeZoneOption(z, { at, mine });
    if (z !== std) return o;
    return { ...o, isDefault: true, label: `${DEFAULT_ZONE_PREFIX} · ${o.label}`,
      keywords: [...o.keywords, "default organization organisation standard company"] };
  });
  const rank = (o) => (o.value === std ? 0 : o.value === mine ? 1 : 2);
  opts.sort((a, b) => rank(a) - rank(b) || a.offset - b.offset || a.label.localeCompare(b.label));
  return opts;
}

/** Short text for showing a saved zone beside a time: "Kolkata, UTC+05:30". */
export function timeZoneShort(zone, at = new Date()) {
  if (!zone) return "";
  const off = formatOffset(offsetMinutes(zone, at));
  return off ? `${zoneCity(zone)}, ${off}` : zone;
}

/** Search for a zone picker: every word typed must appear in the label or the keywords ("india kolkata", "+5:30", "est"). */
export function matchTimeZone(option, query) {
  const words = String(query || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = `${option.label} ${(option.keywords || []).join(" ")}`.toLowerCase().replace(/−/g, "-");
  return words.every((w) => hay.includes(w.replace(/−/g, "-")));
}
