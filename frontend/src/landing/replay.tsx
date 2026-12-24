import { useEffect, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import { SevIcon } from "../components/ui";
import { useWidth } from "../components/chart";

/* A scripted replay of the M-204 example. Everything is a pure function of `p` (0 to 100), so any
   moment can be scrubbed to and it always looks the same. Failure is at p = 50. */
const END = 100, FAIL = 50, SPEED = 5.2;
const STAGES = [[0, "Connect", "Signals arrive from the PLC"], [18, "Monitor", "Vibration leaves its normal band"], [50, "Investigate", "The trip is correlated with earlier signals"], [74, "Report", "The operator receives an explanation"]] as const;
const ease = (x: number) => { const c = Math.min(1, Math.max(0, x)); return c * c * (3 - 2 * c); };
const ripple = (t: number, a: number) => a * (Math.sin(t * 2.1) + 0.6 * Math.sin(t * 5.3 + 1) + 0.4 * Math.sin(t * 11.7));
const temp = (t: number) => (t <= FAIL ? 62 + 23 * ease((t - 20) / 30) : 85 - 7 * ease((t - FAIL) / 45)) + (t < 47 || t > 53 ? ripple(t, 0.35) : 0);
const vib = (t: number) => (t <= FAIL ? 2.1 + 5 * ease((t - 12) / 30) + ripple(t * 1.7, 0.1) : Math.max(0.05, 7 * Math.exp(-(t - FAIL) * 1.6)));
/** Script time to plant time: the ten minutes before the trip fill the first half. */
const plant = (p: number) => { const s = Math.round(14 * 3600 + 32 * 60 + 8 + (p - FAIL) * 12); return [s / 3600, (s / 60) % 60, s % 60].map((n) => String(Math.floor(n)).padStart(2, "0")).join(":"); };

const LOG = [[2, "info", "Motor M-204 reading at 1 s intervals over OPC UA"], [27, "warning", "Vibration above 5 mm/s"], [43, "warning", "Winding temperature above 78 °C"], [50, "critical", "THERMAL_TRIP  Winding reached the 85 °C limit"], [51, "warning", "DRIVE_STOPPED  Drive stopped by protection relay"], [53, "critical", "Incident opened: Motor M-204 stopped"]] as const;

function Trace({ f, p, label, unit, lo, hi, limit, limitLabel, digits }: { f: (t: number) => number; p: number; label: string; unit: string; lo: number; hi: number; limit: number; limitLabel: string; digits: number }) {
  const [ref, w] = useWidth<SVGSVGElement>();
  const H = 104, x = (t: number) => (t / END) * w, y = (v: number) => 8 + (H - 16) * (1 - (v - lo) / (hi - lo));
  let d = "";
  for (let t = 0; t <= p; t += 0.4) d += `${t ? "L" : "M"}${x(t).toFixed(1)},${y(f(t)).toFixed(1)}`;
  const v = f(p), over = v >= limit;
  return <div className="trace"><div className="row between"><span>{label}</span><b className="num" style={{ color: over ? "var(--critical)" : undefined }}>{v.toFixed(digits)} {unit}</b></div>
    <svg ref={ref} height={H} aria-hidden>{w > 0 && <>{[0.25, 0.5, 0.75].map((g) => <line key={g} x1={0} x2={w} y1={H * g} y2={H * g} stroke="var(--grid)" />)}<line x1={0} x2={w} y1={y(limit)} y2={y(limit)} stroke="var(--ink-2)" strokeWidth="1.25" strokeDasharray="5 4" /><text x={2} y={y(limit) - 5}>{limitLabel}</text>
      {p >= FAIL && <><rect x={x(FAIL)} width={w - x(FAIL)} y={0} height={H} fill="var(--critical)" opacity=".05" /><line x1={x(FAIL)} x2={x(FAIL)} y1={0} y2={H} stroke="var(--critical)" /></>}
      <path d={d} fill="none" stroke="var(--series)" strokeWidth="2" strokeLinejoin="round" />{p < END && <circle cx={x(p)} cy={y(v)} r="4" fill="var(--series)" stroke="var(--surface)" strokeWidth="2" />}</>}</svg></div>;
}

export function Replay() {
  const still = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [p, setP] = useState(still ? END : 24), [run, setRun] = useState(!still);
  const box = useRef<HTMLDivElement>(null), seen = useRef(true);
  useEffect(() => { const io = new IntersectionObserver(([e]) => { seen.current = e.isIntersecting; }); io.observe(box.current!); return () => io.disconnect(); }, []);
  useEffect(() => {
    if (!run) return;
    let last = 0, id = 0;
    const step = (now: number) => {
      const dt = last ? Math.min(0.1, (now - last) / 1000) : 0; last = now;
      // Hold on the finished report for a while before starting again.
      if (seen.current) setP((x) => (x >= END + 40 ? 0 : x + dt * SPEED));
      id = requestAnimationFrame(step);
    };
    id = requestAnimationFrame(step);
    return () => cancelAnimationFrame(id);
  }, [run]);
  const t = Math.min(END, p), stage = STAGES.reduce((a, s, i) => (t >= s[0] ? i : a), 0), on = (at: number) => `rv ${t >= at ? "on" : ""}`;
  const failed = t >= FAIL;
  return <figure className="replay" ref={box} aria-label="Replay of a motor failure, from first signal to report. Demonstration data.">
    <div className="replay-top"><div className="row" style={{ gap: 10 }}><b>Motor M-204</b><span className={`st ${failed ? "offline" : t >= 27 ? "degraded" : "online"}`}>{failed ? "Stopped" : t >= 27 ? "Running, degraded" : "Running"}</span></div><span className="num muted">{plant(t)}</span><span className="tag sim">Demonstration data</span></div>
    <div className="replay-body" data-stage={stage}>
      <div className="rp"><h3>Signals</h3><Trace f={temp} p={t} label="Winding temperature" unit="°C" lo={54} hi={92} limit={85} limitLabel="Trip limit 85 °C" digits={1} /><Trace f={vib} p={t} label="Vibration" unit="mm/s" lo={0} hi={8.6} limit={5} limitLabel="Alert limit 5 mm/s" digits={2} /></div>
      <div className="rp"><h3>Events, as recorded</h3><ol className="rlog">{LOG.map(([at, s, text]) => <li key={at} className={on(at)}><span className="num">{plant(at)}</span><span className={`sev ${s}`}><SevIcon s={s} /></span><span>{text}</span></li>)}</ol>
        <div className={`${on(56)} rcorr`}><b>{t < 72 ? "Correlating evidence" : "4 pieces of evidence agree"}</b><ul>{[[58, "Vibration rose first, 8 min before the trip"], [62, "Temperature followed and reached 85 °C"], [66, "The PLC alarm was recorded at the limit"], [70, "Shutdown came one second later"]].map(([at, s]) => <li key={at} className={on(at as number)}>{s}</li>)}</ul></div></div>
      <div className="rp rreport"><h3>Failure report</h3><div className={on(74)}><p className="rtitle">Motor M-204 stopped</p><p>The recorded thermal-trip alarm is consistent with the shutdown.</p></div>
        <dl className={on(79)}><dt>Likely causes</dt><dd>Excessive mechanical load</dd><dd>Cooling-system problem</dd><dd>Temperature sensor issue</dd></dl><dl className={on(84)}><dt>Check first</dt><dd>Inspect cooling and mechanical condition</dd><dd>Verify the temperature sensor</dd></dl><p className={`${on(88)} runk`}>Root cause not yet confirmed</p>
        <div className={`${on(92)} ralert`} role="presentation"><SevIcon s="critical" /><span><b>Critical: Motor M-204 stopped</b><br />Report sent to Operations. Delivered to inbox.</span></div></div>
    </div>
    <div className="replay-ctl"><button className="btn icon" aria-label={run ? "Pause replay" : "Play replay"} onClick={() => { if (!run && p >= END) setP(0); setRun(!run); }}>{run ? <Pause size={15} /> : <Play size={15} />}</button>
      <ol>{STAGES.map(([at, name, text], i) => { const to = STAGES[i + 1]?.[0] ?? END; return <li key={name} style={{ flexGrow: to - at }}><button onClick={() => setP(i === 0 ? 0 : at + 0.5)} aria-current={i === stage ? "step" : undefined}><i><b style={{ transform: `scaleX(${Math.min(1, Math.max(0, (t - at) / (to - at)))})` }} /></i><span className="sn">{name}</span><span className="sd">{text}</span></button></li>; })}</ol></div>
  </figure>;
}
