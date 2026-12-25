import { useEffect, useSyncExternalStore } from "react";
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { currentOrg } from "./api";
import type { Device } from "./types";

type Values = Device["last_values"];
interface Message { hello?: boolean; devices?: Record<string, { seen: string | null; values: Values }>; changed?: string[] }

/** Which screens' data to fetch again when a topic changes. Timed refreshes stay on underneath, in case the stream drops. */
const TOPICS: Record<string, string[]> = {
  alerts: ["/alerts", "/overview", "/insights", "/devices/"],
  incidents: ["/incidents", "/overview", "/insights", "/devices/"],
  investigations: ["/investigations", "/incidents/", "/reports", "/overview"],
  notifications: ["/notifications"],
};

let connected = false, values: Record<string, Values> = {};
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((f) => f());
const subscribe = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; };
export const useConnected = () => useSyncExternalStore(subscribe, () => connected);
/** Newest readings pushed for a device, or undefined before the first push. */
export const useLiveValues = (id: string) => useSyncExternalStore(subscribe, () => values[id]);

type Patchable = { id?: string; last_values?: Values; items?: Device[]; fleet?: Device[] };
function apply(qc: QueryClient, m: Message) {
  if (m.devices && Object.keys(m.devices).length) {
    const seen = m.devices;
    values = { ...values, ...Object.fromEntries(Object.entries(seen).map(([id, d]) => [id, d.values])) };
    const patch = <T extends Device>(d: T): T => (seen[d.id] ? { ...d, last_values: seen[d.id].values, last_seen_at: seen[d.id].seen } : d);
    qc.setQueriesData<Patchable>({ predicate: (q) => q.queryKey[0] === currentOrg() && /^\/(overview|devices(\?|\/[0-9a-f]{32}$|$))/.test(String(q.queryKey[1])) }, (old) => {
      if (!old) return old;
      if (old.fleet) return { ...old, fleet: old.fleet.map(patch) };
      if (old.items) return { ...old, items: old.items.map(patch) };
      return old.last_values ? patch(old as Device) : old;
    });
  }
  for (const t of m.changed ?? []) qc.invalidateQueries({ predicate: (q) => TOPICS[t]?.some((p) => String(q.queryKey[1]).startsWith(p)) ?? false });
}

async function read(qc: QueryClient, org: string, signal: AbortSignal, alive: () => void) {
  const res = await fetch("/api/live", { headers: { "X-Org-Id": org }, signal });
  if (!res.ok || !res.body) throw new Error(String(res.status));
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  for (let rest = ""; ;) {
    const { done, value } = await reader.read();
    if (done) return;
    alive();
    const parts = (rest + value).split("\n\n");
    rest = parts.pop()!;
    for (const p of parts) if (p.startsWith("data: ")) apply(qc, JSON.parse(p.slice(6)));
    if (!connected) { connected = true; }
    tell();
  }
}

/** Keeps one stream open while the tab is visible. Browsers allow only a few connections per site, so hidden tabs give theirs up. */
export function useLiveStream(org: string) {
  const qc = useQueryClient();
  useEffect(() => {
    let stop = false, wait = 1000, ctl: AbortController | null = null, retry = 0, watchdog = 0;
    const down = () => { connected = false; values = {}; tell(); }; // old pushes must not hide newer refreshed readings
    const open = async () => {
      clearTimeout(retry);
      if (stop || document.hidden || ctl) return;
      const mine = (ctl = new AbortController());
      const alive = () => { wait = 1000; clearTimeout(watchdog); watchdog = window.setTimeout(() => mine.abort(), 25000); };
      alive();
      try { await read(qc, org, mine.signal, alive); } catch { /* fall through to the retry */ }
      clearTimeout(watchdog);
      if (ctl === mine) ctl = null;
      if (stop) return;
      down();
      if (!document.hidden) { retry = window.setTimeout(open, wait); wait = Math.min(wait * 2, 15000); }
    };
    const visible = () => { if (document.hidden) ctl?.abort(); else { qc.invalidateQueries(); open(); } };
    values = {};
    open();
    document.addEventListener("visibilitychange", visible);
    return () => { stop = true; clearTimeout(retry); clearTimeout(watchdog); ctl?.abort(); down(); document.removeEventListener("visibilitychange", visible); };
  }, [org, qc]);
}
