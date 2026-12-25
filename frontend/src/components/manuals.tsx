import { useState } from "react";
import { Link } from "react-router";
import { BookOpen } from "lucide-react";
import { api, qs, useAction, useApi } from "../lib/api";
import { addManual, pageLink, pageName } from "../lib/manuals";
import type { Device, Manual, ManualHit, ManualQuote, Page } from "../lib/types";
import { Checks, Dialog, Empty, Field, Note, Query, SearchBox, toast } from "./ui";
import { Cite, Section } from "./findings";

/** The quote with the words that matched the question picked out. */
export function Quote({ m }: { m: { quote: string; words?: string[]; more: boolean } }) {
  const words = [...(m.words ?? [])].sort((a, b) => b.length - a.length).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = words.length ? m.quote.split(new RegExp(`(?<![\\p{L}\\p{N}])(${words.join("|")})(?![\\p{L}\\p{N}])`, "gu")) : [m.quote];
  return <blockquote className="quote">“{parts.map((p, i) => (i % 2 ? <mark key={i}>{p}</mark> : p))}”{m.more && <span className="muted"> Continues on the page.</span>}</blockquote>;
}

const Where = ({ m }: { m: ManualHit }) => <><Link to={pageLink(m)} style={{ fontWeight: 620 }}>{m.title}, {pageName(m)}</Link>{m.section && <span className="muted">, {m.section}</span>}</>;

export function ManualQuotes({ items }: { items: (ManualQuote & { key: string })[] }) {
  return <><ul className="claims">{items.map((m) => <li key={m.key}><div><Where m={m} /> <Cite k={m.key} /></div><div className="muted small">Looked up for: {m.reasons.join("; ")}</div><Quote m={m} /></li>)}</ul>
    <p className="muted small" style={{ marginTop: 8 }}>Quoted word for word. It is general advice for this equipment, not a record of what happened.</p></>;
}
export const ManualSection = ({ items }: { items: (ManualQuote & { key: string })[] }) => items.length ? <Section title="What the manual says" hint="The exact pages to check"><ManualQuotes items={items} /></Section> : null;

export function ManualSearch({ device, manual }: { device?: string; manual?: string }) {
  const [term, setTerm] = useState("");
  const q = useApi<ManualHit[]>(term.trim().length > 1 ? `/manuals/search${qs({ q: term.trim(), device_id: device, manual_id: manual })}` : null, { keep: false });
  return <><div className="filters"><SearchBox value={term} onChange={setTerm} placeholder="Search by alarm code, part or question" /></div>
    {term.trim().length > 1 && <div className="panel"><Query q={q} rows={3} empty={(d) => !d.length && <Empty title={`Nothing found for “${term.trim()}”`}>Try the alarm code, the part name, or fewer words. The search looks for words as they are written in the manual.</Empty>}>{(d) => <ul className="list">{d.map((h) => <li key={h.manual_id + h.page}><Where m={h} /><Quote m={h} /></li>)}</ul>}</Query></div>}</>;
}

export function ManualList({ items, device }: { items: Manual[]; device?: boolean }) {
  return <ul className="list">{items.map((m) => <li key={m.id} className="row top" style={{ gap: 12 }}><BookOpen size={17} aria-hidden style={{ flex: "none", marginTop: 2, color: "var(--ink-3)" }} /><div className="grow"><Link className="main" to={`/app/manuals/${m.id}`} style={{ fontWeight: 620 }}>{m.title}</Link>
    <div className="muted small">{m.pages} page{m.pages === 1 ? "" : "s"}{!device && <>. {m.devices.length ? `For ${m.devices.map((d) => d.external_id).join(", ")}` : "Not linked to a device yet, so reports do not use it"}</>}</div>
    {m.empty_pages > 0 && <div className="small" style={{ color: "var(--warning)" }}>{emptyText(m)}</div>}</div></li>)}</ul>;
}
export const emptyText = (m: Manual) => m.empty_pages === m.pages ? "This file holds only pictures of pages, so it cannot be searched or quoted. Look for a version with selectable text." : `${m.empty_pages} of ${m.pages} pages have no readable text, so search cannot see them.`;

export function ManualDialog({ manual, devices, onClose, onDone }: { manual?: Manual; devices?: string[]; onClose(): void; onDone?(m: Manual): void }) {
  const [title, setTitle] = useState(manual?.title ?? ""), [ids, setIds] = useState<string[]>(manual?.devices.map((d) => d.id) ?? devices ?? []), [file, setFile] = useState<File | null>(null);
  const all = useApi<Page<Device>>("/devices?limit=200");
  const big = !!file && file.size > 50 * 1024 * 1024;
  const save = useAction(() => manual ? api<Manual>(`/manuals/${manual.id}`, { method: "PUT", body: { title, device_ids: ids } }) : addManual(file!, title, ids), (m) => { toast(manual ? "Manual saved" : m.empty_pages === m.pages ? "Manual added, but it has no readable text" : `Manual added, ${m.pages} page${m.pages === 1 ? "" : "s"} read`, !manual && m.empty_pages === m.pages); onDone?.(m); onClose(); });
  return <Dialog title={manual ? "Edit manual" : "Add manual"} onClose={onClose} onSubmit={() => save.mutate()} footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={save.isPending || big || (!manual && !file)}>{save.isPending ? (manual ? "Saving…" : "Reading the PDF…") : manual ? "Save manual" : "Add manual"}</button></>}><div className="form">
    {!manual && <Field label="PDF file" hint="Up to 50 MB. The text must be selectable; scanned pictures cannot be searched." error={big ? "This file is larger than 50 MB. Split it into parts." : undefined}>{(id) => <input id={id} className="input" type="file" accept="application/pdf,.pdf" required onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); if (f && !title) setTitle(f.name.replace(/\.pdf$/i, "").replace(/[_-]+/g, " ").slice(0, 200)); }} />}</Field>}
    <Field label="Title">{(id) => <input id={id} className="input" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
    <Checks label="Which devices is it for?" value={ids} onChange={setIds} options={(all.data?.items ?? []).map((d) => [d.id, `${d.external_id} ${d.name}`])} />
    <p className="muted small">Failure reports for these devices quote it. If you use an outside AI provider, the quoted passages are sent to it with the other evidence.</p>
    {save.error && <Note tone="bad">{save.error.message}</Note>}</div></Dialog>;
}
