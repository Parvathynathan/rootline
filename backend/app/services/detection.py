"""Deterministic failure detection.

A rule produces an *alert*. Only rules marked opens_incident produce an *incident*, and an
incident stays "suspected" until a person verifies it. Nothing in here calls a model.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from fnmatch import fnmatchcase

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from ..db import from_ms, to_ms, utcnow
from ..models import Alert, DetectionRule, Device, Event, TelemetrySample
from .common import SEV_RANK, metric_def, with_unit
from .forecast import BUCKETS, about, project
from . import notify
from .incidents import active_incident, attach_event, correlate

EVENT_CLEAR = timedelta(minutes=5)

KINDS = {
    "threshold": "Threshold",
    "rate_of_change": "Abnormal change",
    "heartbeat": "Missing heartbeat",
    "repeated_error": "Repeated errors",
    "alarm_pattern": "Alarm pattern",
    "forecast": "Early warning",
}
_last_forecast: dict[tuple[str, str], datetime] = {}


def validate_params(kind: str, p: dict) -> dict:
    """Normalise rule parameters. Raises ValueError with a message meant for the form."""
    def num(key, default=None, lo=None):
        v = p.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"{key} must be a number")
        if lo is not None and v < lo:
            raise ValueError(f"{key} must be at least {lo}")
        return v

    if kind == "threshold":
        if not p.get("metric") or p.get("op") not in (">", "<"):
            raise ValueError("Choose a metric and a direction")
        out = {"metric": p["metric"], "op": p["op"], "value": num("value"), "duration_s": num("duration_s", 0, 0)}
        out["clear_value"] = num("clear_value", out["value"])
        if (out["clear_value"] > out["value"]) if out["op"] == ">" else (out["clear_value"] < out["value"]):
            raise ValueError("clear_value must be on the normal side of the limit")
        return out
    if kind == "forecast":
        if not p.get("metric") or p.get("op") not in (">", "<"):
            raise ValueError("Choose a metric and a direction")
        out = {"metric": p["metric"], "op": p["op"], "value": num("value"), "window_s": num("window_s", 600, 60),
               "horizon_s": num("horizon_s", 3600, 60), "min_change": num("min_change", 0, 0),
               "warmup_s": num("warmup_s", 900, 0)}
        if out["window_s"] > 86400:
            raise ValueError("The trend can cover at most 24 hours")
        return out
    if kind == "rate_of_change":
        if not p.get("metric"):
            raise ValueError("Choose a metric")
        if p.get("direction", "any") not in ("any", "up", "down"):
            raise ValueError("direction must be any, up or down")
        return {"metric": p["metric"], "window_s": num("window_s", 60, 5), "baseline_s": num("baseline_s", 600, 30),
                "change_pct": num("change_pct", 50, 1), "min_change": num("min_change", 0, 0),
                "direction": p.get("direction", "any")}
    if kind == "heartbeat":
        return {}  # the timeout belongs to the device, so status and detection cannot disagree
    if kind == "repeated_error":
        if p.get("min_severity", "error") not in SEV_RANK:
            raise ValueError("Unknown severity")
        return {"count": int(num("count", 5, 2)), "window_s": num("window_s", 300, 10),
                "min_severity": p.get("min_severity", "error")}
    if kind == "alarm_pattern":
        codes = [str(c).strip() for c in p.get("codes", []) if str(c).strip()]
        contains = str(p.get("contains", "")).strip()
        if not codes and not contains:
            raise ValueError("Give at least one alarm code or some message text")
        return {"codes": codes, "contains": contains}
    raise ValueError("Unknown rule type")


def applies(rule: DetectionRule, d: Device) -> bool:
    return (rule.org_id == d.org_id and (not rule.device_id or rule.device_id == d.id)
            and (not rule.device_type or rule.device_type == d.device_type))


def _title(rule: DetectionRule, d: Device) -> str:
    t = rule.incident_title or "{device}: {rule}"
    return t.replace("{device}", f"{d.name} {d.external_id}").replace("{rule}", rule.name)


def _raise(s: Session, rule: DetectionRule, d: Device, now: datetime, started: datetime, summary: str, observed: dict,
           is_event: bool = False) -> Alert | None:
    if rule.muted_until and rule.muted_until > now:
        return None
    alert = s.scalar(select(Alert).where(
        Alert.rule_id == rule.id, Alert.device_id == d.id,
        or_(Alert.state == "active", Alert.cleared_at >= now - timedelta(seconds=rule.cooldown_s)))
        .order_by(Alert.detected_at.desc()).limit(1))
    if alert:
        # Same condition still true, repeating, or flapping inside its cooldown: one alert, not many.
        if is_event or alert.state == "cleared":
            alert.occurrences += 1
        if is_event:
            observed = {**observed, "event_ids": (alert.observed.get("event_ids", []) + observed["event_ids"])[-50:]}
        alert.state, alert.cleared_at, alert.last_at = "active", None, now
        alert.observed = observed
        alert.summary = summary
        return alert
    alert = Alert(org_id=d.org_id, rule_id=rule.id, device_id=d.id, rule_name=rule.name, kind=rule.kind,
                  severity=rule.severity, summary=summary, observed=observed, started_at=started, detected_at=now,
                  last_at=now)
    s.add(alert)
    s.flush()
    correlate(s, alert, d, rule.opens_incident, _title(rule, d), now)
    return alert


def _clear(s: Session, rule: DetectionRule, d: Device, now: datetime) -> None:
    s.execute(update(Alert).where(Alert.rule_id == rule.id, Alert.device_id == d.id, Alert.state == "active")
              .values(state="cleared", cleared_at=now))


def _series(s: Session, device_id: str, metric: str, since_ms: int, until_ms: int, limit: int = 2000):
    rows = s.execute(select(TelemetrySample.ts, TelemetrySample.value).where(
        TelemetrySample.device_id == device_id, TelemetrySample.metric == metric,
        TelemetrySample.ts >= since_ms, TelemetrySample.ts <= until_ms)
        .order_by(TelemetrySample.ts.desc()).limit(limit)).all()
    return list(reversed(rows))


def _threshold(s: Session, rule: DetectionRule, d: Device, now: datetime) -> None:
    p, m = rule.params, metric_def(d, rule.params["metric"])
    if not any(x["metric"] == p["metric"] for x in d.metrics):
        return
    now_ms = to_ms(now)
    window = max(int(p["duration_s"] * 1000), 0)
    rows = _series(s, d.id, p["metric"], now_ms - window - d.heartbeat_timeout_s * 1000, now_ms, 500)
    if not rows:
        return
    beyond = (lambda v, lim: v > lim) if p["op"] == ">" else (lambda v, lim: v < lim)
    run = []
    for ts, v in reversed(rows):
        if not beyond(v, p["value"]):
            break
        run.append((ts, v))
    if run and run[0][0] - run[-1][0] >= window:
        extreme = (max if p["op"] == ">" else min)(v for _, v in run)
        word = "above" if p["op"] == ">" else "below"
        held = f" for {int((run[0][0] - run[-1][0]) / 1000)} s" if window else ""
        _raise(s, rule, d, now, from_ms(run[-1][0]),
               f"{m['label']} {word} {with_unit(p['value'], m['unit'])}{held}; "
               f"{'peak' if p['op'] == '>' else 'low'} {with_unit(extreme, m['unit'])}.",
               {"metric": p["metric"], "unit": m["unit"], "limit": p["value"], "op": p["op"], "extreme": extreme,
                "latest": run[0][1], "from_ms": run[-1][0], "to_ms": run[0][0]})
    elif not beyond(rows[-1][1], p.get("clear_value", p["value"])):
        _clear(s, rule, d, now)


def _rate(s: Session, rule: DetectionRule, d: Device, now: datetime) -> None:
    p, m = rule.params, metric_def(d, rule.params["metric"])
    if not any(x["metric"] == p["metric"] for x in d.metrics):
        return
    now_ms = to_ms(now)
    split = now_ms - int(p["window_s"] * 1000)
    rows = _series(s, d.id, p["metric"], split - int(p["baseline_s"] * 1000), now_ms)
    base, recent = [v for t, v in rows if t < split], [(t, v) for t, v in rows if t >= split]
    if len(base) < 5 or len(recent) < 2:
        return
    b, r = sum(base) / len(base), sum(v for _, v in recent) / len(recent)
    change = r - b
    pct = abs(change) / max(abs(b), 1e-9) * 100
    wanted = p["direction"] == "any" or (change > 0) == (p["direction"] == "up")
    if wanted and pct >= p["change_pct"] and abs(change) >= p["min_change"]:
        _raise(s, rule, d, now, from_ms(recent[0][0]),
               f"{m['label']} {'rose' if change > 0 else 'fell'} {pct:.0f}% against its "
               f"{int(p['baseline_s'] / 60)} min baseline: {with_unit(b, m['unit'])} to {with_unit(r, m['unit'])}.",
               {"metric": p["metric"], "unit": m["unit"], "baseline": b, "recent": r, "change_pct": round(pct, 1),
                "from_ms": recent[0][0], "to_ms": recent[-1][0]})
    else:
        _clear(s, rule, d, now)


def _warming_up(s: Session, d: Device, now_ms: int, warmup_s: float) -> bool:
    """A machine that is stopped, or has just started, heats and loads up on its own. That is not a fault."""
    states = [m["metric"] for m in d.metrics if m.get("role") == "state"]
    return bool(states and warmup_s) and s.scalar(select(TelemetrySample.ts).where(
        TelemetrySample.device_id == d.id, TelemetrySample.metric.in_(states), TelemetrySample.value < 0.5,
        TelemetrySample.ts >= now_ms - int(warmup_s * 1000), TelemetrySample.ts <= now_ms).limit(1)) is not None


def _forecast(s: Session, rule: DetectionRule, d: Device, now: datetime) -> None:
    p, m = rule.params, metric_def(d, rule.params["metric"])
    if not any(x["metric"] == p["metric"] for x in d.metrics):
        return
    # A long trend barely moves between two passes, so it is not worked out every time.
    key, step = (rule.id, d.id), max(1000, int(p["window_s"] * 1000 / BUCKETS))
    if key in _last_forecast and abs((now - _last_forecast[key]).total_seconds()) * 2000 < step:
        return
    _last_forecast[key] = now
    active = s.scalar(select(Alert).where(Alert.rule_id == rule.id, Alert.device_id == d.id, Alert.state == "active").limit(1))
    now_ms = to_ms(now)
    bucket = TelemetrySample.ts - TelemetrySample.ts % step
    rows = s.execute(select(func.max(TelemetrySample.ts), func.avg(TelemetrySample.value)).where(
        TelemetrySample.device_id == d.id, TelemetrySample.metric == p["metric"],
        TelemetrySample.ts >= now_ms - int(p["window_s"] * 1000), TelemetrySample.ts <= now_ms)
        .group_by(bucket).order_by(func.max(TelemetrySample.ts))).all()
    if not rows:
        return
    latest = float(rows[-1][1])
    if (latest >= p["value"]) if p["op"] == ">" else (latest <= p["value"]):
        _end_forecast(active, "reached", now)
        return
    if _warming_up(s, d, now_ms, p["warmup_s"]):
        _end_forecast(active, "stopped", now)
        return
    t0 = rows[0][0]
    f = project([((t - t0) / 1000, float(v)) for t, v in rows], p["value"], p["op"], p["window_s"], p["horizon_s"],
                p["min_change"], holding=active is not None)
    if f is None:
        _end_forecast(active, "eased", now)
        return
    per, word = (3600, "hour") if f.basis_s >= 3600 or abs(f.slope) * 60 < 0.05 else (60, "minute")
    first = (active.observed if active else {}).get("first_eta_ms")
    eta_ms = rows[-1][0] + int(f.eta_s * 1000)
    summary = (f"{m['label']} is {'rising' if f.slope > 0 else 'falling'} {with_unit(abs(f.slope) * per, m['unit'])} per {word}. "
               f"If this continues it reaches {with_unit(p['value'], m['unit'])} in {about(f.eta_s)}. Now {with_unit(f.level, m['unit'])}.")
    alert = _raise(s, rule, d, now, now, summary,
                   {"metric": p["metric"], "label": m["label"], "unit": m["unit"], "limit": p["value"], "op": p["op"], "level": round(f.level, 3),
                    "level_ms": rows[-1][0], "slope_per_min": round(f.slope * 60, 5), "eta_ms": eta_ms,
                    "first_eta_ms": first or eta_ms, "trend_from_ms": rows[-1][0] - int(f.basis_s * 1000), "fit": round(f.fit, 3), "window_s": p["window_s"]})
    if alert and alert.detected_at == now and alert.occurrences == 1:
        notify.emit_early_warning(s, alert, d, now)


def _end_forecast(alert: Alert | None, outcome: str, now: datetime) -> None:
    """Every warning records how it turned out, so its usefulness can be measured."""
    if alert is not None:
        alert.state, alert.cleared_at, alert.observed = "cleared", now, {**alert.observed, "outcome": outcome}


def _heartbeat(s: Session, rule: DetectionRule, d: Device, now: datetime, watching_since: datetime) -> None:
    if d.last_seen_at is None:
        return
    # A collector that has only just started has not listened long enough to call anything missing.
    if (now - max(d.last_seen_at, watching_since)).total_seconds() > d.heartbeat_timeout_s:
        integ = d.integration
        why = f" The integration is not connected: {integ.last_error}" if integ.state == "error" else \
            " Its integration is still connected."
        _raise(s, rule, d, now, d.last_seen_at, f"No data for more than {d.heartbeat_timeout_s} s.{why}",
               {"last_seen_at": d.last_seen_at.isoformat(), "timeout_s": d.heartbeat_timeout_s,
                "integration_state": integ.state, "integration_error": integ.last_error})
    elif now - d.last_seen_at < timedelta(seconds=d.heartbeat_timeout_s):
        _clear(s, rule, d, now)


def _match_alarm(p: dict, e: Event) -> bool:
    if p["codes"] and any(fnmatchcase(e.code.upper(), c.upper()) for c in p["codes"]):
        return True
    return bool(p["contains"]) and p["contains"].lower() in e.message.lower()


def _events(s: Session, rules: list[DetectionRule], now: datetime, org_id: str | None) -> int:
    q = select(Event).where(Event.evaluated.is_(False)).order_by(Event.id).limit(2000)
    if org_id:
        q = q.where(Event.org_id == org_id)
    pending = s.scalars(q).all()
    for e in pending:
        e.evaluated = True
        d = s.get(Device, e.device_id) if e.device_id else None
        if d is None or not d.monitoring_enabled or (d.suppressed_until and d.suppressed_until > now):
            continue
        for rule in rules:
            if not applies(rule, d):
                continue
            if rule.kind == "alarm_pattern" and _match_alarm(rule.params, e):
                _raise(s, rule, d, now, e.ts, f"{e.code or 'Event'}: {e.message}"[:600],
                       {"event_ids": [e.id], "code": e.code}, is_event=True)
            elif rule.kind == "repeated_error" and SEV_RANK[e.severity] >= SEV_RANK[rule.params["min_severity"]]:
                since = e.ts - timedelta(seconds=rule.params["window_s"])
                ids = s.scalars(select(Event.id).where(Event.device_id == d.id, Event.fingerprint == e.fingerprint,
                                                       Event.ts > since, Event.ts <= e.ts)).all()
                if len(ids) >= rule.params["count"]:
                    first = s.scalar(select(func.min(Event.ts)).where(Event.id.in_(ids)))
                    _raise(s, rule, d, now, first, f"{len(ids)} occurrences of “{e.message[:200]}” in "
                                                   f"{int(rule.params['window_s'] / 60) or 1} min.",
                           {"event_ids": list(ids)[-20:], "code": e.code, "count": len(ids)}, is_event=True)
        if e.incident_id is None and e.severity in ("warning", "error", "critical"):
            inc = active_incident(s, d.id, now)
            if inc and e.ts >= inc.started_at - timedelta(minutes=5):
                attach_event(s, inc, e)
    return len(pending)


def run_detection(s: Session, now: datetime | None = None, watching_since: datetime | None = None,
                  org_id: str | None = None) -> int:
    now = now or utcnow()
    q = select(DetectionRule).where(DetectionRule.enabled.is_(True))
    if org_id:
        q = q.where(DetectionRule.org_id == org_id)
    rules = s.scalars(q).all()
    dq = select(Device).where(Device.monitoring_enabled.is_(True))
    if org_id:
        dq = dq.where(Device.org_id == org_id)
    for d in s.scalars(dq).all():
        if (d.suppressed_until and d.suppressed_until > now) or not d.integration.enabled:
            continue
        fresh = d.last_seen_at and (now - d.last_seen_at).total_seconds() <= d.heartbeat_timeout_s
        for rule in rules:
            if not applies(rule, d):
                continue
            if rule.kind == "heartbeat":
                _heartbeat(s, rule, d, now, watching_since or now - timedelta(days=1))
            elif fresh and rule.kind == "threshold":
                _threshold(s, rule, d, now)
            elif fresh and rule.kind == "rate_of_change":
                _rate(s, rule, d, now)
            elif fresh and rule.kind == "forecast":
                _forecast(s, rule, d, now)
    handled = _events(s, rules, now, org_id)
    # Event-driven alerts have no "back to normal" signal, so they clear once the events stop.
    s.execute(update(Alert).where(Alert.state == "active", Alert.kind.in_(["alarm_pattern", "repeated_error"]),
                                  Alert.last_at < now - EVENT_CLEAR).values(state="cleared", cleared_at=now))
    # A forecast nobody is updating (data lost, rule off, alerts suppressed) must not keep counting down.
    q = select(Alert).where(Alert.state == "active", Alert.kind == "forecast", Alert.last_at < now - timedelta(minutes=1))
    if org_id:
        q = q.where(Alert.org_id == org_id)
    for a in s.scalars(q):
        if (now - a.last_at).total_seconds() > 60 + a.observed.get("window_s", 0) / BUCKETS:
            _end_forecast(a, "not_watched", now)
    return handled
