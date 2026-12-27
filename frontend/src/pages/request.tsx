import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { api, qs, useAction, useApi } from "../lib/api";
import { useLiveValues } from "../lib/live";
import { usePicture } from "../lib/manuals";
import { useSession } from "../lib/session";
import { day, hm, reading } from "../lib/format";
import type { DeviceDetail, Manual, Member, ServiceMessage, ServiceRequestDetail } from "../lib/types";
import { PhotoButton, PhotoPreview, sendPhoto } from "../components/ask-help";
import { Ago, At, Confirm, Dialog, Field, Note, PageHead, Panel, Query, Sev, SimTag, Status, toast } from "../components/ui";
import { REQUEST_STATUS, Urgent } from "./service";

export default function RequestPage() {
  const { id } = useParams();
  const { can, me } = useSession();
  const q = useApi<ServiceRequestDetail>(`/service/requests/${id}`, { every: 5000, keep: false });
  const members = useApi<Member[]>(can("admin") ? "/members" : null);
  const [dlg, setDlg] = useState<"" | "solve" | "reopen" | "confirm">("");
  const act = useAction(({ path, body, method = "POST" }: { path: string; body?: object; method?: string; msg: string }) => api(`/service/requests/${id}/${path}`, { method, body: body ?? {} }), (_, v) => { toast(v.msg); setDlg(""); });
  const close = () => { act.reset(); setDlg(""); };

  // Reading the conversation clears its notifications, but only while the person can actually see it.
  const last = q.data?.messages.at(-1)?.id, seen = useAction(() => api(`/service/requests/${id}/read`, { method: "POST" })), mark = useRef(seen.mutate);
  mark.current = seen.mutate;
  useEffect(() => {
    if (!last) return;
    const look = () => { if (!document.hidden) { mark.current(); document.removeEventListener("visibilitychange", look); } };
    document.addEventListener("visibilitychange", look); look();
    return () => document.removeEventListener("visibilitychange", look);
  }, [id, last]);

  return <Query q={q} rows={10}>{(r) => {
    const open = ["new", "in_progress", "waiting"].includes(r.status), op = can("operator"), eng = can("engineer"), mine = r.assignee?.id === me.id, asked = r.opened_by.id === me.id;
    return <><PageHead title={r.title} crumbs={[["Service Desk", "/app/service"]]} sub={<span className="row wrap" style={{ gap: "4px 14px" }}><span className="mono">{r.ref}</span>{r.urgent && <Urgent />}<Status s={r.status} label={REQUEST_STATUS[r.status]} /><span>{r.opened_by.name}, <Ago t={r.created_at} /></span></span>}>
      {eng && open && !mine && <button className={`btn ${r.assignee ? "" : "primary"}`} disabled={act.isPending} onClick={() => act.mutate({ path: "take", body: { from_id: r.assignee?.id ?? null }, msg: `You are helping with ${r.ref}` })}>{r.assignee ? "Take over" : "Take this"}</button>}
      {eng && open && <button className={`btn ${mine ? "primary" : ""}`} onClick={() => setDlg("solve")}>Mark as solved</button>}
      {op && r.status === "solved" && (asked || !mine) && <button className="btn primary" onClick={() => setDlg("confirm")}>It works now</button>}
      {op && !open && <button className="btn" onClick={() => setDlg("reopen")}>{r.status === "solved" ? "Still not working" : "Reopen"}</button>}
      {op && open && <button className="btn" disabled={act.isPending} onClick={() => act.mutate({ path: "urgent", method: "PUT", body: { urgent: !r.urgent }, msg: r.urgent ? "Marked as not urgent" : "Marked as urgent. The team was told." })}>{r.urgent ? "Not urgent" : "Make urgent"}</button>}</PageHead>
      {act.error && !dlg && <Note tone="bad">{act.error.message}</Note>}
      {r.solution && !open && <Note tone="ok"><b>What solved it:</b> <span className="pre">{r.solution}</span></Note>}
      {r.status === "solved" && asked && <Note>Please check that it works, then press <b>It works now</b>. It closes by itself after 7 days.</Note>}
      <div className="cols"><Panel title="Conversation" className="chat"><Messages items={r.messages} me={me.id} />
        {!op ? <footer className="muted small">Your role can read this conversation but not write in it.</footer> : r.status === "closed" ? <footer className="muted small">This request is closed. Reopen it to write again.</footer> : <Composer r={r} />}</Panel>
        <div className="stack"><Panel title="Details" pad><dl className="kv">
          <dt>Asked by</dt><dd>{r.opened_by.name}</dd>
          <dt>{can("admin") && open ? <label htmlFor="helper">Helping</label> : "Helping"}</dt><dd>{can("admin") && open ? <select id="helper" className="select" value={r.assignee?.id ?? ""} disabled={act.isPending} onChange={(e) => act.mutate({ path: "assignee", method: "PUT", body: { user_id: e.target.value }, msg: "Request handed over" })}>
            <option value="" disabled>Nobody yet</option>{r.assignee && !members.data?.some((m) => m.user_id === r.assignee!.id && helps(m)) && <option value={r.assignee.id} disabled>{r.assignee.name}</option>}{members.data?.filter(helps).map((m) => <option key={m.user_id} value={m.user_id}>{m.name}{m.user_id === me.id ? " (you)" : ""}</option>)}</select> : r.assignee?.name ?? "Nobody yet"}</dd>
          <dt>Type</dt><dd>{r.kind === "issue" ? "Something is wrong" : "Question"}</dd><dt>Asked</dt><dd><At t={r.created_at} /></dd>
          {r.awaiting_since && <><dt>Waiting</dt><dd>For the team, since <Ago t={r.awaiting_since} /></dd></>}
          {r.incident && <><dt>Incident</dt><dd><Link to={`/app/incidents/${r.incident.id}`}>{r.incident.ref} {r.incident.title}</Link></dd></>}</dl></Panel>
          {r.device && <Machine id={r.device.id} />}</div></div>
      {dlg === "solve" && <TextDialog title={`Mark ${r.ref} as solved`} label="What solved it?" hint="The person who asked sees this, and the next one with the same problem can find it." action="Mark as solved" onClose={close} busy={act.isPending} error={act.error?.message} onSave={(solution) => act.mutate({ path: "solve", body: { solution }, msg: `${r.ref} marked as solved` })} />}
      {dlg === "reopen" && <TextDialog title={`Reopen ${r.ref}`} label="What is still wrong?" action="Reopen" onClose={close} busy={act.isPending} error={act.error?.message} onSave={(text) => act.mutate({ path: "reopen", body: { text }, msg: `${r.ref} reopened. The team was told.` })} />}
      {dlg === "confirm" && <Confirm title="Does it work now?" action="Yes, close it" busy={act.isPending} error={act.error?.message} onConfirm={() => act.mutate({ path: "confirm", msg: `${r.ref} closed` })} onClose={close}>The request closes. You can reopen it if the problem comes back.</Confirm>}
    </>; }}</Query>;
}
const helps = (m: Member) => m.is_active && (m.role === "engineer" || m.role === "admin");

