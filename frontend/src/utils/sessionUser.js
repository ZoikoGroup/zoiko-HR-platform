/**
 * The signed-in person as every screen reads them.
 *
 * The API answers in camelCase (fullName, organizationId); most screens read snake_case (full_name, organization_id), so a
 * person's own name used to fall back to their role ("Good evening, Organization Admin"). Both spellings are kept.
 */
export function withSessionNames(user) {
  if (!user || typeof user !== "object") return user;
  const first = user.first_name ?? user.firstName ?? null;
  const last = user.last_name ?? user.lastName ?? null;
  const full = user.full_name || user.fullName || [first, last].filter(Boolean).join(" ") || null;
  return {
    ...user,
    first_name: first,
    last_name: last,
    full_name: full,
    organization_id: user.organization_id ?? user.organizationId ?? null,
    organization_country: user.organization_country ?? user.organizationCountry ?? null,
    job_title: user.job_title ?? user.jobTitle ?? null,
    is_active: user.is_active ?? user.isActive,
    created_at: user.created_at ?? user.createdAt ?? null,
  };
}
