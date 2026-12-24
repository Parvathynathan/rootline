export const n0 = (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 0 });
export function num(v: number) {
  const a = Math.abs(v);
  return v.toLocaleString("en-US", { maximumFractionDigits: a >= 1000 ? 0 : a >= 10 ? 1 : 2 });
}
export const unit = (v: number, u: string) => num(v) + (u === "%" ? "%" : u ? ` ${u}` : "");
export function reading(v: number, m: { unit: string; role?: string }) { return m.role === "state" ? (v >= 0.5 ? "Yes" : "No") : unit(v, m.unit); }

const d2 = (n: number) => String(n).padStart(2, "0");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const toDate = (t: string | number) => new Date(t);
export const clock = (t: string | number) => { const d = toDate(t); return `${d2(d.getHours())}:${d2(d.getMinutes())}:${d2(d.getSeconds())}`; };
export const hm = (t: string | number) => clock(t).slice(0, 5);
export const day = (t: string | number) => { const d = toDate(t); return `${d2(d.getDate())} ${MONTHS[d.getMonth()]}`; };
export const stamp = (t: string | number) => `${day(t)} ${clock(t)}`;
export const full = (t: string | number) => `${day(t)} ${toDate(t).getFullYear()} ${clock(t)}`;
export const utc = (t: string | number) => toDate(t).toISOString();
export const zone = Intl.DateTimeFormat(undefined, { timeZoneName: "short" }).formatToParts(new Date()).find((p) => p.type === "timeZoneName")?.value ?? "local time";

export function span(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) { const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return m ? `${h} h ${m} min` : `${h} h`; }
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600);
  return h ? `${d} d ${h} h` : `${d} d`;
}
export const ago = (t: string | number) => { const ms = Date.now() - +toDate(t); return ms < 3000 ? "just now" : `${span(ms)} ago`; };
export const between = (a: string, b?: string | null) => span((b ? +toDate(b) : Date.now()) - +toDate(a));
export const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1).replaceAll("_", " ") : s);

export const KIND: Record<string, string> = { threshold: "Threshold", rate_of_change: "Abnormal change", heartbeat: "Missing heartbeat", repeated_error: "Repeated errors", alarm_pattern: "Alarm pattern", forecast: "Early warning" };
/** Time left until a forecast limit, rounded the way the server words it. */
export function untilLimit(ms: number) {
  const m = (ms - Date.now()) / 60000;
  if (m < 0.5) return "any moment now";
  if (m < 1.5) return "in about a minute";
  if (m < 10) return `in about ${Math.round(m)} min`;
  if (m < 60) return `in about ${5 * Math.round(m / 5)} min`;
  return m < 1440 ? `in about ${Math.round(m / 30) / 2} h` : `in about ${Math.round(m / 1440)} days`;
}
export const VERIFICATION: Record<string, string> = { suspected: "Suspected, not verified", verified: "Verified failure", false_alarm: "False alarm" };
