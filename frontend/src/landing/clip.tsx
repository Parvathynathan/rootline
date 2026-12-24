import { useRef, useState } from "react";
import data from "./clip.json";

const chapters = data.chapters as { at: number; name: string; text: string }[];
const mark = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** A recording of the running application. `e2e/record-clip.cjs` makes the video and its chapter times. */
export function Clip() {
  const video = useRef<HTMLVideoElement>(null), [t, setT] = useState(0);
  const now = chapters.reduce((a, c, i) => (t >= c.at - 0.05 ? i : a), 0);
  return <section id="how" className="tour"><h2>From System Signals to Actionable Intelligence</h2><p className="lead">This is the application itself, recorded from start to finish: a motor on the simulated plant is overloaded, and the platform does the rest. The waiting is sped up.</p>
    <div className="clipbox"><video ref={video} src="/tour.mp4" poster="/tour.jpg" controls muted playsInline preload="metadata" aria-label="Screen recording of the application, with captions in the picture" onTimeUpdate={(e) => setT(e.currentTarget.currentTime)} />
      <ol className="chap">{chapters.map((c, i) => <li key={c.name}><button aria-current={i === now ? "step" : undefined} onClick={() => { const v = video.current!; v.currentTime = c.at + 0.05; setT(c.at); void v.play().catch(() => {}); }}><span className="num">{mark(c.at)}</span><b>{c.name}</b><span className="d">{c.text}</span></button></li>)}</ol></div></section>;
}