function Messages({ items, me }: { items: ServiceMessage[]; me: string }) {
  const box = useRef<HTMLDivElement>(null), low = useRef(true), last = items.at(-1)?.id;
  const down = () => { const b = box.current; if (b && low.current) b.scrollTop = b.scrollHeight; };
  useEffect(() => { if (items.at(-1)?.author_id === me) low.current = true; down(); }, [last]); // stays put when the person has scrolled up to read
  let date = "";
  return <div className="messages" ref={box} role="log" aria-label="Messages" tabIndex={0} onScroll={(e) => { const b = e.currentTarget; low.current = b.scrollHeight - b.scrollTop - b.clientHeight < 60; }}>
    {items.map((m) => { const d = day(m.ts), head = d !== date; date = d; return <div key={m.id} style={{ display: "contents" }}>{head && <div className="msg-day">{d}</div>}
      {m.kind === "event" ? <div className="msg-event">{m.text} <time dateTime={m.ts}>{hm(m.ts)}</time></div>
        : <div className={`msg ${m.author_id === me ? "me" : ""} ${m.from_team ? "team" : ""}`}><div className="who"><b>{m.author_id === me ? "You" : m.author}</b>{m.from_team && <span className="tag">Team</span>}<time dateTime={m.ts}>{hm(m.ts)}</time></div>
          {m.kind === "photo" ? <Photo id={m.id} by={m.author} onLoad={down} /> : <div className="pre">{m.text}</div>}</div>}</div>; })}</div>;
}

