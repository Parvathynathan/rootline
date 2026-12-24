import { useState } from "react";
import { NavLink, useParams, useSearchParams } from "react-router";
import { api, qs, useAction, useApi } from "../lib/api";
import { useSession } from "../lib/session";
import { cap, hm, KIND, reading, unit } from "../lib/format";
import type { Alert, Device, Page, Rule, Severity, Telemetry } from "../lib/types";
import { HoverSync, TimeSeries } from "../components/chart";
import { RangePicker, useRange, PRESETS } from "../components/range";
import { Ago, Confirm, Dialog, Empty, Field, Note, PageHead, Pager, Panel, Pick, Query, SearchBox, Sev, Status, toast } from "../components/ui";
import { AlertTable, DeviceLink } from "../components/rows";
import { Link } from "react-router";

export default function Monitoring() {
  const { tab } = useParams();
  return <><PageHead title="Monitoring" sub="Live readings, active alerts, and the rules that decide what counts as abnormal." />
    <nav className="tabs" aria-label="Monitoring sections">{[["live", "Live readings"], ["alerts", "Alerts"], ["rules", "Detection rules"]].map(([t, l]) => <NavLink key={t} to={`/app/monitoring/${t}`}>{l}</NavLink>)}</nav>
    {tab === "alerts" ? <Alerts /> : tab === "rules" ? <Rules /> : <Live />}</>;
}

function Live() {
  const { site } = useSession();
  const [range, setRange] = useRange("15m");
  const devices = useApi<Page<Device>>(`/devices${qs({ site_id: site, limit: 100 })}`, { every: 5000 });
  const rules = useApi<Rule[]>("/rules");
  const [q, setQ] = useState("");
  return <><div className="filters"><SearchBox value={q} onChange={setQ} placeholder="Filter by device or metric" /><div className="grow" /><RangePicker range={range} onChange={setRange} presets={PRESETS.slice(0, 4)} /></div>
    <Query q={devices} empty={(d) => !d.items.length && <div className="panel"><Empty title="No devices at this site" action={<Link className="btn" to="/app/devices/new">Add a device</Link>} /></div>}>{(d) => {
      const t = q.toLowerCase();
      const shown = d.items.map((x) => ({ d: x, metrics: x.metrics.filter((m) => !t || `${x.external_id} ${x.name} ${m.label}`.toLowerCase().includes(t)) })).filter((x) => x.metrics.length);
      return shown.length ? <HoverSync>{shown.map((x) => <LiveDevice key={x.d.id} d={x.d} metrics={x.metrics} rules={rules.data ?? []} range={range} />)}</HoverSync> : <div className="panel"><Empty title="No matching readings">Try a shorter or different filter.</Empty></div>;
    }}</Query></>;
}

export function limitsFor(d: { id: string; device_type: string }, metric: string, rules: Rule[]) {
  return rules.filter((r) => r.enabled && r.kind === "threshold" && r.params.metric === metric && (r.device_id ? r.device_id === d.id : !r.device_type || r.device_type === d.device_type))
    .map((r) => ({ value: r.params.value as number, label: r.params.op === ">" ? "High limit" : "Low limit" })).filter((l, i, a) => a.findIndex((x) => x.value === l.value) === i);
}

function LiveDevice({ d, metrics, rules, range }: { d: Device; metrics: Device["metrics"]; rules: Rule[]; range: { start: string; end: string } }) {
  const tel = useApi<Telemetry>(`/devices/${d.id}/telemetry${qs({ start: range.start, end: range.end, points: 160 })}`);
  return <Panel title={<span className="row wrap"><Link to={`/app/devices/${d.id}`}>{d.external_id}</Link><span className="muted" style={{ fontWeight: 450 }}>{d.name}</span></span>} actions={<><Status s={d.status} /><span className="muted small hide-xs"><Ago t={d.last_seen_at} /></span></>} pad>
    {d.status !== "online" && d.status_reason && <div style={{ marginBottom: 12 }}><Note tone={d.status === "offline" ? "bad" : "warn"}>{d.status_reason}</Note></div>}
    <div className="charts">{metrics.map((m) => <TimeSeries key={m.metric} compact height={118} title={m.label} unit={m.role === "state" ? "" : m.unit} state={m.role === "state"} note={d.last_values[m.metric] && d.status !== "offline" ? <b className="num" style={{ color: "var(--ink)" }}>{reading(d.last_values[m.metric].v, m)}</b> : undefined}
      points={tel.data?.series[m.metric] ?? []} step={tel.data?.step_ms} start={tel.data?.start ?? +new Date(range.start)} end={tel.data?.end ?? +new Date(range.end)} limits={limitsFor(d, m.metric, rules)} />)}</div>
  </Panel>;
}

