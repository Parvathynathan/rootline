import { useSearchParams } from "react-router";
/** Filter state kept in the URL. Changing any filter returns to the first page. */
export function useFilters(): [(k: string) => string, (k: string, v: string) => void, () => void] {
  const [sp, setSp] = useSearchParams();
  return [(k) => sp.get(k) ?? "", (k, v) => setSp((p) => { const n = new URLSearchParams(p); if (v) n.set(k, v); else n.delete(k); if (k !== "offset") n.delete("offset"); return n; }, { replace: true }), () => setSp({}, { replace: true })];
}
