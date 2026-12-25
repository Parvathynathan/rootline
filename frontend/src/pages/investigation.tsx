import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { qs, useApi } from "../lib/api";
import { useSession } from "../lib/session";
import { between, clock, num, stamp } from "../lib/format";
import type { EvidenceItem, InvestigationDetail, ManualQuote, Telemetry } from "../lib/types";
import { TimeSeries } from "../components/chart";
import { At, Empty, Note, PageHead, Panel, Query, SevIcon, SimTag } from "../components/ui";
import { INV_LABEL, InvStatus } from "../components/rows";
import { Cites, CONCLUSION, EngineNote, FindingSections } from "../components/findings";
import { ManualSection, Quote } from "../components/manuals";
import { pageLink } from "../lib/manuals";
import { EventLink } from "../components/event-drawer";
import { AskDialog } from "./investigations";

const STEPS = ["collecting", "analyzing", "reporting", "completed"];
const KINDS: Record<string, string> = { event: "Log or alarm", telemetry: "Reading", gap: "Missing data", alert: "Detection rule", history: "Earlier incident", related: "Related device", deployment: "Change", change: "Change", manual: "Manual" };

export default function InvestigationPage() {
  const { id } = useParams();
  const { can } = useSession();
  const q = useApi<InvestigationDetail>(`/investigations/${id}`, { every: (d) => (d && ["completed", "failed"].includes(d.status) ? false : 1000) });
  const [sel, setSel] = useState<string | null>(null), [ask, setAsk] = useState(false);
  const ev = q.data?.evidence ?? [];
  const cites = useMemo(() => ({ on: sel, title: (k: string) => ev.find((e) => e.key === k)?.title ?? "", go: (k: string) => { setSel(k); requestAnimationFrame(() => document.getElementById("detail")?.scrollIntoView({ block: "nearest" })); } }), [sel, ev]);
  return <Query q={q} rows={10}>{(v) => { const f = v.findings, at = STEPS.indexOf(v.status), cur = ev.find((e) => e.key === sel); return <Cites value={cites}>
    <PageHead title={v.question} crumbs={[["AI Investigations", "/app/investigations"]]} sub={<span className="row wrap" style={{ gap: "4px 14px" }}><span className="mono">{v.ref}</span><InvStatus v={v} /><Link to={`/app/devices/${v.device.id}`}>{v.device.external_id} {v.device.name}</Link>{v.incident && <Link to={`/app/incidents/${v.incident.id}`}>{v.incident.ref}</Link>}<span>{stamp(v.window_start)} to {clock(v.window_end)}</span>{v.device.simulated && <SimTag />}</span>}>
      {v.report && <Link className="btn primary" to={`/app/reports/${v.report.id}`}>Open report {v.report.ref}</Link>}{can("operator") && ["completed", "failed"].includes(v.status) && !v.incident && <button className="btn" onClick={() => setAsk(true)}>Ask another question</button>}</PageHead>
    <ol className="steps" aria-label="Progress">{STEPS.map((s, n) => { const st = v.steps.find((x) => x.status === s), done = v.status === "completed" || (v.status === "failed" ? !!st?.finished_at : n < at), bad = v.status === "failed" && !!st && !st.finished_at; return <li key={s} className={bad ? "bad" : done ? "done" : n === at ? "now" : ""} aria-current={n === at ? "step" : undefined}><b style={{ fontWeight: 600 }}>{bad ? "Failed" : INV_LABEL[s]}</b><small>{s === "completed" && v.finished_at && v.status === "completed" ? clock(v.finished_at) : st ? `${clock(st.started_at)}${s === "collecting" && ev.length ? `, ${ev.length} items` : ""}` : v.status === "queued" && n === 0 ? "Waiting to start" : n === at ? "In progress" : "\u00a0"}</small></li>; })}</ol>
    {v.status === "queued" && <Note>Waiting until {clock(v.not_before)} so that readings just after the failure are included.</Note>}
    {v.status === "failed" && <Note tone="bad"><b>The investigation failed.</b> {v.error} The incident and its evidence are unaffected. You can start it again.</Note>}
    {v.status !== "queued" && <div className="cols" style={{ gridTemplateColumns: undefined }}>
      <div className="stack">{f ? <><section className="panel"><div className="body"><div className="muted small">{CONCLUSION[f.conclusion]}</div><p style={{ fontSize: 18, fontWeight: 600, lineHeight: 1.35, margin: "3px 0 8px" }}>{f.summary}</p><EngineNote e={v.engine} /></div></section><FindingSections f={f} manual={<ManualSection items={ev.filter((e) => e.kind === "manual").map((e) => ({ key: e.key, ...(e.data as unknown as ManualQuote) }))} />} /></> : v.status !== "failed" && <Panel pad><p role="status" className="muted">{INV_LABEL[v.status]}…{v.engine.label && ` Using ${v.engine.label}.`}</p></Panel>}</div>
      <div className="stack" style={{ position: "sticky", top: 68, maxHeight: "calc(100vh - 84px)", overflowY: "auto" }}>
        <div id="detail">{cur ? <Panel title={`Evidence ${cur.key}`} actions={<button className="btn ghost sm" onClick={() => setSel(null)}>Close</button>} pad><Detail e={cur} v={v} /></Panel> : f && <Note>Select a source, such as <span className="mono">{ev[0]?.key ?? "E1"}</span>, to see the original record behind a statement.</Note>}</div>
        <Panel title={`Evidence (${ev.length})`}>{ev.length ? <div>{[...ev].sort((a, b) => (a.ts ?? "~").localeCompare(b.ts ?? "~")).map((e) => <button key={e.key} className={`evi ${sel === e.key ? "on" : ""}`} aria-pressed={sel === e.key} onClick={() => setSel(e.key)}><span className="k">{e.key}</span><span>{e.data.severity ? <span className={`sev ${e.data.severity}`} style={{ marginRight: 5 }}><SevIcon s={String(e.data.severity)} size={10} /></span> : null}{e.title}<span className="muted small" style={{ display: "block" }}>{KINDS[e.kind] ?? e.kind}{e.ts && `, ${e.kind === "history" ? stamp(e.ts) : clock(e.ts)}`}</span></span></button>)}</div> : <Empty title="No evidence collected yet" />}</Panel></div></div>}
    {ask && <AskDialog deviceId={v.device.id} start={v.window_start} end={v.window_end} onClose={() => setAsk(false)} />}
  </Cites>; }}</Query>;
}

