import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ChevronLeft, ChevronRight, Download } from "lucide-react";
import { api, qs, useAction, useApi } from "../lib/api";
import { downloadManual, pageName, usePageImage } from "../lib/manuals";
import { useSession } from "../lib/session";
import { stamp } from "../lib/format";
import type { ManualDetail } from "../lib/types";
import { Confirm, Loading, Note, PageHead, Panel, Query, toast } from "../components/ui";
import { emptyText, ManualDialog, ManualSearch } from "../components/manuals";

export default function ManualPage() {
  const { id } = useParams(), nav = useNavigate(), { can } = useSession();
  const q = useApi<ManualDetail>(`/manuals/${id}`);
  const [edit, setEdit] = useState(false), [del, setDel] = useState(false);
  const get = useAction(downloadManual);
  const remove = useAction(() => api(`/manuals/${id}`, { method: "DELETE" }), () => { toast("Manual deleted"); nav("/app/manuals", { replace: true }); });
  if (q.error?.status === 404) return <><PageHead title="Manual not found" crumbs={[["Manuals", "/app/manuals"]]} /><Note>This manual was deleted. Reports that quoted it keep the quote.</Note></>;
  return <Query q={q} rows={8}>{(m) => <>
    <PageHead title={m.title} crumbs={[["Manuals", "/app/manuals"]]} sub={<span>{m.pages} page{m.pages === 1 ? "" : "s"}, added {stamp(m.created_at)} by {m.uploaded_by}. {m.devices.length ? <>For {m.devices.map((d, i) => <span key={d.id}>{i > 0 && ", "}<Link to={`/app/devices/${d.id}`}>{d.external_id}</Link></span>)}</> : "Not linked to a device yet, so reports do not use it."}</span>}>
      <button className="btn" disabled={get.isPending} onClick={() => get.mutate(m, { onError: (e) => toast(e.message, true) })}><Download size={14} />Download PDF</button>{can("engineer") && <><button className="btn" onClick={() => setEdit(true)}>Edit</button><button className="btn danger" onClick={() => setDel(true)}>Delete</button></>}</PageHead>
    {m.empty_pages > 0 && <Note tone="warn">{emptyText(m)}</Note>}
    <ManualSearch manual={m.id} />
    <div className={m.contents.length ? "cols manual" : ""}><Sheet m={m} />{m.contents.length > 0 && <Panel title="Contents"><Contents m={m} /></Panel>}</div>
    {edit && <ManualDialog manual={m} onClose={() => setEdit(false)} />}
    {del && <Confirm danger title={`Delete ${m.title}?`} action="Delete manual" busy={remove.isPending} error={remove.error?.message} onConfirm={() => remove.mutate()} onClose={() => setDel(false)}>It can no longer be searched, and new reports will not quote it. Reports already made keep their quotes.</Confirm>}
  </>}</Query>;
}

const Contents = ({ m }: { m: ManualDetail }) => { const [sp] = useSearchParams(), at = +(sp.get("page") ?? 1); return <ul className="toc">{m.contents.map((c, i) => <li key={i}><Link to={qs({ page: c.page })} aria-current={c.page === at ? "page" : undefined}><span className="grow">{c.title}</span><span className="num muted">{c.page}</span></Link></li>)}</ul>; };

function Sheet({ m }: { m: ManualDetail }) {
  const [sp, setSp] = useSearchParams();
  const page = Math.min(m.pages, Math.max(1, Math.trunc(+(sp.get("page") ?? 1)) || 1)), mark = sp.get("mark") ?? "";
  const img = usePageImage(m.id, page, mark), text = useApi<{ label: string; section: string; text: string }>(`/manuals/${m.id}/pages/${page}`, { keep: false });
  const go = (n: number) => setSp({ page: String(n) }, { replace: true });
  return <Panel title={<span style={{ textTransform: "none" }}>{pageName({ page, label: text.data?.label ?? "" }).replace(/^p/, "P")} of {m.pages}</span>} actions={<span className="row"><button className="btn sm icon" aria-label="Previous page" disabled={page <= 1} onClick={() => go(page - 1)}><ChevronLeft size={16} /></button><input className="input" style={{ width: 68 }} type="number" min={1} max={m.pages} aria-label="Go to page" key={page} defaultValue={page} onKeyDown={(e) => e.key === "Enter" && go(+e.currentTarget.value)} onBlur={(e) => +e.currentTarget.value !== page && go(+e.currentTarget.value)} /><button className="btn sm icon" aria-label="Next page" disabled={page >= m.pages} onClick={() => go(page + 1)}><ChevronRight size={16} /></button></span>}>
    <div className="sheet">{img.data ? <img src={img.data} alt={`Page ${page}. ${mark ? `The quoted passage is highlighted: ${mark}` : text.data?.text.slice(0, 300) ?? ""}`} /> : img.error ? <div className="body"><Note tone="warn">The picture of this page cannot be shown. {img.error.message} Its text is below, and the PDF can be downloaded.</Note></div> : <Loading rows={10} />}</div>
    <details className="body" open={!!img.error}><summary>Text of this page</summary><p className="pre" style={{ marginTop: 8 }}>{text.data?.text.trim() || "No readable text on this page."}</p></details></Panel>;
}
