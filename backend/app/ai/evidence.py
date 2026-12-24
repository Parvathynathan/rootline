"""Collects evidence and runs every calculation. Numbers in a report come from here, not a model."""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import from_ms, to_ms
from ..models import Alert, AuditEntry, Device, Event, Incident, Investigation, TelemetrySample
from ..services.common import SEV_RANK, with_unit

LEAD = timedelta(minutes=10)
MAX_EVENTS = 40

# Lets the analyser reason about differently named metrics.
ROLE_HINTS = [
    ("temperature", ("temp",)), ("vibration", ("vibr",)), ("current", ("current", "amps")), ("speed", ("speed", "rpm")),
    ("flow", ("flow",)), ("pressure", ("press",)), ("latency", ("latency", "response")), ("error_rate", ("error",)),
    ("memory", ("mem", "heap")), ("cpu", ("cpu",)), ("disk", ("disk",)), ("load", ("load", "util")),
    ("state", ("running", "state")),
]

# With less normal running than this on record, no cause is rated above medium confidence.
MIN_HISTORY_S = 300


def role_of(m: dict) -> str | None:
    if m.get("role"):
        return m["role"]
    name = m["metric"].lower()
    return next((role for role, keys in ROLE_HINTS if any(k in name for k in keys)), None)


def find_anchor(s: Session, inv: Investigation) -> tuple[datetime, str]:
    """The moment the analysis hangs on: the most severe event in the window, else the first alert."""
    events = s.scalars(select(Event).where(
        Event.device_id == inv.device_id, Event.ts >= inv.window_start, Event.ts <= inv.window_end,
        Event.severity.in_(["error", "critical"]), Event.event_type != "platform")
        .order_by(Event.ts).limit(500)).all()
    if inv.incident_id:
        linked = [e for e in events if e.incident_id == inv.incident_id]
        events = linked or events
    if events:
        worst = max(SEV_RANK[e.severity] for e in events)
        first = next(e for e in events if SEV_RANK[e.severity] == worst)
        return first.ts, f"{first.code or first.message[:60]}"
    # An early warning says something may happen; the moment it did happen is a better reference.
    alert = s.scalar(select(Alert).where(Alert.device_id == inv.device_id, Alert.kind != "forecast", Alert.started_at >= inv.window_start,
                                         Alert.started_at <= inv.window_end).order_by(Alert.started_at).limit(1))
    if alert:
        return alert.started_at, alert.rule_name
    return inv.window_end, "end of the requested window"


