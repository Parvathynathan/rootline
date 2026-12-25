import { Link, useNavigate } from "react-router";
import type { MouseEvent, ReactNode } from "react";
import type { Forecast, Alert, Delivery, DeviceRef, EventRow, Incident, Investigation } from "../lib/types";
import { between, KIND, stamp, VERIFICATION } from "../lib/format";
import { Ago, At, Sev, SimTag, Status } from "./ui";
import { EventLink } from "./event-drawer";

/** The whole row is clickable for a mouse; the link in the first cell serves keyboards and screen readers. */
export function LinkRow({ to, children }: { to: string; children: ReactNode }) {
  const nav = useNavigate();
  return <tr className="link" onClick={(e: MouseEvent) => { if (!(e.target as HTMLElement).closest("a, button, input, select") && !getSelection()?.toString()) nav(to); }}>{children}</tr>;
}
export const DeviceLink = ({ d }: { d: DeviceRef | null }) => d ? <Link to={`/app/devices/${d.id}`} title={d.name} className="nowrap">{d.external_id}</Link> : <span className="muted">Connector</span>;

export function IncidentTable({ items, device = true }: { items: Incident[]; device?: boolean }) {
  return <div className="scroll"><table className="stackable"><thead><tr><th>Incident</th><th>Severity</th><th>Status</th>{device && <th>Device</th>}<th>Owner</th><th>Detected</th><th>Duration</th></tr></thead><tbody>
    {items.map((i) => <LinkRow key={i.id} to={`/app/incidents/${i.id}`}><td><Link className="main" to={`/app/incidents/${i.id}`}>{i.title}</Link><div className="muted small"><span className="mono">{i.ref}</span>, {KIND[i.kind] ?? i.kind}{i.verification !== "suspected" && `, ${VERIFICATION[i.verification].toLowerCase()}`}</div></td>
      <td data-l="Severity"><Sev s={i.severity} /></td><td data-l="Status"><Status s={i.status} /></td>{device && <td data-l="Device"><DeviceLink d={i.device} /></td>}<td data-l="Owner">{i.owner?.name ?? <span className="muted">Unassigned</span>}</td><td data-l="Detected" className="nowrap"><At t={i.detected_at} f={stamp} /></td><td data-l="Duration" className="nowrap num">{between(i.started_at, i.resolved_at)}</td></LinkRow>)}</tbody></table></div>;
}

export function InvestigationTable({ items }: { items: Investigation[] }) {
  return <div className="scroll"><table className="stackable"><thead><tr><th>Investigation</th><th>Status</th><th>Leading cause</th><th>Device</th><th>Incident</th><th>Requested</th></tr></thead><tbody>
    {items.map((v) => <LinkRow key={v.id} to={`/app/investigations/${v.id}`}><td><Link className="main" to={`/app/investigations/${v.id}`}>{v.question}</Link><div className="muted small"><span className="mono">{v.ref}</span>, {v.engine.label ?? "engine not started"}</div></td>
      <td data-l="Status"><InvStatus v={v} /></td><td data-l="Leading cause">{v.top_cause ?? <span className="muted">{v.conclusion === "insufficient_evidence" ? "Evidence insufficient" : "None yet"}</span>}</td><td data-l="Device"><DeviceLink d={v.device} /></td><td data-l="Incident">{v.incident ? <Link to={`/app/incidents/${v.incident.id}`}>{v.incident.ref}</Link> : <span className="muted">Ad hoc</span>}</td><td data-l="Requested" className="nowrap"><Ago t={v.created_at} /><div className="muted small">{v.requested_by}</div></td></LinkRow>)}</tbody></table></div>;
}
export const INV_LABEL: Record<string, string> = { queued: "Queued", collecting: "Collecting evidence", analyzing: "Analyzing events", reporting: "Preparing report", completed: "Completed", failed: "Failed" };
export const InvStatus = ({ v }: { v: { status: string } }) => <Status s={["collecting", "analyzing", "reporting"].includes(v.status) ? "running" : v.status} label={INV_LABEL[v.status]} />;

const OUTCOME: Record<string, string> = { eased: "The trend eased before the limit.", stopped: "The machine stopped or restarted first.", not_watched: "Readings or this rule stopped, so the forecast ended." };
/** How an early warning turned out, once it is over. */
export function outcome(a: Alert) {
  const o = (a.observed as unknown as Forecast).outcome;
  if (a.kind !== "forecast" || a.state === "active" || !o) return null;
  return o === "reached" ? `The limit was reached ${between(a.detected_at, a.cleared_at)} after this warning.` : OUTCOME[o];
}

