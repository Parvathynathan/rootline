import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useApi } from "../lib/api";
import { useSession } from "../lib/session";
import type { Integration } from "../lib/types";
import { Ago, Empty, PageHead, Panel, Query, SimTag, Status } from "../components/ui";
import { LinkRow } from "../components/rows";
import { IntegrationForm } from "../components/integration-form";
import { Caps } from "./device";
import { n0 } from "../lib/format";

export default function Integrations() {
  const q = useApi<Integration[]>("/integrations", { every: 5000 });
  const { can } = useSession();
  const [add, setAdd] = useState(false);
  const nav = useNavigate();
  return <><PageHead title="Integrations" sub="Connections to equipment and software. Every connector is read-only.">{can("engineer") && <button className="btn primary" onClick={() => setAdd(true)}>Add integration</button>}</PageHead>
    <Panel><Query q={q} empty={(d) => !d.length && <Empty title="No integrations yet" action={can("engineer") && <button className="btn primary" onClick={() => setAdd(true)}>Add integration</button>}>Connect OPC UA, Modbus TCP, MQTT, an HTTP endpoint, or a gateway that runs next to your equipment.</Empty>}>{(d) => <div className="scroll"><table className="stackable"><thead><tr><th>Integration</th><th>State</th><th>Collects</th><th className="r">Devices</th><th className="r">Readings</th><th className="r">Rejected</th><th>Last data</th></tr></thead><tbody>
      {d.map((i) => <LinkRow key={i.id} to={`/app/integrations/${i.id}`}><td><div className="row wrap"><Link className="main" to={`/app/integrations/${i.id}`}>{i.name}</Link>{i.simulated && <SimTag />}</div><div className="muted small">{i.label}, {i.mode}</div></td><td data-l="State"><div style={{ maxWidth: 300 }}><Status s={i.state} label={i.state === "error" ? "Not connected" : undefined} />{i.state === "error" && i.last_error && <div className="muted small">{i.last_error}</div>}</div></td><td data-l="Collects" className="small"><div style={{ maxWidth: 280 }}><Caps c={i.capabilities} /></div></td><td data-l="Devices" className="r num">{i.devices}</td><td data-l="Readings" className="r num">{n0(i.stats.samples ?? 0)}</td><td data-l="Rejected" className="r num">{n0(i.stats.rejected ?? 0)}</td><td data-l="Last data" className="nowrap"><Ago t={i.last_success_at} /></td></LinkRow>)}</tbody></table></div>}</Query></Panel>
    {add && <IntegrationForm onClose={() => setAdd(false)} onCreated={(id) => nav(`/app/integrations/${id}`)} />}</>;
}
