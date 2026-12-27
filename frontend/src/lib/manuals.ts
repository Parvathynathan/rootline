import { useQuery } from "@tanstack/react-query";
import { ApiError, currentOrg, qs } from "./api";
import type { Manual, ManualQuote } from "./types";

/** "page 12", plus the printed number when the file says it differs. The backend words it the same way in PDF reports. */
export const pageName = (m: { page: number; label: string }) => `page ${m.page}${m.label && m.label !== String(m.page) ? ` (printed ${m.label})` : ""}`;
export const pageLink = (m: Pick<ManualQuote, "manual_id" | "page" | "quote">) => `/app/manuals/${m.manual_id}${qs({ page: m.page, mark: m.quote })}`;

export async function raw(path: string, init: RequestInit = {}): Promise<Response> {
  let r: Response;
  try { r = await fetch(`/api${path}`, { ...init, headers: { "X-Org-Id": currentOrg(), ...init.headers } }); } catch { throw new ApiError(0, "Cannot reach the server. Check your connection and try again."); }
  if (!r.ok) throw new ApiError(r.status, await r.json().then((d) => (typeof d.detail === "string" ? d.detail : ""), () => "") || `The server returned an error (${r.status}).`);
  return r;
}
export const addManual = (file: File, title: string, devices: string[]): Promise<Manual> =>
  raw(`/manuals${qs({ title, filename: file.name.slice(-200), device_id: devices })}`, { method: "POST", body: file, headers: { "Content-Type": "application/pdf" } }).then((r) => r.json());

export async function downloadManual(m: { id: string; filename: string }) {
  const url = URL.createObjectURL(await (await raw(`/manuals/${m.id}/file`)).blob()), a = document.createElement("a");
  a.href = url; a.download = m.filename; a.click(); setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/** Pictures need the organization header, so they are fetched and shown as data. */
export function usePicture(path: string) {
  return useQuery<string, ApiError>({ queryKey: [currentOrg(), "picture", path], staleTime: Infinity, gcTime: 120000, retry: false, queryFn: async () => asDataUrl(await (await raw(path)).blob()) });
}
export const usePageImage = (id: string, page: number, mark: string) => usePicture(`/manuals/${id}/pages/${page}/image${qs({ mark: mark.slice(0, 600) })}`);
export const asDataUrl = (blob: Blob) => new Promise<string>((ok, no) => { const f = new FileReader(); f.onload = () => ok(String(f.result)); f.onerror = () => no(new Error("The picture could not be read.")); f.readAsDataURL(blob); });
