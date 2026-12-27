import { Component, Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import { Activity, Bell, BookOpen, Boxes, FileText, FlaskConical, Gauge, LifeBuoy, LogOut, Menu, Microscope, Plug, Radio, RotateCcw, ScrollText, Search, Settings, Siren, UserRound } from "lucide-react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, qs, useAction, useApi } from "../lib/api";
import { useLiveStream } from "../lib/live";
import { useSession } from "../lib/session";
import { span } from "../lib/format";
import type { Delivery, Meta, Overview, Page, Scenario, Site } from "../lib/types";
import { Ago, Confirm, Dialog, Empty, Loading, Note, Pick, Query, Sev, SevIcon, toast } from "./ui";
import { EventDrawer } from "./event-drawer";
import { AskForHelp } from "./ask-help";

const NAV = [
  ["/app", "Overview", Gauge], ["/app/insights", "Live Insights", Radio], ["/app/monitoring", "Monitoring", Activity], ["/app/devices", "Devices & Systems", Boxes], ["/app/integrations", "Integrations", Plug],
  ["/app/events", "Logs & Events", ScrollText], ["/app/incidents", "Incidents", Siren], ["/app/investigations", "AI Investigations", Microscope],
  ["/app/reports", "Reports", FileText], ["/app/manuals", "Manuals", BookOpen], ["/app/service", "Service Desk", LifeBuoy], ["/app/notifications", "Notifications", Bell], ["/app/settings", "Settings", Settings],
] as const;

export const useOverview = () => { const { site } = useSession(); return useApi<Overview>(`/overview${qs({ site_id: site })}`, { every: 5000 }); };

export function Shell() {
  const { site, setSite, org, me, setOrg } = useSession();
  useLiveStream(org.id);
  const loc = useLocation();
  const [nav, setNav] = useState(false);
  const meta = useApi<Meta>("/meta");
  const sites = useApi<Site[]>("/sites");
  const sys = useApi<{ collector: { alive: boolean; beat_at: string | null }; simulator: boolean }>("/system", { every: 10000 });
  const open = useApi<Page<unknown>>(`/incidents${qs({ status: "open", site_id: site, limit: 1 })}`, { every: 5000 });
  const help = useApi<{ attention: number }>("/service/summary", { every: 10000 });
  useEffect(() => { setNav(false); }, [loc.pathname]);
  useEffect(() => { if (!nav) return; const k = (e: KeyboardEvent) => e.key === "Escape" && setNav(false); addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, [nav]);

  return <div className="shell">
    <a href="#main" className="sr">Skip to content</a>
    <div className={`side ${nav ? "open" : ""}`} id="side" onClick={(e) => e.target === e.currentTarget && setNav(false)}>
      <Link to="/" className="brand"><img src="/indianmark.png" alt="INDIANMARK" width={75} height={46} /><span>{meta.data?.product ?? "Rootline"}</span></Link>
      <nav aria-label="Main">{NAV.map(([to, label, Icon]) => <NavLink key={to} to={to} end={to === "/app"}><Icon size={16} aria-hidden />{label}
        {label === "Incidents" && !!open.data?.total && <span className="count bad" title={`${open.data.total} not acknowledged`}>{open.data.total}</span>}
        {label === "Service Desk" && !!help.data?.attention && <span className="count bad" title={`${help.data.attention} need you`}>{help.data.attention}</span>}</NavLink>)}</nav>
      <div className="foot">
        {me.organizations.length > 1 ? <select className="select" aria-label="Organization" value={org.id} onChange={(e) => setOrg(e.target.value)}>{me.organizations.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select> : <strong>{org.name}</strong>}
        <span>Read-only access to equipment</span>
      </div>
    </div>
    <div>
      <div className="bar">
        <button className="btn ghost icon menu-btn" aria-label={nav ? "Close menu" : "Open menu"} aria-expanded={nav} aria-controls="side" onClick={(e) => { e.stopPropagation(); setNav(!nav); }}><Menu size={18} /></button>
        <Pick label="Site" value={site} onChange={setSite} options={[["", "All sites"], ...(sites.data ?? []).map((s) => [s.id, s.name] as [string, string])]} />
        <GlobalSearch /><div className="grow" /><AskForHelp /><Inbox /><Profile />
      </div>
      {org.is_demo && <DemoBar simulator={!!sys.data?.simulator} />}
      {sys.data && !sys.data.collector.alive && <div style={{ padding: "10px 24px 0" }}><Note tone="bad"><b>Collection has stopped.</b> The background worker last reported <Ago t={sys.data.collector.beat_at} never="never" />. Statuses and readings below may be out of date, and no new incidents will be detected until it restarts.</Note></div>}
      <main className="page" id="main" tabIndex={-1}><Boundary key={loc.pathname}><Suspense fallback={<Loading />}><Outlet /></Suspense></Boundary></main>
    </div>
    <EventDrawer />
    {nav && <button className="scrim" aria-label="Close menu" onClick={() => setNav(false)} />}
  </div>;
}

class Boundary extends Component<{ children: ReactNode }, { error?: Error }> {
  state: { error?: Error } = {};
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() { return this.state.error ? <div className="panel"><Empty title="This page hit an error" action={<button className="btn" onClick={() => this.setState({ error: undefined })}>Try again</button>}>{this.state.error.message}</Empty></div> : this.props.children; }
}

/** Popover that closes on Escape or an outside click. */
export function Pop({ label, button, children, wide, className = "btn ghost" }: { label: string; button: ReactNode; children: (close: () => void) => ReactNode; wide?: boolean; className?: string }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: PointerEvent) => { if (!ref.current!.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); ref.current!.querySelector("button")!.focus(); } };
    addEventListener("pointerdown", down); addEventListener("keydown", key);
    return () => { removeEventListener("pointerdown", down); removeEventListener("keydown", key); };
  }, [open]);
  return <div className="menu" ref={ref}><button className={className} aria-label={label} aria-expanded={open} onClick={() => setOpen(!open)}>{button}</button>{open && <div className={`pop ${wide ? "wide" : ""}`}>{children(() => setOpen(false))}</div>}</div>;
}

