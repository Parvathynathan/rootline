import { useState } from "react";
import { Copy } from "lucide-react";
import { api, useAction, useApi } from "../lib/api";
import type { ConnectorInfo, IntegrationDetail } from "../lib/types";
import { cap } from "../lib/format";
import { Dialog, Field, Note, Query, toast } from "./ui";
import { Caps } from "../pages/device";

export function TokenBox({ token }: { token: string }) {
  return <div className="stack tight"><Note tone="warn">Copy this token now. Only a hash is stored, so it cannot be shown again.</Note><div className="row"><code className="mono panel grow" style={{ padding: "8px 10px", overflowWrap: "anywhere" }}>{token}</code><button type="button" className="btn" onClick={async () => { try { await navigator.clipboard.writeText(token); toast("Token copied"); } catch { toast("Your browser blocked copying. Select the token and copy it by hand.", true); } }}><Copy size={14} />Copy</button></div>
    <p className="muted small">The gateway sends it as a bearer token to <span className="mono">{location.origin}/api/ingest</span>. It allows sending data for this integration only.</p></div>;
}

export function IntegrationForm({ existing, onClose, onCreated }: { existing?: IntegrationDetail; onClose(): void; onCreated?(id: string): void }) {
  const cs = useApi<ConnectorInfo[]>("/connectors");
  const [type, setType] = useState(existing?.connector_type ?? "");
  const [name, setName] = useState(existing?.name ?? ""), [cfg, setCfg] = useState<Record<string, unknown>>(existing?.config ?? {}), [sec, setSec] = useState<Record<string, string>>({}), [poll, setPoll] = useState(existing?.poll_interval_s ?? 5);
  const [done, setDone] = useState<{ id: string; token: string | null } | null>(null);
  const c = cs.data?.find((x) => x.type === type);
  const save = useAction(async () => {
    const config = Object.fromEntries(Object.entries(cfg).filter(([, v]) => v !== ""));
    const secrets = Object.fromEntries(Object.entries(sec).filter(([, v]) => v));
    const body = { name, config, poll_interval_s: Number(poll), ...(!existing && { connector_type: type }), ...((!existing || Object.keys(secrets).length) && { secrets }) };
    return api<{ id: string; token: string | null }>(existing ? `/integrations/${existing.id}` : "/integrations", { method: existing ? "PATCH" : "POST", body });
  }, (r) => { if (existing) { toast("Integration saved"); onClose(); } else if (r.token) setDone(r); else { toast("Integration added. The connector is starting."); onCreated?.(r.id); } });
  if (done) return <Dialog title="Gateway token" onClose={() => onCreated?.(done.id)} footer={<button className="btn primary" onClick={() => onCreated?.(done.id)}>Done</button>}><TokenBox token={done.token!} /></Dialog>;
  if (!c) return <Dialog wide title="Add integration" onClose={onClose}><div className="stack"><p className="muted">Choose how the platform reaches your equipment. What each connector can and cannot collect is listed below it.</p><Query q={cs}>{(d) => <ul className="list panel">{d.map((x) => <li key={x.type} className="row top"><div className="grow"><b>{x.label}</b><p>{x.description}</p><p className="muted small"><Caps c={x.capabilities} /></p></div><button className="btn sm" onClick={() => setType(x.type)}>Choose</button></li>)}</ul>}</Query><p className="muted small">Your protocol is not listed? Connectors implement a small published interface, described in docs/connectors.md, and vendor-specific ones can be added there.</p></div></Dialog>;
  return <Dialog wide title={existing ? `Edit ${existing.name}` : `Add ${c.label} integration`} onClose={onClose} onSubmit={() => save.mutate()} footer={<>{!existing && <button type="button" className="btn ghost" onClick={() => setType("")}>Back</button>}<button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Saving…" : existing ? "Save integration" : "Add integration"}</button></>}>
    <div className="form two"><Field label="Name" wide>{(id) => <input id={id} className="input" required value={name} onChange={(e) => setName(e.target.value)} placeholder={`${c.label}, line 2`} />}</Field>
      {Object.entries(c.schema.properties).map(([k, s]) => s.type === "boolean" ? <label key={k} className="check" style={{ alignSelf: "end", minHeight: 32, alignItems: "center" }}><input type="checkbox" checked={Boolean(cfg[k] ?? s.default)} onChange={(e) => setCfg({ ...cfg, [k]: e.target.checked })} />{s.title}</label> : <Field key={k} label={s.title ?? cap(k)} hint={s.description}>{(id) => <input id={id} className={`input ${s.type === "string" ? "mono" : ""}`} type={s.type === "string" ? "text" : "number"} step="any" required={c.schema.required?.includes(k)} value={String(cfg[k] ?? (s.type === "string" ? "" : s.default ?? ""))} onChange={(e) => setCfg({ ...cfg, [k]: s.type === "string" || e.target.value === "" ? e.target.value : Number(e.target.value) })} />}</Field>)}
      {c.secret_fields.map((k) => <Field key={k} label={k === "auth_value" ? "Auth header value" : cap(k)} hint={existing?.has_secrets ? "A value is stored. Leave empty to keep it, or enter a new one to rotate it." : "Encrypted when stored and never shown again."}>{(id) => <input id={id} className="input" type="password" autoComplete="new-password" value={sec[k] ?? ""} onChange={(e) => setSec({ ...sec, [k]: e.target.value })} />}</Field>)}
      {c.mode !== "push" && <Field label="Poll every (seconds)" hint={c.type === "mqtt" ? "How often received messages are written." : undefined}>{(id) => <input id={id} className="input" type="number" min={1} max={3600} required value={poll} onChange={(e) => setPoll(+e.target.value)} />}</Field>}
      {save.error && <div className="wide"><Note tone="bad">{save.error.message}</Note></div>}</div></Dialog>;
}
