import { Link } from "react-router";
export default function NotFound() { return <div className="stack" style={{ padding: 24 }}><h1>Page not found</h1><p className="muted">The address may be mistyped, or the item was deleted.</p><p><Link className="btn" to="/app">Go to the overview</Link></p></div>; }
