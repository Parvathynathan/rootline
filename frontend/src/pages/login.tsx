import { useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError, useApi } from "../lib/api";
import type { Me, Meta } from "../lib/types";
import { Field, Note } from "../components/ui";

const DEMO = [["operator", "Operator", "Acknowledge and resolve incidents"], ["engineer", "Engineer", "Also connect devices and edit rules"], ["admin", "Administrator", "Also manage people and settings"], ["viewer", "Viewer", "Read only"]];

export default function Login() {
  const meta = useApi<Meta>("/meta");
  const me = useApi<Me>("/auth/me", { keep: false });
  const [email, setEmail] = useState(""), [password, setPassword] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const [sp] = useSearchParams();
  const nav = useNavigate(), qc = useQueryClient();
  const next = sp.get("next")?.startsWith("/app") ? sp.get("next")! : "/app";
  if (me.data) return <Navigate to={next} replace />;
  const go = async (e: string, p: string) => {
    setBusy(true); setErr("");
    try { await api("/auth/login", { method: "POST", body: { email: e, password: p } }); qc.clear(); nav(next, { replace: true }); }
    catch (x) { setErr((x as ApiError).message); setBusy(false); }
  };
  return <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 16 }}><div style={{ width: "min(400px, 100%)" }} className="stack">
    <Link to="/" className="brand" style={{ padding: 0 }}><img src="/icon.svg" alt="" />{meta.data?.product ?? "Rootline"}</Link>
    <form className="panel" onSubmit={(e) => { e.preventDefault(); go(email, password); }}><div className="body form"><h1>Sign in</h1>
      {err && <Note tone="bad">{err}</Note>}
      <Field label="Email">{(id) => <input id={id} className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
      <Field label="Password">{(id) => <input id={id} className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
      <button className="btn primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button></div></form>
    {meta.data?.demo_mode && <section className="panel"><header><h2>Try the demonstration workspace</h2></header><ul className="list">{DEMO.map(([u, l, d]) => <li key={u} className="row between"><div><b>{l}</b><div className="muted small">{d}</div></div><button className="btn sm" disabled={busy} onClick={() => go(`${u}@demo.example.com`, "demo-operations-2026")}>Enter as {l.toLowerCase()}</button></li>)}</ul></section>}
  </div></main>;
}
