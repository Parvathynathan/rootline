import { Link } from "react-router";
import { Check, CircleDot, Info, Radio, RefreshCw } from "lucide-react";
import { qs, useApi } from "../lib/api";
import { useConnected, useLiveValues } from "../lib/live";
import { useSession } from "../lib/session";
import { clock, reading, unit } from "../lib/format";
import type { Insights, Machine, MachineReading } from "../lib/types";
import { useWidth } from "../components/chart";
import { Ago, Empty, PageHead, Panel, Query, Sev, SimTag, Status } from "../components/ui";

interface Series { start: number; end: number; devices: Record<string, Record<string, [number, number][]>> }
const BAND = { good: "Healthy", watch: "Watch", act: "Act now", unknown: "No live data" };

export default function InsightsPage() {
  const { site } = useSession();
  const live = useConnected();
  const q = useApi<Insights>(`/insights${qs({ site_id: site })}`, { every: 3000 });
  const series = useApi<Series>(`/insights/series${qs({ site_id: site })}`, { every: 10000 });
  return <><PageHead title="Live Insights" sub="What is happening now, compared with how each machine normally runs."><LiveBadge live={live} /></PageHead>
    <Query q={q} rows={8}>{(d) => !d.machines.length ? <div className="panel"><Empty title="Nothing is being monitored yet" action={<Link className="btn primary" to="/app/integrations">Add an integration</Link>}>Connect a data source and add a device to see live insights.</Empty></div> : <>
      <div className="cols">
        <Panel title="Right now" actions={<Tally d={d} />}>{d.feed.length ? <ul className="list" aria-live="polite">{d.feed.map((f) => <li key={f.id} className="row top" style={{ gap: 14 }}>
          <div style={{ width: 82, flex: "none" }}><Sev s={f.severity} /></div>
          <div className="grow"><Link to={f.link} style={{ color: "inherit", fontWeight: 620 }}>{f.device.external_id} {f.device.name}</Link><div>{f.text}</div></div>
          {f.since && <span className="muted small nowrap hide-xs"><Ago t={f.since} /></span>}</li>)}</ul>
          : <Empty title="Everything looks normal">{d.summary.unknown ? "Every machine that is reporting is close to its usual levels. Some are not sending data; see below." : "Every machine is reporting and close to its usual levels."}</Empty>}</Panel>
        <Panel title="In the last hour">{d.recent.length ? <ol className="list">{d.recent.map((r, i) => <li key={r.ts + i} className="row top"><span className={`happened ${r.kind === "note" ? "" : r.kind}`}>{r.kind === "ended" ? <Check size={13} aria-label="Ended" /> : r.kind === "began" ? <CircleDot size={13} aria-label="Began" /> : <Info size={13} aria-label="Update" />}</span>
          <div className="grow"><Link to={r.link} style={{ color: "inherit" }}><b style={{ fontWeight: 600 }}>{r.device.external_id}</b> {r.text}</Link><div className="muted small">{clock(r.ts)}</div></div></li>)}</ol> : <Empty title="Quiet">No alerts or incidents started or ended in the last hour.</Empty>}</Panel>
      </div>
      <h2 style={{ margin: "4px 0 -4px" }}>Machine health</h2>
      <div className="machines">{d.machines.map((m) => <MachineCard key={m.id} m={m} series={series.data} />)}</div>
      <p className="muted small">Health starts at 100 and loses points for each reason shown on the card. “Usual” is each reading's own range over the last 6 hours of running, learned after about an hour. These are fixed calculations, not AI, and they do not replace your alarms.</p>
    </>}</Query></>;
}

function LiveBadge({ live }: { live: boolean }) {
  return <span className={`livebadge ${live ? "on" : ""}`} role="status">{live ? <><Radio size={14} aria-hidden />Live</> : <><RefreshCw size={14} aria-hidden />Refreshing every few seconds</>}</span>;
}

function Tally({ d }: { d: Insights }) {
  const s = d.summary;
  return <span className="muted small">{([["act", "to act on"], ["watch", "to watch"], ["good", "healthy"], ["unknown", "without data"]] as const).filter(([k]) => s[k] > 0).map(([k, l]) => `${s[k]} ${l}`).join(", ")}</span>;
}