export function AlertTable({ items, device = true, incident = true }: { items: Alert[]; device?: boolean; incident?: boolean }) {
  return <div className="scroll"><table className="stackable"><thead><tr><th>Condition</th><th>Severity</th><th>State</th>{device && <th>Device</th>}{incident && <th>Incident</th>}<th>Started</th></tr></thead><tbody>
    {items.map((a) => <tr key={a.id}><td><b style={{ fontWeight: 600 }}>{a.rule_name}</b><div className="muted">{a.summary}{a.occurrences > 1 && ` Seen ${a.occurrences} times.`}</div>{outcome(a) && <div className="small">{outcome(a)}</div>}</td><td data-l="Severity"><Sev s={a.severity} /></td><td data-l="State">{a.state === "active" ? <Status s="open" label="Active" /> : <Status s="resolved" label="Cleared" />}</td>{device && <td data-l="Device"><DeviceLink d={a.device} /></td>}{incident && <td data-l="Incident" className="nowrap">{a.incident ? <Link to={`/app/incidents/${a.incident.id}`}>{a.incident.ref}</Link> : <span className="muted">None</span>}</td>}<td data-l="Started" className="nowrap"><At t={a.started_at} f={stamp} /></td></tr>)}</tbody></table></div>;
}

export function EventTable({ items, device = true }: { items: EventRow[]; device?: boolean }) {
  return <div className="scroll"><table className="stackable"><thead><tr><th>Time</th><th>Severity</th>{device && <th>Device</th>}<th>Message</th><th>Type</th><th>Incident</th></tr></thead><tbody>
    {items.map((e) => <tr key={e.id}><td className="nowrap num" data-l="Time"><At t={e.ts} f={stamp} /></td><td data-l="Severity"><Sev s={e.severity} /></td>{device && <td data-l="Device"><DeviceLink d={e.device} /></td>}<td data-l="Message"><div><EventLink id={e.id} className="ev">{e.message}</EventLink>{e.code && <div className="mono muted small">{e.code}</div>}</div></td><td data-l="Type" className="muted">{e.event_type}</td><td data-l="Incident" className="nowrap">{e.incident && <Link to={`/app/incidents/${e.incident.id}`}>{e.incident.ref}</Link>}</td></tr>)}</tbody></table></div>;
}

const CHANNEL: Record<string, string> = { in_app: "In-app inbox", webhook: "Webhook", email: "Email", whatsapp: "WhatsApp" };
export function DeliveryTable({ items, onRetry }: { items: Delivery[]; onRetry?(d: Delivery): void }) {
  return <div className="scroll"><table className="stackable"><thead><tr><th>Notification</th><th>Channel</th><th>Recipient</th><th>Status</th><th>Attempts</th><th>Last update</th>{onRetry && <th><span className="sr">Actions</span></th>}</tr></thead><tbody>
    {items.map((d) => <tr key={d.id}><td><Link className="main" to={d.notification.link}>{d.notification.title}</Link><div className="muted small">{d.notification.rule_name}</div></td><td data-l="Channel">{CHANNEL[d.channel] ?? d.channel}</td><td data-l="Recipient" style={{ overflowWrap: "anywhere" }}>{d.target}</td><td data-l="Status"><div><Status s={d.status} label={d.channel === "whatsapp" && d.status === "delivered" ? "Sent" : undefined} />{d.status !== "delivered" && d.detail && <div className="muted small">{d.detail}</div>}{d.status === "retrying" && d.next_attempt_at && <div className="muted small">Next try {stamp(d.next_attempt_at)}</div>}{d.channel === "in_app" && d.status === "delivered" && <div className="muted small">{d.read_at ? "Read" : "Not read yet"}</div>}</div></td><td data-l="Attempts" className="num">{d.attempts}</td><td data-l="Last update" className="nowrap"><Ago t={d.delivered_at ?? d.created_at} /></td>{onRetry && <td>{d.status === "failed" && d.channel !== "in_app" && <button className="btn sm" onClick={() => onRetry(d)}>Send again</button>}</td>}</tr>)}</tbody></table></div>;
}
export { SimTag };
