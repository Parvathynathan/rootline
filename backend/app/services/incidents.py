from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Alert, Device, Event, Incident, IncidentActivity, IncidentEvidence, Investigation, Organization
from . import notify
from .common import SEV_RANK, next_ref

CORRELATION_WINDOW = timedelta(minutes=30)
LOOKBACK = timedelta(minutes=15)
# Lets the events that follow a trip arrive before the evidence is collected.
SETTLE = timedelta(seconds=15)

DEFAULT_ORG_SETTINGS = {
    "auto_investigate": True,
    "auto_investigate_min_severity": "high",
    "retention_telemetry_days": 90,
    "retention_events_days": 180,
    "retention_audit_days": 730,
    "service_remind_urgent_min": 5,
    "service_remind_normal_min": 30,
    "ai": {},
}


def org_settings(org: Organization) -> dict:
    return {**DEFAULT_ORG_SETTINGS, **(org.settings or {})}


def log(s: Session, incident: Incident, kind: str, text: str, actor: str = "System", ts: datetime | None = None,
        ref: str | None = None) -> None:
    s.add(IncidentActivity(incident_id=incident.id, kind=kind, text=text, actor=actor, ts=ts or utcnow(), ref=ref))


def active_incident(s: Session, device_id: str, now: datetime) -> Incident | None:
    return s.scalar(select(Incident).where(
        Incident.device_id == device_id, Incident.status != "resolved",
        Incident.last_activity_at >= now - CORRELATION_WINDOW).order_by(Incident.detected_at.desc()).limit(1))


def attach_event(s: Session, incident: Incident, event: Event) -> None:
    if event.incident_id:
        return
    event.incident_id = incident.id
    s.add(IncidentEvidence(incident_id=incident.id, kind="event", ref_id=str(event.id), ts=event.ts,
                           summary=f"{event.code + ': ' if event.code else ''}{event.message}"[:1000],
                           snapshot={"severity": event.severity, "event_type": event.event_type, "code": event.code,
                                     "message": event.message, "ts": event.ts.isoformat(),
                                     "received_at": event.received_at.isoformat(), "raw": event.raw}))
    incident.last_activity_at = max(incident.last_activity_at, event.ts)


def attach_alert(s: Session, incident: Incident, alert: Alert) -> None:
    if alert.incident_id == incident.id:
        return
    alert.incident_id = incident.id
    s.add(IncidentEvidence(incident_id=incident.id, kind="alert", ref_id=alert.id, ts=alert.started_at,
                           summary=alert.summary, snapshot={"rule": alert.rule_name, "severity": alert.severity,
                                                            "observed": alert.observed}))
    for eid in alert.observed.get("event_ids", []):
        ev = s.get(Event, eid)
        if ev:
            attach_event(s, incident, ev)
    incident.started_at = min(incident.started_at, alert.started_at)
    incident.last_activity_at = max(incident.last_activity_at, alert.last_at)


def _raise_severity(s: Session, incident: Incident, severity: str, now: datetime) -> None:
    if SEV_RANK[severity] > SEV_RANK[incident.severity]:
        old, incident.severity = incident.severity, severity
        log(s, incident, "severity", f"Severity raised from {old} to {severity}.", ts=now)
        notify.emit(s, incident.org_id, "incident_severity_raised", incident=incident, now=now,
                    title=f"{incident.ref} raised to {severity}", body=incident.title)


def correlate(s: Session, alert: Alert, device: Device, opens: bool, title: str, now: datetime) -> Incident | None:
    """Attach the alert to the device's open incident, or open one if its rule asks for that."""
    incident = active_incident(s, device.id, now)
    if incident:
        attach_alert(s, incident, alert)
        log(s, incident, "alert", alert.summary, ts=now, ref=alert.id)
        _raise_severity(s, incident, alert.severity, now)
        return incident
    if not opens:
        return None
    incident = Incident(org_id=device.org_id, ref=next_ref(s, device.org_id, "incident", "INC"), title=title[:240],
                        device_id=device.id, kind=alert.kind, severity=alert.severity, started_at=alert.started_at,
                        detected_at=now, last_activity_at=now)
    incident.device = device
    s.add(incident)
    s.flush()
    log(s, incident, "opened", f"Opened by detection rule “{alert.rule_name}”.", ts=now, ref=alert.id)
    attach_alert(s, incident, alert)
    # Warnings that led up to this belong to the same story.
    for prior in s.scalars(select(Alert).where(Alert.device_id == device.id, Alert.incident_id.is_(None),
                                               Alert.id != alert.id, Alert.last_at >= now - LOOKBACK)):
        attach_alert(s, incident, prior)
        log(s, incident, "alert", prior.summary, ts=prior.detected_at, ref=prior.id)
    for ev in s.scalars(select(Event).where(
            Event.device_id == device.id, Event.incident_id.is_(None), Event.ts >= now - LOOKBACK, Event.ts <= now,
            Event.severity.in_(["warning", "error", "critical"])).order_by(Event.ts).limit(200)):
        attach_event(s, incident, ev)
    notify.emit(s, device.org_id, "incident_opened", incident=incident, now=now,
                title=f"{incident.ref}: {incident.title}", body=alert.summary)
    cfg = org_settings(s.get(Organization, device.org_id))
    if cfg["auto_investigate"] and SEV_RANK[incident.severity] >= SEV_RANK[cfg["auto_investigate_min_severity"]]:
        queue_investigation(s, incident=incident, now=now, not_before=now + SETTLE)
    return incident


def queue_investigation(s: Session, *, incident: Incident | None = None, device: Device | None = None,
                        question: str = "", start: datetime | None = None, end: datetime | None = None,
                        requested_by: str = "Automatic", now: datetime | None = None,
                        not_before: datetime | None = None) -> Investigation:
    now = now or utcnow()
    device = device or incident.device
    if incident:
        start = start or min(incident.started_at, incident.detected_at) - timedelta(minutes=30)
        end = end or min(now, incident.detected_at + timedelta(minutes=30))
        if end <= start:
            end = now
    inv = Investigation(org_id=device.org_id, ref=next_ref(s, device.org_id, "investigation", "INV"),
                        incident_id=incident.id if incident else None, device_id=device.id,
                        question=question or f"Why did this happen: {incident.title}?", window_start=start,
                        window_end=end, requested_by=requested_by, created_at=now, not_before=not_before or now)
    s.add(inv)
    s.flush()
    if incident:
        log(s, incident, "investigation", f"Investigation {inv.ref} queued.", actor=requested_by, ts=now, ref=inv.id)
    return inv
