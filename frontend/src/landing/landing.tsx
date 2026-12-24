import { useEffect } from "react";
import { Link } from "react-router";
import { useApi } from "../lib/api";
import type { Meta } from "../lib/types";
import { SevIcon, Status } from "../components/ui";
import { Replay } from "./replay";
import "./landing.css";

const CONDITIONS = [
  ["Offline or unresponsive devices", "high", "C-301 has sent nothing for 30 s; the rest of its network is still answering"],
  ["Threshold violations", "warning", "M-204 vibration above 5 mm/s for 5 s"],
  ["Abnormal telemetry", "high", "P-117 flow fell below 75 m³/h while the pump kept running"],
  ["Application errors", "high", "order-service logged an unhandled exception"],
  ["Repeated alarms", "high", "The same error arrived 5 times in 5 minutes; grouped into one incident"],
  ["Unexpected service failures", "critical", "order-service was killed by the system: out of memory"],
  ["Performance degradation", "warning", "Response time rose 80% against its own 10-minute baseline"],
] as const;
const CONNECTORS = [
  ["OPC UA", "PLCs, SCADA servers, industrial gateways", 1, 1, 0, 1], ["Modbus TCP", "Drives, meters, controllers", 1, 0, 0, 0], ["MQTT", "Sensors, gateways, controllers", 1, 1, 1, 1],
  ["HTTP / REST", "Applications, services, device APIs", 1, 1, 1, 1], ["Edge gateway and host agent", "Hosts, log files, isolated networks", 1, 1, 1, 0],
] as const;
const SECURITY = [
  ["Read-only by default", "Connectors have no write path to equipment, and AI has no tools to call."],
  ["Outbound-only gateway", "The edge gateway opens the connection from inside your network. No PLC port needs to face the internet."],
  ["Protected credentials", "Connector secrets are encrypted at rest, never shown again, and can be rotated."],
  ["Tenant isolation", "Every record belongs to one organization, and the server checks it on each request."],
  ["Role-based access", "Viewer, operator, engineer and administrator, enforced on the server."],
  ["Auditable investigations", "Each report keeps its evidence, the engine that wrote it, and who acted on it."],
  ["Configurable retention", "Set how long telemetry, logs and audit records are kept."],
  ["On-premises or hybrid", "Run it all inside your network, with a local AI model or none."],
];
const Yes = ({ v }: { v: number }) => v ? <span className="yes"><svg width="13" height="13" viewBox="0 0 13 13" aria-hidden><path d="M2 7l3 3 6-7" fill="none" stroke="currentColor" strokeWidth="2" /></svg><span className="sr">Yes</span></span> : <span className="no">Not supported</span>;

