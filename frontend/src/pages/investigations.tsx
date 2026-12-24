import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, qs, useAction, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import type { Device, Incident, Investigation, OrgSettings, Page } from "../lib/types";
import { Dialog, Empty, Field, Note, PageHead, Pager, Panel, Query } from "../components/ui";
import { InvestigationTable } from "../components/rows";

export default function Investigations() {
  const { site, can } = useSession();
  const [f, set] = useFilters();
  const [ask, setAsk] = useState(false);
  const offset = +f("offset") || 0;
  const q = useApi<Page<Investigation>>(`/investigations${qs({ status: f("status"), site_id: site, limit: 25, offset })}`, { every: 4000 });
  const settings = useApi<OrgSettings>("/settings");
  const none = settings.data?.ai.provider === "none";
  return <><PageHead title="AI Investigations" sub="Evidence is collected from the original records, analyzed, and written up with its sources. Investigations only read data.">{can("operator") && <button className="btn primary" onClick={() => setAsk(true)}>New investigation</button>}</PageHead>
    {none && <Note>No AI model is connected, so investigations use built-in diagnostic rules.{can("admin") && <> <Link to="/app/settings/ai">Connect a model</Link> to have a language model weigh the same evidence.</>}</Note>}
    <div className="filters"><div className="seg" role="group" aria-label="Investigation status">{[["", "All"], ["running", "Running"], ["completed", "Completed"], ["failed", "Failed"]].map(([v, l]) => <button key={v} aria-pressed={f("status") === v} onClick={() => set("status", v)}>{l}</button>)}</div></div>
    <Panel><Query q={q} empty={(d) => !d.items.length && <Empty title={f("status") ? "None with this status" : "No investigations yet"}>One starts automatically when a serious incident opens. You can also ask about any device and time range.</Empty>}>{(d) => <><InvestigationTable items={d.items} /><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel>
    {ask && <AskDialog onClose={() => setAsk(false)} />}</>;
}

const local = (d: Date) => new Date(+d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
export function AskDialog({ deviceId, incident, start, end, onClose }: { deviceId?: string; incident?: Incident; start?: string; end?: string; onClose(): void }) {
  const nav = useNavigate();
  const devices = useApi<Page<Device>>(incident ? null : "/devices?limit=500");
  const [dev, setDev] = useState(deviceId ?? ""), [q, setQ] = useState(incident ? "" : "What changed, and why?");
  const [a, setA] = useState(local(start ? new Date(start) : new Date(Date.now() - 3600000))), [b, setB] = useState(local(end ? new Date(end) : new Date()));
  const run = useAction(() => api<{ id: string }>("/investigations", { method: "POST", body: incident ? { incident_id: incident.id, question: q } : { device_id: dev, question: q, start: new Date(a).toISOString(), end: new Date(b).toISOString() } }), (r) => { onClose(); nav(`/app/investigations/${r.id}`); });
  const bad = !incident && new Date(b) <= new Date(a) ? "The end must be after the start." : "";
  return <Dialog title={incident ? `Investigate ${incident.ref} again` : "New investigation"} onClose={onClose} onSubmit={() => run.mutate()} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={run.isPending || !!bad || (!incident && !dev)}>{run.isPending ? "Starting…" : "Start investigation"}</button></>}>
    <div className="form two">{!incident && <Field wide label="Device or system">{(id) => <select id={id} className="select" required value={dev} onChange={(e) => setDev(e.target.value)}><option value="">Choose a device</option>{(devices.data?.items ?? []).map((d) => <option key={d.id} value={d.id}>{d.external_id} {d.name}</option>)}</select>}</Field>}
      <Field wide label="Question" hint={incident ? "Optional. New readings and events since the last investigation are included." : undefined}>{(id) => <textarea id={id} className="textarea" style={{ minHeight: 60 }} required={!incident} maxLength={500} value={q} onChange={(e) => setQ(e.target.value)} placeholder={incident ? "Why did this happen?" : undefined} />}</Field>
      {!incident && <><Field label="From">{(id) => <input id={id} className="input" type="datetime-local" required value={a} onChange={(e) => setA(e.target.value)} />}</Field><Field label="To" error={bad}>{(id) => <input id={id} className="input" type="datetime-local" required value={b} onChange={(e) => setB(e.target.value)} />}</Field></>}
      {run.error && <div className="wide"><Note tone="bad">{run.error.message}</Note></div>}</div></Dialog>;
}
