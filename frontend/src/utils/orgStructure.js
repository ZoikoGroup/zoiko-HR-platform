/*
 * The Organization Chart's data (GET /hr/structure: flat lists of departments, teams, positions and people) turned into
 * what the screens draw. The rules themselves (loops, links, renames) are the server's: backend hr/org_structure.py.
 */
const byName = (a, b) => String(a.name).localeCompare(String(b.name));

/** [{...row, children: [...]}] from rows that name their parent. A row whose parent is missing, or that is part of a loop, is
 * a root, so nobody ever disappears from the chart. */
export function treeOf(rows, parentKey) {
  const nodes = new Map((rows || []).map((r) => [r.id, { ...r, children: [] }]));
  const loops = (id) => {
    const seen = new Set([id]);
    for (let p = nodes.get(id)?.[parentKey]; p && nodes.has(p); p = nodes.get(p)[parentKey]) {
      if (seen.has(p)) return true;
      seen.add(p);
    }
    return false;
  };
  const roots = [];
  for (const n of nodes.values()) {
    const parent = nodes.get(n[parentKey]);
    if (parent && !loops(n.id)) parent.children.push(n);
    else roots.push(n);
  }
  const sort = (list) => { list.sort(byName); list.forEach((n) => sort(n.children)); return list; };
  return sort(roots);
}

/** The ids of everything below `id`, which therefore cannot be its parent or manager. */
export function belowIds(rows, parentKey, id) {
  const found = new Set();
  const queue = [id];
  while (queue.length) {
    const current = queue.pop();
    for (const r of rows || []) {
      if (r[parentKey] === current && r.id !== id && !found.has(r.id)) { found.add(r.id); queue.push(r.id); }
    }
  }
  return found;
}

/** Who may be this person's manager: anyone working here except themselves, those who report to them, and leavers. The
 * current manager always stays in the list. */
export function managerChoices(people, personId, currentId) {
  const below = belowIds(people, "manager_id", personId);
  return (people || []).filter((p) => p.id === currentId || (p.id !== personId && !below.has(p.id) && !p.leaving));
}

/** The people on the chart whose name, job title, department or team contains the words typed, with their managers above
 * them (so the line they sit in stays visible). */
export function searchPeople(structure, text) {
  const words = String(text || "").toLowerCase().split(/\s+/).filter(Boolean);
  const people = structure?.people || [];
  if (!words.length) return { people, hits: null };
  const dept = new Map((structure.departments || []).map((d) => [d.id, d.name]));
  const team = new Map((structure.teams || []).map((t) => [t.id, t.name]));
  const byId = new Map(people.map((p) => [p.id, p]));
  const hits = new Set(people.filter((p) => {
    const hay = [p.name, p.job_title, dept.get(p.department_id), team.get(p.team_id), p.employee_code].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  }).map((p) => p.id));
  const shown = new Set();
  for (const id of hits) for (let p = byId.get(id); p && !shown.has(p.id); p = byId.get(p.manager_id)) shown.add(p.id);
  return { people: people.filter((p) => shown.has(p.id)), hits };
}

/** "1 person", "3 people". */
export const peopleText = (n) => `${n} ${n === 1 ? "person" : "people"}`;

const key = (v) => String(v || "").trim().replace(/\s+/g, " ").toLowerCase();
/** True when the typed name is one of the records (case and extra spaces do not matter, like the server). */
export const isKnownName = (names, typed) => (names || []).some((n) => key(n) === key(typed));

/** Just the people of one department, with their managers above them (the same shape as searchPeople). */
export function peopleOfDepartment(found, departmentId) {
  if (!departmentId) return found;
  const byId = new Map(found.people.map((p) => [p.id, p]));
  const hits = new Set(found.people.filter((p) => p.department_id === departmentId && (!found.hits || found.hits.has(p.id))).map((p) => p.id));
  const shown = new Set();
  for (const id of hits) for (let p = byId.get(id); p && !shown.has(p.id); p = byId.get(p.manager_id)) shown.add(p.id);
  return { people: found.people.filter((p) => shown.has(p.id)), hits };
}

/** A person's reporting line: everyone above them, themselves, and the people who report to them directly. */
export function lineOf(people, id) {
  const byId = new Map((people || []).map((p) => [p.id, p]));
  const line = new Set();
  for (let p = byId.get(id); p && !line.has(p.id); p = byId.get(p.manager_id)) line.add(p.id);
  for (const p of people || []) if (p.manager_id === id) line.add(p.id);
  return line;
}

// one colour per department, the same on every tab; amber and red stay free for warnings
const DEPARTMENT_TONES = ["blue", "violet", "teal", "pink", "sky", "green"];
export function departmentTones(departments) {
  return new Map([...(departments || [])].sort((a, b) => a.id - b.id).map((d, i) => [d.id, DEPARTMENT_TONES[i % DEPARTMENT_TONES.length]]));
}
