import { useEffect, useRef, useState, type ReactNode } from "react";
import { Pause, Play } from "lucide-react";
import { END, HOLD, STAGES, clock, stageAt, state, temp, vib } from "./script";
import type { PlantScene } from "./scene";

const LABEL_IDS = ["temp", "vib", "motor", "plc", "gateway"];

/** The hero: a 3D plant that shows one failure from first signal to report, with its steps underneath. */
export function Story({ children }: { children: ReactNode }) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [t, setT] = useState(still ? 21 : 0), [run, setRun] = useState(!still), [mode, setMode] = useState<"loading" | "live" | "none">("loading");
  const now = useRef(t), running = useRef(run), box = useRef<HTMLDivElement>(null), canvas = useRef<HTMLCanvasElement>(null), scene = useRef<PlantScene>(null), draw = useRef<() => void>(null);
  const labels = useRef(new Map<string, HTMLElement>());
  running.current = run;

  useEffect(() => {
    let gone = false, id = 0, last = 0, shown = 0, real = 0, seen = true, ratio = Math.min(devicePixelRatio, 1.75), slow = 0;
    const undo: (() => void)[] = [];
    import("./scene").then(({ createScene }) => document.fonts.ready.then(() => createScene)).then((createScene) => {
      if (gone) return;
      let s: PlantScene;
      try { s = createScene(canvas.current!, labels.current); } catch { setMode("none"); return; }
      scene.current = s;
      const at = () => Math.min(END, now.current), size = () => { const r = box.current!.getBoundingClientRect(); s.size(r.width, r.height, ratio); };
      const ro = new ResizeObserver(() => { size(); s.render(at(), real); }); ro.observe(box.current!);
      const io = new IntersectionObserver(([e]) => { seen = e!.isIntersecting; }); io.observe(box.current!);
      size(); s.render(at(), 0); setMode("live"); draw.current = () => { s.render(at(), real, true); };
      const lost = (e: Event) => { e.preventDefault(); cancelAnimationFrame(id); setMode("none"); }; canvas.current!.addEventListener("webglcontextlost", lost);
      const el = canvas.current!; undo.push(() => { ro.disconnect(); io.disconnect(); el.removeEventListener("webglcontextlost", lost); s.dispose(); });
      const step = (ms: number) => {
        id = requestAnimationFrame(step);
        const dt = last ? (ms - last) / 1000 : 0; last = ms;
        if (!seen || document.hidden || (still && !running.current)) return;
        if (running.current) { const d = Math.min(0.1, dt); real += d; now.current = now.current >= END + HOLD ? 0 : now.current + d; }
        s.render(at(), real);
        // A computer that cannot keep up gets fewer pixels instead of a jerky picture.
        slow = dt > 0.034 ? slow + 1 : Math.max(0, slow - 1); if (slow > 45 && ratio > 0.75) { ratio = Math.max(0.75, ratio * 0.75); slow = 0; size(); }
        if (ms - shown > 100) { shown = ms; setT(now.current); }
      };
      id = requestAnimationFrame(step);
    }).catch(() => { if (!gone) setMode("none"); });
    return () => { gone = true; cancelAnimationFrame(id); undo.forEach((f) => f()); scene.current = null; };
  }, [still]);

  const go = (x: number) => { now.current = x; setT(x); scene.current?.recentre(); if (still) draw.current?.(); };
  const drag = useRef<[number, number] | null>(null);
  const c = Math.min(END, t), stage = stageAt(c), [word, tone] = state(c);
  return <section className="hero3" aria-label="How the platform works">
    <div className={`stage3 ${mode}`} ref={box}>
      <img src="/plant.jpg" alt="" className="still3" />
      <canvas ref={canvas} role="img" aria-label="3D animation of a conveyor motor that overheats and stops, and the report that reaches the operator. Simulated data."
        onPointerDown={(e) => { drag.current = [e.clientX, e.clientY]; e.currentTarget.setPointerCapture(e.pointerId); }} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
        onPointerMove={(e) => { if (!drag.current) return; scene.current?.turn(e.clientX - drag.current[0], e.pointerType === "touch" ? 0 : e.clientY - drag.current[1]); drag.current = [e.clientX, e.clientY]; if (still) draw.current?.(); }} />
      <div className="labels3" aria-hidden>{LABEL_IDS.map((id) => <span key={id} className="pin3" ref={(e) => { if (e) labels.current.set(id, e); else labels.current.delete(id); }}><i /><b> </b></span>)}</div>
    </div>
    <div className="copy3">{children}</div>
    <div className="steps3">
      <div className="now3"><button className="play3" aria-label={run ? "Pause animation" : "Play animation"} disabled={mode === "none"} onClick={() => setRun(!run)}>{run ? <Pause size={18} /> : <Play size={18} />}</button>
        <div><b data-tone={tone}>M-204: {word}</b><span className="num">{temp(c).toFixed(0)} °C, {vib(c).toFixed(1)} mm/s at {clock(c)}</span></div></div>
      <ol>{STAGES.map((s, i) => { const to = STAGES[i + 1]?.at ?? END; return <li key={s.name}><button onClick={() => go(s.at + (still ? 5 : 0.01))} aria-current={i === stage ? "step" : undefined}><i><b style={{ transform: `scaleX(${Math.min(1, Math.max(0, (c - s.at) / (to - s.at)))})` }} /></i><span className="sn">{s.name}</span><span className="sd">{s.text}</span></button></li>; })}</ol>
    </div>
  </section>;
}