function Detail({ e, v }: { e: EvidenceItem; v: InvestigationDetail }) {
  const metric = (e.data.metric as string) ?? e.ref_id ?? "", m = v.metrics?.find((x) => x.metric === metric), isTel = e.kind === "telemetry" || e.kind === "gap", dev = e.device_id ?? v.device.id;
  const q = useApi<Telemetry>(isTel ? `/devices/${dev}/telemetry${qs({ start: v.window_start, end: v.window_end, metric, points: 200 })}` : null, { keep: false });
  const d = e.data, trig = v.findings?.trigger_ts, n = (k: string) => typeof d[k] === "number" ? `${num(d[k] as number)}${m?.unit ? ` ${m.unit}` : ""}` : null;
  return <div className="stack" style={{ gap: 12 }}><p style={{ fontWeight: 600 }}>{e.title}</p>
    {isTel && <Query q={q}>{(t) => <TimeSeries title={m?.label ?? metric} unit={m?.role === "state" ? "" : m?.unit ?? ""} state={m?.role === "state"} points={t.series[metric] ?? []} start={t.start} end={t.end} step={t.step_ms} height={170} marks={trig ? [{ t: +new Date(trig), severity: "critical", label: "Failure" }] : []} highlight={d.from ? [+new Date(d.from as string), +new Date(d.to as string)] : undefined} />}</Query>}
    <dl className="kv">{e.ts && <><dt>{e.kind === "telemetry" ? "Peak before failure" : "Time"}</dt><dd><At t={e.ts} /></dd></>}{typeof d.seconds_from_trigger === "number" && d.seconds_from_trigger !== 0 && <><dt>Relative to failure</dt><dd>{Math.abs(d.seconds_from_trigger)} s {d.seconds_from_trigger < 0 ? "before" : "after"}</dd></>}
      {e.kind === "telemetry" && m?.role !== "state" && <>{n("baseline_mean") && <><dt>Normal level</dt><dd>{n("baseline_mean")}</dd></>}{n("value_at_trigger") && <><dt>At failure</dt><dd>{n("value_at_trigger")}</dd></>}{n("mean_after") && <><dt>Average after</dt><dd>{n("mean_after")}</dd></>}{typeof d.samples === "number" && <><dt>Readings used</dt><dd>{d.samples}</dd></>}</>}
      {e.kind === "gap" && <><dt>Length</dt><dd>{between(d.from as string, d.to as string)}</dd></>}{typeof d.count === "number" && d.count > 1 && <><dt>Logged</dt><dd>{d.count} times</dd></>}
      {e.kind === "history" && <><dt>Resolution</dt><dd>{String(d.resolution ?? "")}</dd></>}</dl>
    {e.kind === "manual" && <><Quote m={d as unknown as ManualQuote} /><Link className="btn" to={pageLink(d as unknown as ManualQuote)}>Open the page</Link></>}
    {e.kind === "event" && e.ref_id && <EventLink id={e.ref_id} className="btn">Open original record</EventLink>}
    {isTel && <Link className="btn" to={`/app/devices/${dev}${qs({ range: "custom", start: v.window_start, end: v.window_end, metric })}`}>Open in device history</Link>}
    {e.kind === "history" && e.ref_id && <Link className="btn" to={`/app/incidents/${e.ref_id}`}>Open earlier incident</Link>}
    {e.kind === "alert" && v.incident && <Link className="btn" to={`/app/incidents/${v.incident.id}`}>Open incident {v.incident.ref}</Link>}
  </div>;
}
