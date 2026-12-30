// Recruitment for managers is for reading (the API refuses their changes): they see jobs, candidates, interviews and
// offers, and score the interviews they take. Everything else on these pages is HR's.
import * as api from "../service/api";

function me(user) {
  try { return user ?? (typeof api.getStoredUser === "function" ? api.getStoredUser() : null); } catch { return null; }
}
const roleOf = (user) => String(user?.role?.value ?? user?.role ?? "").toLowerCase();

export const canChangeRecruitment = (user) => roleOf(me(user)) !== "manager";

// HR scores any interview; a manager only the ones they are the interviewer of.
export function canScoreInterview(interview, user) {
  const person = me(user);
  return roleOf(person) !== "manager" || (person?.id != null && String(interview?.interviewer_id) === String(person.id));
}
