import { useState } from "react";
import { Link, useParams } from "react-router";
import { Download, Printer } from "lucide-react";
import { currentOrg, useApi } from "../lib/api";
import { cap, clock, full, VERIFICATION, zone } from "../lib/format";
import type { ReportDetail } from "../lib/types";
import { Empty, Note, PageHead, Panel, Query, Sev, SimTag, toast } from "../components/ui";
import { DeliveryTable } from "../components/rows";
import { CauseList, Cites, CONCLUSION, ClaimText, EngineNote } from "../components/findings";
import { ManualQuotes } from "../components/manuals";
import { EventLink } from "../components/event-drawer";

export default function ReportPage() {
  const { id } = useParams();
  const q = useApi<ReportDetail>(`/reports/${id}`, { every: 15000 });
  const [busy, setBusy] = useState(false), [on, setOn] = useState<string | null>(null);
  const pdf = async (ref: string) => {
    setBusy(true);
    try {
      const r = await fetch(`/api/reports/${id}/pdf`, { headers: { "X-Org-Id": currentOrg() } });
      if (!r.ok) throw new Error(`The server returned an error (${r.status}).`);
      const url = URL.createObjectURL(await r.blob()), a = document.createElement("a");
      a.href = url; a.download = `${ref}.pdf`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) { toast(`The PDF could not be created. ${(e as Error).message}`, true); } finally { setBusy(false); }
  };
  return <Query q={q} rows={12}>{(r) => { const c = r.content, i = c.incident, inv = c.investigation, f = inv?.findings, conf = i.confirmed_cause; return <Cites value={{ on, title: (k) => c.evidence.find((e) => e.key === k)?.title ?? "", go: (k) => { setOn(k); document.getElementById(`ev-${k}`)?.scrollIntoView({ block: "center" }); } }}>
    <PageHead title={r.ref} crumbs={[["Reports", "/app/reports"]]} sub={<span className="noprint">Generated {full(r.created_at)} by {r.generated_by}</span>}><button className="btn" onClick={() => window.print()}><Printer size={14} />Print</button><button className="btn primary" disabled={busy} onClick={() => pdf(r.ref)}><Download size={14} />{busy ? "Preparing…" : "Download PDF"}</button></PageHead>
    {(r.current_status !== i.status || r.current_verification !== i.verification) && <Note>This report records what was known when it was generated. The incident is now {r.current_status}, and is recorded as: {VERIFICATION[r.current_verification].toLowerCase()}. <Link to={`/app/incidents/${i.id}`}>Open {i.ref}</Link></Note>}
    <article className="doc"><div className="row wrap between"><span className="mono muted">{i.ref}</span><span className="row"><Sev s={i.severity} solid />{c.device.simulated && <SimTag />}</span></div><h1>{i.title}</h1>
      <dl className="kv"><dt>Device</dt><dd><Link to={`/app/devices/${c.device.id}`}>{c.device.external_id} {c.device.name}</Link></dd><dt>Site</dt><dd>{c.device.site}{c.device.asset_group && `, ${c.device.asset_group}`}</dd><dt>Failure started</dt><dd className="num">{full(i.started_at)}</dd><dt>Detected</dt><dd className="num">{full(i.detected_at)}</dd><dt>Status</dt><dd>{cap(i.status)}</dd><dt>Root cause</dt><dd><b>{conf || (i.verification === "false_alarm" ? "False alarm" : "Not yet confirmed")}</b></dd></dl>
      {f ? <><h2>Summary</h2><p>{f.immediate_explanation?.statement} {f.summary}</p>{c.impact && <><h2>Impact</h2><p>{c.impact}</p></>}
        <h2>Observed facts</h2><ul className="claims">{f.observed_facts.map((x, n) => <li key={n}><ClaimText c={x} /></li>)}</ul>
        <h2>{f.causes.length ? "Probable causes" : "Cause"}</h2>{f.causes.length ? <><p className="muted" style={{ marginBottom: 12 }}>{CONCLUSION[f.conclusion]}. These are hypotheses ranked by how well the evidence fits.</p><CauseList causes={f.causes} /></> : <p>The collected evidence does not support a cause.</p>}
        {!!c.manual?.length && <><h2>What the manual says</h2><ManualQuotes items={c.manual} /></>}
        <h2>Unknowns</h2><ul className="claims">{f.unknowns.map((u) => <li key={u}>{u}</li>)}</ul>
        <h2>Recommended next steps</h2><ol className="claims">{f.actions.map((a, n) => <li key={n}><b style={{ fontWeight: 600 }}>{n + 1}. {a.step}</b> <span className="muted">{a.rationale}</span></li>)}</ol></> : <><h2>Summary</h2><p>This report was generated before an investigation completed, so it lists the recorded timeline and evidence without an analysis.</p>{c.impact && <><h2>Impact</h2><p>{c.impact}</p></>}</>}
      <h2>Timeline</h2><div className="scroll"><table><thead><tr><th>Time ({zone})</th><th>Source</th><th>Event</th></tr></thead><tbody>{c.timeline.map((t, n) => <tr key={n}><td className="num nowrap">{clock(t.ts)}</td><td className="nowrap">{t.source}</td><td>{t.text}</td></tr>)}</tbody></table></div>
      {c.evidence.length > 0 && <><h2>Evidence</h2><div className="scroll"><table><thead><tr><th>Ref</th><th>Time</th><th>Record</th></tr></thead><tbody>{c.evidence.map((e) => <tr key={e.key} id={`ev-${e.key}`} className={on === e.key ? "sel" : ""}><td className="mono">{e.key}</td><td className="num nowrap">{e.ts ? (e.kind === "history" ? full(e.ts) : clock(e.ts)) : ""}</td><td>{e.kind === "event" && e.ref_id ? <EventLink id={e.ref_id}>{e.title}</EventLink> : e.title}</td></tr>)}</tbody></table></div></>}
      {i.resolution_note && <><h2>Resolution</h2><p>{i.resolution_note}</p></>}
      {inv && <div style={{ marginTop: 28, paddingTop: 12, borderTop: "1px solid var(--line)" }}><EngineNote e={inv.engine} /><p className="muted small">Investigation {inv.ref}, evidence window {full(inv.window[0])} to {clock(inv.window[1])}. Recommendations are advisory. No command was sent to equipment.</p></div>}</article>
    <div className="noprint" style={{ maxWidth: 900 }}><Panel title="Delivery status">{r.deliveries.length ? <DeliveryTable items={r.deliveries} /> : <Empty title="This report was not sent to anyone">No notification rule matched when it was generated.</Empty>}</Panel></div>
  </Cites>; }}</Query>;
}
