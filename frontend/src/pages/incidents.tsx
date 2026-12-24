import { qs, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import type { Device, Incident, Page } from "../lib/types";
import { Empty, PageHead, Pager, Panel, Pick, Query, SearchBox } from "../components/ui";
import { IncidentTable } from "../components/rows";

export default function Incidents() {
  const { site } = useSession();
  const [f, set, clear] = useFilters();
  const status = f("status") || "active", offset = +f("offset") || 0;
  const devices = useApi<Page<Device>>(`/devices${qs({ site_id: site, limit: 500 })}`);
  const q = useApi<Page<Incident>>(`/incidents${qs({ status: status === "all" ? "" : status, severity: f("severity"), owner: f("owner"), device_id: f("device"), q: f("q"), site_id: site, limit: 25, offset })}`, { every: 5000 });
  const filtered = ["severity", "owner", "device", "q"].some((k) => f(k));
  return <><PageHead title="Incidents" sub="Failures that need a person. Repeated symptoms on one device are grouped into a single incident." />
    <div className="filters"><div className="seg" role="group" aria-label="Incident status">{[["active", "Active"], ["open", "Open"], ["acknowledged", "Acknowledged"], ["resolved", "Resolved"], ["all", "All"]].map(([v, l]) => <button key={v} aria-pressed={status === v} onClick={() => set("status", v === "active" ? "" : v)}>{l}</button>)}</div>
      <SearchBox value={f("q")} onChange={(v) => set("q", v)} placeholder="Search reference or title" />
      <Pick label="Severity" value={f("severity")} onChange={(v) => set("severity", v)} options={[["", "Any severity"], ["critical", "Critical"], ["high", "High"], ["warning", "Warning"], ["info", "Info"]]} />
      <Pick label="Owner" value={f("owner")} onChange={(v) => set("owner", v)} options={[["", "Any owner"], ["me", "Assigned to me"], ["none", "Unassigned"]]} />
      <Pick label="Device" value={f("device")} onChange={(v) => set("device", v)} options={[["", "Any device"], ...(devices.data?.items ?? []).map((d) => [d.id, d.external_id] as [string, string])]} />{filtered && <button className="btn ghost" onClick={clear}>Clear filters</button>}</div>
    <Panel><Query q={q} empty={(d) => !d.items.length && (filtered ? <Empty title="No incidents match these filters" action={<button className="btn" onClick={clear}>Clear filters</button>} /> : <Empty title={status === "active" ? "No active incidents" : "No incidents here"} action={<button className="btn" onClick={() => set("status", "all")}>Show all incidents</button>}>{status === "active" && "Nothing currently needs attention at this site."}</Empty>)}>{(d) => <><IncidentTable items={d.items} /><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel></>;
}
