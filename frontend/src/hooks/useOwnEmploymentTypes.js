import { useEffect, useState } from "react";

/** The organization's own employment types (Company Profile › Employment types); [] while loading and when it has none, and
 * the form then keeps its fixed list. */
export default function useOwnEmploymentTypes(enabled = true) {
  const [types, setTypes] = useState([]);
  useEffect(() => {
    if (!enabled) return undefined;
    let live = true;
    import("../service/hrService").then((api) => api.getOwnEmploymentTypes()).then((list) => { if (live) setTypes(Array.isArray(list) ? list : []); }).catch(() => {});
    return () => { live = false; };
  }, [enabled]);
  return types;
}
