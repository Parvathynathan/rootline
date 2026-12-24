"""Validates and stores readings and events from every connector and gateway."""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timedelta

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from ..connectors.base import Issue, RawEvent, Sample
from ..db import from_ms, to_ms, utcnow
from ..models import Device, Event, Integration, TelemetrySample

MAX_FUTURE = timedelta(minutes=5)
MAX_RAW = 32 * 1024


def fingerprint(event_type: str, code: str, message: str) -> str:
    """Groups repeats of the same problem: by code, or by message with its numbers removed."""
    basis = code or re.sub(r"\d+", "#", message)[:200]
    return hashlib.sha1(f"{event_type}|{basis}".encode()).hexdigest()


def clean(text: str, limit: int) -> str:
    """Device text is untrusted. NUL bytes and broken surrogates would make the database reject the whole batch."""
    return str(text).replace("\x00", "\ufffd").encode("utf-8", "replace").decode()[:limit]


def _keep_valid(m: re.Match) -> str:
    x = m.group()
    return x if x == "\\\\" or (len(x) == 12 and x[2:4] in ("d8", "d9", "da", "db")) else "\\ufffd"


def _bounded_raw(raw: dict) -> dict:
    try:
        text = json.dumps(raw, default=str)
    except (TypeError, ValueError):
        return {"unserializable": True}
    text = re.sub(r"\\\\|\\u0000|\\ud[89a-f][0-9a-f]{2}(?:\\ud[c-f][0-9a-f]{2})?", _keep_valid, text)
    return json.loads(text) if len(text) <= MAX_RAW else {"truncated": True, "preview": text[:4000]}


def platform_event(s: Session, org_id: str, integration_id: str | None, device_id: str | None, severity: str,
                   code: str, message: str, raw: dict | None = None, ts: datetime | None = None) -> None:
    s.add(Event(org_id=org_id, device_id=device_id, integration_id=integration_id, ts=ts or utcnow(),
                severity=severity, event_type="platform", code=code, message=message[:8000], raw=raw or {},
                fingerprint=fingerprint("platform", code, message)))


def ingest(s: Session, integration: Integration, samples: list[Sample], events: list[RawEvent], issues: list[Issue],
           now: datetime | None = None) -> dict:
    now = now or utcnow()
    limit = now + MAX_FUTURE
    device_ids = {x.device_id for x in samples} | {e.device_id for e in events if e.device_id}
    devices = {d.id: d for d in s.scalars(select(Device).where(
        Device.id.in_(device_ids), Device.org_id == integration.org_id,
        Device.integration_id == integration.id))} if device_ids else {}
    issues = list(issues)

    rows, latest = [], {}
    for x in samples:
        d = devices.get(x.device_id)
        if d is None or not d.monitoring_enabled:
            continue
        if not math.isfinite(x.value):
            issues.append(Issue(d.id, f"{x.metric}: value is not finite"))
            continue
        if x.ts_ms > to_ms(limit):
            issues.append(Issue(d.id, f"{x.metric}: timestamp is more than 5 minutes in the future"))
            continue
        if not any(m["metric"] == x.metric for m in d.metrics):
            issues.append(Issue(d.id, f"{x.metric}: not declared on {d.external_id}"))
            continue
        rows.append({"org_id": d.org_id, "device_id": d.id, "metric": x.metric, "ts": x.ts_ms, "value": x.value})
        cur = latest.setdefault(d.id, {})
        if x.metric not in cur or cur[x.metric]["ts"] <= x.ts_ms:
            cur[x.metric] = {"v": x.value, "ts": x.ts_ms}
    if rows:
        s.execute(insert(TelemetrySample), rows)

    stored_events = 0
    for e in events:
        d = devices.get(e.device_id) if e.device_id else None
        if e.device_id and (d is None or not d.monitoring_enabled):
            continue
        if e.ts > limit:
            issues.append(Issue(e.device_id, f"event {e.code or e.message[:40]}: timestamp is in the future"))
            continue
        code, message = clean(e.code or "", 80), clean(e.message, 8000)
        s.add(Event(org_id=integration.org_id, device_id=e.device_id, integration_id=integration.id, ts=e.ts,
                    received_at=now, severity=e.severity, event_type=e.event_type[:20], code=code,
                    message=message, raw=_bounded_raw(e.raw),
                    correlation_id=clean(e.correlation_id, 120) if e.correlation_id else None,
                    fingerprint=fingerprint(e.event_type, code, message)))
        stored_events += 1
        if d:
            latest.setdefault(d.id, {})
            latest[d.id].setdefault("_seen", to_ms(e.ts))

    for device_id, values in latest.items():
        d = devices[device_id]
        seen = values.pop("_seen", None)
        newest = max([v["ts"] for v in values.values()] + ([seen] if seen else []))
        seen_at = min(from_ms(newest), now)
        if d.last_seen_at is None or seen_at > d.last_seen_at:
            d.last_seen_at = seen_at
        merged = dict(d.last_values)
        for metric, v in values.items():
            if metric not in merged or merged[metric]["ts"] <= v["ts"]:
                merged[metric] = v
        d.last_values = merged

    stats = dict(integration.stats)
    stats["samples"] = stats.get("samples", 0) + len(rows)
    stats["events"] = stats.get("events", 0) + stored_events
    if issues:
        stats["rejected"] = stats.get("rejected", 0) + len(issues)
        stats["last_issue"] = clean(issues[-1].reason, 500)
        stats["last_issue_at"] = now.isoformat()
        # One log line a minute per integration is enough to investigate without flooding the log.
        logged = stats.get("issue_logged_at")
        if not logged or now - datetime.fromisoformat(logged) > timedelta(minutes=1):
            stats["issue_logged_at"] = now.isoformat()
            platform_event(s, integration.org_id, integration.id, issues[0].device_id, "warning", "READ_ISSUE",
                           clean(f"{len(issues)} reading{'s' if len(issues) > 1 else ''} rejected. {issues[0].reason}", 2000),
                           {"issues": [clean(i.reason, 500) for i in issues[:20]]}, now)
    integration.stats = stats
    if rows or stored_events:
        integration.last_success_at = now
    return {"accepted_samples": len(rows), "accepted_events": stored_events, "rejected": len(issues),
            "issues": [i.reason for i in issues[:20]]}
