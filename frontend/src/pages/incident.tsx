import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, qs, useAction, useApi } from "../lib/api";
import { useSession } from "../lib/session";
import { between, cap, clock, day, KIND, stamp, VERIFICATION } from "../lib/format";
import type { IncidentDetail, Member, Rule, Telemetry } from "../lib/types";
import { HoverSync, TimeSeries } from "../components/chart";
import { Ago, At, Confirm, Dialog, Empty, Field, Note, PageHead, Panel, Query, Sev, SevIcon, SimTag, Status, toast } from "../components/ui";
import { AlertTable, DeliveryTable, INV_LABEL, InvStatus } from "../components/rows";
import { EventLink } from "../components/event-drawer";
import { Confidence, CONCLUSION, EngineNote } from "../components/findings";
import { AskDialog } from "./investigations";
import { limitsFor } from "./monitoring";

interface Entry { ts: string; sev?: string; color?: string; body: ReactNode; who?: string }

export default function IncidentPage() {
  const { id } = useParams();
  const { can, me } = useSession();
  const nav = useNavigate();
  const q = useApi<IncidentDetail>(`/incidents/${id}`, { every: 4000 });
  const members = useApi<Member[]>("/members");
  const [dlg, setDlg] = useState<"" | "resolve" | "reopen" | "ask">("");
  const act = useAction(({ path, body }: { path: string; body?: object; msg: string }) => api<{ id?: string }>(`/incidents/${id}/${path}`, { method: "POST", body: body ?? {} }), (r, v) => { toast(v.msg); setDlg(""); if (v.path === "report" && r?.id) nav(`/app/reports/${r.id}`); });
  return <Query q={q} rows={10}>{(i) => {
    const op = can("operator"), inv = i.investigations[0], f = inv?.findings, report = i.reports[0];
    return <><PageHead title={i.title} crumbs={[["Incidents", "/app/incidents"]]} sub={<span className="row wrap" style={{ gap: "4px 14px" }}><span className="mono">{i.ref}</span><Sev s={i.severity} solid /><Status s={i.status} /><span>{VERIFICATION[i.verification]}</span>{i.device.simulated && <SimTag />}</span>}>
      {op && i.status === "open" && <button className="btn primary" disabled={act.isPending} onClick={() => act.mutate({ path: "acknowledge", msg: `${i.ref} acknowledged` })}>Acknowledge</button>}
      {op && i.status !== "resolved" && <button className={`btn ${i.status === "acknowledged" ? "primary" : ""}`} onClick={() => setDlg("resolve")}>Resolve</button>}
      {op && i.status === "resolved" && <button className="btn" onClick={() => setDlg("reopen")}>Reopen</button>}
      {op && <button className="btn" disabled={inv && !["completed", "failed"].includes(inv.status)} onClick={() => setDlg("ask")}>Investigate again</button>}
      {report && <Link className="btn" to={`/app/reports/${report.id}`}>Open report</Link>}{op && !report && inv?.status !== "completed" && <button className="btn" onClick={() => act.mutate({ path: "report", msg: "Report generated" })}>Generate report</button>}</PageHead>
      {act.error && !dlg && <Note tone="bad">{act.error.message}</Note>}
      {i.status === "resolved" && <Note tone="ok"><b>Resolved <At t={i.resolved_at!} f={stamp} />.</b> {i.confirmed_cause ? <>Confirmed cause: {i.confirmed_cause}. </> : "Root cause was not confirmed. "}{i.resolution_note}</Note>}
      {i.escalation_level > 0 && i.status === "open" && <Note tone="warn">Escalated because nobody acknowledged it in time.</Note>}
      <div className="cols"><div className="stack">
        <Panel title="What happened" actions={inv && <Link className="small" to={`/app/investigations/${inv.id}`}>Open investigation {inv.ref}</Link>} pad>
          {!inv ? <Empty title="Not investigated yet">{op ? "Start an investigation to have the evidence collected and analyzed." : "An operator can start one."}</Empty> : f ? <div className="stack">
            {f.immediate_explanation && <p style={{ fontSize: 16.5, lineHeight: 1.45 }}>{f.immediate_explanation.statement}</p>}
            {f.causes.length ? <div><h3 style={{ marginBottom: 6 }}>Possible causes</h3><ul className="claims">{f.causes.slice(0, 3).map((c) => <li key={c.title} className="row between top wrap"><div className="grow" style={{ flexBasis: 260 }}><b style={{ fontWeight: 600 }}>{c.title}</b><div className="muted">{c.explanation}</div></div><Confidence c={c.confidence} /></li>)}</ul></div> : <Note tone="warn">{f.summary}</Note>}
            <div><h3 style={{ marginBottom: 6 }}>Check first</h3><ol className="claims">{f.actions.filter((a) => a.kind === "verify").slice(0, 3).map((a) => <li key={a.step}>{a.step}</li>)}</ol></div>
            <div className="row between wrap"><b style={{ fontWeight: 600 }}>{i.confirmed_cause ? "Root cause confirmed by a person" : i.verification === "false_alarm" ? "Marked as a false alarm" : f.causes.length ? "Root cause not yet confirmed" : CONCLUSION[f.conclusion]}</b><EngineNote e={inv.engine} /></div>
          </div> : inv.status === "failed" ? <Note tone="bad">The investigation failed: {inv.error}</Note> : <div role="status" className="row"><InvStatus v={inv} /><span className="muted">{inv.status === "queued" ? "Waiting a few seconds so that readings just after the failure are included." : `${INV_LABEL[inv.status]}…`}</span></div>}
        </Panel>
        <Signals i={i} />
        <Panel title="Timeline" pad><TimelineView entries={buildTimeline(i)} /></Panel>
        {op && <NoteForm id={i.id} />}
        {i.alerts.length > 0 && <Panel title="Grouped alerts"><AlertTable items={i.alerts} device={false} incident={false} /></Panel>}
        <Panel title="Notifications sent">{i.deliveries.length ? <DeliveryTable items={i.deliveries} /> : <Empty title="No notification was sent for this incident">No notification rule matched its severity, site and type.</Empty>}</Panel>
      </div>
      <div className="stack"><Panel title="Details" pad><dl className="kv">
        <dt>Device</dt><dd><Link to={`/app/devices/${i.device.id}`}>{i.device.external_id} {i.device.name}</Link></dd><dt>Device status</dt><dd><Status s={i.device_status} /></dd><dt>Site</dt><dd>{i.device.site}</dd><dt>Criticality</dt><dd>{cap(i.criticality)}</dd>{i.impact_note && <><dt>Impact</dt><dd>{i.impact_note}</dd></>}
        <dt>Detected by</dt><dd>{KIND[i.kind] ?? i.kind}</dd><dt>Started</dt><dd><At t={i.started_at} /></dd><dt>Detected</dt><dd><At t={i.detected_at} /></dd><dt>Duration</dt><dd>{between(i.started_at, i.resolved_at)}</dd>
        <dt>Acknowledged</dt><dd>{i.acknowledged_at ? <>{i.acknowledged_by}, <Ago t={i.acknowledged_at} /></> : "Not yet"}</dd>
        <dt><label htmlFor="owner">Owner</label></dt><dd>{op ? <select id="owner" className="select" value={i.owner?.id ?? ""} disabled={act.isPending} onChange={(e) => act.mutate({ path: "assign", body: { user_id: e.target.value || null }, msg: "Owner updated" })}><option value="">Unassigned</option>{(members.data ?? []).filter((m) => m.is_active && m.role !== "viewer").map((m) => <option key={m.user_id} value={m.user_id}>{m.name}{m.user_id === me.id ? " (you)" : ""}</option>)}</select> : i.owner?.name ?? "Unassigned"}</dd></dl></Panel>
        <Panel title="Reports">{i.reports.length ? <ul className="list">{i.reports.map((r) => <li key={r.id}><Link to={`/app/reports/${r.id}`}>{r.ref}</Link> <span className="muted">by {r.generated_by}, <Ago t={r.created_at} /></span></li>)}</ul> : <Empty title="No report yet">One is generated when an investigation completes.</Empty>}</Panel>
        {i.investigations.length > 1 && <Panel title="Earlier investigations"><ul className="list">{i.investigations.slice(1).map((v) => <li key={v.id}><Link to={`/app/investigations/${v.id}`}>{v.ref}</Link> <span className="muted">{v.question}</span></li>)}</ul></Panel>}</div></div>
      {dlg === "resolve" && <ResolveDialog i={i} busy={act.isPending} error={act.error?.message} onClose={() => { act.reset(); setDlg(""); }} onSave={(b) => act.mutate({ path: "resolve", body: b, msg: `${i.ref} resolved` })} />}
      {dlg === "reopen" && <Confirm title={`Reopen ${i.ref}?`} action="Reopen incident" busy={act.isPending} error={act.error?.message} onConfirm={() => act.mutate({ path: "reopen", msg: `${i.ref} reopened` })} onClose={() => setDlg("")}>It returns to the active list. The earlier resolution stays in the timeline.</Confirm>}
      {dlg === "ask" && <AskDialog incident={i} onClose={() => setDlg("")} />}
    </>; }}</Query>;
}