export default function Landing() {
  const meta = useApi<Meta>("/meta"), name = meta.data?.product ?? "Rootline";
  useEffect(() => { document.title = `${name}: understand why your systems fail`; }, [name]);
  return <div className="land">
    <header className="lh"><Link to="/" className="brand" style={{ padding: 0 }}><img src="/icon.svg" alt="" />{name}</Link><nav aria-label="Page"><a href="#how">How it works</a><a href="#detect">Detection</a><a href="#connectors">Connectors</a><a href="#security">Security</a></nav><Link className="btn" to="/login">Sign in</Link></header>
    <main>
      <section className="hero"><p className="hook">Connect Your. Make It Yours.</p><h1><span>Your Systems Fail. </span><span>We Help You Understand Why.</span></h1>
        <div className="hero-side"><p className="tagline">Every device. Every signal. One intelligent platform.</p><p>Connect your supported hardware and software systems to one intelligent monitoring platform. We analyze available logs, operational signals, and failure events to identify potential causes, explain what happened, and report actionable insights before small issues become bigger problems.</p>
          <div className="row wrap"><Link className="btn primary lg" to="/app">Explore the Platform</Link><a className="btn lg" href="#how">See How It Works</a></div></div></section>
      <Replay />
      <section className="statement"><p>Your systems generate the signals. We turn those signals into operational clarity.</p><p className="sub">Monitor performance, detect failures, investigate root causes, and receive reports that help your team act with confidence.</p></section>

      <section id="how"><h2>From System Signals to Actionable Intelligence</h2><ol className="flow">
        <li><h3>Connect</h3><p>Integrate supported systems through compatible connectors.</p><div className="spec mono">opc.tcp://line-2-plc:4840<br />10 readings found, 5 selected</div></li>
        <li><h3>Monitor</h3><p>Collect available telemetry, logs, alarms, and status information.</p><div className="spec mono">M-204 winding 62.4 °C<br />M-204 vibration 2.08 mm/s</div></li>
        <li><h3>Investigate</h3><p>Correlate events and use AI to identify likely causes.</p><div className="spec mono">vibration rose 81 s before trip<br />current rose 51 s before trip</div></li>
        <li><h3>Report</h3><p>Notify users with evidence, severity, impact, and recommended next steps.</p><div className="spec mono">RPT-1005, critical, 13 sources<br />delivered to 3 people</div></li></ol></section>

      <section id="detect" className="split"><div><h2>Know When Something Goes Wrong</h2><p className="lead">Rules you can read decide what counts as abnormal, so the same signals always give the same result. Related symptoms are grouped into one incident instead of a flood of alerts.</p><p className="muted small">The examples come from the simulated plant in the demonstration workspace.</p></div>
        <ul className="conds">{CONDITIONS.map(([t, s, e]) => <li key={t}><span className={`sev ${s}`}><SevIcon s={s} size={12} /></span><div><b>{t}</b><span>{e}</span></div></li>)}</ul></section>

      <section><h2>Don't Just See the Error. Understand the Cause.</h2><p className="lead">Every statement points back to the original record. What was observed, what is likely, and what is still unknown are kept apart.</p>
        <div className="case"><div className="raw"><h3>What the systems recorded</h3><ul><li><b>Temperature reached 85 °C</b><span>Winding sensor, PLC</span></li><li><b>Vibration increased in the preceding 10 minutes</b><span>Drive-end accelerometer</span></li><li><b>PLC recorded a thermal-trip alarm</b><span className="mono">THERMAL_TRIP</span></li><li><b>Shutdown occurred immediately afterward</b><span className="mono">DRIVE_STOPPED</span></li></ul></div>
          <article className="rep"><div className="row between wrap"><h3>Incident: Motor M-204 stopped</h3><span className="tag sim">Demonstration data</span></div>
            <dl><div className="fact"><dt>Immediate explanation</dt><dd>The recorded PLC thermal-trip alarm is consistent with the shutdown.</dd></div><div className="fact"><dt>Supporting evidence</dt><dd>Temperature reached 85 °C. Vibration had been rising for 10 minutes. The alarm preceded the stop.</dd></div><div className="hyp"><dt>Potential causes</dt><dd>Cooling-system problems, excessive mechanical load, or a sensor issue.</dd></div><div className="rec"><dt>Recommended investigation</dt><dd>Verify the temperature sensor, inspect cooling and mechanical conditions, and review the PLC alarm history.</dd></div></dl>
            <p className="status"><Status s="pending" label="Status: Root cause not yet confirmed" /></p></article></div>
        <ul className="key"><li className="fact">Observed fact</li><li className="hyp">Hypothesis</li><li className="rec">Recommendation</li></ul></section>

      <section className="split rev"><div><h2>The Right Information. Before You Have to Ask.</h2><p className="lead">Route reports by severity, device, site and incident type, and escalate when nobody acknowledges. A message is marked delivered only after the receiving system confirms it.</p></div>
        <div className="deliv"><p className="rule">When an incident opens at <b>high</b> severity or above at <b>Riverside Works</b>, notify <b>operators</b> and <b>Maintenance webhook</b>. If not acknowledged within <b>15 min</b>, notify <b>administrators</b>.</p>
          <table><thead><tr><th>Recipient</th><th>Status</th><th className="r">Attempts</th></tr></thead><tbody><tr><td>Operator inbox</td><td><Status s="delivered" /></td><td className="r num">1</td></tr><tr><td>Maintenance webhook</td><td><Status s="retrying" label="Retrying: server answered 503" /></td><td className="r num">2</td></tr><tr><td>Administrator inbox</td><td><Status s="pending" label="Waiting for escalation" /></td><td className="r num">0</td></tr></tbody></table><span className="tag sim">Demonstration data</span></div></section>

      <section id="connectors"><h2>One Intelligence Layer Across Your Infrastructure</h2><p className="lead">Each connector states what it can collect. What your equipment exposes still depends on its model, firmware and configuration. Other systems need their own connector, built against a small documented interface.</p>
        <div className="scroll"><table className="caps"><thead><tr><th>Connector</th><th>Typical systems</th><th>Telemetry</th><th>Alarms and events</th><th>Logs</th><th>Discovery</th></tr></thead><tbody>{CONNECTORS.map(([n, d, ...c]) => <tr key={n}><th scope="row">{n}</th><td className="muted">{d}</td>{c.map((v, i) => <td key={i}><Yes v={v} /></td>)}</tr>)}</tbody></table></div></section>

      <section id="security"><h2>Built to sit next to equipment that matters</h2><dl className="sec">{SECURITY.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}</dl><p className="muted small" style={{ marginTop: 20, maxWidth: "72ch" }}>Not included today: sending commands to equipment. If remediation is added later, each action will need an authorized person's approval.</p></section>

      <section className="final"><h2>Your Systems Are Sending Signals. Make Every Signal Count.</h2><p>Bring your operational data together, uncover potential failures, and give your team the evidence it needs to respond.</p><Link className="btn lg" to="/app">Explore the Platform</Link></section>
    </main>
    <footer className="lf"><b>{name}</b><p>We connect to your supported systems, monitor their signals, investigate their failures, and report what matters.</p></footer></div>;
}
