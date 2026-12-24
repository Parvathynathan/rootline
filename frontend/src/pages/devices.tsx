import { Link } from "react-router";
import { qs, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import type { Device, DeviceStatus, Page } from "../lib/types";
import { Ago, Empty, PageHead, Pager, Panel, Pick, Query, SearchBox, SimTag, Status } from "../components/ui";
import { LinkRow } from "../components/rows";
import { cap } from "../lib/format";

export default function Devices() {
  const { site, can } = useSession();
  const [f, set, clear] = useFilters();
  const offset = +f("offset") || 0;
  const q = useApi<Page<Device> & { counts: Record<DeviceStatus, number>; types: string[] }>(`/devices${qs({ site_id: site, status: f("status"), device_type: f("type"), q: f("q"), limit: 25, offset })}`, { every: 5000 });
  const filtered = !!(f("status") || f("type") || f("q"));
  return <><PageHead title="Devices & Systems" sub="Every machine, controller, host and application registered in this organization.">{can("engineer") && <Link className="btn primary" to="/app/devices/new">Add device</Link>}</PageHead>
    <div className="filters"><SearchBox value={f("q")} onChange={(v) => set("q", v)} placeholder="Search by ID, name or asset group" />
      <Pick label="Status" value={f("status")} onChange={(v) => set("status", v)} options={[["", "Any status"], ...(["online", "degraded", "offline", "unknown"] as DeviceStatus[]).map((s) => [s, `${cap(s)}${q.data ? ` (${q.data.counts[s]})` : ""}`] as [string, string])]} />
      <Pick label="Type" value={f("type")} onChange={(v) => set("type", v)} options={[["", "Any type"], ...(q.data?.types ?? []).map((t) => [t, cap(t)] as [string, string])]} />{filtered && <button className="btn ghost" onClick={clear}>Clear filters</button>}</div>
    <Panel><Query q={q} empty={(d) => !d.items.length && (filtered ? <Empty title="No devices match these filters" action={<button className="btn" onClick={clear}>Clear filters</button>} /> : <Empty title="No devices registered" action={can("engineer") && <Link className="btn primary" to="/app/devices/new">Add device</Link>}>Add the machines and systems you want to monitor.</Empty>)}>{(d) => <><div className="scroll"><table className="stackable"><thead><tr><th>Device</th><th>Status</th><th>Type</th><th>Site</th><th>Integration</th><th>Last seen</th></tr></thead><tbody>
      {d.items.map((x) => <LinkRow key={x.id} to={`/app/devices/${x.id}`}><td><div className="row wrap"><Link className="main" to={`/app/devices/${x.id}`}>{x.external_id}</Link>{x.simulated && <SimTag />}{!x.monitoring_enabled && <span className="tag">Monitoring off</span>}</div><div className="muted small">{x.name}</div></td><td data-l="Status"><div style={{ maxWidth: 380 }}><Status s={x.status} />{x.status !== "online" && x.status_reason && <div className="muted small">{x.status_reason}</div>}</div></td><td data-l="Type">{cap(x.device_type)}</td><td data-l="Site"><div>{x.site}<div className="muted small">{x.asset_group}</div></div></td><td data-l="Integration"><Link to={`/app/integrations/${x.integration.id}`}>{x.integration.name}</Link></td><td data-l="Last seen" className="nowrap"><Ago t={x.last_seen_at} /></td></LinkRow>)}</tbody></table></div><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel></>;
}