function Signals({ i }: { i: IncidentDetail }) {
  const anchor = +new Date(i.started_at), start = new Date(anchor - 10 * 60000).toISOString(), stop = Math.min(Date.now(), anchor + 10 * 60000);
  const [end] = useState(() => new Date(stop).toISOString());
  const live = Date.now() - anchor < 10 * 60000;
  const q = useApi<Telemetry>(`/devices/${i.device.id}/telemetry${qs({ start, end: live ? undefined : end, points: 300 })}`, { every: live && 5000 });
  const rules = useApi<Rule[]>("/rules");
  const marks = i.evidence.filter((e) => e.kind === "event").map((e) => ({ t: +new Date(e.ts), severity: String(e.snapshot.severity ?? "error"), label: e.summary }));
  return <Panel title="Signals around the failure" actions={<Link className="small" to={`/app/devices/${i.device.id}${qs({ range: "custom", start, end })}`}>Open full history</Link>} pad><Query q={q}>{(t) => { const ms = i.metrics.filter((m) => t.series[m.metric]?.length); return ms.length ? <HoverSync><div className="charts">{ms.map((m) => <TimeSeries key={m.metric} height={128} title={m.label} unit={m.role === "state" ? "" : m.unit} state={m.role === "state"} points={t.series[m.metric]} start={t.start} end={t.end} step={t.step_ms} marks={marks} limits={limitsFor(i.device, m.metric, rules.data ?? [])} />)}</div></HoverSync> : <Empty title="No readings around this time">The device sent no telemetry in the 10 minutes before or after.</Empty>; }}</Query></Panel>;
}

