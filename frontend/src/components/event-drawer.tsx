import { Link, useSearchParams } from "react-router";
import { useApi, qs } from "../lib/api";
import { between, full, stamp, utc } from "../lib/format";
import type { EventDetail } from "../lib/types";
import { At, Dialog, Query, Sev, SimTag } from "./ui";
import type { ReactNode } from "react";

/** Opens the original log record over whatever page is showing, so evidence is one click away without losing your place. */
export function EventLink({ id, children, className }: { id: number | string; children: ReactNode; className?: string }) {
  const [sp] = useSearchParams();
  const n = new URLSearchParams(sp); n.set("event", String(id));
  return <Link className={className} to={{ search: n.toString() }} preventScrollReset>{children}</Link>;
}

export function EventDrawer() {
  const [sp, setSp] = useSearchParams();
  const id = sp.get("event");
  const q = useApi<EventDetail>(id ? `/events/${id}` : null, { keep: false });
  if (!id) return null;
  return <Dialog drawer title={`Event ${id}`} onClose={() => setSp((p) => { const n = new URLSearchParams(p); n.delete("event"); return n; })}>
    <Query q={q}>{(e) => <div className="stack">
      <div className="row wrap"><Sev s={e.severity} solid /><span className="tag">{e.event_type}</span>{e.code && <span className="mono">{e.code}</span>}{e.device?.simulated && <SimTag />}</div>
      <p className="pre" style={{ fontSize: 15 }}>{e.message}</p>
      <dl className="kv">
        <dt>Source time</dt><dd><At t={e.ts} /><br /><span className="mono muted small">{utc(e.ts)}</span></dd>
        <dt>Received</dt><dd><At t={e.received_at} /> <span className="muted">({between(e.ts, e.received_at)} later)</span></dd>
        <dt>Device</dt><dd>{e.device ? <Link to={`/app/devices/${e.device.id}`}>{e.device.external_id} {e.device.name}</Link> : "None. This is a connector message."}</dd>
        {e.integration_id && <><dt>Integration</dt><dd><Link to={`/app/integrations/${e.integration_id}`}>Open connector diagnostics</Link></dd></>}
        {e.incident && <><dt>Incident</dt><dd><Link to={`/app/incidents/${e.incident.id}`}>{e.incident.ref}</Link></dd></>}
        {e.correlation_id && <><dt>Correlation ID</dt><dd><Link className="mono" to={`/app/events${qs({ q: e.correlation_id, range: "7d" })}`}>{e.correlation_id}</Link></dd></>}
        <dt>Occurrences</dt><dd>{e.occurrences} of this message, first seen <At t={e.first_seen} f={full} />. {e.occurrences > 1 && <Link to={`/app/events${qs({ fingerprint: e.fingerprint, start: e.first_seen, end: new Date(+new Date() + 60000).toISOString(), range: "custom" })}`}>Show all</Link>}</dd>
      </dl>
      <div><h3 style={{ marginBottom: 6 }}>Original record</h3><pre className="mono panel pre" style={{ margin: 0, padding: 12, fontSize: 12, background: "var(--canvas)" }}>{JSON.stringify(e.raw, null, 2)}</pre></div>
      {e.nearby.length > 0 && <div><h3 style={{ marginBottom: 6 }}>Same device, around the same time</h3><ul className="list panel">{e.nearby.map((x) => <li key={x.id}><div className="row between"><Sev s={x.severity} /><span className="muted small num">{stamp(x.ts)}</span></div><EventLink id={x.id}>{x.message}</EventLink></li>)}</ul></div>}
    </div>}</Query></Dialog>;
}
