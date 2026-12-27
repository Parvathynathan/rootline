import { useState, type ReactNode } from "react";
import { NavLink, useParams } from "react-router";
import { api, qs, useAction, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import { cap, full, zone } from "../lib/format";
import type { Member, OrgSettings, Page, Role, Severity, Site } from "../lib/types";
import { Confirm, Dialog, Empty, Field, Note, PageHead, Pager, Panel, Query, SearchBox, toast } from "../components/ui";

const SEVS: Severity[] = ["info", "warning", "high", "critical"];
export default function Settings() {
  const { tab } = useParams();
  const { can } = useSession();
  const tabs: [string, string][] = [["organization", "Organization"], ["members", "People"], ["sites", "Sites"], ["ai", "AI model"], ...(can("admin") ? [["audit", "Audit log"] as [string, string]] : []), ["profile", "Your profile"]];
  return <><PageHead title="Settings" /><nav className="tabs" aria-label="Settings sections">{tabs.map(([t, l]) => <NavLink key={t} to={`/app/settings/${t}`}>{l}</NavLink>)}</nav>
    {tab === "members" ? <Members /> : tab === "sites" ? <Sites /> : tab === "ai" ? <Loaded>{(s) => <AI s={s} />}</Loaded> : tab === "audit" ? <Audit /> : tab === "profile" ? <Profile /> : <Loaded>{(s) => <Organization s={s} />}</Loaded>}</>;
}
function Loaded({ children }: { children: (s: OrgSettings) => ReactNode }) { const q = useApi<OrgSettings>("/settings"); return <Query q={q}>{children}</Query>; }
const AdminOnly = () => <Note>Only administrators can change these settings.</Note>;

function Organization({ s }: { s: OrgSettings }) {
  const { can } = useSession(), ok = can("admin"), ver = useApi<{ version: string }>("/system");
  const [f, set] = useState({ auto_investigate: s.auto_investigate, auto_investigate_min_severity: s.auto_investigate_min_severity, service_remind_urgent_min: s.service_remind_urgent_min, service_remind_normal_min: s.service_remind_normal_min, retention_telemetry_days: s.retention_telemetry_days, retention_events_days: s.retention_events_days, retention_audit_days: s.retention_audit_days });
  const save = useAction(() => api("/settings", { method: "PUT", body: f }), () => toast("Settings saved"));
  const days = (k: "retention_telemetry_days" | "retention_events_days" | "retention_audit_days", l: string, min: number, hint?: string) => <Field label={l} hint={hint}>{(id) => <input id={id} className="input" type="number" min={min} max={3650} required value={f[k]} onChange={(e) => set({ ...f, [k]: +e.target.value })} />}</Field>;
  return <form className="stack" style={{ maxWidth: 760 }} onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>{!ok && <AdminOnly />}<fieldset disabled={!ok} style={{ border: 0, margin: 0, padding: 0 }} className="stack">
    <Panel title="Investigations" pad><div className="form"><label className="check"><input type="checkbox" checked={f.auto_investigate} onChange={(e) => set({ ...f, auto_investigate: e.target.checked })} />Investigate new incidents automatically</label>{f.auto_investigate && <Field label="For incidents of at least">{(id) => <select id={id} className="select auto" value={f.auto_investigate_min_severity} onChange={(e) => set({ ...f, auto_investigate_min_severity: e.target.value as Severity })}>{SEVS.map((x) => <option key={x} value={x}>{cap(x)}</option>)}</select>}</Field>}</div></Panel>
    <Panel title="Service Desk reminders" pad><div className="form two">{([["service_remind_urgent_min", "Urgent requests, after (minutes)"], ["service_remind_normal_min", "Other requests, after (minutes)"]] as const).map(([k, l]) => <Field key={k} label={l}>{(id) => <input id={id} className="input" type="number" min={1} max={1440} required value={f[k]} onChange={(e) => set({ ...f, [k]: +e.target.value })} />}</Field>)}<p className="muted small wide">Engineers and administrators are reminded up to three times while someone waits for an answer. The person helping is reminded first.</p></div></Panel>
    <Panel title="Retention" pad><div className="form two">{days("retention_telemetry_days", "Telemetry (days)", 1)}{days("retention_events_days", "Logs and events (days)", 1, "Records attached to an incident are kept with it.")}{days("retention_audit_days", "Audit log (days)", 30)}</div></Panel>
    {ver.data && <Panel title="Version" pad><p>{ver.data.version}</p></Panel>}
    <Panel title="Access to equipment" pad><p>Every connector is read-only and there is no way to send a command from this platform. Remediation with approvals is not part of this version.</p></Panel>
    {save.error && <Note tone="bad">{save.error.message}</Note>}{ok && <div><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save settings"}</button></div>}</fieldset></form>;
}

function AI({ s }: { s: OrgSettings }) {
  const { can } = useSession(), ok = can("admin");
  const [f, set] = useState({ provider: s.ai.provider, model: s.ai.model, base_url: s.ai.base_url, api_key: "", timeout_s: s.ai.timeout_s, max_attempts: s.ai.max_attempts });
  const save = useAction(() => api("/settings/ai", { method: "PUT", body: { ...f, api_key: f.api_key || null } }), () => { toast("AI settings saved"); set((x) => ({ ...x, api_key: "" })); });
  const test = useAction(() => api<{ ok?: boolean; detail?: string; seconds?: number }>("/settings/ai/test", { method: "POST" }));
  const dirty = f.provider !== s.ai.provider || f.model !== s.ai.model || f.base_url !== s.ai.base_url || f.timeout_s !== s.ai.timeout_s || f.max_attempts !== s.ai.max_attempts || !!f.api_key;
  return <form className="stack" style={{ maxWidth: 760 }} onSubmit={(e) => { e.preventDefault(); test.reset(); save.mutate(); }}>{!ok && <AdminOnly />}
    <p className="muted" style={{ maxWidth: "72ch" }}>The model receives only the evidence collected for an investigation. It has no tools and cannot reach equipment. Its answer is checked: every statement must cite evidence, and numbers must match it. If the model fails or times out, built-in rules write the report and it says so.</p>
    <fieldset disabled={!ok} style={{ border: 0, margin: 0, padding: 0 }}><Panel title="Provider" pad><div className="form two">
      <Field wide label="Provider">{(id) => <select id={id} className="select" value={f.provider} onChange={(e) => { const p = e.target.value; set({ ...f, provider: p, model: p === s.ai.provider ? s.ai.model : "", base_url: p === "ollama" ? "http://127.0.0.1:11434" : "" }); }}><option value="none">None: use built-in diagnostic rules</option><option value="ollama">Ollama (runs on your own hardware)</option><option value="openai_compatible">OpenAI-compatible endpoint (vLLM, LM Studio and others)</option><option value="anthropic">Anthropic</option></select>}</Field>
      {f.provider !== "none" && <><Field label="Model" hint={f.provider === "ollama" ? "A model already pulled on that server." : f.provider === "anthropic" ? "Leave empty for the default." : undefined}>{(id) => <input id={id} className="input mono" required={f.provider !== "anthropic"} value={f.model} onChange={(e) => set({ ...f, model: e.target.value })} />}</Field>
        {f.provider !== "anthropic" && <Field label="Server address" hint="If this app runs in Docker and the model runs on the same computer, use host.docker.internal instead of localhost.">{(id) => <input id={id} className="input mono" type="url" required value={f.base_url} onChange={(e) => set({ ...f, base_url: e.target.value })} />}</Field>}
        {f.provider !== "ollama" && <Field label="API key" hint={s.ai.has_key ? "A key is stored. Leave empty to keep it." : "Encrypted when stored and never shown again."}>{(id) => <input id={id} className="input" type="password" autoComplete="new-password" value={f.api_key} onChange={(e) => set({ ...f, api_key: e.target.value })} />}</Field>}
        <Field label="Time limit (seconds)" hint="For each attempt. Models on an ordinary PC can need 300 or more.">{(id) => <input id={id} className="input" type="number" min={5} max={600} value={f.timeout_s} onChange={(e) => set({ ...f, timeout_s: +e.target.value })} />}</Field><Field label="Attempts">{(id) => <input id={id} className="input" type="number" min={1} max={4} value={f.max_attempts} onChange={(e) => set({ ...f, max_attempts: +e.target.value })} />}</Field>
        {["anthropic", "openai_compatible"].includes(f.provider) && <div className="wide"><Note tone="warn">Evidence from your logs and telemetry will be sent to this provider. Use Ollama to keep it on your own network.</Note></div>}</>}
    </div></Panel></fieldset>
    {save.error && <Note tone="bad">{save.error.message}</Note>}{test.data && <Note tone={test.data.ok === false ? "bad" : "ok"}>{test.data.detail ?? "The model answered."}</Note>}{test.error && <Note tone="bad"><b>The model did not answer.</b> {test.error.message}</Note>}
    {ok && <div className="row"><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button><button type="button" className="btn" disabled={test.isPending || dirty || s.ai.provider === "none"} title={dirty ? "Save first" : undefined} onClick={() => test.mutate()}>{test.isPending ? "Asking the model…" : "Test model"}</button></div>}</form>;
}

const ROLE_TEXT: Record<Role, string> = { viewer: "Read only", operator: "Acknowledge, investigate and resolve", engineer: "Also manage devices, integrations and rules", admin: "Also manage people and settings" };
function Members() {
  const { can, me } = useSession(), ok = can("admin");
  const q = useApi<Member[]>("/members");
  const [add, setAdd] = useState(false), [del, setDel] = useState<Member | null>(null);
  const role = useAction(({ m, r }: { m: Member; r: Role }) => api(`/members/${m.id}`, { method: "PATCH", body: { role: r } }), () => toast("Role changed"));
  const remove = useAction((m: Member) => api(`/members/${m.id}`, { method: "DELETE" }), () => { toast("Person removed"); setDel(null); });
  return <><div className="row between"><p className="muted">Roles control what each person can do in this organization.</p>{ok && <button className="btn primary" onClick={() => setAdd(true)}>Add person</button>}</div>{role.error && <Note tone="bad">{role.error.message}</Note>}
    <Panel><Query q={q}>{(d) => <div className="scroll"><table className="stackable"><thead><tr><th>Name</th><th>Email</th><th>Role</th>{ok && <th><span className="sr">Actions</span></th>}</tr></thead><tbody>{d.map((m) => <tr key={m.id}><td><b style={{ fontWeight: 600 }}>{m.name}</b>{m.user_id === me.id && <span className="muted"> (you)</span>}</td><td data-l="Email">{m.email}</td><td data-l="Role"><div>{ok ? <select className="select auto" aria-label={`Role for ${m.name}`} value={m.role} onChange={(e) => role.mutate({ m, r: e.target.value as Role })}>{(Object.keys(ROLE_TEXT) as Role[]).map((r) => <option key={r} value={r}>{cap(r)}</option>)}</select> : cap(m.role)}<div className="muted small">{ROLE_TEXT[m.role]}</div></div></td>{ok && <td style={{ textAlign: "right" }}><button className="btn sm danger" disabled={m.user_id === me.id} onClick={() => setDel(m)}>Remove</button></td>}</tr>)}</tbody></table></div>}</Query></Panel>
    {add && <MemberDialog onClose={() => setAdd(false)} />}{del && <Confirm danger title={`Remove ${del.name}?`} action="Remove person" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate(del)} onClose={() => setDel(null)}>They lose access to this organization immediately. Their past actions stay in the audit log.</Confirm>}</>;
}
function MemberDialog({ onClose }: { onClose(): void }) {
  const [f, set] = useState({ name: "", email: "", role: "operator", password: "" });
  const save = useAction(() => api("/members", { method: "POST", body: f }), () => { toast("Person added"); onClose(); });
  return <Dialog title="Add person" onClose={onClose} onSubmit={() => save.mutate()} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Adding…" : "Add person"}</button></>}><div className="form two">
    <Field label="Name">{(id) => <input id={id} className="input" required value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} />}</Field><Field label="Email">{(id) => <input id={id} className="input" type="email" required value={f.email} onChange={(e) => set({ ...f, email: e.target.value })} />}</Field>
    <Field label="Role" hint={ROLE_TEXT[f.role as Role]}>{(id) => <select id={id} className="select" value={f.role} onChange={(e) => set({ ...f, role: e.target.value })}>{Object.keys(ROLE_TEXT).map((r) => <option key={r} value={r}>{cap(r)}</option>)}</select>}</Field><Field label="Initial password" hint="At least 12 characters. Give it to them privately; they can change it after signing in.">{(id) => <input id={id} className="input" type="password" autoComplete="new-password" required minLength={12} value={f.password} onChange={(e) => set({ ...f, password: e.target.value })} />}</Field>{save.error && <div className="wide"><Note tone="bad">{save.error.message}</Note></div>}</div></Dialog>;
}

