import { Link } from "react-router";
import { useOverview } from "../components/shell";
import { EventColumns } from "../components/chart";
import { Ago, Empty, PageHead, Panel, Query, Sev, SevIcon, Status } from "../components/ui";
import { InvStatus } from "../components/rows";
import { reading, between, span, unit, untilLimit } from "../lib/format";
import type { Alert, Forecast, Overview, Device, DeviceStatus, Severity } from "../lib/types";

const COLORS: Record<DeviceStatus, string> = { online: "#3fa36d", degraded: "var(--high)", offline: "var(--critical)", unknown: "#a3aec6" };

export function DeviceTile({ d }: { d: Device }) {
  const vals = d.metrics.filter((m) => m.role !== "state" && d.last_values[m.metric]).slice(0, 3);
  return <Link to={`/app/devices/${d.id}`}><div className="row between"><b className="clip">{d.external_id}</b><Status s={d.status} /></div><div className="muted small clip">{d.name}</div>
    {d.status === "online" || d.status === "degraded" ? <div className="vals">{vals.map((m) => <span key={m.metric}>{m.label} <b>{reading(d.last_values[m.metric].v, m)}</b></span>)}</div> : <div className="muted small">{d.last_seen_at ? <>Last seen <Ago t={d.last_seen_at} /></> : "Never connected"}</div>}</Link>;
}

function EarlyWarnings({ d }: { d: Overview["early_warnings"] }) {
  const p = d.past;
  const record = p.total > 0 && <p className="muted small" style={{ padding: "10px 16px", margin: 0 }}>Last 30 days: {p.total} ended. {p.reached} reached the limit{p.median_lead_s !== null && `, typically ${span(p.median_lead_s * 1000)} after the warning`}. {p.eased} eased first.</p>;
  return <Panel title="Early warnings" actions={<Link className="small" to="/app/monitoring/alerts">All alerts</Link>}>
    {d.items.length > 0 && <ul className="list">{d.items.map((a: Alert) => { const f = a.observed as unknown as Forecast; return <li key={a.id} className="row top" style={{ gap: 14 }}>
      <div style={{ width: 82, flex: "none" }}><Sev s={a.severity} /></div>
      <div className="grow">{a.device && <Link to={`/app/devices/${a.device.id}?metric=${f.metric}`} style={{ color: "inherit", fontWeight: 620 }}>{a.device.external_id} {a.device.name}</Link>}<div className="muted small">{f.label} {unit(f.level, f.unit)} and {f.slope_per_min > 0 ? "rising" : "falling"}, limit {unit(f.limit, f.unit)}</div></div>
      <div style={{ textAlign: "right" }}><b style={{ fontWeight: 620 }}>{untilLimit(f.eta_ms)}</b><div className="muted small">if this continues</div></div></li>; })}</ul>}
    {record}</Panel>;
}

