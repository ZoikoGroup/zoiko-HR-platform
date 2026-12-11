import { useEffect, useState } from "react";

/** The value, but only after it has stopped changing for `delay` ms — so typing in a search box sends one request, not one per key. */
export default function useDebouncedValue(value, delay = 300) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    if (value === settled) return undefined;
    const t = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(t);
  }, [value, delay, settled]);
  return settled;
}