function Sites() {
  const { can } = useSession(), ok = can("engineer");
  const q = useApi<Site[]>("/sites");
  const [add, setAdd] = useState(false), [del, setDel] = useState<Site | null>(null), [f, set] = useState({ name: "", location: "", timezone: Intl.DateTimeFormat().resolvedOptions().timeZone });
  const save = useAction(() => api("/sites", { method: "POST", body: f }), () => { toast("Site added"); setAdd(false); set({ ...f, name: "", location: "" }); });
  const remove = useAction((s: Site) => api(`/sites/${s.id}`, { method: "DELETE" }), () => { toast("Site deleted"); setDel(null); });
  return <><div className="row between"><p className="muted">Sites group devices by location.</p>{ok && <button className="btn primary" onClick={() => setAdd(true)}>Add site</button>}</div>
    <Panel><Query q={q} empty={(d) => !d.length && <Empty title="No sites yet">Add one before registering devices.</Empty>}>{(d) => <div className="scroll"><table className="stackable"><thead><tr><th>Site</th><th>Location</th><th>Time zone</th><th className="r">Devices</th>{ok && <th><span className="sr">Actions</span></th>}</tr></thead><tbody>{d.map((s) => <tr key={s.id}><td><b style={{ fontWeight: 600 }}>{s.name}</b></td><td data-l="Location">{s.location}</td><td data-l="Time zone">{s.timezone}</td><td data-l="Devices" className="r num">{s.devices}</td>{ok && <td style={{ textAlign: "right" }}><button className="btn sm danger" onClick={() => setDel(s)}>Delete</button></td>}</tr>)}</tbody></table></div>}</Query></Panel>
    {add && <Dialog title="Add site" onClose={() => setAdd(false)} onSubmit={() => save.mutate()} footer={<><button type="button" className="btn" onClick={() => setAdd(false)}>Cancel</button><button className="btn primary" disabled={save.isPending}>Add site</button></>}><div className="form"><Field label="Name">{(id) => <input id={id} className="input" required value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} />}</Field><Field label="Location">{(id) => <input id={id} className="input" value={f.location} onChange={(e) => set({ ...f, location: e.target.value })} />}</Field><Field label="Time zone" hint="For example Europe/Berlin">{(id) => <input id={id} className="input" required value={f.timezone} onChange={(e) => set({ ...f, timezone: e.target.value })} />}</Field>{save.error && <Note tone="bad">{save.error.message}</Note>}</div></Dialog>}
    {del && <Confirm danger title={`Delete ${del.name}?`} action="Delete site" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate(del)} onClose={() => setDel(null)}>{del.devices ? `${del.devices} device${del.devices > 1 ? "s belong" : " belongs"} to it. Move or delete them first.` : "This cannot be undone."}</Confirm>}</>;
}