export default function OverviewPage() {
  const q = useOverview();
  return <><PageHead title="Overview" sub={q.data && <>Updated <Ago t={q.data.generated_at} /></>} />
    <Query q={q} rows={8}>{(d) => {
      const n = d.devices, order: DeviceStatus[] = ["offline", "degraded", "unknown", "online"];
      if (!n.total) return <div className="panel"><Empty title="Nothing is being monitored yet" action={<div className="row"><Link className="btn primary" to="/app/integrations">Add an integration</Link></div>}>Connect a data source first, then register the devices it can see.</Empty></div>;
      return <>
        <section className="panel health" aria-label="Current state">
          <div><div className="lab">Devices reporting normally</div><div className="big num">{n.online} <span className="muted" style={{ fontSize: 17, fontWeight: 500 }}>of {n.total}</span></div>
            <div className="segbar" aria-hidden>{order.map((s) => n[s] > 0 && <i key={s} style={{ flex: n[s], background: COLORS[s] }} />)}</div>
            <div className="row wrap small" style={{ gap: "2px 14px" }}>{order.map((s) => n[s] > 0 && <Link key={s} to={`/app/devices?status=${s}`} style={{ textDecoration: "none" }}><Status s={s} label={`${n[s]} ${s}`} /></Link>)}</div></div>
          <div><div className="lab">Open incidents</div><div className="big num">{d.incidents.open}</div><Link className="small" to="/app/incidents">{d.incidents.unacknowledged ? `${d.incidents.unacknowledged} not acknowledged` : d.incidents.open ? "All acknowledged" : "View history"}</Link></div>
          <div><div className="lab">Active alerts</div><div className="big num">{d.alerts.active}</div><Link className="small" to="/app/monitoring/alerts">{(["critical", "high", "warning"] as Severity[]).filter((s) => d.alerts.by_severity[s]).map((s) => `${d.alerts.by_severity[s]} ${s}`).join(", ") || "None right now"}</Link></div>
          <div><div className="lab">Last failure report</div>{d.reports[0] ? <><Link to={`/app/reports/${d.reports[0].id}`} style={{ fontWeight: 600 }}>{d.reports[0].title}</Link><div className="muted small"><Ago t={d.reports[0].created_at} /></div></> : <span className="muted">None yet</span>}</div>
        </section>
        <div className="cols">
          <div className="stack">
            {(d.early_warnings.items.length > 0 || d.early_warnings.past.total > 0) && <EarlyWarnings d={d.early_warnings} />}
            <Panel title="Needs attention" actions={<Link className="small" to="/app/incidents">All incidents</Link>}>
              {!d.incidents.items.length && !d.attention.length ? <Empty title="No open incidents">Every monitored device is reporting. Resolved incidents are in the incident history.</Empty> : <ul className="list">
                {d.incidents.items.map((i) => <li key={i.id} className="row top" style={{ gap: 14 }}><div style={{ width: 82, flex: "none" }}><Sev s={i.severity} /></div><div className="grow"><Link to={`/app/incidents/${i.id}`} style={{ color: "inherit", fontWeight: 620 }}>{i.title}</Link><div className="muted small"><span className="mono">{i.ref}</span>, {i.device.site}, running {between(i.started_at)}</div></div><div style={{ textAlign: "right" }}><Status s={i.status} /><div className="muted small">{i.owner?.name ?? "Unassigned"}</div></div></li>)}
                {d.attention.filter((x) => !d.incidents.items.some((i) => i.device.id === x.id)).map((x) => <li key={x.id} className="row top" style={{ gap: 14 }}><div style={{ width: 82, flex: "none" }}><Status s={x.status} /></div><div className="grow"><Link to={`/app/devices/${x.id}`} style={{ color: "inherit", fontWeight: 620 }}>{x.external_id} {x.name}</Link><div className="muted small">{x.status_reason}</div></div></li>)}</ul>}
            </Panel>
            <Panel title="Fleet" actions={<Link className="small" to="/app/devices">All devices</Link>}><div className="fleet">{d.fleet.map((x) => <DeviceTile key={x.id} d={x} />)}</div></Panel>
          </div>
          <div className="stack">
            <Panel pad><EventColumns data={d.events_by_hour} /></Panel>
            <Panel title="Investigations" actions={<Link className="small" to="/app/investigations">All</Link>}>{d.investigations.length ? <ul className="list">{d.investigations.slice(0, 4).map((v) => <li key={v.id}><div className="row between"><Link to={`/app/investigations/${v.id}`} className="mono">{v.ref}</Link><InvStatus v={v} /></div><div>{v.device.external_id}: {v.top_cause ?? (v.conclusion === "insufficient_evidence" ? "evidence was insufficient" : "no finding yet")}</div><div className="muted small"><Ago t={v.created_at} /></div></li>)}</ul> : <Empty title="No investigations yet">One starts automatically when a serious incident opens.</Empty>}</Panel>
            <Panel title="Latest alerts" actions={<Link className="small" to="/app/monitoring/alerts">All</Link>}>{d.alerts.items.length ? <ul className="list">{d.alerts.items.slice(0, 5).map((a) => <li key={a.id} className="row top"><span className={`sev ${a.severity}`} style={{ paddingTop: 4 }}><SevIcon s={a.severity} /><span className="sr">{a.severity}</span></span><div className="grow">{a.device && <b style={{ fontWeight: 600 }}>{a.device.external_id} </b>}{a.summary}<div className="muted small"><Ago t={a.started_at} />{a.state !== "active" && ", cleared"}</div></div></li>)}</ul> : <Empty title="No alerts in this view" />}</Panel>
          </div>
        </div></>;
    }}</Query></>;
}