function GlobalSearch() {
  const [q, setQ] = useState(""), [term, setTerm] = useState(""), [open, setOpen] = useState(false), [i, setI] = useState(0);
  const nav = useNavigate();
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => { const h = setTimeout(() => setTerm(q.trim()), 200); return () => clearTimeout(h); }, [q]);
  useEffect(() => { const k = (e: KeyboardEvent) => { const t = e.target as HTMLElement; if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(t.tagName)) { e.preventDefault(); ref.current?.focus(); } }; addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, []);
  const res = useApi<{ kind: string; label: string; detail: string; link: string }[]>(term.length > 1 ? `/search${qs({ q: term })}` : null, { keep: false });
  const items = res.data ?? [];
  const go = (to: string) => { nav(to); setQ(""); setOpen(false); ref.current?.blur(); };
  return <div className="searchbox menu"><Search size={14} aria-hidden />
    <input ref={ref} className="input" type="search" role="combobox" aria-expanded={open && term.length > 1} aria-controls="search-results" aria-activedescendant={items[i] ? `sr-${i}` : undefined} aria-label="Search devices, incidents, manuals and reports" placeholder="Search devices, incidents, manuals" value={q}
      onChange={(e) => { setQ(e.target.value); setOpen(true); setI(0); }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
      onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setI(Math.min(items.length - 1, i + 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setI(Math.max(0, i - 1)); } else if (e.key === "Enter" && items[i]) go(items[i].link); else if (e.key === "Escape") { setQ(""); setOpen(false); } }} />
    {open && term.length > 1 && <div className="pop wide" style={{ left: 0, right: "auto" }} id="search-results" role="listbox">
      {res.isLoading ? <Loading rows={2} /> : items.length ? items.map((r, n) => <button key={r.link} id={`sr-${n}`} role="option" aria-selected={n === i} className="item" onMouseDown={(e) => { e.preventDefault(); go(r.link); }}><span className="tag">{r.kind}</span><span className="grow clip"><b>{r.label}</b> <span className="muted">{r.detail}</span></span></button>) : <div className="item muted">Nothing matches “{term}”.</div>}</div>}
  </div>;
}

