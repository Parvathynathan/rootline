import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { Dialog, Field } from "./ui";

export const PRESETS: [string, string, number][] = [["15m", "15 min", 15], ["1h", "1 h", 60], ["6h", "6 h", 360], ["24h", "24 h", 1440], ["7d", "7 d", 10080]];
export interface Range { start: string; end: string; live: boolean; key: string }

/** The range lives in the URL, so a view can be shared or reloaded. Presets follow the clock; custom ranges do not. */
export function useRange(initial = "1h"): [Range, (next: Record<string, string>) => void] {
  const [sp, setSp] = useSearchParams();
  const key = sp.get("range") ?? (sp.get("start") ? "custom" : initial);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { if (key === "custom") return; setNow(Date.now()); const h = setInterval(() => setNow(Date.now()), key === "15m" || key === "1h" ? 5000 : 30000); return () => clearInterval(h); }, [key]);
  const mins = PRESETS.find((p) => p[0] === key)?.[2] ?? 60;
  const range = key === "custom" && sp.get("start") && sp.get("end") ? { start: sp.get("start")!, end: sp.get("end")!, live: false, key }
    : { start: new Date(now - mins * 60000).toISOString(), end: new Date(now).toISOString(), live: true, key };
  return [range, (next) => setSp((p) => { const n = new URLSearchParams(p); ["range", "start", "end", "offset"].forEach((k) => n.delete(k)); Object.entries(next).forEach(([k, v]) => n.set(k, v)); return n; }, { replace: true })];
}
const local = (iso: string) => { const d = new Date(iso); return new Date(+d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };

export function RangePicker({ range, onChange, presets = PRESETS }: { range: Range; onChange(n: Record<string, string>): void; presets?: typeof PRESETS }) {
  const [open, setOpen] = useState(false);
  const [a, setA] = useState(""), [b, setB] = useState("");
  const bad = a && b && new Date(b) <= new Date(a) ? "The end must be after the start." : "";
  return <><div className="seg" role="group" aria-label="Time range">{presets.map(([k, l]) => <button key={k} aria-pressed={range.key === k} onClick={() => onChange({ range: k })}>{l}</button>)}
    <button aria-pressed={range.key === "custom"} onClick={() => { setA(local(range.start)); setB(local(range.end)); setOpen(true); }}>Custom</button></div>
    {open && <Dialog title="Custom time range" onClose={() => setOpen(false)} onSubmit={() => { if (!bad && a && b) { onChange({ range: "custom", start: new Date(a).toISOString(), end: new Date(b).toISOString() }); setOpen(false); } }}
      footer={<><button type="button" className="btn" onClick={() => setOpen(false)}>Cancel</button><button className="btn primary" disabled={!a || !b || !!bad}>Apply</button></>}>
      <div className="form two"><Field label="From">{(id) => <input id={id} className="input" type="datetime-local" value={a} onChange={(e) => setA(e.target.value)} />}</Field><Field label="To" error={bad}>{(id) => <input id={id} className="input" type="datetime-local" value={b} onChange={(e) => setB(e.target.value)} />}</Field></div></Dialog>}</>;
}
