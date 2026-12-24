/* The story both the 3D scene and its captions follow. Everything is a pure function of `t` in seconds,
   so any moment can be jumped to and always looks the same. */
export const END = 46, HOLD = 4, FAIL = 23.5;
export const STAGES = [
  { at: 0, name: "Sense", text: "Sensors read the motor every second" },
  { at: 7, name: "Collect", text: "The gateway sends readings out. Nothing can write back" },
  { at: 14, name: "Detect", text: "Vibration rises, heat follows, the motor trips" },
  { at: 27, name: "Investigate", text: "The records are lined up to find the likely cause" },
  { at: 37, name: "Report", text: "Your team gets the cause, the evidence and what to check" },
] as const;
export const ease = (x: number) => { const c = Math.min(1, Math.max(0, x)); return c * c * (3 - 2 * c); };
const ripple = (t: number, a: number) => a * (Math.sin(t * 4.1) + 0.6 * Math.sin(t * 9.3 + 1) + 0.4 * Math.sin(t * 17.7));
export const temp = (t: number) => (t <= FAIL ? 62 + 23 * ease((t - 14.5) / 9) : 85 - 9 * ease((t - FAIL) / 22)) + (Math.abs(t - FAIL) < 1 ? 0 : ripple(t, 0.18));
export const vib = (t: number) => Math.max(0.02, t <= FAIL ? 2.1 + 5 * ease((t - 12) / 9) + ripple(t * 1.7, 0.09) : 7.1 * Math.exp(-(t - FAIL) * 1.8));
/** How far the conveyor has moved: steady until the trip, then it coasts to a stop. */
export const travel = (t: number) => (t <= FAIL ? t : FAIL + (1 - Math.exp(-(t - FAIL) * 1.8)) / 1.8);
export const stageAt = (t: number) => STAGES.reduce((a, s, i) => (t >= s.at ? i : a), 0);
/** Script time to plant time: the minutes before the trip are compressed. */
export const clock = (t: number) => { const s = Math.round(14 * 3600 + 32 * 60 + 8 + (t - FAIL) * (t < FAIL ? 24 : 2)); return [s / 3600, (s / 60) % 60, s % 60].map((n) => String(Math.floor(n)).padStart(2, "0")).join(":"); };
export type Tone = "ok" | "warn" | "bad" | "info";
export const state = (t: number): [string, Tone] => (t >= FAIL ? ["Stopped", "bad"] : vib(t) > 5 ? ["Running, degraded", "warn"] : ["Running", "ok"]);
