import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Info, Search, X } from "lucide-react";
import { Link } from "react-router";
import type { ApiError } from "../lib/api";
import { ago, cap, full, utc } from "../lib/format";

const BRAND = document.title; // from index.html, read before any page changes it

/* ---------- severity and status ---------- */
const SHAPE: Record<string, ReactNode> = {
  critical: <path d="M6 .5 11.5 6 6 11.5.5 6z" />, // diamond
  high: <path d="M6 1 11.5 11H.5z" />, error: <path d="M6 1 11.5 11H.5z" />, // triangle
  warning: <rect x="1.5" y="1.5" width="9" height="9" rx="1" />, // square
  info: <circle cx="6" cy="6" r="3.5" />, debug: <circle cx="6" cy="6" r="2.5" />,
};
export function SevIcon({ s, size = 11 }: { s: string; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 12 12" fill="currentColor" aria-hidden>{SHAPE[s] ?? SHAPE.info}</svg>;
}
export const Sev = ({ s, solid, label }: { s: string; solid?: boolean; label?: string }) => <span className={`sev ${s} ${solid ? "solid" : ""}`}><SevIcon s={s} />{label ?? cap(s)}</span>;

const FILLED = new Set(["online", "connected", "delivered", "completed", "acknowledged", "in_progress"]);
export function Status({ s, label }: { s: string; label?: string }) {
  return <span className={`st ${s}`}>
    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden>
      {FILLED.has(s) ? <circle cx="5" cy="5" r="4" fill="currentColor" />
        : ["offline", "error", "failed"].includes(s) ? <path d="M1.5 1.5l7 7M8.5 1.5l-7 7" stroke="currentColor" strokeWidth="2.2" />
          : ["degraded", "retrying"].includes(s) ? <><circle cx="5" cy="5" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.8" /><path d="M5 1.5a3.5 3.5 0 0 1 0 7z" fill="currentColor" /></>
            : ["resolved", "solved", "closed"].includes(s) ? <path d="M1 5l3 3 5-6" fill="none" stroke="currentColor" strokeWidth="2" />
              : <circle cx="5" cy="5" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.8" />}
    </svg>{label ?? cap(s)}</span>;
}
export const SimTag = () => <span className="tag sim" title="This source is a simulator, not real equipment">Simulated</span>;

/* ---------- time ---------- */
export function Ago({ t, never = "Never" }: { t: string | null; never?: string }) {
  const [, tick] = useState(0);
  useEffect(() => { const h = setInterval(() => tick((n) => n + 1), 5000); return () => clearInterval(h); }, []);
  return t ? <time dateTime={t} title={`${full(t)}\n${utc(t)}`}>{ago(t)}</time> : <span>{never}</span>;
}
export const At = ({ t, f = full }: { t: string; f?: (t: string) => string }) => <time dateTime={t} title={utc(t)} className="num nowrap">{f(t)}</time>;

/* ---------- structure ---------- */
export function PageHead({ title, sub, crumbs, children }: { title: ReactNode; sub?: ReactNode; crumbs?: [string, string][]; children?: ReactNode }) {
  useEffect(() => { if (typeof title === "string") document.title = `${title} · ${BRAND}`; }, [title]);
  return <div className="pagehead"><div>
    {crumbs && <nav aria-label="Breadcrumb" className="crumbs">{crumbs.map(([t, to]) => <span key={to}><Link to={to}>{t}</Link> /</span>)}</nav>}
    <h1>{title}</h1>{sub && <div className="sub">{sub}</div>}</div>
    {children && <div className="row wrap noprint">{children}</div>}</div>;
}
export function Panel({ title, actions, children, pad, footer, className = "" }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; pad?: boolean; footer?: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{title && <header><h2>{title}</h2>{actions && <div className="row">{actions}</div>}</header>}{pad ? <div className="body">{children}</div> : children}{footer && <footer>{footer}</footer>}</section>;
}
export const Empty = ({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) => <div className="empty"><strong>{title}</strong>{children && <span>{children}</span>}{action}</div>;
export function Note({ tone = "info", children }: { tone?: "info" | "bad" | "warn" | "ok"; children: ReactNode }) {
  const I = tone === "ok" ? CheckCircle2 : tone === "info" ? Info : AlertTriangle;
  return <div className={`note ${tone}`} role={tone === "bad" ? "alert" : undefined}><I size={15} aria-hidden /><div className="grow">{children}</div></div>;
}
export const Loading = ({ rows = 4 }: { rows?: number }) => <div role="status" aria-label="Loading" style={{ padding: 16, display: "grid", gap: 10 }}>{Array.from({ length: rows }, (_, i) => <div key={i} className="skel" style={{ height: 16, width: `${92 - (i * 17) % 40}%` }} />)}</div>;

/** One place decides between loading, failed, empty and ready. Stale data stays visible when a refresh fails. */
export function Query<T>({ q, children, rows, empty }: { q: { data?: T; error: ApiError | null; refetch(): unknown }; children: (d: T) => ReactNode; rows?: number; empty?: (d: T) => ReactNode | false }) {
  if (q.data !== undefined) return <>{q.error && <div style={{ padding: 8 }}><Note tone="warn">Could not refresh: {q.error.message} Showing the last data received.</Note></div>}{(empty && empty(q.data)) || children(q.data)}</>;
  if (q.error) return <div className="empty"><strong>{q.error.status === 404 ? "Not found" : "This could not be loaded"}</strong><span>{q.error.message}</span>{q.error.status !== 404 && <button className="btn" onClick={() => q.refetch()}>Try again</button>}</div>;
  return <Loading rows={rows} />;
}

export function Pager({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange(o: number): void }) {
  if (total === 0) return null;
  return <div className="pager"><span className="num">{offset + 1} to {Math.min(offset + limit, total)} of {total.toLocaleString("en-US")}</span>
    {total > limit && <div className="row"><button className="btn sm icon" aria-label="Previous page" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}><ChevronLeft size={15} /></button>
      <button className="btn sm icon" aria-label="Next page" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}><ChevronRight size={15} /></button></div>}</div>;
}

/* ---------- forms ---------- */
export function Field({ label, hint, error, children, wide }: { label: string; hint?: ReactNode; error?: string; children: (id: string) => ReactNode; wide?: boolean }) {
  const id = useId();
  return <div className={`field ${wide ? "wide" : ""}`}><label htmlFor={id}>{label}</label>{children(id)}{hint && <span className="hint">{hint}</span>}{error && <span className="err" role="alert">{error}</span>}</div>;
}
export function SearchBox({ value, onChange, placeholder }: { value: string; onChange(v: string): void; placeholder: string }) {
  const [v, set] = useState(value);
  const latest = useRef(onChange);
  latest.current = onChange;
  useEffect(() => { set(value); }, [value]);
  useEffect(() => { if (v === value) return; const h = setTimeout(() => latest.current(v), 300); return () => clearTimeout(h); }, [v, value]);
  return <div className="searchbox"><Search size={14} aria-hidden /><input className="input" type="search" aria-label={placeholder} placeholder={placeholder} value={v} onChange={(e) => set(e.target.value)} /></div>;
}
export function Pick({ label, value, onChange, options }: { label: string; value: string; onChange(v: string): void; options: [string, string][] }) {
  return <select className="select auto" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>{options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>;
}
export function Checks<T extends string>({ label, value, onChange, options }: { label: string; value: T[]; onChange(v: T[]): void; options: [T, string][] }) {
  return <fieldset style={{ border: 0, padding: 0, margin: 0 }} className="field"><legend className="label" style={{ padding: 0, marginBottom: 4, fontSize: 12.5, fontWeight: 600 }}>{label}</legend>
    <div className="row wrap" style={{ gap: "6px 16px" }}>{options.map(([v, t]) => <label key={v} className="check"><input type="checkbox" checked={value.includes(v)} onChange={(e) => onChange(e.target.checked ? [...value, v] : value.filter((x) => x !== v))} />{t}</label>)}</div></fieldset>;
}

/* ---------- dialogs ---------- */
export function Dialog({ title, onClose, children, footer, wide, drawer, onSubmit }: { title: ReactNode; onClose(): void; children: ReactNode; footer?: ReactNode; wide?: boolean; drawer?: boolean; onSubmit?(): void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => { const d = ref.current!; if (!d.open) d.showModal(); return () => d.close(); }, []);
  const inner = <><header><h2 id={id} style={{ fontSize: 15.5 }}>{title}</h2><button type="button" className="btn ghost icon" aria-label="Close" onClick={onClose}><X size={17} /></button></header><div className="body">{children}</div>{footer && <footer>{footer}</footer>}</>;
  return <dialog ref={ref} aria-labelledby={id} className={`${wide ? "wide" : ""} ${drawer ? "drawer" : ""}`} onCancel={(e) => { e.preventDefault(); onClose(); }} onMouseDown={(e) => { if (e.target === ref.current) onClose(); }}>
    {onSubmit ? <form className="dlg" onSubmit={(e: FormEvent) => { e.preventDefault(); onSubmit(); }}>{inner}</form> : <div className="dlg">{inner}</div>}</dialog>;
}
export function Confirm({ title, children, action, danger, busy, error, onConfirm, onClose }: { title: string; children: ReactNode; action: string; danger?: boolean; busy?: boolean; error?: string; onConfirm(): void; onClose(): void }) {
  return <Dialog title={title} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className={`btn ${danger ? "danger" : "primary"}`} disabled={busy} onClick={onConfirm}>{busy ? "Working…" : action}</button></>}>
    <div className="stack tight"><p>{children}</p>{error && <Note tone="bad">{error}</Note>}</div></Dialog>;
}

/* ---------- toasts ---------- */
let push: (t: { text: string; bad?: boolean }) => void = () => {};
export const toast = (text: string, bad?: boolean) => push({ text, bad });
export function Toasts() {
  const [items, set] = useState<{ id: number; text: string; bad?: boolean }[]>([]);
  useEffect(() => { let n = 0; push = (t) => { const id = ++n; set((x) => [...x.slice(-2), { id, ...t }]); setTimeout(() => set((x) => x.filter((i) => i.id !== id)), t.bad ? 8000 : 4500); }; }, []);
  return <div className="toasts" role="status" aria-live="polite">{items.map((t) => <div key={t.id} className="toast">{t.bad ? <AlertTriangle size={15} /> : <CheckCircle2 size={15} />}<span>{t.text}</span></div>)}</div>;
}
