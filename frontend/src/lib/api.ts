import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

let orgId = localStorage.getItem("org") ?? "";
export const currentOrg = () => orgId;
export function setCurrentOrg(id: string) { orgId = id; localStorage.setItem("org", id); }

type Params = Record<string, string | number | boolean | string[] | null | undefined>;
export function qs(params: Params) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v)) v.forEach((x) => p.append(k, x));
    else if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

export async function api<T = unknown>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method: init.method ?? "GET",
      headers: { ...(init.body !== undefined && { "Content-Type": "application/json" }), ...(orgId && { "X-Org-Id": orgId }) },
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    const message = typeof d === "string" ? d : Array.isArray(d) && d[0] ? `${d[0].loc?.slice(1).join(" ")}: ${d[0].msg}` : `The server returned an error (${res.status}).`;
    throw new ApiError(res.status, message);
  }
  return data as T;
}

/** Live data refetches on a timer; TanStack Query pauses it while the tab is hidden. */
export function useApi<T>(path: string | null, opts: { every?: number | false | ((d: T | undefined) => number | false); keep?: boolean } = {}) {
  const { every, keep = true } = opts;
  return useQuery<T, ApiError>({
    queryKey: [orgId, path], queryFn: () => api<T>(path!), enabled: path !== null, placeholderData: keep ? keepPreviousData : undefined,
    refetchInterval: typeof every === "function" ? (q) => every(q.state.data as T | undefined) : every,
    retry: (n, e) => n < 2 && (e.status === 0 || e.status >= 500),
  });
}

export function useAction<V = void, R = unknown>(fn: (v: V) => Promise<R>, onDone?: (r: R, v: V) => void) {
  const qc = useQueryClient();
  return useMutation<R, ApiError, V>({ mutationFn: fn, onSuccess: async (r, v) => { onDone?.(r, v); await qc.invalidateQueries(); } });
}