function Audit() {
  const [f, set] = useFilters(), offset = +f("offset") || 0;
  const q = useApi<Page<{ id: number; ts: string; actor: string; action: string; target_type: string; target: string; detail: Record<string, unknown> }>>(`/audit${qs({ q: f("q"), limit: 50, offset })}`);
  return <><div className="filters"><SearchBox value={f("q")} onChange={(v) => set("q", v)} placeholder="Search person, action or item" /></div><Panel><Query q={q} empty={(d) => !d.items.length && <Empty title="No entries match" />}>{(d) => <><div className="scroll"><table className="stackable"><thead><tr><th>Time ({zone})</th><th>Person</th><th>Action</th><th>Item</th><th>Detail</th></tr></thead><tbody>{d.items.map((a) => <tr key={a.id}><td data-l="Time" className="num nowrap">{full(a.ts)}</td><td data-l="Person">{a.actor}</td><td data-l="Action" className="mono">{a.action}</td><td data-l="Item">{a.target}</td><td data-l="Detail" className="muted small" style={{ overflowWrap: "anywhere" }}>{Object.entries(a.detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ")}</td></tr>)}</tbody></table></div><Pager total={d.total} limit={50} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel></>;
}

function Profile() {
  const { me, org } = useSession();
  const [p, setP] = useState({ notify_min_severity: org.notify_min_severity, notify_muted: org.notify_muted }), [w, setW] = useState({ current: "", new: "", again: "" });
  const save = useAction(() => api("/preferences", { method: "PUT", body: p }), () => toast("Preferences saved"));
  const pass = useAction(() => api("/auth/password", { method: "POST", body: { current: w.current, new: w.new } }), () => { toast("Password changed"); setW({ current: "", new: "", again: "" }); });
  const mismatch = w.again && w.new !== w.again ? "The two passwords do not match." : "";
  return <div className="stack" style={{ maxWidth: 620 }}><Panel title={me.name} pad><dl className="kv"><dt>Email</dt><dd>{me.email}</dd><dt>Role here</dt><dd>{cap(org.role)}: {ROLE_TEXT[org.role].toLowerCase()}</dd></dl></Panel>
    <Panel title="Notifications for you" pad><form className="form" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}><Field label="Only notify me at or above" hint={`In ${org.name}`}>{(id) => <select id={id} className="select auto" value={p.notify_min_severity} onChange={(e) => setP({ ...p, notify_min_severity: e.target.value as Severity })}>{SEVS.map((x) => <option key={x} value={x}>{cap(x)}</option>)}</select>}</Field><label className="check"><input type="checkbox" checked={p.notify_muted} onChange={(e) => setP({ ...p, notify_muted: e.target.checked })} />Mute all inbox notifications</label>{save.error && <Note tone="bad">{save.error.message}</Note>}<div><button className="btn primary" disabled={save.isPending}>Save preferences</button></div></form></Panel>
    <Panel title="Change password" pad><form className="form" onSubmit={(e) => { e.preventDefault(); if (!mismatch) pass.mutate(); }}><input type="hidden" autoComplete="username" value={me.email} />{([["current", "Current password", "current-password"], ["new", "New password", "new-password"], ["again", "Repeat new password", "new-password"]] as const).map(([k, l, a]) => <Field key={k} label={l} error={k === "again" ? mismatch : undefined} hint={k === "new" ? "At least 12 characters." : undefined}>{(id) => <input id={id} className="input" type="password" autoComplete={a} required minLength={k === "current" ? undefined : 12} value={w[k]} onChange={(e) => setW({ ...w, [k]: e.target.value })} />}</Field>)}{pass.error && <Note tone="bad">{pass.error.message}</Note>}<div><button className="btn" disabled={pass.isPending || !!mismatch}>Change password</button></div></form></Panel></div>;
}
