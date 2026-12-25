import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError, useApi } from "../lib/api";
import type { Meta } from "../lib/types";
import { Field, Loading, Note } from "../components/ui";

/** Shown once, from the link the installer prints. The code sits after the # so it never reaches a server log. */
export default function Setup() {
  const meta = useApi<Meta>("/meta"), nav = useNavigate(), qc = useQueryClient();
  const [code] = useState(() => decodeURIComponent(location.hash.slice(1)));
  const [f, setF] = useState({ organization: "", name: "", email: "", password: "" }), [again, setAgain] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const input = (k: keyof typeof f, label: string, type: string, auto: string, hint?: string, min?: number) => <Field label={label} hint={hint}>{(id) => <input id={id} className="input" type={type} autoComplete={auto} required minLength={min} maxLength={type === "password" ? 200 : 120} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />}</Field>;
  if (!meta.data) return meta.error ? <main className="login"><div><Note tone="bad">{meta.error.message}</Note></div></main> : <Loading />;
  if (!meta.data.needs_setup && !busy) return <Navigate to="/login" replace />;
  const go = async () => {
    if (f.password !== again) return setErr("The two passwords are different.");
    setBusy(true); setErr("");
    try { await api("/setup", { method: "POST", body: { ...f, code } }); qc.clear(); nav("/app", { replace: true }); }
    catch (x) { setErr((x as ApiError).message); setBusy(false); }
  };
  return <main className="login"><div className="stack">
    <Link to="/login" className="brand"><img src="/indianmark.png" alt="INDIANMARK" width={75} height={46} /><span>{meta.data.product}</span></Link>
    <form className="panel" onSubmit={(e) => { e.preventDefault(); go(); }}><div className="body form"><h1>Set up {meta.data.product}</h1>
      {code ? <p className="muted">This creates your organization and its first administrator. You can add other people afterwards.</p> : <Note tone="warn">Part of the link is missing. Copy the whole setup link that the installer printed.</Note>}
      {err && <Note tone="bad">{err}</Note>}
      {input("organization", "Organization", "text", "organization", undefined, 2)}{input("name", "Your name", "text", "name")}{input("email", "Your email", "email", "username")}
      {input("password", "Password", "password", "new-password", "12 characters or more.", 12)}
      <Field label="Same password again">{(id) => <input id={id} className="input" type="password" autoComplete="new-password" required value={again} onChange={(e) => setAgain(e.target.value)} />}</Field>
      <button className="btn primary" disabled={busy || !code}>{busy ? "Setting up…" : "Finish setup"}</button></div></form></div></main>;
}