def analyse_series(points: list[tuple[int, float]], anchor_ms: int) -> dict | None:
    """Compare the ten minutes before the anchor with the steady period before that.

    The anchor instant itself is excluded: a reading taken as the machine trips already shows
    the stop, and would hide what led up to it.
    """
    before = [(t, v) for t, v in points if t < anchor_ms]
    after = [v for t, v in points if t >= anchor_ms]
    if len(before) < 8:
        return None
    lead_start = anchor_ms - int(LEAD.total_seconds() * 1000)
    base = [v for t, v in before if t < lead_start]
    if len(base) < 5:
        base = [v for _, v in before[: max(5, len(before) // 3)]]
        lead = before[len(base):]
    else:
        lead = [(t, v) for t, v in before if t >= lead_start]
    if not lead:
        return None
    mean, sd = statistics.fmean(base), statistics.pstdev(base)
    band = max(3 * sd, 0.12 * abs(mean), 1e-9)
    peak_t, peak = max(lead, key=lambda p: abs(p[1] - mean))
    last = lead[-1][1]
    direction = "up" if peak > mean else "down"
    if abs(peak - mean) < band:
        # Inside the noise. If the noise itself is wide, that is "cannot tell", which is not "did not change".
        direction = "steady" if abs(peak - mean) < max(0.12 * abs(mean), 1e-9) or 3 * sd < 0.25 * abs(mean) else "unclear"
    onset = None
    if direction in ("up", "down"):
        beyond = [abs(v - mean) >= band and (v > mean) == (peak > mean) for _, v in lead]
        for i in range(len(beyond)):
            if all(beyond[i:i + 3]):
                onset = lead[i][0]
                break
    steps = [abs(b[1] - a[1]) for a, b in zip(lead, lead[1:])]
    return {"samples": len(points), "baseline_mean": round(mean, 3), "baseline_sd": round(sd, 3),
            "peak": round(peak, 3), "peak_ts": peak_t, "value_at_trigger": round(last, 3),
            "mean_after": round(statistics.fmean(after), 3) if after else None, "direction": direction,
            "change_pct": round((peak - mean) / abs(mean) * 100, 1) if abs(mean) > 1e-9 else None,
            "onset_ts": onset, "largest_step_share": round(max(steps) / abs(peak - mean), 2)
            if steps and direction in ("up", "down") else 0, "history_s": round((lead[-1][0] - before[0][0]) / 1000), "flat": sd == 0 and len(set(v for _, v in lead)) == 1}


def _downsample(points, n=90):
    if len(points) <= n:
        return points
    step = len(points) / n
    keep = [points[int(i * step)] for i in range(n)] + [points[-1]]
    peak, low = max(points, key=lambda p: p[1]), min(points, key=lambda p: p[1])
    return sorted({*map(tuple, keep), tuple(peak), tuple(low)})


def _span(ms: float) -> str:
    sec = abs(ms) / 1000
    return f"{sec:.0f} s" if sec < 120 else f"{sec / 60:.0f} min"


def collect(s: Session, inv: Investigation) -> dict:
    device: Device = inv.device
    start, end = inv.window_start, inv.window_end
    anchor, anchor_label = find_anchor(s, inv)
    anchor_ms = to_ms(anchor)
    items: list[dict] = []
    features: dict[str, list[str]] = defaultdict(list)  # feature -> evidence keys
    unknowns: list[str] = []

    def add(kind, title, data, ts=None, ref=None, dev=device) -> str:
        key = f"E{len(items) + 1}"
        items.append({"key": key, "kind": kind, "device_id": dev.id if dev else None, "ref_id": ref, "ts": ts,
                      "title": title, "data": data})
        return key

    # Events: repeats collapse to the first one plus a count, and nothing is dropped silently.
    rows = s.scalars(select(Event).where(Event.device_id == device.id, Event.ts >= start, Event.ts <= end)
                     .order_by(Event.ts).limit(3000)).all()
    groups: dict[str, list[Event]] = defaultdict(list)
    for e in rows:
        groups[e.fingerprint].append(e)
    ranked = sorted(groups.values(), key=lambda g: (-SEV_RANK[g[0].severity], abs((g[0].ts - anchor).total_seconds())))
    if len(ranked) > MAX_EVENTS:
        unknowns.append(f"{len(ranked) - MAX_EVENTS} lower-severity event types in the window were not analysed.")
    for g in sorted(ranked[:MAX_EVENTS], key=lambda g: g[0].ts):
        e = g[0]
        offset = (e.ts - anchor).total_seconds()
        key = add("event", f"{e.code + ': ' if e.code else ''}{e.message}"[:400],
                  {"severity": e.severity, "type": e.event_type, "code": e.code, "count": len(g),
                   "last_ts": g[-1].ts.isoformat(), "seconds_from_trigger": round(offset, 1)}, e.ts, str(e.id))
        text = f"{e.code} {e.message}".lower()
        for word in ("thermal", "overcurrent", "trip", "cavitation", "blockage", "strainer", "out of memory", "oom",
                     "timeout", "refused", "http_5", "restart", "sensor", "leak", "disk", "gc", "stopped", "emergency"):
            if word in text and e.severity != "debug":
                features[f"event:{word}"].append(key)
        if e.code == "READ_ISSUE":
            features["gap:telemetry"].append(key)

    # Telemetry
    roles_seen = {}
    series = {m["metric"]: [(t, v) for t, v in s.execute(select(TelemetrySample.ts, TelemetrySample.value).where(
        TelemetrySample.device_id == device.id, TelemetrySample.metric == m["metric"],
        TelemetrySample.ts >= to_ms(start), TelemetrySample.ts <= to_ms(end))
        .order_by(TelemetrySample.ts).limit(20_000))] for m in device.metrics}
    # Readings and alarms travel separately, so the stop can be sampled just before the alarm's
    # own timestamp. If a running signal shows it, cut the "before" period there.
    cut_ms = anchor_ms
    for m in device.metrics:
        if role_of(m) == "state":
            drops = [b[0] for a, b in zip(series[m["metric"]], series[m["metric"]][1:]) if a[1] >= 0.5 > b[1]
                     and abs(b[0] - anchor_ms) <= 60_000]
            cut_ms = min([cut_ms, *drops])
    # Normal means normal running: readings from before the machine last started are left out of the comparison.
    since = 0
    for m in device.metrics:
        if role_of(m) == "state":
            starts = [b[0] for a, b in zip(series[m["metric"]], series[m["metric"]][1:]) if a[1] < 0.5 <= b[1] and b[0] < cut_ms]
            since = max([since, *starts])
    history = []
    for m in device.metrics:
        pts, role = series[m["metric"]], role_of(m)
        st = analyse_series(pts if role == "state" else [x for x in pts if x[0] >= since], cut_ms)
        if st is None:
            unknowns.append(f"{m['label']}: too few readings in the window to compare against normal.")
            continue
        unit = m.get("unit", "")
        b, p = with_unit(st["baseline_mean"], unit), with_unit(st["peak"], unit)
        if role == "state":
            stopped = st["value_at_trigger"] >= 0.5 and st["mean_after"] is not None and st["mean_after"] < 0.5
            stopped = stopped or st["direction"] == "down"
            title = f"{m['label']} changed from running to stopped around the trigger" if stopped else \
                f"{m['label']} did not change before the trigger"
            key = add("telemetry", title, {**st, "metric": m["metric"], "unit": unit, "points": _downsample(pts)},
                      from_ms(cut_ms if stopped else st["peak_ts"]), m["metric"])
            features["state:stopped" if stopped else "state:unchanged"].append(key)
            continue
        history.append(st["history_s"])
        if st["direction"] == "unclear":
            title = f"{m['label']} varied too much beforehand to say whether it changed"
            unknowns.append(f"{m['label']}: readings before the failure were too uneven to compare against normal.")
        elif st["direction"] == "steady":
            title = f"{m['label']} stayed near its normal {b} before the trigger"
        else:
            lead_txt = f", starting {_span(cut_ms - st['onset_ts'])} before the trigger" if st["onset_ts"] else ""
            title = f"{m['label']} {'rose' if st['direction'] == 'up' else 'fell'} from {b} to {p}{lead_txt}"
        key = add("telemetry", title, {**st, "metric": m["metric"], "unit": unit, "points": _downsample(pts)},
                  from_ms(st["peak_ts"]), m["metric"])
        if role:
            roles_seen[role] = st
            features[f"{role}:{st['direction']}"].append(key)
            if st["largest_step_share"] >= 0.8 and st["direction"] in ("up", "down"):
                features[f"{role}:jump"].append(key)
        gaps = [(a[0], c[0]) for a, c in zip(pts, pts[1:]) if c[0] - a[0] > device.heartbeat_timeout_s * 1000]
        if gaps and not features.get("gap:telemetry"):
            g = max(gaps, key=lambda x: x[1] - x[0])
            features["gap:telemetry"].append(add("gap", f"No readings arrived for {_span(g[1] - g[0])}",
                                                 {"from": from_ms(g[0]).isoformat(), "to": from_ms(g[1]).isoformat()},
                                                 from_ms(g[0]), m["metric"]))

    thin = bool(history) and min(history) < MIN_HISTORY_S
    if thin:
        unknowns.append(f"Only {_span(min(history) * 1000)} of normal running was recorded before the failure, which is little to compare against.")

    # Alerts raised by detection rules
    for a in s.scalars(select(Alert).where(Alert.device_id == device.id, Alert.started_at >= start,
                                           Alert.started_at <= end).order_by(Alert.started_at).limit(20)):
        key = add("alert", f"{a.rule_name}: {a.summary}"[:400],
                  {"severity": a.severity, "kind": a.kind, "occurrences": a.occurrences}, a.started_at, a.id)
        if a.kind == "heartbeat":
            features["connection:lost"].append(key)
            if a.observed.get("integration_state") == "error":
                features["integration:down"].append(key)
            else:
                features["integration:up"].append(key)

    # Other equipment in the same asset group
    if device.asset_group:
        peers = s.scalars(select(Device).where(Device.org_id == device.org_id, Device.asset_group == device.asset_group,
                                               Device.id != device.id)).all()
        for peer in peers:
            for e in s.scalars(select(Event).where(Event.device_id == peer.id, Event.ts >= start, Event.ts <= end,
                                                   Event.severity.in_(["warning", "error", "critical"]))
                               .order_by(Event.ts).limit(5)):
                key = add("related", f"{peer.external_id}: {e.message}"[:400],
                          {"severity": e.severity, "code": e.code,
                           "seconds_from_trigger": round((e.ts - anchor).total_seconds(), 1)}, e.ts, str(e.id), peer)
                features["peer:event"].append(key)

    # Configuration changes on this device or its integration in the preceding day
    for c in s.scalars(select(AuditEntry).where(
            AuditEntry.org_id == device.org_id, AuditEntry.target_id.in_([device.id, device.integration_id]),
            AuditEntry.ts >= anchor - timedelta(days=1), AuditEntry.ts <= end,
            AuditEntry.action.in_(["device.updated", "integration.updated"])).limit(10)):
        features["change:config"].append(add("change", f"{c.actor} changed {c.target}", {"action": c.action, **c.detail},
                                             c.ts, str(c.id)))

    # History
    past = s.scalars(select(Incident).where(Incident.device_id == device.id, Incident.id != (inv.incident_id or ""),
                                            Incident.detected_at < anchor).order_by(Incident.detected_at.desc()).limit(5)).all()
    for p in past:
        cause = f" Confirmed cause: {p.confirmed_cause}" if p.confirmed_cause else ""
        key = add("history", f"{p.ref} on {p.detected_at:%d %b %Y}: {p.title}.{cause}",
                  {"status": p.status, "verification": p.verification, "confirmed_cause": p.confirmed_cause,
                   "resolution": p.resolution_note}, p.detected_at, p.id)
        features["history:incident"].append(key)

    return {"items": items, "features": dict(features), "unknowns": unknowns, "anchor": anchor,
            "anchor_label": anchor_label, "roles": sorted(r for r in roles_seen), "past": past, "thin_baseline": thin}
