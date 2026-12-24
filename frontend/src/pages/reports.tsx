import { Link } from "react-router";
import { qs, useApi } from "../lib/api";
import { useFilters } from "../lib/params";
import { useSession } from "../lib/session";
import type { Page, Report } from "../lib/types";
import { At, Empty, PageHead, Pager, Panel, Query, SearchBox, Sev, SimTag, Status } from "../components/ui";
import { LinkRow } from "../components/rows";
import { stamp } from "../lib/format";

export default function Reports() {
  const { site } = useSession();
  const [f, set] = useFilters();
  const offset = +f("offset") || 0;
  const q = useApi<Page<Report>>(`/reports${qs({ q: f("q"), site_id: site, limit: 25, offset })}`, { every: 10000 });
  return <><PageHead title="Reports" sub="A dated record of each failure: evidence, probable cause, what is still unknown, and what to check." />
    <div className="filters"><SearchBox value={f("q")} onChange={(v) => set("q", v)} placeholder="Search reference or title" /></div>
    <Panel><Query q={q} empty={(d) => !d.items.length && <Empty title={f("q") ? "No reports match" : "No reports yet"}>{f("q") ? "Try a different search." : "A report is generated when an investigation completes."}</Empty>}>{(d) => <><div className="scroll"><table className="stackable"><thead><tr><th>Report</th><th>Severity</th><th>Device</th><th>Incident now</th><th>Generated</th></tr></thead><tbody>
      {d.items.map((r) => <LinkRow key={r.id} to={`/app/reports/${r.id}`}><td><Link className="main" to={`/app/reports/${r.id}`}>{r.title}</Link><div className="muted small"><span className="mono">{r.ref}</span> {r.summary}</div></td><td data-l="Severity"><Sev s={r.severity} /></td><td data-l="Device"><div><Link to={`/app/devices/${r.device.id}`}>{r.device.external_id}</Link>{r.device.simulated && <> <SimTag /></>}<div className="muted small">{r.device.site}</div></div></td><td data-l="Incident now"><div><Status s={r.current_status} /><div className="small"><Link to={`/app/incidents/${r.incident.id}`}>{r.incident.ref}</Link></div></div></td><td data-l="Generated" className="nowrap"><At t={r.created_at} f={stamp} /></td></LinkRow>)}</tbody></table></div><Pager total={d.total} limit={25} offset={offset} onChange={(o) => set("offset", o ? String(o) : "")} /></>}</Query></Panel></>;
}