function Inbox() {
  const q = useApi<Page<Delivery> & { unread: number }>("/notifications?limit=6", { every: 5000 });
  const read = useAction((ids: string[] | null) => api("/notifications/read", { method: "POST", body: { ids } }));
  const n = q.data?.unread ?? 0;
  return <div className="bell"><Pop wide label={`Notifications, ${n} unread`} className="btn ghost icon" button={<><Bell size={17} />{n > 0 && <span className="dot">{n > 99 ? "99+" : n}</span>}</>}>{(close) => <>
    <div className="row between" style={{ padding: "4px 9px 6px" }}><b>Notifications</b>{n > 0 && <button className="btn ghost sm" onClick={() => read.mutate(null)}>Mark all read</button>}</div>
    <Query q={q} rows={3} empty={(d) => !d.items.length && <div className="item muted">Nothing yet. Incidents and reports that match your notification rules appear here.</div>}>{(d) => <>{d.items.map((x) => <Link key={x.id} className="item top" to={x.notification.link} onClick={() => { if (!x.read_at) read.mutate([x.id]); close(); }}>
      <span className={`sev ${x.notification.severity}`} style={{ paddingTop: 4 }}><SevIcon s={x.notification.severity} /></span><span className="grow"><span style={{ fontWeight: x.read_at ? 450 : 640 }}>{x.notification.title}</span><br /><span className="muted small"><Ago t={x.created_at} /></span></span></Link>)}</>}</Query>
    <hr /><Link className="item" to="/app/notifications/inbox" onClick={close}>Open notifications</Link></>}</Pop></div>;
}

function Profile() {
  const { me, org } = useSession();
  const qc = useQueryClient(), nav = useNavigate();
  const out = async () => { await api("/auth/logout", { method: "POST" }); qc.clear(); nav("/login"); };
  return <Pop label="Your account" className="btn ghost icon" button={<UserRound size={17} />}>{(close) => <>
    <div style={{ padding: "6px 9px" }}><b>{me.name}</b><div className="muted small clip">{me.email}</div><div className="muted small">Role: {org.role}</div></div><hr />
    <Link className="item" to="/app/settings/profile" onClick={close}><Settings size={15} />Your settings</Link><button className="item" onClick={out}><LogOut size={15} />Sign out</button></>}</Pop>;
}

function DemoBar({ simulator }: { simulator: boolean }) {
  const { can } = useSession();
  const [open, setOpen] = useState(false), [reset, setReset] = useState(false);
  const q = useApi<Scenario[]>(simulator ? "/simulator/scenarios" : null, { every: open ? 1000 : 5000 });
  const start = useAction((s: Scenario) => api(`/simulator/scenarios/${s.id}`, { method: "POST" }), (_, s) => { toast(`${s.title}: started on the simulator`); setOpen(false); });
  const doReset = useAction(() => api("/simulator/reset", { method: "POST" }), () => { toast("Simulated equipment returned to normal operation"); setReset(false); });
  const run = q.data?.find((s) => s.running);
  return <div className="demo noprint"><span><b>Demonstration workspace.</b> <span className="hide-xs">Equipment is simulated, except the host monitoring this server.</span>{run && <> Running: {run.title}, {span((run.elapsed_s ?? 0) * 1000)}{run.elapsed_s! < run.failure_after_s && `, failure in ${span((run.failure_after_s - run.elapsed_s!) * 1000)}`}.</>}</span><div className="grow" />
    {simulator && <button className="btn sm" onClick={() => setOpen(true)} disabled={!can("operator")} title={can("operator") ? undefined : "Needs the operator role"}><FlaskConical size={14} />Trigger a failure</button>}
    {simulator && run && <button className="btn sm" onClick={() => setReset(true)} disabled={!can("operator")}><RotateCcw size={14} />Reset equipment</button>}
    {open && <Dialog title="Trigger a simulated failure" onClose={() => setOpen(false)}><div className="stack">
      <p className="muted">Each scenario changes the behaviour of simulated equipment. The platform sees it only through its normal connectors, so detection, investigation and reporting run exactly as they would for real signals.</p>
      <Query q={q}>{(d) => <ul className="list panel">{d.map((s) => <li key={s.id} className="row top"><div className="grow"><b>{s.title}</b><p className="muted">{s.summary}</p><p className="muted small">{s.failure_after_s ? `Fails about ${span(s.failure_after_s * 1000)} after starting.` : "Fails immediately."}</p></div><button className="btn sm" disabled={s.running || start.isPending} onClick={() => start.mutate(s)}>{s.running ? "Running" : "Start"}</button></li>)}</ul>}</Query>
      {start.error && <Note tone="bad">{start.error.message}</Note>}</div></Dialog>}
    {reset && <Confirm title="Reset simulated equipment?" action="Reset equipment" busy={doReset.isPending} error={doReset.error?.message} onConfirm={() => doReset.mutate()} onClose={() => setReset(false)}>Running scenarios stop and all simulated devices return to normal operation. Incidents and reports already recorded stay as they are.</Confirm>}
  </div>;
}
export { Sev };