function Alerts() {
  const { site } = useSession();
  const [sp, setSp] = useSearchParams();
  const state = sp.get("state") ?? "active", offset = +(sp.get("offset") ?? 0);
  const set = (k: string, v: string) => setSp((p) => { const n = new URLSearchParams(p); v ? n.set(k, v) : n.delete(k); if (k !== "offset") n.delete("offset"); return n; }, { replace: true });
  const q = useApi<Page<Alert>>(`/alerts${qs({ state: state === "all" ? "" : state, severity: sp.get("severity"), site_id: site, limit: 25, offset })}`, { every: 5000 });
  return <><div className="filters"><div className="seg" role="group" aria-label="Alert state">{[["active", "Active"], ["cleared", "Cleared"], ["all", "All"]].map(([v, l]) => <button key={v} aria-pressed={state === v} onClick={() => set("state", v)}>{l}</button>)}</div>
    <Pick label="Severity" value={sp.get("severity") ?? ""} onChange={(v) => set("severity", v)} options={[["", "Any severity"], ["critical", "Critical"], ["high", "High"], ["warning", "Warning"], ["info", "Info"]]} /></div>
    <Panel><Query q={q} empty={(d) => !d.items.length && <Empty title={state === "active" ? "No active alerts" : "No alerts match"}>{state === "active" ? "No detection rule is currently triggered at this site." : "Change the filters to see more."}</Empty>}>{(d) => <><AlertTable items={d.items} /><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel></>;
}

export function describeRule(r: Rule, metrics: Map<string, { label: string; unit: string }>) {
  const p = r.params as Record<string, never>, m = metrics.get(p.metric), name = m?.label ?? p.metric, u = m?.unit ?? "";
  const dur = (s: number) => (s >= 7200 && s % 3600 === 0 ? `${s / 3600} h` : s >= 60 && s % 60 === 0 ? `${s / 60} min` : `${s} s`);
  switch (r.kind) {
    case "threshold": return `${name} ${p.op === ">" ? "above" : "below"} ${unit(p.value, u)}${p.duration_s ? ` for ${dur(p.duration_s)}` : ""}. Clears at ${unit(p.clear_value, u)}.`;
    case "rate_of_change": return `${name} ${p.direction === "any" ? "moves" : p.direction === "up" ? "rises" : "falls"} ${p.change_pct}% or more within ${dur(p.window_s)} compared with the ${dur(p.baseline_s)} before.`;
    case "forecast": return `${name} is on course to ${p.op === ">" ? "rise above" : "fall below"} ${unit(p.value, u)} within ${dur(p.horizon_s)}, judged on its last ${dur(p.window_s)}.`;
    case "heartbeat": return "No data received for longer than the device's own timeout.";
    case "repeated_error": return `The same ${p.min_severity} or worse message arrives ${p.count} times in ${dur(p.window_s)}.`;
    default: return [(p.codes as string[])?.length && `Alarm code is ${(p.codes as string[]).join(" or ")}`, p.contains && `message contains “${p.contains}”`].filter(Boolean).join(", or ") + ".";
  }
}

function Rules() {
  const { can } = useSession();
  const q = useApi<Rule[]>("/rules");
  const devices = useApi<Page<Device>>("/devices?limit=500");
  const [edit, setEdit] = useState<Partial<Rule> | null>(null), [del, setDel] = useState<Rule | null>(null);
  const mute = useAction(({ r, m }: { r: Rule; m: number }) => api(`/rules/${r.id}/mute`, { method: "POST", body: { minutes: m } }), (_, { m, r }) => toast(m ? `“${r.name}” muted for 1 hour` : `“${r.name}” is active again`));
  const remove = useAction((r: Rule) => api(`/rules/${r.id}`, { method: "DELETE" }), () => { toast("Rule deleted"); setDel(null); });
  const early = useAction(() => api<{ added: string[] }>("/rules/early-warnings", { method: "POST" }), (r) => toast(`${r.added.length} early warning${r.added.length === 1 ? "" : "s"} added`));
  const missing = (q.data ?? []).filter((r) => r.kind === "threshold" && r.enabled && !q.data!.some((x) => x.kind === "forecast" && x.device_id === r.device_id && x.device_type === r.device_type && ["metric", "op", "value"].every((k) => x.params[k] === r.params[k]))).length;
  const metrics = new Map((devices.data?.items ?? []).flatMap((d) => d.metrics.map((m) => [m.metric, m] as const)));
  return <><div className="row between wrap"><p className="muted" style={{ maxWidth: "72ch" }}>Detection is deterministic: a rule fires the same way every time on the same data. AI is used only afterwards, to explain an incident.</p>{can("engineer") && <button className="btn primary" onClick={() => setEdit({ kind: "threshold", severity: "warning", params: {}, enabled: true, cooldown_s: 60 })}>Add rule</button>}</div>
    {can("engineer") && missing > 0 && <Note><div className="row between wrap"><span><b>Get warned before a limit is reached.</b> {missing} of your limits {missing === 1 ? "has" : "have"} no early warning yet. This adds one for each and tells operators, engineers and administrators in the app.</span><button className="btn sm" disabled={early.isPending} onClick={() => early.mutate(undefined)}>{early.isPending ? "Adding…" : "Add early warnings"}</button></div>{early.error && <p>{early.error.message}</p>}</Note>}
    <Panel><Query q={q} empty={(d) => !d.length && <Empty title="No detection rules">Without rules, readings are stored but nothing raises an alert.</Empty>}>{(d) => <div className="scroll"><table className="stackable"><thead><tr><th>Rule</th><th>Type</th><th>Applies to</th><th>Severity</th><th>Opens incident</th><th>State</th>{can("engineer") && <th><span className="sr">Actions</span></th>}</tr></thead><tbody>
      {d.map((r) => { const muted = r.muted_until && +new Date(r.muted_until) > Date.now(); return <tr key={r.id}><td><b style={{ fontWeight: 600 }}>{r.name}</b><div className="muted">{describeRule(r, metrics)}</div></td><td data-l="Type" className="nowrap">{KIND[r.kind]}</td><td data-l="Applies to">{r.device_id ? <DeviceLink d={devices.data?.items.find((x) => x.id === r.device_id) ?? null} /> : r.device_type ? `All: ${r.device_type}` : "All devices"}</td><td data-l="Severity"><Sev s={r.severity} /></td><td data-l="Opens incident">{r.opens_incident ? "Yes" : "No"}</td><td data-l="State" className="nowrap">{!r.enabled ? <Status s="disabled" /> : muted ? <Status s="pending" label={`Muted to ${hm(r.muted_until!)}`} /> : <Status s="online" label="Active" />}</td>
        {can("engineer") && <td><div className="row" style={{ justifyContent: "flex-end" }}><button className="btn sm" onClick={() => mute.mutate({ r, m: muted ? 0 : 60 })}>{muted ? "Unmute" : "Mute 1 h"}</button><button className="btn sm" onClick={() => setEdit(r)}>Edit</button><button className="btn sm danger" onClick={() => setDel(r)}>Delete</button></div></td>}</tr>; })}</tbody></table></div>}</Query></Panel>
    {edit && <RuleDialog rule={edit} devices={devices.data?.items ?? []} onClose={() => setEdit(null)} />}
    {del && <Confirm danger title="Delete this rule?" action="Delete rule" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate(del)} onClose={() => setDel(null)}>“{del.name}” stops detecting immediately. Alerts and incidents it already raised are kept.</Confirm>}</>;
}

