from __future__ import annotations

from ..connectors import CONNECTORS
from ..db import utcnow
from ..models import Alert, Delivery, Device, Event, Incident, Integration, Investigation, Report
from ..services import notify, status


def iso(dt):
    return dt.isoformat() if dt else None


def device_ref(d: Device) -> dict:
    return {"id": d.id, "external_id": d.external_id, "name": d.name, "device_type": d.device_type, "site": d.site.name,
            "simulated": d.integration.is_simulated}


class DeviceView:
    """Holds the lookups needed to derive status once per request."""

    def __init__(self, s, org_id):
        self.now = utcnow()
        self.worker = status.worker_state(s, self.now)
        self.serious = status.serious_alerts(s, org_id)

    def status(self, d: Device) -> tuple[str, str]:
        return status.derive(d, self.now, self.worker["alive"], self.serious.get(d.id, 0))

    def __call__(self, d: Device, full: bool = False) -> dict:
        st, why = self.status(d)
        out = {**device_ref(d), "status": st, "status_reason": why, "site_id": d.site_id, "asset_group": d.asset_group,
               "criticality": d.criticality, "monitoring_enabled": d.monitoring_enabled, "last_seen_at": iso(d.last_seen_at),
               "suppressed_until": iso(d.suppressed_until) if d.suppressed_until and d.suppressed_until > self.now else None,
               "metrics": d.metrics, "last_values": d.last_values,
               "integration": {"id": d.integration.id, "name": d.integration.name, "connector_type": d.integration.connector_type,
                               "label": CONNECTORS[d.integration.connector_type].label, "state": d.integration.state}}
        if full:
            out |= {"impact_note": d.impact_note, "meta": d.meta, "source_config": d.source_config,
                    "heartbeat_timeout_s": d.heartbeat_timeout_s, "created_at": iso(d.created_at),
                    "integration_detail": integration(d.integration), "site_timezone": d.site.timezone}
        return out


def integration(i: Integration) -> dict:
    c = CONNECTORS[i.connector_type]
    cap = c.capabilities
    st = i.state
    if not i.enabled:
        st = "disabled"
    elif i.connector_type == "agent" and i.last_success_at:
        st = "connected" if (utcnow() - i.last_success_at).total_seconds() < 120 else "error"
    err = i.last_error
    if i.connector_type == "agent" and st == "error":
        err = "The agent has not reported for more than 2 minutes."
    return {"id": i.id, "name": i.name, "connector_type": i.connector_type, "label": c.label, "mode": c.mode,
            "capabilities": vars(cap), "config": i.config, "has_secrets": bool(i.secrets_enc),
            "secrets_rotated_at": iso(i.secrets_rotated_at), "has_token": bool(i.token_hash),
            "poll_interval_s": i.poll_interval_s, "enabled": i.enabled, "simulated": i.is_simulated, "state": st,
            "state_since": iso(i.state_since), "last_success_at": iso(i.last_success_at), "last_error": err,
            "last_error_at": iso(i.last_error_at), "stats": {k: v for k, v in i.stats.items() if k != "issue_logged_at"},
            "created_at": iso(i.created_at)}


def event(e: Event, devices: dict, incidents: dict | None = None, full: bool = False) -> dict:
    d = devices.get(e.device_id)
    out = {"id": e.id, "ts": iso(e.ts), "received_at": iso(e.received_at), "severity": e.severity, "event_type": e.event_type,
           "code": e.code, "message": e.message, "correlation_id": e.correlation_id,
           "device": device_ref(d) if d else None, "integration_id": e.integration_id,
           "incident": {"id": e.incident_id, "ref": (incidents or {}).get(e.incident_id)} if e.incident_id else None}
    if full:
        out["raw"], out["fingerprint"] = e.raw, e.fingerprint
    return out


def alert(a: Alert, devices: dict, incidents: dict | None = None) -> dict:
    d = devices.get(a.device_id)
    return {"id": a.id, "rule_id": a.rule_id, "rule_name": a.rule_name, "kind": a.kind, "severity": a.severity, "state": a.state,
            "summary": a.summary, "observed": a.observed, "occurrences": a.occurrences, "started_at": iso(a.started_at),
            "detected_at": iso(a.detected_at), "last_at": iso(a.last_at), "cleared_at": iso(a.cleared_at),
            "device": device_ref(d) if d else None,
            "incident": {"id": a.incident_id, "ref": (incidents or {}).get(a.incident_id)} if a.incident_id else None}


def incident(i: Incident, users: dict) -> dict:
    return {"id": i.id, "ref": i.ref, "title": i.title, "kind": i.kind, "severity": i.severity, "status": i.status,
            "verification": i.verification, "started_at": iso(i.started_at), "detected_at": iso(i.detected_at),
            "last_activity_at": iso(i.last_activity_at), "acknowledged_at": iso(i.acknowledged_at),
            "acknowledged_by": users.get(i.acknowledged_by), "resolved_at": iso(i.resolved_at),
            "owner": {"id": i.owner_id, "name": users.get(i.owner_id)} if i.owner_id else None,
            "resolution_note": i.resolution_note, "confirmed_cause": i.confirmed_cause,
            "escalation_level": i.escalation_level, "device": device_ref(i.device)}


def investigation(v: Investigation, incident_ref: str | None = None, full: bool = False) -> dict:
    f = v.findings or {}
    out = {"id": v.id, "ref": v.ref, "question": v.question, "status": v.status, "steps": v.steps, "engine": v.engine,
           "error": v.error, "requested_by": v.requested_by, "created_at": iso(v.created_at), "started_at": iso(v.started_at),
           "finished_at": iso(v.finished_at), "not_before": iso(v.not_before), "window_start": iso(v.window_start), "window_end": iso(v.window_end),
           "device": device_ref(v.device), "incident": {"id": v.incident_id, "ref": incident_ref} if v.incident_id else None,
           "summary": f.get("summary"), "conclusion": f.get("conclusion"),
           "top_cause": f["causes"][0]["title"] if f.get("causes") else None}
    if full:
        out["findings"] = v.findings
    return out


def report(r: Report, full: bool = False) -> dict:
    c = r.content
    inv = c.get("investigation")
    out = {"id": r.id, "ref": r.ref, "title": r.title, "created_at": iso(r.created_at), "generated_by": r.generated_by,
           "incident": {"id": r.incident_id, "ref": c["incident"]["ref"]}, "severity": c["incident"]["severity"],
           "device": c["device"], "current_status": r.incident.status,
           "summary": inv["findings"]["summary"] if inv else None, "investigation_id": r.investigation_id}
    if full:
        out["content"] = c
        out["current_verification"] = r.incident.verification
    return out


def delivery(d: Delivery) -> dict:
    n = d.notification
    return {"id": d.id, "channel": d.channel, "target": notify.mask_phone(d.target) if d.channel == "whatsapp" else d.target, "status": d.status, "attempts": d.attempts, "detail": d.detail,
            "next_attempt_at": iso(d.next_attempt_at), "delivered_at": iso(d.delivered_at), "read_at": iso(d.read_at),
            "created_at": iso(d.created_at), "notification": {
                "id": n.id, "trigger": n.trigger, "severity": n.severity, "title": n.title, "body": n.body, "link": n.link,
                "incident_id": n.incident_id, "rule_name": n.rule_name, "created_at": iso(n.created_at)}}
