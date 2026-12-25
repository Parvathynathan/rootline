"""What is happening now, in plain sentences, and a health score whose every deduction is shown.

Fixed calculations, no model, so it is fast enough to run while someone watches and always gives the
same answer for the same data. Nothing here raises alerts or incidents; it only describes.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import to_ms, utcnow
from ..models import Alert, DetectionRule, Device, Incident, IncidentActivity, TelemetrySample
from . import status
from .common import SEV_RANK, metric_def, with_unit
from .detection import applies
from .forecast import about

HISTORY = timedelta(hours=6)      # what counts as recent normal
RECENT_GAP = timedelta(minutes=10)  # kept out of it, so a fault does not become the new normal while it grows
BUCKET_MS = 300_000
MIN_BUCKETS = 12                  # an hour of running before anything is called usual
REFRESH = timedelta(minutes=15)
UNUSUAL, VERY_UNUSUAL = 4.0, 8.0  # distance from usual, in ordinary swings
NOW_S = 20                        # averaged, so one odd sample is not news
RECENT = timedelta(hours=1)


@dataclass
class Usual:
    mid: float
    low: float
    high: float
    swing: float


_usual: dict[str, tuple[datetime, dict[str, Usual]]] = {}


def spread(vals: list[float]) -> Usual:
    """vals: sorted averages from ordinary running."""
    mid = statistics.median(vals)
    low, high = vals[int(len(vals) * 0.1)], vals[min(len(vals) - 1, int(len(vals) * 0.9))]
    mad = statistics.median(abs(v - mid) for v in vals) * 1.4826
    # A very steady reading would make any flicker look dramatic, so a swing is at least 1% of its level.
    # A short history has not seen the full range yet, so it is trusted less until there are three hours of it.
    caution = 1 + max(0, 36 - len(vals)) / 24
    return Usual(mid, low, high, max(mad, (high - low) / 2.56, abs(mid) * 0.01, 1e-6) * caution)


def how_unusual(v: float, u: Usual) -> float:
    """Distance from usual in ordinary swings, signed. Zero when it is too small a change to mention."""
    off = (v - u.mid) / u.swing
    return off if abs(off) >= UNUSUAL and abs(v - u.mid) >= abs(u.mid) * 0.05 else 0.0


def usual_levels(s: Session, d: Device, now: datetime, fault_from: datetime | None = None) -> dict[str, Usual]:
    """The middle and ordinary range of each reading over recent running. Kept for a while, because it changes slowly."""
    kept = _usual.get(d.id)
    if kept and abs(now - kept[0]) < (REFRESH if kept[1] else timedelta(minutes=1)):
        return kept[1]
    until = min(now - RECENT_GAP, fault_from - RECENT_GAP if fault_from else now)
    bucket = TelemetrySample.ts - TelemetrySample.ts % BUCKET_MS
    rows = s.execute(select(TelemetrySample.metric, bucket.label("b"), func.avg(TelemetrySample.value)).where(
        TelemetrySample.device_id == d.id, TelemetrySample.metric.in_([m["metric"] for m in d.metrics]),
        TelemetrySample.ts >= to_ms(until - HISTORY), TelemetrySample.ts <= to_ms(until))
        .group_by(TelemetrySample.metric, "b")).all()
    states = {m["metric"] for m in d.metrics if m.get("role") == "state"}
    idle = {b for metric, b, v in rows if metric in states and v < 0.99}
    out = {}
    for m in d.metrics:
        vals = sorted(float(v) for metric, b, v in rows if metric == m["metric"] and b not in idle)
        if m["metric"] in states or len(vals) < MIN_BUCKETS:
            continue
        out[m["metric"]] = spread(vals)
    _usual[d.id] = (now, out)
    return out


def _minutes(a: datetime, b: datetime) -> str:
    m = max(0, (b - a).total_seconds()) / 60
    if m < 1:
        return "less than a minute"
    if m < 90:
        return f"{m:.0f} min"
    return f"{m / 60:.0f} h" if m < 2880 else f"{m / 1440:.0f} days"


def build(s: Session, org_id: str, site_id: str | None = None, now: datetime | None = None) -> dict:
    now = now or utcnow()
    q = select(Device).where(Device.org_id == org_id).order_by(Device.external_id)
    if site_id:
        q = q.where(Device.site_id == site_id)
    devices = s.scalars(q).all()
    ids = [d.id for d in devices]
    alive, serious = status.worker_state(s, now)["alive"], status.serious_alerts(s, org_id)
    rules = s.scalars(select(DetectionRule).where(DetectionRule.org_id == org_id, DetectionRule.enabled.is_(True),
                                                  DetectionRule.kind == "threshold")).all()
    alerts: dict[str, list[Alert]] = {}
    for a in s.scalars(select(Alert).where(Alert.device_id.in_(ids), Alert.state == "active").order_by(Alert.detected_at)):
        alerts.setdefault(a.device_id, []).append(a)
    incidents: dict[str, list[Incident]] = {}
    for i in s.scalars(select(Incident).where(Incident.device_id.in_(ids), Incident.status != "resolved").order_by(Incident.detected_at)):
        incidents.setdefault(i.device_id, []).append(i)
    level: dict[tuple[str, str], float] = {(d, m): float(v) for d, m, v in s.execute(
        select(TelemetrySample.device_id, TelemetrySample.metric, func.avg(TelemetrySample.value)).where(
            TelemetrySample.device_id.in_(ids), TelemetrySample.ts >= to_ms(now) - NOW_S * 1000, TelemetrySample.ts <= to_ms(now))
        .group_by(TelemetrySample.device_id, TelemetrySample.metric))}

    feed, machines = [], []

    def tell(d: Device, kind: str, severity: str, text: str, link: str, since: datetime | None = None) -> None:
        feed.append({"id": f"{kind}:{d.id}:{link}", "kind": kind, "severity": severity, "text": text, "link": link,
                     "since": since.isoformat() if since else None, "device": {"id": d.id, "external_id": d.external_id, "name": d.name}})

    for d in devices:
        st, why = status.derive(d, now, alive, serious.get(d.id, 0))
        page = f"/app/devices/{d.id}"
        mine, open_inc = alerts.get(d.id, []), incidents.get(d.id, [])
        quiet = bool(d.suppressed_until and d.suppressed_until > now)
        state = next((m["metric"] for m in d.metrics if m.get("role") == "state"), None)
        stopped = bool(state and st in ("online", "degraded") and d.last_values.get(state, {}).get("v", 1) < 0.5)
        usual = usual_levels(s, d, now, min((i.started_at for i in open_inc), default=None)) if st in ("online", "degraded") else {}
        reasons: list[dict] = []

        def less(points: int, text: str, into=reasons) -> None:
            into.append({"points": points, "text": text})

        for i in open_inc:
            tell(d, "incident", i.severity, f"{i.title}. Open for {_minutes(i.detected_at, now)}"
                 f"{', nobody has acknowledged it' if i.status == 'open' else ', acknowledged'}.", f"/app/incidents/{i.id}", i.detected_at)
        if open_inc:
            worst = max(open_inc, key=lambda i: SEV_RANK[i.severity])
            less({"critical": 60, "high": 45}.get(worst.severity, 25), f"Open {worst.severity} incident {worst.ref}")

        covered = set()  # readings an alert or a forecast already speaks for
        for a in mine:
            covered.add(a.observed.get("metric"))
            if a.kind == "forecast":
                left = max(0.0, a.observed["eta_ms"] / 1000 - now.timestamp())
                tell(d, "forecast", "high" if left < 600 else "warning", a.summary, f"{page}?metric={a.observed['metric']}", a.detected_at)
                less(25 if left < 600 else 15 if left < 3600 else 8, f"{a.observed['label']} is heading for its limit in {about(left)}")
            elif not any(a.incident_id == i.id for i in open_inc):
                tell(d, "alert", a.severity, f"{a.rule_name}. {a.summary}", f"{page}?tab=incidents", a.detected_at)
        loose = [a for a in mine if a.kind != "forecast" and not any(a.incident_id == i.id for i in open_inc)]
        if loose:
            worst = max(loose, key=lambda a: SEV_RANK[a.severity])
            less({"critical": 40, "high": 30, "warning": 15}.get(worst.severity, 5), f"Active {worst.severity} alert: {worst.rule_name}")

        if st == "offline" and not open_inc:
            tell(d, "offline", "high", f"No data for {_minutes(d.last_seen_at, now)}. Its condition is unknown.", page, d.last_seen_at)
        if stopped and not open_inc:
            tell(d, "stopped", "info", "The machine is stopped.", page)

        readings, odd = [], []
        for m in d.metrics:
            if m.get("role") == "state":
                continue
            key, u = m["metric"], usual.get(m["metric"])
            v = level.get((d.id, key), d.last_values.get(key, {}).get("v"))
            unusual = None
            if u and v is not None and not stopped:
                if off := how_unusual(v, u):
                    unusual = "high" if off > 0 else "low"
                    if key not in covered:
                        odd.append((abs(off), m, v, u, unusual))
            limit = _nearest_limit(rules, d, key, v, u) if v is not None and not stopped else None
            readings.append({"metric": key, "label": m["label"], "unit": m["unit"], "value": d.last_values.get(key, {}).get("v"), "unusual": unusual,
                             "usual": {"low": round(u.low, 4), "high": round(u.high, 4), "mid": round(u.mid, 4)} if u else None, "limit": limit})
            if limit and limit["used"] >= 0.8 and key not in covered and not open_inc:
                less(10, f"{m['label']} is close to its limit of {with_unit(limit['value'], m['unit'])}")
        if odd and not quiet:
            odd.sort(key=lambda x: -x[0])
            for n, (off, m, v, u, side) in enumerate(odd[:3]):
                less((15 if off >= VERY_UNUSUAL else 8) if n == 0 else 5, f"{m['label']} is {'higher' if side == 'high' else 'lower'} than usual")
            if not open_inc:  # an open incident already tells this story
                parts = [f"{m['label']} is {with_unit(v, m['unit'])}, {'above' if side == 'high' else 'below'} its usual {with_unit(u.mid, m['unit'])}"
                         for _, m, v, u, side in odd[:3]]
                tell(d, "unusual", "warning" if odd[0][0] >= VERY_UNUSUAL else "info", ". ".join(parts) + ".", f"{page}?metric={odd[0][1]['metric']}")

        known = st in ("online", "degraded")
        score = max(0, 100 - sum(r["points"] for r in reasons)) if known else None
        band = "unknown" if not known else "good" if score >= 85 else "watch" if score >= 60 else "act"
        machines.append({"id": d.id, "external_id": d.external_id, "name": d.name, "device_type": d.device_type, "site": d.site.name,
                         "simulated": d.integration.is_simulated, "status": st, "status_reason": why, "stopped": stopped, "alerts_paused": quiet,
                         "learning": known and not usual and any(m.get("role") != "state" for m in d.metrics),
                         "score": score, "band": band, "reasons": sorted(reasons, key=lambda r: -r["points"]), "readings": readings})

    order = {"incident": 0, "forecast": 1, "alert": 2, "offline": 3, "unusual": 4, "stopped": 5}
    feed.sort(key=lambda f: (-SEV_RANK[f["severity"]], order[f["kind"]], f["device"]["external_id"]))
    bands = {"act": 0, "watch": 1, "unknown": 2, "good": 3}
    # A machine that went quiet matters. One that has never connected can wait at the end.
    never = {d.id for d in devices if d.last_seen_at is None}
    machines.sort(key=lambda m: (4 if m["id"] in never else bands[m["band"]], m["external_id"]))
    scored = [m["score"] for m in machines if m["score"] is not None]
    return {"generated_at": now.isoformat(), "collector_alive": alive, "feed": feed, "recent": _recent(s, ids, now),
            "machines": machines, "summary": {**{b: sum(m["band"] == b for m in machines) for b in bands},
                                              "average": round(sum(scored) / len(scored)) if scored else None}}


def _nearest_limit(rules: list[DetectionRule], d: Device, metric: str, v: float, u: Usual | None) -> dict | None:
    """The limit this reading is closest to, and how much of the way there from its usual level it has gone."""
    best = None
    for r in rules:
        if r.params["metric"] != metric or not applies(r, d):
            continue
        lim, sign = r.params["value"], 1 if r.params["op"] == ">" else -1
        room = (lim - u.mid) * sign if u else None
        used = min(1.0, max(0.0, (v - u.mid) * sign / room)) if room and room > 0 else 1.0 if (v - lim) * sign > 0 else 0.0
        if best is None or used > best["used"]:
            best = {"value": lim, "op": r.params["op"], "used": round(used, 3)}
    return best


def _recent(s: Session, ids: list[str], now: datetime) -> list[dict]:
    """The last hour as it happened: what began, what people did, and what went back to normal."""
    refs = {d.id: d for d in s.scalars(select(Device).where(Device.id.in_(ids)))}
    out = []

    def add(ts, kind, device_id, text, link):
        d = refs[device_id]
        out.append({"ts": ts.isoformat(), "kind": kind, "text": text, "link": link, "device": {"id": d.id, "external_id": d.external_id, "name": d.name}})

    for a in s.scalars(select(Alert).where(Alert.device_id.in_(ids), Alert.last_at >= now - RECENT).order_by(Alert.last_at.desc()).limit(40)):
        link = f"/app/devices/{a.device_id}?tab=incidents"
        if a.detected_at >= now - RECENT:
            add(a.detected_at, "began", a.device_id, a.rule_name, link)
        if a.state == "cleared" and a.cleared_at:
            how = {"reached": "reached the limit", "eased": "eased before the limit", "stopped": "ended because the machine stopped",
                   "not_watched": "ended because readings stopped"}.get(a.observed.get("outcome"), "back to normal")
            add(a.cleared_at, "ended", a.device_id, f"{a.rule_name}: {how}", link)
    rows = s.execute(select(IncidentActivity, Incident).join(Incident, Incident.id == IncidentActivity.incident_id).where(
        Incident.device_id.in_(ids), IncidentActivity.ts >= now - RECENT,
        IncidentActivity.kind.in_(["opened", "acknowledged", "resolved", "severity", "escalated"]))
        .order_by(IncidentActivity.ts.desc()).limit(40))
    for act, inc in rows:
        add(act.ts, "ended" if act.kind == "resolved" else "began" if act.kind == "opened" else "note", inc.device_id,
            f"{inc.ref} opened: {inc.title}" if act.kind == "opened" else f"{inc.ref}: {act.text}"[:240], f"/app/incidents/{inc.id}")
    return sorted(out, key=lambda x: x["ts"], reverse=True)[:12]
