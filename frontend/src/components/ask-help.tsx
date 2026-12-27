import { useEffect, useRef, useState } from "react";
import { ImagePlus, LifeBuoy, X } from "lucide-react";
import { useLocation, useNavigate } from "react-router";
import { api, useAction, useApi } from "../lib/api";
import { asDataUrl, raw } from "../lib/manuals";
import { useSession } from "../lib/session";
import type { Device, IncidentDetail, Page, ServiceRequest } from "../lib/types";
import { Dialog, Field, Note, toast } from "./ui";

export const MAX_PHOTO = 15 * 1024 * 1024;
export const sendPhoto = (id: string, f: File) => raw(`/service/requests/${id}/photos`, { method: "POST", body: f, headers: { "Content-Type": "application/octet-stream" } });

/** Choose or take a photo. On a phone this offers the camera. */
export function PhotoButton({ onPick, disabled }: { onPick(f: File): void; disabled?: boolean }) {
  const ref = useRef<HTMLInputElement>(null);
  return <><input ref={ref} type="file" className="sr" tabIndex={-1} aria-label="Photo file" accept="image/jpeg,image/png,image/webp" onChange={(e) => {
    const f = e.target.files?.[0]; e.target.value = "";
    if (f && f.size > MAX_PHOTO) toast("The photo is larger than 15 MB. Take it at a lower resolution.", true); else if (f) onPick(f);
  }} /><button type="button" className="btn" disabled={disabled} onClick={() => ref.current!.click()}><ImagePlus size={15} />Add photo</button></>;
}
export function PhotoPreview({ file, onRemove }: { file: File; onRemove(): void }) {
  const [url, set] = useState("");
  useEffect(() => { let on = true; asDataUrl(file).then((u) => on && set(u), () => {}); return () => { on = false; }; }, [file]);
  return <span className="photo-chip">{url && <img src={url} alt="" />}<span className="clip">{file.name}</span><button type="button" className="btn ghost sm icon" aria-label={`Remove ${file.name}`} onClick={onRemove}><X size={14} /></button></span>;
}

export function AskForHelp() {
  const { can } = useSession(), [open, setOpen] = useState(false);
  if (!can("operator")) return null;
  return <><button className="btn help-btn" onClick={() => setOpen(true)} aria-label="Ask for help"><LifeBuoy size={15} /><span className="hide-xs">Ask for help</span></button>{open && <HelpDialog onClose={() => setOpen(false)} />}</>;
}

/** Knows which machine or incident the person was looking at when they pressed the button. */
export function HelpDialog({ onClose }: { onClose(): void }) {
  const loc = useLocation(), nav = useNavigate();
  const [, page, pid] = /^\/app\/(devices|incidents)\/([0-9a-f]{32})/.exec(loc.pathname) ?? [];
  const inc = useApi<IncidentDetail>(page === "incidents" ? `/incidents/${pid}` : null), devices = useApi<Page<Device>>("/devices?limit=500");
  const [picked, setPicked] = useState<string | null>(page === "devices" ? pid : null);
  const [f, set] = useState({ title: "", text: "", kind: "issue", urgent: false }), [photos, setPhotos] = useState<File[]>([]);
  const device = picked ?? inc.data?.device.id ?? "";
  const linked = inc.data && device === inc.data.device.id ? inc.data : null;
  const save = useAction(async () => {
    const r = await api<ServiceRequest & { notified: number }>("/service/requests", { method: "POST", body: { ...f, device_id: device || null, incident_id: linked?.id ?? null } });
    const failed: string[] = [];
    for (const p of photos) await sendPhoto(r.id, p).catch((e: Error) => failed.push(`${p.name}: ${e.message}`));
    return { r, failed };
  }, ({ r, failed }) => {
    if (r.notified) toast(`${r.ref} sent to ${r.notified} ${r.notified === 1 ? "person" : "people"}`); else toast(`${r.ref} is saved, but nobody could be notified. Contact someone directly.`, true);
    if (failed.length) toast(`Not every photo was sent. ${failed.join(" ")}`, true);
    onClose(); nav(`/app/service/${r.id}`);
  });
  return <Dialog title="Ask for help" onClose={onClose} onSubmit={() => save.mutate()} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={!f.title.trim() || save.isPending || (page === "incidents" && inc.isPending)}>{save.isPending ? "Sending…" : "Send to the team"}</button></>}><div className="form">
    <div className="seg" role="group" aria-label="Type" style={{ justifySelf: "start" }}>{[["issue", "Something is wrong"], ["question", "I have a question"]].map(([v, l]) => <button type="button" key={v} aria-pressed={f.kind === v} onClick={() => set({ ...f, kind: v })}>{l}</button>)}</div>
    <Field label={f.kind === "issue" ? "What is wrong?" : "What do you want to know?"}>{(id) => <input id={id} className="input" autoFocus required maxLength={160} value={f.title} onChange={(e) => set({ ...f, title: e.target.value })} placeholder={f.kind === "issue" ? "Such as: C-301 is making a loud noise" : "Such as: How do I read this chart?"} />}</Field>
    <Field label="Details (optional)">{(id) => <textarea id={id} className="textarea" maxLength={4000} value={f.text} onChange={(e) => set({ ...f, text: e.target.value })} placeholder="When it started, what you saw or heard, what you already tried" />}</Field>
    <Field label="Machine" hint={linked && `${linked.ref} is attached: ${linked.title}`}>{(id) => <select id={id} className="select" value={device} onChange={(e) => setPicked(e.target.value)}><option value="">No particular machine</option>{(devices.data?.items ?? []).map((d) => <option key={d.id} value={d.id}>{d.external_id} {d.name}</option>)}</select>}</Field>
    <label className="check"><input type="checkbox" checked={f.urgent} onChange={(e) => set({ ...f, urgent: e.target.checked })} /><span><b>Urgent</b><br /><span className="muted small">A machine has stopped, or will soon. The team is reminded sooner.</span></span></label>
    <div className="row wrap"><PhotoButton disabled={photos.length >= 5} onPick={(p) => setPhotos([...photos, p])} />{photos.map((p, i) => <PhotoPreview key={i} file={p} onRemove={() => setPhotos(photos.filter((_, n) => n !== i))} />)}</div>
    <Note>In danger, follow your site's emergency procedure first. This message does not stop a machine.</Note>
    {save.error && <Note tone="bad">{save.error.message}</Note>}</div></Dialog>;
}
