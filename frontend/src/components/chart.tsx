import { createContext, useContext, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { clock, day, hm, num, stamp, unit as withUnit } from "../lib/format";

export type Point = [t: number, avg: number, min: number, max: number];
export interface Mark { t: number; severity: string; label: string }

/** Charts inside one HoverSync share a crosshair, so several metrics can be read at the same instant. */
const Hover = createContext<{ t: number | null; set(t: number | null): void }>({ t: null, set: () => {} });
export function HoverSync({ children }: { children: ReactNode }) { const [t, set] = useState<number | null>(null); const v = useMemo(() => ({ t, set }), [t]); return <Hover value={v}>{children}</Hover>; }

export function useWidth<T extends Element>() {
  const ref = useRef<T>(null);
  const [w, set] = useState(0);
  useEffect(() => { const ro = new ResizeObserver(([e]) => set(e.contentRect.width)); ro.observe(ref.current!); return () => ro.disconnect(); }, []);
  return [ref, w] as const;
}

export function ticks(lo: number, hi: number, n = 4) {
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw)!;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-6; v += step) out.push(+v.toPrecision(10));
  return out;
}
const TIME_STEPS = [10, 30, 60, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800, 2592000].map((s) => s * 1000);
export function timeTicks(a: number, b: number, n: number) {
  const step = TIME_STEPS.find((s) => (b - a) / s <= n) ?? TIME_STEPS.at(-1)!;
  const off = new Date(a).getTimezoneOffset() * 60000, out: number[] = [];
  for (let t = Math.ceil((a - off) / step) * step + off; t <= b; t += step) out.push(t);
  return { out, label: step >= 86400000 ? day : step < 60000 ? clock : hm };
}

interface Props {
  title: string; unit: string; points: Point[]; start: number; end: number; step?: number; height?: number; state?: boolean;
  limits?: { value: number; label: string }[]; marks?: Mark[]; highlight?: [number, number]; note?: ReactNode; compact?: boolean;
  /** A straight line from the latest level to where a reading is expected to meet its limit. */
  forecast?: { from: [number, number]; to: [number, number] };
}

