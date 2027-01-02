/*
 * The one field for a position, department or team name on any form. It suggests the organization's own records while you
 * type (the same ones as on the Organization Chart). A name that is not one of them yet can be added there with one click,
 * so nothing is set up twice. The server links the saved name to its record.
 *
 * It stays a normal text box: a name can be saved without being added, and HR then sees it under "Names to match" on the chart.
 */
import { useCallback, useContext, useEffect, useState } from "react";
import { Loader2, Plus } from "lucide-react";
import SuggestInput from "./SuggestInput";
import { AuthContext } from "../context/AuthContext";
import { ROLES } from "../config/roles";
import { isKnownName } from "../utils/orgStructure";

const KINDS = {
  position: { one: "position", many: "positions" },
  department: { one: "department", many: "departments" },
  team: { one: "team", many: "teams" },
};
const service = () => import("../service/hrService");           // lazily: a form stays usable when the lists cannot be loaded
const rows = (res) => { const v = res?.data ?? res; return Array.isArray(v) ? v : v?.items || []; };

async function loadNames(kind) {
  const api = await service();
  if (kind === "position") return rows(await api.getDesignations()).filter((d) => (d.status || "active") === "active").map((d) => d.title);
  if (kind === "team") return rows(await api.getTeams()).filter((t) => t.is_active !== false).map((t) => t.name);
  return rows(await api.getDepartments()).filter((d) => d.is_active !== false).map((d) => d.name);
}

async function addRecord(kind, name) {
  const api = await service();
  if (kind === "position") return api.createDesignation({ title: name });
  if (kind === "team") return api.createTeam({ name });
  const { departmentCodeFor } = await import("./NewDepartmentDialog");
  const taken = rows(await api.getDepartments()).map((d) => d.code);
  return api.createDepartment({ name, code: departmentCodeFor(name, taken) });
}

export default function StructureInput({ kind = "position", id, value = "", onChange, onBlur, invalid = false, ...rest }) {
  const auth = useContext(AuthContext);
  const canAdd = [ROLES.HR_ADMIN, ROLES.ADMIN].includes(auth?.role || auth?.user?.role);
  const words = KINDS[kind];
  const [names, setNames] = useState(null);                     // null: not loaded, so nothing is said about the typed name
  const [adding, setAdding] = useState(false);
  const [note, setNote] = useState(null);

  const refresh = useCallback(() => loadNames(kind).then((list) => { setNames(list.filter(Boolean)); return list; }), [kind]);
  useEffect(() => {
    let live = true;
    loadNames(kind).then((list) => live && setNames(list.filter(Boolean))).catch(() => {});
    return () => { live = false; };
  }, [kind]);

  const typed = String(value || "").trim().replace(/\s+/g, " ");
  const isNew = names !== null && typed.length > 1 && !invalid && !isKnownName(names, typed);

  const add = async () => {
    setAdding(true);
    setNote(null);
    try {
      await addRecord(kind, typed);
      const list = await refresh();
      setNote(isKnownName(list, typed) ? { tone: "ok", text: `“${typed}” was added to your ${words.many}.` }
        : { tone: "ok", text: `“${typed}” was added and is waiting for approval. You can keep using it here.` });
    } catch (e) {
      const said = Array.isArray(e?.validation) ? e.validation[0]?.msg : null;
      setNote({ tone: "error", text: String(said || e?.message || `The ${words.one} could not be added. Try again.`).replace(/^Value error,\s*/i, "") });
    } finally {
      setAdding(false);
    }
  };

  return (
    <>
      <SuggestInput {...rest} id={id} value={value ?? ""} suggestions={names || []} onBlur={onBlur}
        onChange={(v) => { setNote(null); onChange(v); }} />
      {note ? (
        <p role={note.tone === "error" ? "alert" : "status"} className={`mt-1 text-xs ${note.tone === "error" ? "text-rose-600" : "text-emerald-700"}`}>{note.text}</p>
      ) : isNew && (
        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-amber-800">
          <span>Not one of your {words.many} yet.</span>
          {canAdd ? (
            <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={add} disabled={adding}
              className="inline-flex items-center gap-1 rounded font-semibold text-blue-700 underline-offset-2 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 disabled:opacity-60">
              {adding ? <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" /> : <Plus className="h-3 w-3" aria-hidden="true" />}
              Add “{typed.length > 40 ? `${typed.slice(0, 40)}…` : typed}”
            </button>
          ) : <span>You can still use it. HR will match it.</span>}
        </p>
      )}
    </>
  );
}