/** Forecast rules are stored in seconds and edited in minutes. */
const minutes = (r: Partial<Rule>) => { const p = (r.kind === "forecast" ? r.params : {}) as Record<string, number>; return { window_min: (p.window_s ?? 600) / 60, horizon_min: (p.horizon_s ?? 3600) / 60, warmup_min: (p.warmup_s ?? 900) / 60 }; };

function RuleDialog({ rule, devices, onClose }: { rule: Partial<Rule>; devices: Device[]; onClose(): void }) {
  const [f, set] = useState({ name: rule.name ?? "", kind: rule.kind ?? "threshold", target: rule.device_id ? `d:${rule.device_id}` : rule.device_type ? `t:${rule.device_type}` : "", severity: rule.severity ?? "warning", opens_incident: rule.opens_incident ?? false, incident_title: rule.incident_title ?? "", cooldown_s: rule.cooldown_s ?? 60, enabled: rule.enabled ?? true });
  const [p, setP] = useState<Record<string, unknown>>({ op: ">", duration_s: 30, window_s: rule.kind === "repeated_error" ? 300 : 60, baseline_s: 600, change_pct: 50, min_change: 0, direction: "any", count: 5, min_severity: "error", codes: [], contains: "", ...rule.params, ...minutes(rule) });
  const save = useAction(() => {
    const n = (k: string) => Number(p[k]);
    const params = { threshold: { metric: p.metric, op: p.op, value: n("value"), duration_s: n("duration_s"), clear_value: p.clear_value === "" || p.clear_value === undefined ? n("value") : n("clear_value") }, rate_of_change: { metric: p.metric, window_s: n("window_s"), baseline_s: n("baseline_s"), change_pct: n("change_pct"), min_change: n("min_change"), direction: p.direction }, heartbeat: {}, forecast: { metric: p.metric, op: p.op, value: n("value"), window_s: n("window_min") * 60, horizon_s: n("horizon_min") * 60, warmup_s: n("warmup_min") * 60, min_change: n("min_change") }, repeated_error: { count: n("count"), window_s: n("window_s"), min_severity: p.min_severity }, alarm_pattern: { codes: String(p.codes).split(",").map((x) => x.trim()).filter(Boolean), contains: p.contains } }[f.kind];
    const { target, ...rest } = f;
    const body = { ...rest, params, device_id: target.startsWith("d:") ? target.slice(2) : null, device_type: target.startsWith("t:") ? target.slice(2) : null };
    return api(rule.id ? `/rules/${rule.id}` : "/rules", { method: rule.id ? "PUT" : "POST", body });
  }, () => { toast(rule.id ? "Rule saved" : "Rule added"); onClose(); });
  const pool = devices.filter((d) => !f.target || f.target === `d:${d.id}` || f.target === `t:${d.device_type}`);
  const metrics = [...new Map(pool.flatMap((d) => d.metrics).map((m) => [m.metric, m])).values()];
  const m = metrics.find((x) => x.metric === p.metric);
  const numField = (k: string, label: string, hint?: string, req = true) => <Field label={label} hint={hint}>{(id) => <input id={id} className="input" type="number" step="any" required={req} value={String(p[k] ?? "")} onChange={(e) => setP({ ...p, [k]: e.target.value })} />}</Field>;
  const pick = (k: string, label: string, opts: [string, string][]) => <Field label={label}>{(id) => <select id={id} className="select" required value={String(p[k] ?? "")} onChange={(e) => setP({ ...p, [k]: e.target.value })}>{opts.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>}</Field>;
  const metricPick = pick("metric", "Metric", [["", "Choose a metric"], ...metrics.map((x) => [x.metric, `${x.label}${x.unit ? ` (${x.unit})` : ""}`] as [string, string])]);
  return <Dialog wide title={rule.id ? "Edit detection rule" : "Add detection rule"} onClose={onClose} onSubmit={() => save.mutate()} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Saving…" : rule.id ? "Save rule" : "Add rule"}</button></>}>
    <div className="form two">
      <Field label="Name" wide>{(id) => <input id={id} className="input" required maxLength={160} value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} />}</Field>
      <Field label="Type">{(id) => <select id={id} className="select" value={f.kind} onChange={(e) => set({ ...f, kind: e.target.value })}>{Object.entries(KIND).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}</Field>
      <Field label="Applies to">{(id) => <select id={id} className="select" value={f.target} onChange={(e) => set({ ...f, target: e.target.value })}><option value="">All devices</option><optgroup label="Device type">{[...new Set(devices.map((d) => d.device_type))].map((t) => <option key={t} value={`t:${t}`}>{t}</option>)}</optgroup><optgroup label="One device">{devices.map((d) => <option key={d.id} value={`d:${d.id}`}>{d.external_id} {d.name}</option>)}</optgroup></select>}</Field>
      {f.kind === "threshold" && <>{metricPick}{pick("op", "Direction", [[">", "Above the limit"], ["<", "Below the limit"]])}{numField("value", `Limit${m?.unit ? ` (${m.unit})` : ""}`)}{numField("duration_s", "Held for (seconds)", "Ignores brief spikes shorter than this.")}{numField("clear_value", "Clears at", "Leave empty to clear at the limit itself. A gap prevents an alert from flapping.", false)}</>}
      {f.kind === "rate_of_change" && <>{metricPick}{pick("direction", "Direction", [["any", "Rise or fall"], ["up", "Rise"], ["down", "Fall"]])}{numField("change_pct", "Change of at least (%)")}{numField("window_s", "Within (seconds)")}{numField("baseline_s", "Compared with the previous (seconds)")}{numField("min_change", "Ignore changes smaller than", "In the metric's own unit.")}</>}
      {f.kind === "forecast" && <>{metricPick}{pick("op", "Heading", [[">", "Up towards the limit"], ["<", "Down towards the limit"]])}{numField("value", `Limit${m?.unit ? ` (${m.unit})` : ""}`, "Usually the same limit as your threshold rule.")}{numField("window_min", "Judge the trend over (minutes)", "Shorter reacts faster. Longer suits slow changes such as a disk filling.")}{numField("horizon_min", "Warn when the limit is within (minutes)", "It never looks further ahead than six times the trend it has seen.")}{numField("warmup_min", "Ignore after a start (minutes)", "For devices with a running signal. Machines warm up normally.")}</>}
      {f.kind === "repeated_error" && <>{numField("count", "Repeats")}{numField("window_s", "Within (seconds)")}{pick("min_severity", "Counting messages of", [["warning", "Warning or worse"], ["error", "Error or worse"], ["critical", "Critical only"]])}</>}
      {f.kind === "alarm_pattern" && <><Field label="Alarm codes" hint="Separate several with commas.">{(id) => <input id={id} className="input mono" value={String(p.codes)} onChange={(e) => setP({ ...p, codes: e.target.value })} />}</Field><Field label="Or message contains">{(id) => <input id={id} className="input" value={String(p.contains)} onChange={(e) => setP({ ...p, contains: e.target.value })} />}</Field></>}
      {f.kind === "heartbeat" && <div className="wide"><Note>The timeout is set on each device, so its status and this rule always agree.</Note></div>}
      <Field label="Severity">{(id) => <select id={id} className="select" value={f.severity} onChange={(e) => set({ ...f, severity: e.target.value as Severity })}>{["info", "warning", "high", "critical"].map((s) => <option key={s} value={s}>{cap(s)}</option>)}</select>}</Field>
      <Field label="Quiet period after clearing (seconds)">{(id) => <input id={id} className="input" type="number" min={0} value={f.cooldown_s} onChange={(e) => set({ ...f, cooldown_s: +e.target.value })} />}</Field>
      <label className="check wide"><input type="checkbox" checked={f.opens_incident} onChange={(e) => set({ ...f, opens_incident: e.target.checked })} /><span>Open an incident when this fires<br /><span className="muted small">Otherwise it raises an alert, which is added to any incident already open on the device.</span></span></label>
      {f.opens_incident && <Field wide label="Incident title" hint="{device} is replaced with the device name. Leave empty to use the rule name.">{(id) => <input id={id} className="input" value={f.incident_title} onChange={(e) => set({ ...f, incident_title: e.target.value })} />}</Field>}
      <label className="check wide"><input type="checkbox" checked={f.enabled} onChange={(e) => set({ ...f, enabled: e.target.checked })} />Rule is on</label>
      {save.error && <div className="wide"><Note tone="bad">{save.error.message}</Note></div>}
    </div></Dialog>;
}
