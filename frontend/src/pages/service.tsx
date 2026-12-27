import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { qs, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import type { Page, RequestStatus, ServiceRequest } from "../lib/types";
import { HelpDialog } from "../components/ask-help";
import { Ago, Empty, PageHead, Pager, Panel, Pick, Query, SearchBox, Sev, Status } from "../components/ui";

export const REQUEST_STATUS: Record<RequestStatus, string> = { new: "New", in_progress: "In progress", waiting: "Waiting for operator", solved: "Solved, to be confirmed", closed: "Closed" };
export const Urgent = () => <Sev s="high" label="Urgent" />;

export default function Service() {
  const { site, can } = useSession();
  const [f, set, clear] = useFilters(), [ask, setAsk] = useState(false);
  const status = f("status") || "open", offset = +f("offset") || 0, filtered = ["q", "who"].some((k) => f(k));
  const q = useApi<Page<ServiceRequest>>(`/service/requests${qs({ status, who: f("who"), q: f("q"), site_id: site, limit: 25, offset })}`, { every: 5000 });
  const button = can("operator") && <button className="btn primary" onClick={() => setAsk(true)}>Ask for help</button>;
  return <><PageHead title="Service Desk" sub="Questions and issues for your engineers and administrators">{button}</PageHead>
    <div className="filters"><div className="seg" role="group" aria-label="Status">{[["open", "Open"], ["solved", "Solved"], ["closed", "Closed"], ["all", "All"]].map(([v, l]) => <button key={v} aria-pressed={status === v} onClick={() => set("status", v)}>{l}</button>)}</div>
      <SearchBox value={f("q")} onChange={(v) => set("q", v)} placeholder="Search requests, messages and solutions" />
      <Pick label="Whose" value={f("who")} onChange={(v) => set("who", v)} options={[["", "Everyone's"], ["opened", "Asked by me"], ...(can("engineer") ? [["assigned", "I am helping with"] as [string, string]] : [])]} />
      {filtered && <button className="btn ghost" onClick={clear}>Clear filters</button>}</div>
    <Panel><Query q={q} empty={(d) => !d.items.length && (filtered ? <Empty title="No requests match these filters" action={<button className="btn" onClick={clear}>Clear filters</button>} />
      : <Empty title={status === "open" ? "No open requests" : "No requests here"}>{status === "open" && "When someone asks for help, every engineer and administrator is notified and the conversation appears here."}</Empty>)}>{(d) => <><RequestTable items={d.items} /><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel>
    {ask && <HelpDialog onClose={() => setAsk(false)} />}</>;
}

export function RequestTable({ items, device = true }: { items: ServiceRequest[]; device?: boolean }) {
  const nav = useNavigate();
  return <div className="scroll"><table className="stackable"><thead><tr><th>Request</th>{device && <th>Machine</th>}<th>Status</th><th>Asked by</th><th>Helping</th><th>Last activity</th></tr></thead><tbody>
    {items.map((r) => <tr key={r.id} className="link" onClick={(e) => { if (!(e.target as HTMLElement).closest("a")) nav(`/app/service/${r.id}`); }}>
      <td><Link className="main" to={`/app/service/${r.id}`}>{r.title}</Link><div className="row muted small"><span className="mono">{r.ref}</span>{r.urgent && r.status !== "closed" && <Urgent />}</div></td>
      {device && <td data-l="Machine">{r.device ? <Link to={`/app/devices/${r.device.id}`}>{r.device.external_id}</Link> : <span className="muted">None</span>}</td>}
      <td data-l="Status"><Status s={r.status} label={REQUEST_STATUS[r.status]} /></td><td data-l="Asked by">{r.opened_by?.name}</td><td data-l="Helping">{r.assignee?.name ?? <span className="muted">Nobody yet</span>}</td><td data-l="Last activity" className="nowrap"><Ago t={r.last_activity_at} /></td></tr>)}</tbody></table></div>;
}