function Photo({ id, by, onLoad }: { id: number; by: string; onLoad(): void }) {
  const q = usePicture(`/service/photos/${id}`), [big, setBig] = useState(false);
  if (q.error) return <span className="muted">The photo could not be loaded. <button className="btn sm" onClick={() => q.refetch()}>Try again</button></span>;
  if (!q.data) return <div className="skel" style={{ width: 220, height: 150 }} role="status" aria-label="Loading photo" />;
  return <><button className="photo" aria-label={`Open photo from ${by}`} onClick={() => setBig(true)}><img src={q.data} alt={`From ${by}`} onLoad={onLoad} /></button>{big && <Dialog wide title={`Photo from ${by}`} onClose={() => setBig(false)}><img src={q.data} alt={`From ${by}`} style={{ display: "block", maxWidth: "100%", margin: "0 auto" }} /></Dialog>}</>;
}

function Composer({ r }: { r: ServiceRequestDetail }) {
  const team = r.on_team;
  const [text, setText] = useState(""), [photo, setPhoto] = useState<File | null>(null), [needs, setNeeds] = useState(false);
  const send = useAction(async () => {
    // The photo goes first, so a refused one leaves the words in the box.
    if (photo) { await sendPhoto(r.id, photo); setPhoto(null); }
    if (text.trim()) await api(`/service/requests/${r.id}/messages`, { method: "POST", body: { text, needs_answer: team && needs } });
  }, () => { setText(""); setNeeds(false); });
  const ready = (!!text.trim() || !!photo) && !send.isPending;
  return <form className="composer" onSubmit={(e) => { e.preventDefault(); if (ready) send.mutate(); }}>
    <textarea className="textarea" aria-label="Message" placeholder={team ? `Write to ${r.opened_by.name}` : "Write to the team"} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && matchMedia("(pointer: fine)").matches) { e.preventDefault(); if (ready) send.mutate(); } }} />
    {send.error && <Note tone="bad">{send.error.message}</Note>}
    <div className="row wrap"><PhotoButton onPick={setPhoto} disabled={send.isPending} />{photo && <PhotoPreview file={photo} onRemove={() => setPhoto(null)} />}
      {team && r.status !== "solved" && <label className="check"><input type="checkbox" checked={needs} disabled={!text.trim()} onChange={(e) => setNeeds(e.target.checked)} />I need an answer</label>}<div className="grow" /><button className="btn primary" disabled={!ready}>{send.isPending ? "Sending…" : "Send"}</button></div></form>;
}

/** What the machine says right now, so nobody has to ask the operator to read it out. */
function Machine({ id }: { id: string }) {
  const q = useApi<DeviceDetail>(`/devices/${id}`, { every: 5000 }), manuals = useApi<Manual[]>(`/manuals${qs({ device_id: id })}`), live = useLiveValues(id);
  return <Panel title="Machine now" actions={<Link className="small" to={`/app/devices/${id}`}>Open</Link>} pad><Query q={q}>{(d) => { const now = { ...d.last_values, ...live }, alerts = d.alerts.filter((a) => a.state === "active"); return <div className="stack">
    <div><b>{d.external_id} {d.name}</b><div className="row wrap"><Status s={d.status} /><span className="muted small">Last seen <Ago t={d.last_seen_at} never="never" /></span>{d.simulated && <SimTag />}</div></div>
    {d.metrics.length > 0 && <dl className="kv">{d.metrics.map((m) => <div key={m.metric} style={{ display: "contents" }}><dt>{m.label}</dt><dd className="num">{now[m.metric] ? reading(now[m.metric].v, m) : "No reading"}</dd></div>)}</dl>}
    {alerts.length > 0 ? <div><h3>Active alerts</h3><ul className="claims">{alerts.slice(0, 5).map((a) => <li key={a.id}><Sev s={a.severity} /> {a.summary}</li>)}</ul></div> : <p className="muted small">No active alerts.</p>}
    {!!manuals.data?.length && <div><h3>Manuals</h3><ul>{manuals.data.map((m) => <li key={m.id}><Link to={`/app/manuals/${m.id}`}>{m.title}</Link></li>)}</ul></div>}</div>; }}</Query></Panel>;
}

function TextDialog({ title, label, hint, action, onSave, onClose, busy, error }: { title: string; label: string; hint?: string; action: string; onSave(x: string): void; onClose(): void; busy: boolean; error?: string }) {
  const [x, set] = useState("");
  return <Dialog title={title} onClose={onClose} onSubmit={() => onSave(x)} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy || !x.trim()}>{busy ? "Saving…" : action}</button></>}>
    <div className="form"><Field label={label} hint={hint}>{(id) => <textarea id={id} className="textarea" autoFocus required maxLength={4000} value={x} onChange={(e) => set(e.target.value)} />}</Field>{error && <Note tone="bad">{error}</Note>}</div></Dialog>;
}
