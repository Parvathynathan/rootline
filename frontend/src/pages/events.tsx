import { qs, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import type { Device, EventRow, Integration, Page } from "../lib/types";
import { RangePicker, useRange } from "../components/range";
import { Empty, PageHead, Pager, Panel, Pick, Query, SearchBox } from "../components/ui";
import { EventTable } from "../components/rows";
import { zone } from "../lib/format";

const MIN: Record<string, string[]> = { info: ["info", "warning", "error", "critical"], warning: ["warning", "error", "critical"], error: ["error", "critical"], critical: ["critical"] };
export default function Events() {
  const { site } = useSession();
  const [f, set] = useFilters();
  const [range, setRange] = useRange("24h");
  const offset = +f("offset") || 0;
  const devices = useApi<Page<Device>>(`/devices${qs({ site_id: site, limit: 500 })}`);
  const ints = useApi<Integration[]>("/integrations");
  const q = useApi<Page<EventRow>>(`/events${qs({ start: range.start, end: range.end, site_id: site, device_id: f("device"), integration_id: f("integration"), severity: MIN[f("severity")] ?? [], event_type: f("type"), fingerprint: f("fingerprint"), q: f("q"), limit: 50, offset })}`);
  const filtered = ["device", "integration", "severity", "type", "fingerprint", "q"].some((k) => f(k));
  return <><PageHead title="Logs & Events" sub={`Original records as received from devices and connectors. Times are shown in ${zone}.`} />
    <div className="filters"><SearchBox value={f("q")} onChange={(v) => set("q", v)} placeholder="Search message, code, correlation ID" />
      <Pick label="Minimum severity" value={f("severity")} onChange={(v) => set("severity", v)} options={[["", "Any severity"], ["info", "Info or worse"], ["warning", "Warning or worse"], ["error", "Error or worse"], ["critical", "Critical only"]]} />
      <Pick label="Device" value={f("device")} onChange={(v) => set("device", v)} options={[["", "Any device"], ...(devices.data?.items ?? []).map((d) => [d.id, d.external_id] as [string, string])]} />
      <Pick label="Integration" value={f("integration")} onChange={(v) => set("integration", v)} options={[["", "Any integration"], ...(ints.data ?? []).map((d) => [d.id, d.name] as [string, string])]} />
      <Pick label="Type" value={f("type")} onChange={(v) => set("type", v)} options={[["", "Any type"], ["alarm", "Alarms"], ["log", "Logs"], ["error", "Errors"], ["state", "State changes"], ["platform", "Connector messages"]]} />
      {f("fingerprint") && <span className="tag">Repeats of one message</span>}
      {filtered && <ClearButton />}<div className="grow" /><RangePicker range={range} onChange={setRange} /></div>
    <Panel><Query q={q} rows={10} empty={(d) => !d.items.length && <Empty title="No events match">{filtered ? "Clear a filter or choose a longer time range." : "Nothing was recorded in this time range."}</Empty>}>{(d) => <><EventTable items={d.items} /><Pager total={d.total} limit={50} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel></>;
}
function ClearButton() { const [, , clear] = useFilters(); return <button className="btn ghost" onClick={clear}>Clear filters</button>; }
