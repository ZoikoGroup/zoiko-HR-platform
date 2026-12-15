/** "Use my organization's details" on the offer form (HR Admin BUG-1/6), as plain functions. */

const formatOf = (formats, country) => formats?.countries?.[country] || formats?.default || null;

/** The form's employer fields with the organization's own details copied in. A field the organization has no value for
 *  keeps what was typed, unless the country changed: another country's number, state and postal code never carry over. */
export function withEmployerDetails(entity, details, formats) {
  const country = details.entity_country || entity.entity_country || null;
  const moved = country !== (entity.entity_country || null);
  const kept = (key) => (moved && ["entity_tax_id", "entity_region", "entity_postal_code"].includes(key) ? "" : entity[key] || "");
  const next = { ...entity, entity_country: country };
  for (const key of ["entity_tax_id", "entity_name", "entity_address", "entity_city", "entity_region", "entity_postal_code"]) {
    next[key] = details[key] || kept(key);
  }
  next.entity_id_type = details.entity_tax_id ? details.entity_id_type
    : (!moved && entity.entity_id_type) || formatOf(formats, country)?.ids?.[0]?.key || null;
  return next;
}

/** { filled, missing }: labels, named the way the country writes them. */
export function employerDetailsReport(entity, details, formats) {
  const fmt = formatOf(formats, entity.entity_country);
  const idLabel = (fmt?.ids || []).find((t) => t.key === entity.entity_id_type)?.label || "registration number";
  const labels = [
    ["entity_country", "country"], ["entity_tax_id", idLabel], ["entity_name", "legal name"], ["entity_address", "street address"],
    ["entity_city", "city"], ...(fmt && !fmt.region_label ? [] : [["entity_region", (fmt?.region_label || "state / region")]]),
    ["entity_postal_code", fmt?.postal_label || "postal code"],
  ];
  return {
    filled: labels.filter(([k]) => details[k]).map(([, l]) => l),
    missing: labels.filter(([k]) => !String(entity[k] || "").trim()).map(([, l]) => l),
  };
}
