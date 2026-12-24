import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { Plus, Radar, Trash2 } from "lucide-react";
import { api, useAction, useApi } from "../lib/api";
import { cap, num } from "../lib/format";
import type { DeviceDetail, DiscoveredPoint, Integration, Site } from "../lib/types";
import { Dialog, Empty, Field, Note, PageHead, Panel, Query, toast } from "../components/ui";

interface Row { metric: string; label: string; unit: string; role: string; source: Record<string, unknown> }
/** What each protocol needs to find a reading, and what it needs once per device. */
const SOURCE: Record<string, { row: [string, string, string?][]; device: [string, string, string][] }> = {
  opcua: { row: [["node_id", "Node ID"]], device: [["event_source", "Event source name", "The name this device's alarms carry in OPC UA events. Defaults to the device ID."]] },
  mqtt: { row: [["key", "JSON key"]], device: [["telemetry_topic", "Telemetry topic", "Topic carrying a JSON object of readings."], ["events_topic", "Events topic", "Optional topic carrying alarms and log messages."]] },
  modbus: { row: [["address", "Register"], ["kind", "Table", "holding,input"], ["type", "Type", "uint16,int16,uint32,int32,float32"], ["scale", "Scale"]], device: [["unit_id", "Unit ID", "The Modbus unit (slave) address, usually 1 to 247."]] },
  http: { row: [["pointer", "JSON pointer"]], device: [["path", "Metrics path", "Defaults to the integration's discovery path."], ["events_path", "Events path", "Optional path returning recent errors as a JSON list."]] },
  agent: { row: [], device: [] },
};
const ROLES = ["temperature", "vibration", "current", "speed", "flow", "pressure", "latency", "error_rate", "memory", "cpu", "disk", "load", "state"];
const TYPES = ["motor", "pump", "compressor", "chiller", "plc", "sensor", "ups", "server", "host", "application", "gateway"];
const key = (s: string) => s.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+|_+$/g, "").slice(0, 63);
const words = (s: string) => cap(s.replace(/([a-z])([A-Z])/g, "$1 $2").replaceAll("_", " ").toLowerCase());

export default function DeviceForm() {
  const { id } = useParams();
  const existing = useApi<DeviceDetail>(id ? `/devices/${id}` : null, { every: false });
  const sites = useApi<Site[]>("/sites"), ints = useApi<Integration[]>("/integrations");
  if (id) return <Query q={existing}>{(d) => <Form key={d.id} d={d} sites={sites.data ?? []} ints={ints.data ?? []} />}</Query>;
  return <Query q={sites}>{(s) => <Query q={ints}>{(i) => !i.length || !s.length ? <><PageHead title="Add device" crumbs={[["Devices & Systems", "/app/devices"]]} /><div className="panel"><Empty title={i.length ? "Add a site first" : "Connect a data source first"} action={<Link className="btn primary" to={i.length ? "/app/settings/sites" : "/app/integrations"}>{i.length ? "Go to sites" : "Add an integration"}</Link>}>A device needs {i.length ? "a site it belongs to" : "an integration that supplies its data"}.</Empty></div></> : <Form sites={s} ints={i} />}</Query>}</Query>;
}

