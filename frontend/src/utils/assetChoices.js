/**
 * utils/assetChoices.js
 * ---------------------
 * The choices behind the Add / Edit Asset forms (Org Admin Assets page and HR Assets catalog): common asset types, each
 * with the category it usually belongs to and the prefix of its asset tag (LAP-0001), and the default categories. The
 * organisation's own asset names and categories are added to these lists by the forms, and anything else can be typed.
 */

export const ASSET_TYPES = [
  { name: "Laptop", category: "IT Equipment", prefix: "LAP" },
  { name: "Desktop Computer", category: "IT Equipment", prefix: "DSK" },
  { name: "Monitor", category: "IT Equipment", prefix: "MON" },
  { name: "Docking Station", category: "IT Equipment", prefix: "DOC" },
  { name: "Printer", category: "IT Equipment", prefix: "PRN" },
  { name: "Router", category: "Networking", prefix: "RTR" },
  { name: "Network Switch", category: "Networking", prefix: "SWT" },
  { name: "Keyboard", category: "Peripherals", prefix: "KBD" },
  { name: "Mouse", category: "Peripherals", prefix: "MOU" },
  { name: "Headset", category: "Peripherals", prefix: "HDS" },
  { name: "Webcam", category: "Peripherals", prefix: "CAM" },
  { name: "External Hard Drive", category: "Peripherals", prefix: "HDD" },
  { name: "Mobile Phone", category: "Mobile Devices", prefix: "MOB" },
  { name: "Tablet", category: "Mobile Devices", prefix: "TAB" },
  { name: "SIM Card", category: "Mobile Devices", prefix: "SIM" },
  { name: "ID Card", category: "Access & ID", prefix: "IDC" },
  { name: "Access Card", category: "Access & ID", prefix: "ACC" },
  { name: "Office Chair", category: "Furniture", prefix: "CHR" },
  { name: "Desk", category: "Furniture", prefix: "DSK" },
  { name: "Software Licence", category: "Software", prefix: "LIC" },
  { name: "Vehicle", category: "Vehicles", prefix: "VEH" },
];

export const DEFAULT_ASSET_CATEGORIES = [
  "IT Equipment", "Peripherals", "Networking", "Mobile Devices", "Access & ID", "Furniture", "Software", "Vehicles", "Other",
];

const norm = (s) => String(s || "").trim().toLowerCase();

/** The known type for a name ("laptop " -> Laptop), or null. */
export function assetType(name) {
  return ASSET_TYPES.find((t) => norm(t.name) === norm(name)) || null;
}

/** Tag prefix for a name: the known type's, else the first three letters (Projector -> PRO), else AST. */
export function tagPrefix(name) {
  const known = assetType(name);
  if (known) return known.prefix;
  const letters = String(name || "").replace(/[^A-Za-z0-9]/g, "").toUpperCase();
  return letters.slice(0, 3) || "AST";
}

/** Merge lists of labels, case-insensitively, keeping the first spelling; sorted. */
function mergeLabels(...lists) {
  const seen = new Map();
  for (const list of lists) for (const v of list || []) {
    const label = String(v || "").trim();
    if (label && !seen.has(label.toLowerCase())) seen.set(label.toLowerCase(), label);
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b));
}

/** Options for the asset name dropdown: the organisation's own asset names first in the merge, then the common types. */
export function assetNameOptions(orgNames = []) {
  return mergeLabels(orgNames, ASSET_TYPES.map((t) => t.name)).map((n) => ({
    value: n, label: n, keywords: [assetType(n)?.category].filter(Boolean),
  }));
}

/** Options for the category dropdown: the organisation's categories plus the defaults. */
export function categoryOptions(orgCategories = [], current = "") {
  return mergeLabels(orgCategories, DEFAULT_ASSET_CATEGORIES, current ? [current] : []).map((c) => ({ value: c, label: c }));
}