function buildTimeline(i: IncidentDetail): Entry[] {
  // Alerts appear once, from the evidence, so the activity log's copy of them is left out.
  const out: Entry[] = i.evidence.map((e) => ({ ts: e.ts, sev: String(e.snapshot.severity ?? "info"), who: e.kind === "event" ? "Device" : "Detection", body: e.kind === "event" ? <EventLink id={e.ref_id}>{e.summary}</EventLink> : <>{e.summary}{e.snapshot.rule ? <span className="muted"> Rule: {String(e.snapshot.rule)}.</span> : null}</> }));
  for (const a of i.activity) if (a.kind !== "alert") out.push({ ts: a.ts, who: a.actor, color: "var(--accent)", body: a.kind === "investigation" && a.ref ? <Link to={`/app/investigations/${a.ref}`}>{a.text}</Link> : a.kind === "report" && a.ref ? <Link to={`/app/reports/${a.ref}`}>{a.text}</Link> : <span className="pre">{a.text}</span> });
  return out.sort((a, b) => +new Date(a.ts) - +new Date(b.ts));
}
export function TimelineView({ entries }: { entries: Entry[] }) {
  let last = "";
  return <ol className="tl">{entries.map((e, n) => { const d = day(e.ts), head = d !== last; last = d; return <li key={n}><span className="t">{head && <span style={{ display: "block", fontWeight: 600, color: "var(--ink)" }}>{d}</span>}<time dateTime={e.ts}>{clock(e.ts)}</time></span><span className="m">{e.sev ? <span className={`sev ${e.sev}`} style={{ marginTop: head ? 18 : 0 }}><SevIcon s={e.sev} /></span> : <i style={{ borderColor: e.color, marginTop: head ? 19 : 1 }} />}</span><div style={{ paddingTop: head ? 18 : 0 }}><span className="muted small">{e.who}</span><br />{e.body}</div></li>; })}</ol>;
}

function NoteForm({ id }: { id: string }) {
  const [text, setText] = useState("");
  const add = useAction(() => api(`/incidents/${id}/notes`, { method: "POST", body: { text } }), () => { setText(""); toast("Note added"); });
  return <form className="panel" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}><div className="body form" style={{ gap: 10 }}><Field label="Add a note" error={add.error?.message}>{(x) => <textarea id={x} className="textarea" style={{ minHeight: 62 }} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} placeholder="What you saw or did on site" />}</Field><div><button className="btn" disabled={!text.trim() || add.isPending}>{add.isPending ? "Adding…" : "Add note"}</button></div></div></form>;
}

function ResolveDialog({ i, onSave, onClose, busy, error }: { i: IncidentDetail; onSave(b: object): void; onClose(): void; busy: boolean; error?: string }) {
  const [v, setV] = useState("verified"), [cause, setCause] = useState(""), [note, setNote] = useState("");
  const causes = i.investigations[0]?.findings?.causes ?? [];
  return <Dialog title={`Resolve ${i.ref}`} onClose={onClose} onSubmit={() => onSave({ verification: v, confirmed_cause: v === "verified" ? cause : "", note })} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy || !note.trim() || (v === "verified" && !cause.trim())}>{busy ? "Resolving…" : "Resolve incident"}</button></>}>
    <div className="form"><fieldset style={{ border: 0, padding: 0, margin: 0 }} className="stack tight"><legend style={{ fontWeight: 600, fontSize: 12.5, marginBottom: 6, padding: 0 }}>What did you find?</legend>{[["verified", "The cause was confirmed on site"], ["suspected", "Fixed or cleared, but the cause was not confirmed"], ["false_alarm", "False alarm, nothing was wrong"]].map(([k, l]) => <label key={k} className="check"><input type="radio" name="v" checked={v === k} onChange={() => setV(k)} />{l}</label>)}</fieldset>
      {v === "verified" && <Field label="Confirmed cause" hint={causes.length > 0 && <>Suggested by the investigation: {causes.map((c) => <button type="button" key={c.title} className="btn sm" style={{ margin: "2px 4px 2px 0" }} onClick={() => setCause(c.title)}>{c.title}</button>)}</>}>{(id) => <input id={id} className="input" required maxLength={2000} value={cause} onChange={(e) => setCause(e.target.value)} />}</Field>}
      <Field label="Resolution" hint="What was done. Future investigations of this device can refer to it.">{(id) => <textarea id={id} className="textarea" required maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>{error && <Note tone="bad">{error}</Note>}</div></Dialog>;
}