function Form({ d, sites, ints }: { d?: DeviceDetail; sites: Site[]; ints: Integration[] }) {
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const [f, set] = useState({ external_id: d?.external_id ?? "", name: d?.name ?? "", device_type: d?.device_type ?? "", site_id: d?.site_id ?? sites[0]?.id ?? "", integration_id: d?.integration.id ?? sp.get("integration") ?? ints[0]?.id ?? "", asset_group: d?.asset_group ?? "", criticality: d?.criticality ?? "medium", impact_note: d?.impact_note ?? "", heartbeat_timeout_s: d?.heartbeat_timeout_s ?? 60 });
  const [src, setSrc] = useState<Record<string, unknown>>(d?.source_config ?? {});
  const [rows, setRows] = useState<Row[]>(d?.metrics.map((m) => ({ ...m, role: m.role ?? "", source: m.source ?? {} })) ?? []);
  const [disc, setDisc] = useState(false);
  useEffect(() => { document.title = `${d ? "Edit" : "Add"} device`; }, [d]);
  const integ = ints.find((i) => i.id === f.integration_id), type = integ?.connector_type ?? d?.integration.connector_type ?? "agent", spec = SOURCE[type];
  const t = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => set({ ...f, [k]: e.target.value }) });
  const numeric = new Set(["address", "scale", "unit_id"]);
  const clean = (o: Record<string, unknown>) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== "" && v !== undefined).map(([k, v]) => [k, numeric.has(k) ? Number(v) : v]));
  const save = useAction(() => {
    const body: Record<string, unknown> = { ...f, heartbeat_timeout_s: Number(f.heartbeat_timeout_s), source_config: clean(src), metrics: rows.map((r) => ({ ...r, role: r.role || null, source: clean(r.source) })) };
    if (d) { delete body.external_id; delete body.integration_id; }
    return api<{ id: string }>(d ? `/devices/${d.id}` : "/devices", { method: d ? "PATCH" : "POST", body });
  }, (r) => { toast(d ? "Device saved" : "Device added. Readings appear once the connector sends them."); nav(`/app/devices/${d?.id ?? (r as { id: string }).id}`); });
  const upd = (i: number, p: Partial<Row>) => setRows(rows.map((r, n) => (n === i ? { ...r, ...p } : r)));
  const badKeys = rows.map((r) => r.metric).filter((m, i, a) => a.indexOf(m) !== i);

  return <form className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
    <PageHead title={d ? `Edit ${d.external_id}` : "Add device"} crumbs={[["Devices & Systems", "/app/devices"], ...(d ? [[d.external_id, `/app/devices/${d.id}`] as [string, string]] : [])]} />
    <Panel title="Identity" pad><div className="form two">
      <Field label="Device ID" hint={d ? "The ID cannot change, because recorded history refers to it." : "The tag people use on site, for example M-204."}>{(id) => <input id={id} className="input mono" required disabled={!!d} pattern="[A-Za-z0-9][A-Za-z0-9 ._:\/\-]*" {...t("external_id")} />}</Field>
      <Field label="Name">{(id) => <input id={id} className="input" required placeholder="Infeed conveyor motor" {...t("name")} />}</Field>
      <Field label="Type" hint="Detection rules and analysis can target a type.">{(id) => <><input id={id} className="input" required list="types" {...t("device_type")} /><datalist id="types">{TYPES.map((x) => <option key={x} value={x} />)}</datalist></>}</Field>
      <Field label="Site">{(id) => <select id={id} className="select" required {...t("site_id")}>{sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
      <Field label="Asset group">{(id) => <input id={id} className="input" placeholder="Line 2" {...t("asset_group")} />}</Field>
      <Field label="Criticality">{(id) => <select id={id} className="select" {...t("criticality")}>{["low", "medium", "high", "critical"].map((x) => <option key={x} value={x}>{cap(x)}</option>)}</select>}</Field>
      <Field wide label="What happens if it fails" hint="Shown as the impact in failure reports.">{(id) => <textarea id={id} className="textarea" {...t("impact_note")} />}</Field>
    </div></Panel>
    <Panel title="Connection" pad><div className="form two">
      <Field label="Integration" hint={integ && `${integ.label}, ${integ.mode}`}>{(id) => <select id={id} className="select" required disabled={!!d} value={f.integration_id} onChange={(e) => { set({ ...f, integration_id: e.target.value }); setSrc({}); setRows(rows.map((r) => ({ ...r, source: {} }))); }}>{(d ? [d.integration_detail] : ints).map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>}</Field>
      <Field label="Report offline after (seconds without data)">{(id) => <input id={id} className="input" type="number" min={10} max={86400} required {...t("heartbeat_timeout_s")} />}</Field>
      {spec.device.map(([k, l, h]) => <Field key={k} label={l} hint={h}>{(id) => <input id={id} className="input mono" type={numeric.has(k) ? "number" : "text"} value={String(src[k] ?? "")} onChange={(e) => setSrc({ ...src, [k]: e.target.value })} />}</Field>)}
    </div></Panel>
    <Panel title="Readings" actions={<>{integ?.capabilities.discovery && <button type="button" className="btn sm" onClick={() => setDisc(true)}><Radar size={14} />Discover</button>}<button type="button" className="btn sm" onClick={() => setRows([...rows, { metric: "", label: "", unit: "", role: "", source: {} }])}><Plus size={14} />Add reading</button></>}>
      {!rows.length ? <Empty title="No readings mapped yet">{integ?.capabilities.discovery ? "Discover what the source offers, or add a reading by hand." : type === "agent" ? "Add the metric names the gateway will send." : "Add each register or value you want to record."}</Empty> :
        <div className="scroll"><table><thead><tr><th>Label</th><th>Key</th><th>Unit</th><th>Measures</th>{spec.row.map(([k, l]) => <th key={k}>{l}</th>)}<th><span className="sr">Remove</span></th></tr></thead><tbody>{rows.map((r, i) => <tr key={i}>
          <td style={{ minWidth: 150 }}><input className="input" aria-label="Label" required value={r.label} onChange={(e) => upd(i, { label: e.target.value, metric: !r.metric || r.metric === key(r.label) ? key(e.target.value) : r.metric })} /></td><td style={{ minWidth: 140 }}><input className="input mono" aria-label="Key" required pattern="[a-z][a-z0-9_]*" aria-invalid={badKeys.includes(r.metric)} value={r.metric} onChange={(e) => upd(i, { metric: e.target.value })} /></td><td style={{ minWidth: 76 }}><input className="input" aria-label="Unit" maxLength={16} value={r.unit} onChange={(e) => upd(i, { unit: e.target.value })} /></td>
          <td style={{ minWidth: 130 }}><select className="select" aria-label="Measures" value={r.role} onChange={(e) => upd(i, { role: e.target.value })}><option value="">Other</option>{ROLES.map((x) => <option key={x} value={x}>{x === "state" ? "Running state" : cap(x)}</option>)}</select></td>
          {spec.row.map(([k, l, opts]) => <td key={k} style={{ minWidth: opts ? 104 : k === "node_id" || k === "pointer" ? 220 : 96 }}>{opts ? <select className="select" aria-label={l} value={String(r.source[k] ?? opts.split(",")[0])} onChange={(e) => upd(i, { source: { ...r.source, [k]: e.target.value } })}>{opts.split(",").map((o) => <option key={o}>{o}</option>)}</select> : <input className="input mono" aria-label={l} required={k !== "scale" && k !== "key"} type={numeric.has(k) ? "number" : "text"} step="any" value={String(r.source[k] ?? "")} onChange={(e) => upd(i, { source: { ...r.source, [k]: e.target.value } })} />}</td>)}
          <td><button type="button" className="btn ghost sm icon" aria-label={`Remove ${r.label || "reading"}`} onClick={() => setRows(rows.filter((_, n) => n !== i))}><Trash2 size={14} /></button></td></tr>)}</tbody></table></div>}
      {badKeys.length > 0 && <div style={{ padding: 12 }}><Note tone="bad">Each key can be used once. Duplicate: {badKeys.join(", ")}.</Note></div>}</Panel>
    {save.error && <Note tone="bad">{save.error.message}</Note>}
    <div className="row"><button className="btn primary" disabled={save.isPending || badKeys.length > 0}>{save.isPending ? "Saving…" : d ? "Save device" : "Add device"}</button><Link className="btn" to={d ? `/app/devices/${d.id}` : "/app/devices"}>Cancel</Link></div>
    {disc && integ && <Discover integ={integ} have={rows} onClose={() => setDisc(false)} onAdd={(pts) => {
      const used = new Set(rows.map((r) => r.metric));
      setRows([...rows, ...pts.map((p) => { let k = key(p.label) || "value"; while (used.has(k)) k += "_2"; used.add(k); const { topic, path, ...source } = p.source as Record<string, unknown>; return { metric: k, label: words(p.label), unit: p.unit, role: ROLES.find((r) => key(p.label).includes(r.slice(0, 4))) ?? (/run|state/i.test(p.label) ? "state" : ""), source }; })]);
      const topic = pts[0]?.source.topic; if (type === "mqtt" && topic && !src.telemetry_topic) setSrc({ ...src, telemetry_topic: topic });
      setDisc(false);
    }} />}
  </form>;
}

function Discover({ integ, have, onAdd, onClose }: { integ: Integration; have: Row[]; onAdd(p: DiscoveredPoint[]): void; onClose(): void }) {
  const [sel, setSel] = useState<string[]>([]), [q, setQ] = useState("");
  const run = useAction(() => api<DiscoveredPoint[]>(`/integrations/${integ.id}/discover`, { method: "POST" }));
  useEffect(() => { run.mutate(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const known = new Set(have.map((r) => JSON.stringify(Object.values(r.source))));
  const pts = (run.data ?? []).filter((p) => `${p.path} ${p.label} ${p.group}`.toLowerCase().includes(q.toLowerCase()));
  const groups = [...new Set(pts.map((p) => p.group))];
  return <Dialog wide title={`Readings available from ${integ.name}`} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={!sel.length} onClick={() => onAdd((run.data ?? []).filter((p) => sel.includes(p.path)))}>{sel.length ? `Add ${sel.length} reading${sel.length > 1 ? "s" : ""}` : "Add readings"}</button></>}>
    {run.error ? <div className="stack tight"><Note tone="bad">{run.error.message}</Note><div><button className="btn" onClick={() => run.mutate()}>Try again</button></div></div> : !run.data ? <p role="status" className="muted">Asking the source what it offers. This can take a few seconds.</p> : !run.data.length ? <Empty title="The source reported nothing">It answered, but offered no numeric values. You can still add readings by hand.</Empty> : <div className="stack">
      <input className="input" type="search" aria-label="Filter readings" placeholder="Filter by name" value={q} onChange={(e) => setQ(e.target.value)} />
      {groups.map((g) => { const mine = pts.filter((p) => p.group === g), paths = mine.map((p) => p.path), all = paths.every((p) => sel.includes(p)); return <section key={g}><div className="row between" style={{ marginBottom: 6 }}><h3 className="mono">{g || "Top level"}</h3><button type="button" className="btn ghost sm" onClick={() => setSel(all ? sel.filter((s) => !paths.includes(s)) : [...new Set([...sel, ...paths])])}>{all ? "Clear" : "Select all"}</button></div>
        <ul className="list panel">{mine.map((p) => <li key={p.path}><label className="check"><input type="checkbox" checked={sel.includes(p.path)} onChange={(e) => setSel(e.target.checked ? [...sel, p.path] : sel.filter((s) => s !== p.path))} /><span className="grow">{p.label}{known.has(JSON.stringify(Object.values(p.source))) && <span className="tag" style={{ marginLeft: 6 }}>Already mapped</span>}<span className="mono muted small" style={{ display: "block", overflowWrap: "anywhere" }}>{p.path}</span></span><b className="num nowrap">{p.value === null ? "" : `${num(p.value)} ${p.unit}`}</b></label></li>)}</ul></section>; })}
      {!pts.length && <p className="muted">Nothing matches “{q}”.</p>}</div>}
  </Dialog>;
}