function MachineCard({ m, series }: { m: Machine; series?: Series }) {
  const now = useLiveValues(m.id);
  // The readings that explain the score first, then the rest in their usual order.
  const shown = [...m.readings].sort((a, b) => +!!b.unusual - +!!a.unusual || (b.limit?.used ?? 0) - (a.limit?.used ?? 0) || 0).slice(0, 3);
  return <article className={`panel machine ${m.band}`} aria-label={`${m.external_id} ${m.name}`}>
    <header><Gauge score={m.score} band={m.band} /><div className="grow"><Link className="main" to={`/app/devices/${m.id}`}>{m.external_id}</Link><div className="muted small clip">{m.name}</div>
      <div className="row wrap small" style={{ gap: "2px 10px" }}><span className={`band ${m.band}`}>{BAND[m.band]}</span>{m.stopped ? <Status s="unknown" label="Stopped" /> : m.band !== "unknown" && m.status !== "online" ? <Status s={m.status} /> : null}{m.alerts_paused && <span className="muted">Alerts paused</span>}</div></div>{m.simulated && <SimTag />}</header>
    {m.band === "unknown" ? <div className="body muted small">{m.status_reason}</div> : <>
      <div className="body readings">{shown.map((r) => <Live key={r.metric} r={r} value={now?.[r.metric]?.v ?? r.value} points={series?.devices[m.id]?.[r.metric] ?? []} start={series?.start ?? 0} end={series?.end ?? 1} at={now?.[r.metric]?.ts} />)}</div>
      <footer>{m.reasons.length ? <ul className="why">{m.reasons.map((r) => <li key={r.text}><b className="num">−{r.points}</b> {r.text}</li>)}</ul> : <span className="muted small">{m.learning ? "Learning what is usual. This takes about an hour of running." : "All readings are close to usual."}</span>}</footer></>}
  </article>;
}

const Gauge = ({ score, band }: { score: number | null; band: Machine["band"] }) => {
  const c = 2 * Math.PI * 21;
  return <svg className={`gauge ${band}`} width="54" height="54" viewBox="0 0 54 54" role="img" aria-label={score === null ? "Health unknown" : `Health ${score} out of 100`}>
    <circle cx="27" cy="27" r="21" fill="none" stroke="var(--sunken)" strokeWidth="6" />
    {score !== null && score > 0 && <circle cx="27" cy="27" r="21" fill="none" stroke="currentColor" strokeWidth="6" strokeLinecap="round" strokeDasharray={`${(score / 100) * c} ${c}`} transform="rotate(-90 27 27)" />}
    <text x="27" y="32" textAnchor="middle">{score ?? "–"}</text></svg>;
};

function Live({ r, value, points, start, end, at }: { r: MachineReading; value: number | null; points: [number, number][]; start: number; end: number; at?: number }) {
  const [ref, w] = useWidth<SVGSVGElement>();
  const H = 34, pts = value !== null && at && at > (points.at(-1)?.[0] ?? 0) ? [...points, [at, value] as [number, number]] : points;
  const t1 = Math.max(end, at ?? 0), all = [...pts.map((p) => p[1]), ...(r.usual ? [r.usual.low, r.usual.high] : [])];
  const lo = Math.min(...all), hi = Math.max(...all), pad = Math.max((hi - lo) * 0.15, Math.abs(hi) * 0.01, 0.01);
  const x = (t: number) => 2 + ((t - start) / Math.max(1, t1 - start)) * (w - 7), y = (v: number) => 2 + (1 - (v - lo + pad) / (hi - lo + 2 * pad)) * (H - 4);
  const last = pts.at(-1);
  return <div className="livereading"><div className="row between"><span className="muted small clip">{r.label}</span><b className="num">{value === null ? "–" : reading(value, r)}</b></div>
    <svg ref={ref} height={H} role="img" aria-label={`${r.label}, last 10 minutes`}>{w > 0 && pts.length > 1 && <>
      {r.usual && <rect x={2} width={w - 7} y={y(r.usual.high)} height={Math.max(2, y(r.usual.low) - y(r.usual.high))} fill="var(--series-wash)" />}
      <path d={pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("")} fill="none" stroke="var(--series)" strokeWidth="1.75" strokeLinejoin="round" />
      {last && <circle cx={x(last[0])} cy={y(last[1])} r="3" fill="var(--series)" />}</>}</svg>
    <div className="small muted clip">{r.unusual ? <b className="odd">{r.unusual === "high" ? "Above" : "Below"} usual</b> : r.usual ? "Usual" : ""}{r.usual && ` ${unit(r.usual.low, "")} to ${unit(r.usual.high, r.unit)}`}{r.limit && r.limit.used >= 0.5 && `, limit ${unit(r.limit.value, r.unit)}`}</div></div>;
}
