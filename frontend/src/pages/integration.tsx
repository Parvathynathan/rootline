import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, useAction, useApi } from "../lib/api";
import { useSession } from "../lib/session";
import { between, cap, n0, stamp } from "../lib/format";
import type { IntegrationDetail } from "../lib/types";
import { Ago, Confirm, Dialog, Empty, Note, PageHead, Panel, Query, SimTag, Status, toast } from "../components/ui";
import { DeviceTile } from "./overview";
import { EventTable } from "../components/rows";
import { IntegrationForm, TokenBox } from "../components/integration-form";
import { Caps } from "./device";

export default function IntegrationPage() {
  const { id } = useParams();
  const { can } = useSession();
  const nav = useNavigate();
  const q = useApi<IntegrationDetail>(`/integrations/${id}`, { every: 5000 });
  const [edit, setEdit] = useState(false), [del, setDel] = useState(false), [rotate, setRotate] = useState(false), [token, setToken] = useState("");
  const test = useAction(() => api<{ ok: boolean; connect_ms: number }>(`/integrations/${id}/test`, { method: "POST" }));
  const toggle = useAction((enabled: boolean) => api(`/integrations/${id}`, { method: "PATCH", body: { enabled } }), (_, e) => toast(e ? "Integration started" : "Integration paused"));
  const remove = useAction(() => api(`/integrations/${id}`, { method: "DELETE" }), () => { toast("Integration deleted"); nav("/app/integrations", { replace: true }); });
  const newToken = useAction(() => api<{ token: string }>(`/integrations/${id}/token`, { method: "POST" }), (r) => { setRotate(false); setToken(r.token); });
  return <Query q={q} rows={8}>{(i) => <>
    <PageHead title={i.name} crumbs={[["Integrations", "/app/integrations"]]} sub={<span className="row wrap"><Status s={i.state} label={i.state === "error" ? "Not connected" : undefined} />{i.state_since && <span>for {between(i.state_since)}</span>}<span>{i.label}</span>{i.simulated && <SimTag />}</span>}>
      {can("engineer") && <>{i.connector_type !== "agent" ? <button className="btn" disabled={test.isPending} onClick={() => test.mutate()}>{test.isPending ? "Testing…" : "Test connection"}</button> : <button className="btn" onClick={() => setRotate(true)}>Replace token</button>}<button className="btn" onClick={() => setEdit(true)}>Edit</button><button className="btn" disabled={toggle.isPending} onClick={() => toggle.mutate(!i.enabled)}>{i.enabled ? "Pause" : "Start"}</button><button className="btn danger" onClick={() => setDel(true)}>Delete</button></>}</PageHead>
    {test.data && <Note tone="ok">The connection works. It took {n0(test.data.connect_ms)} ms to connect and pass a health check.</Note>}{test.error && <Note tone="bad"><b>Connection test failed.</b> {test.error.message}</Note>}
    {i.state === "error" && i.last_error && !test.error && <Note tone="bad"><b>Not receiving data.</b> {i.last_error} <span className="muted">(<Ago t={i.last_error_at} />)</span> The connector keeps retrying by itself.</Note>}
    <div className="cols"><div className="stack">
      <Panel title={`Devices (${i.devices.length})`} actions={can("engineer") && <Link className="btn sm" to={`/app/devices/new?integration=${i.id}`}>Add device</Link>}>{i.devices.length ? <div className="fleet">{i.devices.map((d) => <DeviceTile key={d.id} d={d} />)}</div> : <Empty title="No devices use this integration yet" />}</Panel>
      <Panel title="Connector messages" actions={<Link className="small" to={`/app/events?integration=${i.id}&type=platform&range=7d`}>All</Link>}>{i.log.length ? <EventTable items={i.log} /> : <Empty title="No connector messages">Connection changes and rejected data are recorded here.</Empty>}</Panel></div>
      <div className="stack"><Panel title="Diagnostics" pad><dl className="kv"><dt>Readings stored</dt><dd className="num">{n0(i.stats.samples ?? 0)}</dd><dt>Events stored</dt><dd className="num">{n0(i.stats.events ?? 0)}</dd><dt>Rejected records</dt><dd className="num">{n0(i.stats.rejected ?? 0)}</dd><dt>Reconnects</dt><dd className="num">{n0(i.stats.reconnects ?? 0)}</dd><dt>Last data</dt><dd><Ago t={i.last_success_at} /></dd>{i.stats.last_issue && <><dt>Last rejection</dt><dd>{i.stats.last_issue}{i.stats.last_issue_at && <span className="muted small"> ({stamp(i.stats.last_issue_at)})</span>}</dd></>}</dl></Panel>
        <Panel title="Configuration" pad><dl className="kv"><dt>Mode</dt><dd>{cap(i.mode)}{i.mode !== "push" && `, every ${i.poll_interval_s} s`}</dd><dt>Capabilities</dt><dd><Caps c={i.capabilities} /></dd>{Object.entries(i.config).filter(([, v]) => v !== "").map(([k, v]) => [<dt key={k}>{cap(k)}</dt>, <dd key={k + "v"} className="mono">{String(v)}</dd>])}<dt>Credentials</dt><dd>{i.has_token ? "Gateway token (hash stored)" : i.has_secrets ? <>Stored encrypted{i.secrets_rotated_at && <>, changed <Ago t={i.secrets_rotated_at} /></>}</> : "None stored"}</dd></dl></Panel></div></div>
    {edit && <IntegrationForm existing={i} onClose={() => setEdit(false)} />}
    {token && <Dialog title="New gateway token" onClose={() => setToken("")} footer={<button className="btn primary" onClick={() => setToken("")}>Done</button>}><TokenBox token={token} /></Dialog>}
    {rotate && <Confirm title="Replace the gateway token?" action="Replace token" busy={newToken.isPending} error={newToken.error?.message} onConfirm={() => newToken.mutate()} onClose={() => setRotate(false)}>The current token stops working immediately. The gateway holds its data and sends it once you give it the new token.</Confirm>}
    {del && <Confirm danger title={`Delete ${i.name}?`} action="Delete integration" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate()} onClose={() => setDel(false)}>{i.devices.length ? `${i.devices.length} device${i.devices.length > 1 ? "s use" : " uses"} it. Delete or move those devices first.` : "Collection stops and stored credentials are erased. This cannot be undone."}</Confirm>}
  </>}</Query>;
}