export function TimeSeries({ title, unit, points, start, end, step = 0, height = 150, state, limits = [], marks = [], highlight, note, compact, forecast }: Props) {
  const [ref, w] = useWidth<SVGSVGElement>();
  const hover = useContext(Hover);
  const [own, setOwn] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const id = useId();
  const pad = { l: 44, r: 10, t: marks.length ? 16 : 8, b: 20 };
  const H = state ? 74 : height, iw = Math.max(10, w - pad.l - pad.r), ih = H - pad.t - pad.b;

  const { lo, hi, yt } = useMemo(() => {
    if (state) return { lo: -0.1, hi: 1.1, yt: [0, 1] };
    let a = Infinity, b = -Infinity;
    for (const p of points) { a = Math.min(a, p[2]); b = Math.max(b, p[3]); }
    // Bring a limit into view only when the data is near enough for it to matter.
    for (const l of limits) { const span = Math.max(b - a, Math.abs(l.value) * 0.1); if (l.value > a - span * 2 && l.value < b + span * 2) { a = Math.min(a, l.value); b = Math.max(b, l.value); } }
    if (forecast) { a = Math.min(a, forecast.to[1]); b = Math.max(b, forecast.to[1]); }
    if (!isFinite(a)) { a = 0; b = 1; }
    const padY = Math.max((b - a) * 0.12, Math.abs(b) * 0.02, 0.05), low = a >= 0 ? Math.max(0, a - padY) : a - padY;
    return { lo: low, hi: b + padY, yt: ticks(low, b + padY, compact ? 3 : 4) };
  }, [points, limits, state, compact, forecast?.to[1]]);

  const x = (t: number) => pad.l + ((t - start) / (end - start)) * iw;
  const y = (v: number) => pad.t + ih - ((v - lo) / (hi - lo)) * ih;

  // A gap in the data is drawn as a gap, never bridged.
  const runs = useMemo(() => {
    const gaps = points.slice(1).map((p, i) => p[0] - points[i][0]).sort((a, b) => a - b);
    const limit = Math.max(step * 2.5, (gaps[Math.floor(gaps.length * 0.9)] ?? 0) * 3.5, 5000);
    const out: Point[][] = [];
    points.forEach((p, i) => { if (!i || p[0] - points[i - 1][0] > limit) out.push([]); out.at(-1)!.push(p); });
    return out;
  }, [points, step]);
  const line = (r: Point[]) => r.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const band = (r: Point[]) => r.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[3]).toFixed(1)}`).join("") + [...r].reverse().map((p) => `L${x(p[0]).toFixed(1)},${y(p[2]).toFixed(1)}`).join("") + "Z";

  const at = hover.t ?? own;
  const near = at === null || !points.length ? null : points.reduce((a, b) => (Math.abs(b[0] - at) < Math.abs(a[0] - at) ? b : a));
  const shown = near && Math.abs(near[0] - at!) < Math.max(step * 3, (end - start) / 40) ? near : null;
  const move = (t: number | null) => { setOwn(t); hover.set(t); };
  const onMove = (e: PointerEvent) => { const r = ref.current!.getBoundingClientRect(); move(Math.min(end, Math.max(start, start + ((e.clientX - r.left - pad.l) / iw) * (end - start)))); };
  const onKey = (e: KeyboardEvent) => {
    if (!points.length) return;
    const i = shown ? points.indexOf(shown) : points.length - 1;
    const j = e.key === "ArrowLeft" ? i - 1 : e.key === "ArrowRight" ? i + 1 : e.key === "Home" ? 0 : e.key === "End" ? points.length - 1 : null;
    if (j !== null) { e.preventDefault(); move(points[Math.min(points.length - 1, Math.max(0, j))][0]); } else if (e.key === "Escape") move(null);
  };
  const tt = timeTicks(start, end, Math.max(2, Math.floor(iw / 78)));
  const fmt = (v: number) => (state ? (v >= 0.5 ? "Yes" : "No") : withUnit(v, unit));
  const last = points.at(-1);

  return <figure className="chart">
    <figcaption><span><b id={id}>{title}</b>{unit && <span className="muted"> ({unit})</span>}{note && <span className="muted"> {note}</span>}</span>
      {points.length > 0 && !compact && <button className="btn ghost sm noprint" onClick={() => setTable(!table)} aria-pressed={table}>{table ? "Show chart" : "Show table"}</button>}</figcaption>
    {table ? <div style={{ maxHeight: 220, overflow: "auto" }}><table><thead><tr><th>Time</th><th className="r">Average</th><th className="r">Lowest</th><th className="r">Highest</th></tr></thead><tbody>
      {[...points].reverse().slice(0, 300).map((p) => <tr key={p[0]}><td className="num">{stamp(p[0])}</td><td className="r num">{fmt(p[1])}</td><td className="r num">{fmt(p[2])}</td><td className="r num">{fmt(p[3])}</td></tr>)}</tbody></table></div>
      : <svg ref={ref} height={H} role="img" aria-labelledby={id} tabIndex={0} onPointerMove={onMove} onPointerLeave={() => move(null)} onKeyDown={onKey} onBlur={() => move(null)}
        aria-description={last ? `Latest ${fmt(last[1])} at ${stamp(last[0])}. Use the arrow keys to read values.` : "No data in this range."}>
        {w > 0 && <>
          {highlight && <rect x={x(Math.max(start, highlight[0]))} y={pad.t} width={Math.max(2, x(Math.min(end, highlight[1])) - x(Math.max(start, highlight[0])))} height={ih} fill="var(--critical)" opacity=".07" />}
          {yt.map((v) => <g key={v}><line x1={pad.l} x2={w - pad.r} y1={y(v)} y2={y(v)} stroke="var(--grid)" /><text x={pad.l - 7} y={y(v) + 4} textAnchor="end">{state ? (v ? "Yes" : "No") : num(v)}</text></g>)}
          {tt.out.map((t) => <text key={t} x={x(t)} y={H - 5} textAnchor={x(t) > w - 30 ? "end" : x(t) < pad.l + 16 ? "start" : "middle"}>{tt.label(t)}</text>)}
          {!state && runs.map((r, i) => <path key={i} d={band(r)} fill="var(--series-wash)" />)}
          {limits.filter((l) => l.value >= lo && l.value <= hi).map((l) => <g key={l.label}><line x1={pad.l} x2={w - pad.r} y1={y(l.value)} y2={y(l.value)} stroke="var(--ink-2)" strokeWidth="1.5" strokeDasharray="6 4" /><text x={pad.l + 4} y={y(l.value) - 4} style={{ fill: "var(--ink)" }}>{l.label} {withUnit(l.value, unit)}</text></g>)}
          {runs.map((r, i) => r.length === 1 ? <circle key={i} cx={x(r[0][0])} cy={y(r[0][1])} r="2.5" fill="var(--series)" /> : <path key={i} d={line(r)} fill="none" stroke="var(--series)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />)}
          {forecast && (() => { const [t0, v0] = forecast.from, [t1, v1] = forecast.to, t = Math.min(t1, end), v = v0 + ((v1 - v0) * (t - t0)) / Math.max(1, t1 - t0); return t > t0 && <g><path d={`M${x(t0)},${y(v0)}L${x(t)},${y(v)}`} fill="none" stroke="var(--series)" strokeWidth="2" strokeDasharray="2 5" strokeLinecap="round" />{t1 <= end && <circle cx={x(t1)} cy={y(v1)} r="4" fill="var(--surface)" stroke="var(--series)" strokeWidth="2" />}</g>; })()}
          {[...marks].sort((a, b) => +(a.severity === "critical") - +(b.severity === "critical")).filter((m) => m.t >= start && m.t <= end).map((m, i) => <g key={i} style={{ color: m.severity === "critical" ? "var(--critical)" : m.severity === "warning" ? "var(--warning-mark)" : "var(--high)" }}><line x1={x(m.t)} x2={x(m.t)} y1={12} y2={H - pad.b} stroke="currentColor" strokeWidth="1" /><path d={`M${x(m.t)} 1l5 5-5 5-5-5z`} fill="currentColor"><title>{`${clock(m.t)} ${m.label}`}</title></path></g>)}
          {!points.length && <text x={pad.l + iw / 2} y={pad.t + ih / 2} textAnchor="middle" style={{ fontSize: 12.5 }}>No readings in this range</text>}
          {shown && <g><line x1={x(shown[0])} x2={x(shown[0])} y1={pad.t} y2={H - pad.b} stroke="var(--ink-2)" /><circle cx={x(shown[0])} cy={y(shown[1])} r="4.5" fill="var(--series)" stroke="var(--surface)" strokeWidth="2" /></g>}
        </>}</svg>}
    {shown && !table && <div className="tip" style={{ top: 30, left: x(shown[0]) > w / 2 ? undefined : x(shown[0]) + 12, right: x(shown[0]) > w / 2 ? w - x(shown[0]) + 12 : undefined }}><b>{fmt(shown[1])}</b> <span>{(end - start > 86400000 ? stamp : clock)(shown[0])}</span>{shown[3] - shown[2] > 0.001 && !state && <div><span>{num(shown[2])} to {num(shown[3])}</span></div>}</div>}
  </figure>;
}

/** Stacked columns of warning, error and critical events for each hour. */
export function EventColumns({ data }: { data: { ts: string; warning: number; error: number; critical: number }[] }) {
  const [ref, w] = useWidth<SVGSVGElement>();
  const [on, setOn] = useState<number | null>(null);
  const keys = [["warning", "Warning", "var(--warning-mark)"], ["error", "Error", "var(--high)"], ["critical", "Critical", "var(--critical)"]] as const;
  const H = 130, pad = { l: 30, r: 6, t: 8, b: 20 }, max = Math.max(4, ...data.map((d) => d.warning + d.error + d.critical));
  const yt = ticks(0, max, 3).filter(Number.isInteger), top = Math.max(max, yt.at(-1) ?? max), slot = (w - pad.l - pad.r) / data.length, bw = Math.min(24, Math.max(3, slot - 4)), ih = H - pad.t - pad.b;
  const h = (v: number) => (v / top) * ih, d = on === null ? null : data[on];
  return <figure className="chart"><figcaption><b>Warnings and errors per hour, last 24 h</b><div className="legend">{keys.map(([k, l, c]) => <span key={k}><i style={{ background: c }} />{l}</span>)}</div></figcaption>
    <svg ref={ref} height={H} role="img" aria-label={`Events per hour. ${data.reduce((a, x) => a + x.warning + x.error + x.critical, 0)} in 24 hours.`} onPointerLeave={() => setOn(null)}>
      {w > 0 && <>{yt.map((v) => <g key={v}><line x1={pad.l} x2={w - pad.r} y1={H - pad.b - h(v)} y2={H - pad.b - h(v)} stroke="var(--grid)" /><text x={pad.l - 6} y={H - pad.b - h(v) + 4} textAnchor="end">{v}</text></g>)}
        {data.map((x, i) => { let base = H - pad.b; const cx = pad.l + slot * i + (slot - bw) / 2; const present = keys.filter(([k]) => x[k] > 0);
          return <g key={x.ts} opacity={on === null || on === i ? 1 : 0.55}>{present.map(([k, , c], j) => { const hh = h(x[k]), isTop = j === present.length - 1, r = isTop ? Math.min(4, hh, bw / 2) : 0; base -= hh; const y0 = base, gap = j ? 2 : 0, b = y0 + hh - gap; return <path key={k} fill={c} d={`M${cx},${b}V${y0 + r}Q${cx},${y0} ${cx + r},${y0}H${cx + bw - r}Q${cx + bw},${y0} ${cx + bw},${y0 + r}V${b}Z`} />; })}
            {(i % Math.ceil(56 / slot) === 0) && <text x={pad.l + slot * i + slot / 2} y={H - 5} textAnchor="middle">{hm(x.ts)}</text>}
            <rect x={pad.l + slot * i} y={0} width={slot} height={H - pad.b} fill="transparent" onPointerEnter={() => setOn(i)} /></g>; })}</>}</svg>
    {d && <div className="tip" style={{ top: 26, ...(on! > data.length / 2 ? { right: w - (pad.l + slot * on!) + 6 } : { left: pad.l + slot * (on! + 1) + 6 }) }}><span>{hm(d.ts)} to {hm(+new Date(d.ts) + 3600000)}</span>{keys.map(([k, l, c]) => <div key={k}><i className="k" style={{ background: c }} /><b>{d[k]}</b> <span>{l}</span></div>)}</div>}
    <table className="sr"><caption>Events per hour</caption><tbody>{data.map((x) => <tr key={x.ts}><th>{hm(x.ts)}</th><td>{x.warning} warnings, {x.error} errors, {x.critical} critical</td></tr>)}</tbody></table></figure>;
}
