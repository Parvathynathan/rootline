import { createContext, useContext, type ReactNode } from "react";
import type { Cause, Claim, Engine, Findings } from "../lib/types";
import { cap } from "../lib/format";
import { Note } from "./ui";

/** How a citation behaves is decided by the page: select evidence in the workspace, or jump to a list in a report. */
export const Cites = createContext<{ on: string | null; go(key: string): void; title(key: string): string }>({ on: null, go: () => {}, title: () => "" });
export function Cite({ k }: { k: string }) { const c = useContext(Cites); return <button type="button" className={`cite ${c.on === k ? "on" : ""}`} title={c.title(k)} aria-label={`Evidence ${k}: ${c.title(k)}`} onClick={() => c.go(k)}>{k}</button>; }
export const ClaimText = ({ c }: { c: Claim }) => <>{c.statement}{c.evidence.map((k) => <Cite key={k} k={k} />)}</>;

export const Confidence = ({ c }: { c: Cause["confidence"] }) => { const n = { low: 1, medium: 2, high: 3 }[c]; return <span className="conf"><i aria-hidden>{[1, 2, 3].map((x) => <b key={x} className={x <= n ? "f" : ""} />)}</i>{cap(c)} confidence</span>; };
export const CONCLUSION: Record<Findings["conclusion"], string> = { probable_cause: "Probable cause, not yet confirmed", candidate_causes: "Several possible causes", insufficient_evidence: "Evidence is insufficient" };

export function EngineNote({ e }: { e: Engine }) {
  return <p className="muted small">Prepared by: {e.label}{e.seconds !== undefined && `, ${e.seconds < 1 ? "under 1" : Math.round(e.seconds)} s`}.{e.fallback_reason && <> The configured AI model{e.attempted && ` (${e.attempted})`} did not give a usable answer ({e.fallback_reason}), so built-in rules were used instead.</>}</p>;
}

export function CauseList({ causes }: { causes: Cause[] }) {
  return <div>{causes.map((c) => <div className="cause" key={c.title}><div className="row between wrap"><h3>{c.title}</h3><Confidence c={c.confidence} /></div><p style={{ marginTop: 3 }}>{c.explanation}</p>
    <div className="forag"><div><h4>Evidence for</h4><ul>{c.supporting.map((s, i) => <li key={i}><ClaimText c={s} /></li>)}</ul></div><div><h4>Evidence against</h4>{c.contradicting.length ? <ul>{c.contradicting.map((s, i) => <li key={i}><ClaimText c={s} /></li>)}</ul> : <p className="muted">None found in the collected evidence.</p>}</div></div></div>)}</div>;
}

export function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return <section className="panel"><header><div><h2>{title}</h2>{hint && <div className="muted small">{hint}</div>}</div></header><div className="body">{children}</div></section>;
}
export function FindingSections({ f, manual }: { f: Findings; manual?: ReactNode }) {
  return <>
    {f.conclusion === "insufficient_evidence" && <Note tone="warn"><b>The evidence does not support a cause.</b> {f.summary}</Note>}
    <Section title="Observed facts" hint="Taken directly from recorded signals">{f.immediate_explanation && <p style={{ paddingBottom: 10, marginBottom: 8, borderBottom: "1px solid var(--line)", fontSize: 14.5 }}><ClaimText c={f.immediate_explanation} /></p>}<ul className="claims">{f.observed_facts.map((c, i) => <li key={i}><ClaimText c={c} /></li>)}</ul></Section>
    {f.causes.length > 0 && <Section title="Probable causes" hint="Hypotheses, ranked by how well the evidence fits. None is confirmed until someone checks on site."><CauseList causes={f.causes} /></Section>}
    {manual}
    <Section title="Unknowns" hint="What the available data cannot show"><ul className="claims">{f.unknowns.map((u) => <li key={u}>{u}</li>)}{!f.unknowns.length && <li className="muted">None listed.</li>}</ul></Section>
    <Section title="Recommended actions" hint="For a qualified person to carry out. Nothing here is sent to equipment."><ol className="claims">{f.actions.map((a, i) => <li key={i} className="row top"><span className="tag" style={{ width: 82, justifyContent: "center", flex: "none", marginTop: 1 }}>{a.kind === "verify" ? "Check first" : "If confirmed"}</span><div><b style={{ fontWeight: 600 }}>{a.kind === "corrective" ? a.step.replace(/^If confirmed: ./, (m) => m.slice(-1).toUpperCase()) : a.step}</b><div className="muted">{a.rationale}</div></div></li>)}</ol></Section>
    {f.removed.length > 0 && <Note tone="warn">{f.removed.length} statement{f.removed.length > 1 ? "s were" : " was"} removed from the model's answer because the evidence did not support {f.removed.length > 1 ? "them" : "it"}: {f.removed.join("; ")}</Note>}
  </>;
}
