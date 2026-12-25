import { useState } from "react";
import { Link, NavLink, useParams } from "react-router";
import { api, qs, useAction, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import { cap, KIND } from "../lib/format";
import type { Channel, Delivery, Device, NotificationRule, OrgSettings, Page, Role, Severity, Site } from "../lib/types";
import { Ago, Checks, Confirm, Dialog, Empty, Field, Note, PageHead, Pager, Panel, Pick, Query, SevIcon, Status, toast } from "../components/ui";
import { DeliveryTable } from "../components/rows";

export default function Notifications() {
  const { tab } = useParams();
  return <><PageHead title="Notifications" sub="Who is told, how, and whether it arrived." />
    <nav className="tabs" aria-label="Notification sections">{[["inbox", "Inbox"], ["deliveries", "Delivery log"], ["rules", "Routing rules"], ["channels", "Channels"]].map(([t, l]) => <NavLink key={t} to={`/app/notifications/${t}`}>{l}</NavLink>)}</nav>
    {tab === "deliveries" ? <Deliveries /> : tab === "rules" ? <Rules /> : tab === "channels" ? <Channels /> : <Inbox />}</>;
}

function Inbox() {
  const [f, set] = useFilters();
  const offset = +f("offset") || 0;
  const q = useApi<Page<Delivery> & { unread: number }>(`/notifications${qs({ unread: f("show") === "unread", limit: 25, offset })}`, { every: 5000 });
  const read = useAction((ids: string[] | null) => api("/notifications/read", { method: "POST", body: { ids } }));
  return <Panel title={q.data ? `${q.data.unread} unread` : "Inbox"} actions={<><div className="seg" role="group" aria-label="Show"><button aria-pressed={!f("show")} onClick={() => set("show", "")}>All</button><button aria-pressed={f("show") === "unread"} onClick={() => set("show", "unread")}>Unread</button></div><button className="btn sm" disabled={!q.data?.unread} onClick={() => read.mutate(null)}>Mark all read</button></>}>
    <Query q={q} empty={(d) => !d.items.length && <Empty title={f("show") ? "Nothing unread" : "Your inbox is empty"}>Notifications that match your role and preferences appear here.</Empty>}>{(d) => <><ul className="list">{d.items.map((x) => <li key={x.id} className="row top" style={{ gap: 12 }}><span className={`sev ${x.notification.severity}`} style={{ paddingTop: 3 }}><SevIcon s={x.notification.severity} /><span className="sr">{x.notification.severity}</span></span><div className="grow"><Link to={x.notification.link} onClick={() => !x.read_at && read.mutate([x.id])} style={{ color: "inherit", fontWeight: x.read_at ? 450 : 660, textDecoration: "none" }}>{x.notification.title}</Link><div className="muted">{x.notification.body}</div></div><div className="muted small nowrap" style={{ textAlign: "right" }}><Ago t={x.created_at} />{!x.read_at && <div><button className="btn ghost sm" onClick={() => read.mutate([x.id])}>Mark read</button></div>}</div></li>)}</ul><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel>;
}

function Deliveries() {
  const { can } = useSession();
  const [f, set] = useFilters();
  const offset = +f("offset") || 0;
  const q = useApi<Page<Delivery>>(`/deliveries${qs({ status: f("status"), channel: f("channel"), limit: 25, offset })}`, { every: 5000 });
  const retry = useAction((d: Delivery) => api(`/deliveries/${d.id}/retry`, { method: "POST" }), () => toast("Queued to send again"));
  return <><p className="muted" style={{ maxWidth: "74ch" }}>“Delivered” means the inbox stored the message, the webhook answered with success, or the mail server accepted it. “Sent” means WhatsApp accepted it, which does not prove it reached the phone. Temporary failures are retried up to four times over about 40 minutes.</p>
    <div className="filters"><Pick label="Status" value={f("status")} onChange={(v) => set("status", v)} options={[["", "Any status"], ["delivered", "Delivered"], ["pending", "Pending"], ["retrying", "Retrying"], ["failed", "Failed"]]} /><Pick label="Channel" value={f("channel")} onChange={(v) => set("channel", v)} options={[["", "Any channel"], ["in_app", "In-app inbox"], ["webhook", "Webhook"], ["email", "Email"], ["whatsapp", "WhatsApp"]]} /></div>
    <Panel><Query q={q} empty={(d) => !d.items.length && <Empty title="No deliveries match">Each notification sent to a person or channel is recorded here.</Empty>}>{(d) => <><DeliveryTable items={d.items} onRetry={can("operator") ? (x) => retry.mutate(x) : undefined} /><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel></>;
}

interface RulesData { triggers: Record<string, string>; items: NotificationRule[] }
function Rules() {
  const { can } = useSession();
  const q = useApi<RulesData>("/notification-rules"), ch = useApi<Channel[]>(can("admin") || can("engineer") ? "/channels" : null), sites = useApi<Site[]>("/sites"), devs = useApi<Page<Device>>("/devices?limit=500");
  const [edit, setEdit] = useState<Partial<NotificationRule> | null>(null), [del, setDel] = useState<NotificationRule | null>(null);
  const remove = useAction((r: NotificationRule) => api(`/notification-rules/${r.id}`, { method: "DELETE" }), () => { toast("Rule deleted"); setDel(null); });
  const edits = can("engineer");
  const names = (ids: string[]) => ids.map((i) => ch.data?.find((c) => c.id === i)?.name ?? "a channel");
  return <><div className="row between wrap"><p className="muted" style={{ maxWidth: "70ch" }}>Every rule that matches is applied. People with the listed roles get an inbox message, subject to their own preferences.</p>{edits && <button className="btn primary" onClick={() => setEdit({})}>Add rule</button>}</div>
    <Panel><Query q={q} empty={(d) => !d.items.length && <Empty title="No routing rules">Nobody is notified until a rule exists.</Empty>}>{(d) => <ul className="list">{d.items.map((r) => <li key={r.id} className="row top wrap" style={{ gap: 14 }}><div className="grow" style={{ flexBasis: 320 }}><div className="row"><b style={{ fontWeight: 620 }}>{r.name}</b>{!r.enabled && <Status s="disabled" />}</div>
      <p>When {r.triggers.map((t) => d.triggers[t].toLowerCase()).join(", ")}, at <b style={{ fontWeight: 600 }}>{r.min_severity}</b> severity or above{r.site_id && `, at ${sites.data?.find((s) => s.id === r.site_id)?.name}`}{r.device_id && `, on ${devs.data?.items.find((x) => x.id === r.device_id)?.external_id}`}{r.incident_kind && `, for ${KIND[r.incident_kind].toLowerCase()} incidents`}: notify {[...r.roles.map((x) => `${x}s`), ...names(r.channel_ids)].join(", ") || "nobody"}.</p>
      {r.escalate_after_min && <p className="muted">If not acknowledged within {r.escalate_after_min} min: notify {[...r.escalate_roles.map((x) => `${x}s`), ...names(r.escalate_channel_ids)].join(", ")}.</p>}</div>{edits && <div className="row"><button className="btn sm" onClick={() => setEdit(r)}>Edit</button><button className="btn sm danger" onClick={() => setDel(r)}>Delete</button></div>}</li>)}</ul>}</Query></Panel>
    {edit && q.data && <RuleDialog rule={edit} triggers={q.data.triggers} channels={ch.data ?? []} sites={sites.data ?? []} devices={devs.data?.items ?? []} onClose={() => setEdit(null)} />}
    {del && <Confirm danger title="Delete this rule?" action="Delete rule" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate(del)} onClose={() => setDel(null)}>“{del.name}” stops sending notifications immediately.</Confirm>}</>;
}

const ROLES: [Role, string][] = [["viewer", "Viewers"], ["operator", "Operators"], ["engineer", "Engineers"], ["admin", "Administrators"]];
function RuleDialog({ rule, triggers, channels, sites, devices, onClose }: { rule: Partial<NotificationRule>; triggers: Record<string, string>; channels: Channel[]; sites: Site[]; devices: Device[]; onClose(): void }) {
  const [f, set] = useState({ name: "", triggers: ["incident_opened"], min_severity: "high" as Severity, site_id: null as string | null, device_id: null as string | null, incident_kind: null as string | null, roles: ["operator"] as Role[], channel_ids: [] as string[], escalate_after_min: null as number | null, escalate_roles: [] as Role[], escalate_channel_ids: [] as string[], enabled: true, ...rule });
  const save = useAction(() => { const { id: _, ...body } = f as NotificationRule; return api(rule.id ? `/notification-rules/${rule.id}` : "/notification-rules", { method: rule.id ? "PUT" : "POST", body }); }, () => { toast(rule.id ? "Rule saved" : "Rule added"); onClose(); });
  const chan: [string, string][] = channels.map((c) => [c.id, c.name]), esc = f.escalate_after_min !== null;
  const problem = !f.triggers.length ? "Choose at least one event." : !f.roles.length && !f.channel_ids.length ? "Choose at least one role or channel to notify." : esc && !f.escalate_roles.length && !f.escalate_channel_ids.length ? "Choose who to escalate to." : "";
  const sel = (k: "site_id" | "device_id" | "incident_kind", label: string, any: string, opts: [string, string][]) => <Field label={label}>{(id) => <select id={id} className="select" value={f[k] ?? ""} onChange={(e) => set({ ...f, [k]: e.target.value || null })}><option value="">{any}</option>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}</Field>;
  return <Dialog wide title={rule.id ? "Edit routing rule" : "Add routing rule"} onClose={onClose} onSubmit={() => save.mutate()} footer={<>{problem && <span className="muted small grow">{problem}</span>}<button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={save.isPending || !!problem}>{save.isPending ? "Saving…" : rule.id ? "Save rule" : "Add rule"}</button></>}>
    <div className="form two"><Field wide label="Name">{(id) => <input id={id} className="input" required value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} />}</Field>
      <div className="wide"><Checks label="When" value={f.triggers} onChange={(v) => set({ ...f, triggers: v })} options={Object.entries(triggers)} /></div>
      <Field label="Severity at least">{(id) => <select id={id} className="select" value={f.min_severity} onChange={(e) => set({ ...f, min_severity: e.target.value as Severity })}>{["info", "warning", "high", "critical"].map((s) => <option key={s} value={s}>{cap(s)}</option>)}</select>}</Field>
      {sel("site_id", "Site", "Any site", sites.map((s) => [s.id, s.name]))}{sel("device_id", "Device", "Any device", devices.map((d) => [d.id, `${d.external_id} ${d.name}`]))}{sel("incident_kind", "Incident type", "Any type", Object.entries(KIND))}
      <div className="wide"><Checks label="Notify people with these roles" value={f.roles} onChange={(v) => set({ ...f, roles: v })} options={ROLES} /></div>
      {chan.length > 0 && <div className="wide"><Checks label="And these channels" value={f.channel_ids} onChange={(v) => set({ ...f, channel_ids: v })} options={chan} /></div>}
      <label className="check wide"><input type="checkbox" checked={esc} onChange={(e) => set({ ...f, escalate_after_min: e.target.checked ? 15 : null })} />Escalate if nobody acknowledges the incident</label>
      {esc && <><Field label="After (minutes)">{(id) => <input id={id} className="input" type="number" min={1} max={1440} required value={f.escalate_after_min!} onChange={(e) => set({ ...f, escalate_after_min: +e.target.value })} />}</Field><div className="wide"><Checks label="Escalate to roles" value={f.escalate_roles} onChange={(v) => set({ ...f, escalate_roles: v })} options={ROLES} /></div>{chan.length > 0 && <div className="wide"><Checks label="Escalate to channels" value={f.escalate_channel_ids} onChange={(v) => set({ ...f, escalate_channel_ids: v })} options={chan} /></div>}</>}
      <label className="check wide"><input type="checkbox" checked={f.enabled} onChange={(e) => set({ ...f, enabled: e.target.checked })} />Rule is on</label>{save.error && <div className="wide"><Note tone="bad">{save.error.message}</Note></div>}</div></Dialog>;
}

function Channels() {
  const { can } = useSession();
  const q = useApi<Channel[]>(can("engineer") ? "/channels" : null), st = useApi<OrgSettings>("/settings");
  const [edit, setEdit] = useState<Channel | "new" | null>(null), [del, setDel] = useState<Channel | null>(null), [res, setRes] = useState<{ id: string; ok: boolean; text: string } | null>(null);
  const test = useAction((c: Channel) => api<{ ok: boolean; detail: string }>(`/channels/${c.id}/test`, { method: "POST" }).then((r) => setRes({ id: c.id, ok: r.ok, text: `${r.ok ? (c.kind === "whatsapp" ? "Sent" : "Delivered") : "Not sent"}: ${r.detail}` }), (e) => setRes({ id: c.id, ok: false, text: e.message })));
  const remove = useAction((c: Channel) => api(`/channels/${c.id}`, { method: "DELETE" }), () => { toast("Channel deleted"); setDel(null); });
  if (!can("engineer")) return <Panel><Empty title="You need the engineer role to see channels">Ask an administrator if you need to change where notifications go.</Empty></Panel>;
  return <><div className="row between wrap"><p className="muted">The in-app inbox is always on. Add WhatsApp, email or webhooks to reach people elsewhere.</p>{can("admin") && <button className="btn primary" onClick={() => setEdit("new")}>Add channel</button>}</div>
    {st.data && !st.data.email_available && <Note>Email is not configured on this server, so email channels cannot be used yet. Set the SMTP settings described in the README.</Note>}
    <Panel><Query q={q} empty={(d) => !d.length && <Empty title="No external channels">Notifications currently reach the in-app inbox only.</Empty>}>{(d) => <ul className="list">{d.map((c) => <li key={c.id}><div className="row top wrap"><div className="grow"><b style={{ fontWeight: 620 }}>{c.name}</b><div className="muted" style={{ overflowWrap: "anywhere" }}>{c.kind === "webhook" ? <>Webhook to <span className="mono">{c.config.url}</span>{c.signed && ", signed"}</> : `${c.kind === "whatsapp" ? "WhatsApp" : "Email"} to ${c.config.recipients?.join(", ")}`}</div></div>{can("admin") && <div className="row"><button className="btn sm" disabled={test.isPending} onClick={() => test.mutate(c)}>{test.isPending && test.variables?.id === c.id ? "Sending…" : "Send test"}</button><button className="btn sm" onClick={() => setEdit(c)}>Edit</button><button className="btn sm danger" onClick={() => setDel(c)}>Delete</button></div>}</div>{res?.id === c.id && <div style={{ marginTop: 8 }}><Note tone={res.ok ? "ok" : "bad"}>{res.text}</Note></div>}</li>)}</ul>}</Query></Panel>
    {edit && <ChannelDialog channel={edit === "new" ? undefined : edit} email={!!st.data?.email_available} template={st.data?.whatsapp_template ?? ""} onClose={() => setEdit(null)} />}
    {del && <Confirm danger title={`Delete ${del.name}?`} action="Delete channel" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate(del)} onClose={() => setDel(null)}>Routing rules that use it stop sending to it.</Confirm>}</>;
}
function ChannelDialog({ channel, email, template, onClose }: { channel?: Channel; email: boolean; template: string; onClose(): void }) {
  const c = channel?.config, lines = c?.recipients?.join("\n") ?? "";
  const [f, set] = useState({ name: channel?.name ?? "", kind: channel?.kind ?? "whatsapp", url: c?.url ?? "", signing_secret: "", recipients: lines, numbers: lines, phone_number_id: c?.phone_number_id ?? "", access_token: "", template: c?.template ?? "machine_alert", language: c?.language ?? "en", consent: false });
  const save = useAction(() => api(channel ? `/channels/${channel.id}` : "/channels", { method: channel ? "PUT" : "POST", body: { ...f, recipients: f.kind === "email" ? f.recipients.split(/[\s,;]+/).filter(Boolean) : [], numbers: f.kind === "whatsapp" ? f.numbers.split(/[\n,;]+/).filter((x) => x.trim()) : [] } }), () => { toast(channel ? "Channel saved" : "Channel added. Select it in a routing rule to use it."); onClose(); });
  const text = (k: "name" | "phone_number_id" | "template" | "language", label: string, hint?: string) => <Field label={label} hint={hint}>{(id) => <input id={id} className={`input ${k === "name" ? "" : "mono"}`} required value={f[k]} onChange={(e) => set({ ...f, [k]: e.target.value })} />}</Field>;
  const secret = (k: "signing_secret" | "access_token", label: string, hint: string, required: boolean) => <Field label={label} hint={channel ? "Leave empty to keep the saved one." : hint}>{(id) => <input id={id} className="input" type="password" autoComplete="new-password" required={required && !channel} value={f[k]} onChange={(e) => set({ ...f, [k]: e.target.value })} />}</Field>;
  return <Dialog title={channel ? "Edit channel" : "Add channel"} onClose={onClose} onSubmit={() => save.mutate()} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Saving…" : channel ? "Save channel" : "Add channel"}</button></>}><div className="form">
    {!channel && <Field label="Type">{(id) => <select id={id} className="select" value={f.kind} onChange={(e) => set({ ...f, kind: e.target.value as Channel["kind"] })}><option value="whatsapp">WhatsApp</option><option value="webhook">Webhook</option><option value="email" disabled={!email}>Email{email ? "" : " (not configured on this server)"}</option></select>}</Field>}
    {text("name", "Name")}
    {f.kind === "webhook" ? <><Field label="URL" hint="Receives a JSON POST. Must be a public HTTPS address.">{(id) => <input id={id} className="input mono" type="url" required value={f.url} onChange={(e) => set({ ...f, url: e.target.value })} />}</Field>{secret("signing_secret", "Signing secret", "Optional. Requests then carry an HMAC-SHA256 signature so the receiver can verify them.", false)}</>
      : f.kind === "email" ? <Field label="Recipients" hint="Separate addresses with commas.">{(id) => <textarea id={id} className="textarea" required value={f.recipients} onChange={(e) => set({ ...f, recipients: e.target.value })} />}</Field>
        : <><details><summary>What you need from Meta first</summary><ol style={{ paddingLeft: 20, listStyle: "decimal", display: "grid", gap: 6, marginTop: 8 }}><li>A WhatsApp Business account with a sending number, set up at developers.facebook.com.</li><li>An approved <b>Utility</b> template with exactly this wording:<pre className="mono small" style={{ whiteSpace: "pre-wrap", margin: "6px 0", padding: 10, background: "var(--sunken)", borderRadius: 8 }}>{template}</pre></li><li>A system user access token with the <span className="mono">whatsapp_business_messaging</span> permission. The temporary token on Meta's setup page soon expires.</li></ol><p className="muted small" style={{ marginTop: 8 }}>Meta charges your account for messages.</p></details>
          {text("phone_number_id", "Phone number ID", "The long number under API Setup in Meta's dashboard, not the phone number itself.")}{secret("access_token", "Access token", "Stored encrypted and never shown again.", true)}
          <div className="form two">{text("template", "Template name")}{text("language", "Template language", "Such as en or en_US")}</div>
          <Field label="Send to" hint="One number per line with the country code, such as +91 98765 43210. Up to 20.">{(id) => <textarea id={id} className="textarea" required value={f.numbers} onChange={(e) => set({ ...f, numbers: e.target.value })} />}</Field>
          <label className="check"><input type="checkbox" required checked={f.consent} onChange={(e) => set({ ...f, consent: e.target.checked })} />These people agreed to get WhatsApp alerts</label></>}
    {save.error && <Note tone="bad">{save.error.message}</Note>}</div></Dialog>;
}
