import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api, qs, useAction, useApi } from "../lib/api";
import { useSession } from "../lib/session";
import { between, cap, hm, reading, stamp, unit, untilLimit } from "../lib/format";
import type { Forecast, DeviceDetail, EventRow, Manual, Page, Rule, Telemetry } from "../lib/types";
import { HoverSync, TimeSeries } from "../components/chart";
import { RangePicker, useRange } from "../components/range";
import { Ago, At, Confirm, Empty, Note, PageHead, Pager, Panel, Query, SimTag, Status, toast } from "../components/ui";
import { AlertTable, EventTable, IncidentTable, InvestigationTable } from "../components/rows";
import { ManualDialog, ManualList, ManualSearch } from "../components/manuals";
import { AskDialog } from "./investigations";
import { Pop } from "../components/shell";
import { limitsFor } from "./monitoring";

const TABS = [["telemetry", "Telemetry"], ["events", "Logs and alarms"], ["incidents", "Incidents"], ["investigations", "Investigations"], ["manuals", "Manuals"], ["connection", "Connection and setup"]];

export default function DevicePage() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const tab = sp.get("tab") ?? "telemetry";
  const { can } = useSession();
  const nav = useNavigate();
  const q = useApi<DeviceDetail>(`/devices/${id}`, { every: 5000 });
  const [ask, setAsk] = useState(false), [del, setDel] = useState(false);
  const patch = useAction((body: object) => api(`/devices/${id}`, { method: "PATCH", body }), () => toast("Monitoring updated"));
  const remove = useAction(() => api(`/devices/${id}`, { method: "DELETE" }), () => { toast("Device deleted"); nav("/app/devices", { replace: true }); });
  return <Query q={q} rows={8}>{(d) => { const quiet = d.suppressed_until && +new Date(d.suppressed_until) > Date.now(); return <>
    <PageHead title={`${d.external_id} ${d.name}`} crumbs={[["Devices & Systems", "/app/devices"]]} sub={<span className="row wrap"><Status s={d.status} /><span>Last seen <Ago t={d.last_seen_at} never="never" /></span><span>{d.site}{d.asset_group && `, ${d.asset_group}`}</span>{d.simulated && <SimTag />}</span>}>
      {can("operator") && <button className="btn primary" onClick={() => setAsk(true)}>Investigate</button>}
      {can("engineer") && <><Link className="btn" to="edit">Edit</Link><Pop label="More device actions" className="btn" button="More">{(close) => <>
        {quiet ? <button className="item" onClick={() => { patch.mutate({ suppress_minutes: 0 }); close(); }}>Resume alerts now</button> : [30, 120, 480].map((m) => <button key={m} className="item" onClick={() => { patch.mutate({ suppress_minutes: m }); close(); }}>Suppress alerts for {m < 60 ? `${m} min` : `${m / 60} h`}</button>)}
        <button className="item" onClick={() => { patch.mutate({ monitoring_enabled: !d.monitoring_enabled }); close(); }}>{d.monitoring_enabled ? "Turn monitoring off" : "Turn monitoring on"}</button><hr /><button className="item" style={{ color: "var(--critical)" }} onClick={() => { setDel(true); close(); }}>Delete device</button></>}</Pop></>}
    </PageHead>
    {d.status !== "online" && d.status_reason && <Note tone={d.status === "offline" ? "bad" : "warn"}>{d.status_reason}</Note>}
    {quiet && <Note>Alerts from this device are suppressed until {hm(d.suppressed_until!)}. Readings are still recorded.</Note>}
    <nav className="tabs" aria-label="Device sections">{TABS.map(([t, l]) => <Link key={t} className={tab === t ? "active" : ""} aria-current={tab === t ? "page" : undefined} to={{ search: qs({ ...Object.fromEntries(sp), tab: t, event: null, offset: null }) }} replace>{l}</Link>)}</nav>
    {tab === "telemetry" && <TelemetryTab d={d} />}
    {tab === "events" && <EventsTab id={d.id} />}
    {tab === "incidents" && <><Panel title="Incidents">{d.incidents.length ? <IncidentTable items={d.incidents} device={false} /> : <Empty title="No incidents recorded for this device" />}</Panel><Panel title="Alerts">{d.alerts.length ? <AlertTable items={d.alerts} device={false} /> : <Empty title="No alerts recorded for this device" />}</Panel></>}
    {tab === "investigations" && <Panel>{d.investigations.length ? <InvestigationTable items={d.investigations} /> : <Empty title="Not investigated yet" action={can("operator") && <button className="btn" onClick={() => setAsk(true)}>Investigate</button>}>Ask a question about any time range, even without an incident.</Empty>}</Panel>}
    {tab === "manuals" && <ManualsTab id={d.id} />}
    {tab === "connection" && <Connection d={d} />}
    {ask && <AskDialog deviceId={d.id} onClose={() => setAsk(false)} start={sp.get("start") ?? undefined} end={sp.get("end") ?? undefined} />}
    {del && <Confirm danger title={`Delete ${d.external_id}?`} action="Delete device" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate()} onClose={() => setDel(false)}>Its telemetry, alerts, incidents, investigations and reports are deleted with it. This cannot be undone. To keep the history, turn monitoring off instead.</Confirm>}
  </>; }}</Query>;
}

function ManualsTab({ id }: { id: string }) {
  const { can } = useSession();
  const q = useApi<Manual[]>(`/manuals${qs({ device_id: id })}`), [add, setAdd] = useState(false);
  const button = can("engineer") && <button className="btn" onClick={() => setAdd(true)}>Add manual</button>;
  return <>{!!q.data?.length && <ManualSearch device={id} />}<Panel title="Manuals for this device" actions={!!q.data?.length && button}><Query q={q} empty={(d) => !d.length && <Empty title="No manual for this device" action={button}>Add its PDF manual and failure reports will quote the page to check. To link one you already added, open it from Manuals and edit it.</Empty>}>{(d) => <ManualList items={d} device />}</Query></Panel>
    {add && <ManualDialog devices={[id]} onClose={() => setAdd(false)} />}</>;
}

const forecastLine = (f?: Forecast) => f && { from: [f.level_ms, f.level] as [number, number], to: [f.eta_ms, f.limit] as [number, number] };

function TelemetryTab({ d }: { d: DeviceDetail }) {
  const [range, setRange] = useRange("1h");
  const [sp] = useSearchParams();
  const q = useApi<Telemetry>(`/devices/${d.id}/telemetry${qs({ start: range.start, end: range.end, points: 400 })}`);
  const ev = useApi<Page<EventRow>>(`/events${qs({ device_id: d.id, start: range.start, end: range.end, severity: ["warning", "error", "critical"], limit: 100 })}`);
  const rules = useApi<Rule[]>("/rules");
  const focus = sp.get("metric");
  const metrics = [...d.metrics].sort((a, b) => +(b.metric === focus) - +(a.metric === focus) || +(a.role === "state") - +(b.role === "state"));
  const warnings = range.live ? d.alerts.filter((a) => a.kind === "forecast" && a.state === "active").map((a) => a.observed as unknown as Forecast) : [];
  // Leave room on the right for where the reading is heading, but never more than the history shown.
  const until = (t: Telemetry) => Math.max(t.end, ...warnings.map((f) => Math.min(f.eta_ms + (t.end - t.start) * 0.03, t.end + (t.end - t.start) * 0.5)));
  const marks = (ev.data?.items ?? []).map((e) => ({ t: +new Date(e.ts), severity: e.severity, label: e.message }));
  return <div className="cols side-r"><Panel title="Readings" actions={<RangePicker range={range} onChange={setRange} />} pad>
    <Query q={q} rows={8}>{(t) => <div className={q.isPlaceholderData && !range.live ? "fetching" : ""}>{warnings.map((f) => <div key={f.metric} style={{ marginBottom: 12 }}><Note tone="warn"><b>Early warning.</b> {f.label} is at {unit(f.level, f.unit)} and {f.slope_per_min > 0 ? "rising" : "falling"}. If this continues it reaches {unit(f.limit, f.unit)} {untilLimit(f.eta_ms)}. The dotted line shows where it is heading.</Note></div>)}<HoverSync><div className="charts" style={{ gridTemplateColumns: "minmax(0,1fr)" }}>{metrics.map((m) => <TimeSeries key={m.metric} title={m.label} unit={m.role === "state" ? "" : m.unit} state={m.role === "state"} points={t.series[m.metric] ?? []} start={t.start} end={until(t)} forecast={forecastLine(warnings.find((f) => f.metric === m.metric))} step={t.step_ms} limits={limitsFor(d, m.metric, rules.data ?? [])} marks={marks} />)}</div></HoverSync>
      {!d.metrics.length && <Empty title="No metrics defined">Edit the device to map the readings it sends.</Empty>}{marks.length > 0 && <p className="muted small" style={{ marginTop: 12 }}>Diamonds mark warnings and errors in the device's log. The shaded band spans the lowest and highest reading in each interval.</p>}</div>}</Query></Panel>
    <div className="stack"><Panel title="Latest readings"><dl className="kv" style={{ padding: 16 }}>{d.metrics.map((m) => <FragmentKV key={m.metric} k={m.label} v={d.last_values[m.metric] ? <><b className="num" style={{ fontWeight: 640 }}>{reading(d.last_values[m.metric].v, m)}</b> <span className="muted small"><Ago t={new Date(d.last_values[m.metric].ts).toISOString()} /></span></> : <span className="muted">None received</span>} />)}</dl></Panel><Identity d={d} /></div></div>;
}
const FragmentKV = ({ k, v }: { k: string; v: React.ReactNode }) => <><dt>{k}</dt><dd>{v}</dd></>;

function Identity({ d }: { d: DeviceDetail }) {
  return <Panel title="Identity" pad><dl className="kv">{([["Type", cap(d.device_type)], ["Site", `${d.site} (${d.site_timezone})`], ["Asset group", d.asset_group], ["Criticality", cap(d.criticality)], ["If it fails", d.impact_note], ...Object.entries(d.meta).map(([k, v]) => [cap(k), v]), ["Added", <At t={d.created_at} f={stamp} />]] as [string, React.ReactNode][]).filter(([, v]) => v).map(([k, v]) => <FragmentKV key={k} k={k} v={v} />)}</dl></Panel>;
}

function EventsTab({ id }: { id: string }) {
  const [range, setRange] = useRange("24h");
  const [offset, setOffset] = useState(0);
  const q = useApi<Page<EventRow>>(`/events${qs({ device_id: id, start: range.start, end: range.end, limit: 25, offset })}`);
  return <Panel title="Logs and alarms" actions={<RangePicker range={range} onChange={(n) => { setOffset(0); setRange(n); }} />}><Query q={q} empty={(d) => !d.items.length && <Empty title="No log entries in this range">Choose a longer range, or check on the Connection tab that this connector supplies events.</Empty>}>{(d) => <><EventTable items={d.items} device={false} /><Pager total={d.total} limit={25} offset={offset} onChange={setOffset} /></>}</Query></Panel>;
}

function Connection({ d }: { d: DeviceDetail }) {
  const i = d.integration_detail;
  return <div className="cols even"><Panel title="Connection" actions={<Link className="small" to={`/app/integrations/${i.id}`}>Diagnostics</Link>} pad><dl className="kv">
    <FragmentKV k="Integration" v={<Link to={`/app/integrations/${i.id}`}>{i.name}</Link>} /><FragmentKV k="Protocol" v={i.label} /><FragmentKV k="State" v={<><Status s={i.state} />{i.state_since && <span className="muted"> for {between(i.state_since)}</span>}</>} /><FragmentKV k="Last success" v={<Ago t={i.last_success_at} />} />{i.last_error && <FragmentKV k="Last error" v={<>{i.last_error} <span className="muted small">(<Ago t={i.last_error_at} />)</span></>} />}
    <FragmentKV k="Offline after" v={`${d.heartbeat_timeout_s} s without data`} /><FragmentKV k="Capabilities" v={<Caps c={i.capabilities} />} /></dl></Panel>
    <Panel title="Mapped metrics"><div className="scroll"><table><thead><tr><th>Metric</th><th>Unit</th><th>Source at the device</th></tr></thead><tbody>{d.metrics.map((m) => <tr key={m.metric}><td>{m.label}<div className="mono muted small">{m.metric}</div></td><td>{m.unit || <span className="muted">None</span>}</td><td className="mono small" style={{ overflowWrap: "anywhere" }}>{Object.entries(m.source).map(([k, v]) => `${k}: ${v}`).join(", ") || "Sent by the gateway"}</td></tr>)}</tbody></table></div></Panel><Identity d={d} /></div>;
}
export function Caps({ c }: { c: { telemetry: boolean; events: boolean; logs: boolean; discovery: boolean; commands: boolean } }) {
  const have = [c.telemetry && "telemetry", c.events && "events and alarms", c.logs && "logs", c.discovery && "device discovery"].filter(Boolean);
  return <>{cap(have.join(", "))}. <span className="muted">{[!c.events && "No events", !c.logs && "No logs", !c.discovery && "No discovery"].filter(Boolean).map((x) => `${x}. `)}{!c.commands && "Cannot send commands."}</span></>;
}
