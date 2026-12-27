"""Overview, events, alerts, rules, incidents, investigations, reports, notifications."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import String, case, cast, func, select

from ..config import get_settings
from ..db import utcnow
from ..models import (EVENT_SEVERITIES, SEVERITIES, Alert, Delivery, DetectionRule, Device, Event, Incident, IncidentActivity,
                      IncidentEvidence, Investigation, InvestigationEvidence, Manual, Membership, Notification, NotificationRule, Report, ServiceRequest, User)
from ..services import detection, incidents, notify, reports
from ..services.common import audit
from . import serialize as z
from .deps import Ctx, Engineer, Operator, Viewer

router = APIRouter(prefix="/api", tags=["operations"])
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
SEV_ORDER = case({s: i for i, s in enumerate(SEVERITIES)}, value=Incident.severity)


def page(ctx: Ctx, q, limit: int, offset: int):
    total = ctx.s.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    return ctx.s.scalars(q.limit(limit).offset(offset)).all(), total


def devices_for(ctx: Ctx, ids) -> dict[str, Device]:
    ids = {i for i in ids if i}
    return {d.id: d for d in ctx.s.scalars(select(Device).where(Device.org_id == ctx.org_id, Device.id.in_(ids)))} if ids else {}


def incident_refs(ctx: Ctx, ids) -> dict[str, str]:
    ids = {i for i in ids if i}
    return dict(ctx.s.execute(select(Incident.id, Incident.ref).where(Incident.org_id == ctx.org_id, Incident.id.in_(ids))).all()) if ids else {}


def user_names(ctx: Ctx) -> dict[str, str]:
    return dict(ctx.s.execute(select(User.id, User.name).join(Membership, Membership.user_id == User.id)
                              .where(Membership.org_id == ctx.org_id)).all())


# ---------------------------------------------------------------- early warnings
def early_warning_summary(s, ids: list[str], devices: dict, refs: dict, now: datetime) -> dict:
    """Warnings running now, soonest first, and how the last 30 days of them turned out."""
    rows = s.scalars(select(Alert).where(Alert.device_id.in_(ids), Alert.kind == "forecast",
                                         Alert.detected_at >= now - timedelta(days=30))).all()
    ended = [a for a in rows if a.state != "active"]
    lead = sorted((a.cleared_at - a.detected_at).total_seconds() for a in ended if a.observed.get("outcome") == "reached")
    return {"items": [z.alert(a, devices, refs) for a in sorted((a for a in rows if a.state == "active"), key=lambda a: a.observed["eta_ms"])],
            "past": {"total": len(ended), "reached": len(lead), "eased": sum(a.observed.get("outcome") == "eased" for a in ended),
                     "median_lead_s": round(lead[len(lead) // 2]) if lead else None}}


# ---------------------------------------------------------------- overview
@router.get("/overview")
def overview(ctx: Viewer, site_id: str | None = None):
    s, now, view = ctx.s, utcnow(), z.DeviceView(ctx.s, ctx.org_id)
    dq = select(Device).where(Device.org_id == ctx.org_id).order_by(Device.external_id)
    if site_id:
        dq = dq.where(Device.site_id == site_id)
    devices = {d.id: d for d in s.scalars(dq)}
    ids = list(devices)
    views = [view(d) for d in devices.values()]
    names = user_names(ctx)

    open_inc = s.scalars(select(Incident).where(Incident.device_id.in_(ids), Incident.status != "resolved")
                         .order_by(SEV_ORDER.desc(), Incident.detected_at.desc())).all()
    recent = s.scalars(select(Incident).where(Incident.device_id.in_(ids), Incident.status == "resolved")
                       .order_by(Incident.detected_at.desc()).limit(5)).all()
    alerts = s.scalars(select(Alert).where(Alert.device_id.in_(ids), Alert.state == "active").order_by(Alert.detected_at.desc())).all()
    invs = s.scalars(select(Investigation).where(Investigation.device_id.in_(ids)).order_by(Investigation.created_at.desc()).limit(4)).all()
    reps = s.scalars(select(Report).join(Incident, Incident.id == Report.incident_id).where(Incident.device_id.in_(ids))
                     .order_by(Report.created_at.desc()).limit(4)).all()
    dels = s.scalars(select(Delivery).join(Notification).where(Delivery.org_id == ctx.org_id, Delivery.channel != "in_app")
                     .order_by(Delivery.created_at.desc()).limit(5)).all()

    # Warning-and-above events per hour for 24 hours
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
    buckets = [{"ts": z.iso(start + timedelta(hours=h)), "warning": 0, "error": 0, "critical": 0} for h in range(24)]
    for ts, sev in s.execute(select(Event.ts, Event.severity).where(Event.device_id.in_(ids), Event.ts >= start, Event.ts <= now,
                                                                    Event.severity.in_(["warning", "error", "critical"]))):
        buckets[min(23, int((ts - start).total_seconds() // 3600))][sev] += 1
    refs = incident_refs(ctx, [a.incident_id for a in alerts] + [v.incident_id for v in invs])
    return {
        "generated_at": z.iso(now), "collector": {k: z.iso(v) if isinstance(v, datetime) else v for k, v in view.worker.items()},
        "devices": {"total": len(views), **{k: sum(v["status"] == k for v in views) for k in ("online", "degraded", "offline", "unknown")}},
        "attention": [v for v in views if v["status"] != "online"],
        "fleet": views,
        "alerts": {"active": len(alerts), "by_severity": {k: sum(a.severity == k for a in alerts) for k in SEVERITIES},
                   "items": [z.alert(a, devices, refs) for a in alerts[:8]]},
        "early_warnings": early_warning_summary(s, ids, devices, refs, now),
        "incidents": {"open": len(open_inc), "unacknowledged": sum(i.status == "open" for i in open_inc),
                      "critical": sum(i.severity == "critical" for i in open_inc),
                      "items": [z.incident(i, names) for i in open_inc[:8]], "recent": [z.incident(i, names) for i in recent]},
        "events_by_hour": buckets,
        "investigations": [z.investigation(v, refs.get(v.incident_id)) for v in invs],
        "reports": [z.report(r) for r in reps], "deliveries": [z.delivery(d) for d in dels]}


@router.get("/search")
def search(ctx: Viewer, q: Annotated[str, Query(min_length=2, max_length=80)]):
    like = f"%{q.lower()}%"
    s = ctx.s
    devs = s.scalars(select(Device).where(Device.org_id == ctx.org_id, func.lower(Device.external_id).like(like) | func.lower(Device.name).like(like)).limit(6))
    incs = s.scalars(select(Incident).where(Incident.org_id == ctx.org_id, func.lower(Incident.ref).like(like) | func.lower(Incident.title).like(like))
                     .order_by(Incident.detected_at.desc()).limit(6))
    reps = s.scalars(select(Report).where(Report.org_id == ctx.org_id, func.lower(Report.ref).like(like)).limit(4))
    invs = s.scalars(select(Investigation).where(Investigation.org_id == ctx.org_id, func.lower(Investigation.ref).like(like)).limit(4))
    mans = s.scalars(select(Manual).where(Manual.org_id == ctx.org_id, func.lower(Manual.title).like(like)).limit(4))
    reqs = s.scalars(select(ServiceRequest).where(ServiceRequest.org_id == ctx.org_id, func.lower(ServiceRequest.ref).like(like) | func.lower(ServiceRequest.title).like(like))
                     .order_by(ServiceRequest.created_at.desc()).limit(4))
    return ([{"kind": "Device", "label": d.external_id, "detail": d.name, "link": f"/app/devices/{d.id}"} for d in devs]
            + [{"kind": "Incident", "label": i.ref, "detail": i.title, "link": f"/app/incidents/{i.id}"} for i in incs]
            + [{"kind": "Request", "label": r.ref, "detail": r.title, "link": f"/app/service/{r.id}"} for r in reqs]
            + [{"kind": "Investigation", "label": v.ref, "detail": v.question, "link": f"/app/investigations/{v.id}"} for v in invs]
            + [{"kind": "Manual", "label": m.title, "detail": f"{m.page_count} pages", "link": f"/app/manuals/{m.id}"} for m in mans]
            + [{"kind": "Report", "label": r.ref, "detail": r.title, "link": f"/app/reports/{r.id}"} for r in reps])


# ---------------------------------------------------------------- events
@router.get("/events")
def list_events(ctx: Viewer, start: datetime | None = None, end: datetime | None = None, device_id: str | None = None,
                site_id: str | None = None, integration_id: str | None = None, incident_id: str | None = None,
                severity: Annotated[list[str] | None, Query()] = None, event_type: str | None = None, fingerprint: str | None = None,
                q: str | None = None, limit: Limit = 50, offset: Offset = 0):
    query = select(Event).where(Event.org_id == ctx.org_id).order_by(Event.ts.desc(), Event.id.desc())
    if start:
        query = query.where(Event.ts >= start)
    if end:
        query = query.where(Event.ts <= end)
    for col, val in ((Event.device_id, device_id), (Event.integration_id, integration_id), (Event.incident_id, incident_id),
                     (Event.event_type, event_type), (Event.fingerprint, fingerprint)):
        if val:
            query = query.where(col == val)
    if site_id:
        query = query.where(Event.device_id.in_(select(Device.id).where(Device.org_id == ctx.org_id, Device.site_id == site_id)))
    if severity:
        query = query.where(Event.severity.in_([x for x in severity if x in EVENT_SEVERITIES]))
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(Event.message).like(like) | func.lower(Event.code).like(like)
                            | func.lower(func.coalesce(Event.correlation_id, "")).like(like) | (cast(Event.id, String) == q))
    rows, total = page(ctx, query, limit, offset)
    devs, refs = devices_for(ctx, [e.device_id for e in rows]), incident_refs(ctx, [e.incident_id for e in rows])
    return {"items": [z.event(e, devs, refs) for e in rows], "total": total}


@router.get("/events/{eid}")
def get_event(eid: int, ctx: Viewer):
    e = ctx.get(Event, eid, "Event")
    repeats, first = ctx.s.execute(select(func.count(), func.min(Event.ts)).where(
        Event.org_id == ctx.org_id, Event.device_id == e.device_id, Event.fingerprint == e.fingerprint)).one()
    around = ctx.s.scalars(select(Event).where(Event.org_id == ctx.org_id, Event.device_id == e.device_id, Event.id != e.id,
                                               Event.ts >= e.ts - timedelta(minutes=5), Event.ts <= e.ts + timedelta(minutes=5))
                           .order_by(Event.ts).limit(20)).all() if e.device_id else []
    devs = devices_for(ctx, [e.device_id])
    return {**z.event(e, devs, incident_refs(ctx, [e.incident_id]), full=True), "occurrences": repeats, "first_seen": z.iso(first),
            "nearby": [z.event(x, devs) for x in around]}


# ---------------------------------------------------------------- alerts and rules
@router.get("/alerts")
def list_alerts(ctx: Viewer, state: str | None = None, device_id: str | None = None, site_id: str | None = None,
                severity: str | None = None, limit: Limit = 50, offset: Offset = 0):
    q = select(Alert).where(Alert.org_id == ctx.org_id).order_by(Alert.detected_at.desc())
    for col, val in ((Alert.state, state), (Alert.device_id, device_id), (Alert.severity, severity)):
        if val:
            q = q.where(col == val)
    if site_id:
        q = q.where(Alert.device_id.in_(select(Device.id).where(Device.org_id == ctx.org_id, Device.site_id == site_id)))
    rows, total = page(ctx, q, limit, offset)
    devs, refs = devices_for(ctx, [a.device_id for a in rows]), incident_refs(ctx, [a.incident_id for a in rows])
    return {"items": [z.alert(a, devs, refs) for a in rows], "total": total}


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: str
    params: dict[str, Any] = {}
    device_id: str | None = None
    device_type: str | None = None
    severity: Literal["info", "warning", "high", "critical"]
    opens_incident: bool = False
    incident_title: str = Field("", max_length=200)
    cooldown_s: int = Field(60, ge=0, le=86400)
    enabled: bool = True


def rule_view(r: DetectionRule, devs: dict) -> dict:
    muted = r.muted_until if r.muted_until and r.muted_until > utcnow() else None
    return {"id": r.id, "name": r.name, "kind": r.kind, "kind_label": detection.KINDS[r.kind], "params": r.params, "device_id": r.device_id,
            "device": devs[r.device_id].external_id if r.device_id in devs else None, "device_type": r.device_type, "severity": r.severity,
            "opens_incident": r.opens_incident, "incident_title": r.incident_title, "cooldown_s": r.cooldown_s, "enabled": r.enabled,
            "muted_until": z.iso(muted)}


@router.get("/rules")
def list_rules(ctx: Viewer):
    rows = ctx.s.scalars(select(DetectionRule).where(DetectionRule.org_id == ctx.org_id).order_by(DetectionRule.name)).all()
    devs = devices_for(ctx, [r.device_id for r in rows])
    return [rule_view(r, devs) for r in rows]


def _rule_values(ctx: Ctx, body: RuleIn) -> dict:
    if body.device_id:
        ctx.get(Device, body.device_id, "Device")
    try:
        params = detection.validate_params(body.kind, body.params)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**body.model_dump(), "params": params, "device_type": body.device_type or None, "device_id": body.device_id or None}


@router.post("/rules", status_code=201)
def create_rule(body: RuleIn, ctx: Engineer):
    r = DetectionRule(org_id=ctx.org_id, **_rule_values(ctx, body))
    ctx.s.add(r)
    ctx.s.flush()
    audit(ctx.s, ctx.org_id, ctx.user, "rule.created", "rule", r.id, r.name)
    ctx.s.commit()
    return {"id": r.id}


@router.put("/rules/{rid}")
def update_rule(rid: str, body: RuleIn, ctx: Engineer):
    r = ctx.get(DetectionRule, rid, "Rule")
    before = {"severity": r.severity, "params": r.params, "enabled": r.enabled}
    for k, v in _rule_values(ctx, body).items():
        setattr(r, k, v)
    audit(ctx.s, ctx.org_id, ctx.user, "rule.updated", "rule", r.id, r.name, {"before": before})
    ctx.s.commit()
    return {"ok": True}


@router.post("/rules/early-warnings", status_code=201)
def add_early_warnings(ctx: Engineer):
    """One early warning for every fixed limit that lacks one, and a rule to notify people about them."""
    rows = ctx.s.scalars(select(DetectionRule).where(DetectionRule.org_id == ctx.org_id)).all()
    key = lambda r: (r.device_id, r.device_type, r.params["metric"], r.params["op"], r.params["value"])  # noqa: E731
    have, added = {key(r) for r in rows if r.kind == "forecast"}, []
    for r in rows:
        if r.kind != "threshold" or not r.enabled or key(r) in have:
            continue
        have.add(key(r))
        slow = r.params["metric"] == "disk"  # a disk fills over hours, not minutes
        new = DetectionRule(org_id=ctx.org_id, name=f"Early warning: {r.name}"[:160], kind="forecast", severity="warning", device_id=r.device_id,
                            device_type=r.device_type, cooldown_s=600, params=detection.validate_params("forecast", {
                                **{k: r.params[k] for k in ("metric", "op", "value")},
                                "window_s": 21600 if slow else 600, "horizon_s": 86400 if slow else 3600}))
        ctx.s.add(new)
        ctx.s.flush()
        audit(ctx.s, ctx.org_id, ctx.user, "rule.created", "rule", new.id, new.name)
        added.append(new.name)
    notices = ctx.s.scalars(select(NotificationRule).where(NotificationRule.org_id == ctx.org_id)).all()
    if added and not any("early_warning" in n.triggers for n in notices):
        n = NotificationRule(org_id=ctx.org_id, name="Early warnings", triggers=["early_warning"], min_severity="warning",
                             roles=["operator", "engineer", "admin"], channel_ids=[], escalate_roles=[], escalate_channel_ids=[])
        ctx.s.add(n)
        ctx.s.flush()
        audit(ctx.s, ctx.org_id, ctx.user, "notification_rule.created", "notification_rule", n.id, n.name)
    ctx.s.commit()
    return {"added": added}


class Mute(BaseModel):
    minutes: int = Field(ge=0, le=10080)


@router.post("/rules/{rid}/mute")
def mute_rule(rid: str, body: Mute, ctx: Operator):
    r = ctx.get(DetectionRule, rid, "Rule")
    r.muted_until = utcnow() + timedelta(minutes=body.minutes) if body.minutes else None
    audit(ctx.s, ctx.org_id, ctx.user, "rule.muted" if body.minutes else "rule.unmuted", "rule", r.id, r.name, {"minutes": body.minutes})
    ctx.s.commit()
    return {"ok": True}


@router.delete("/rules/{rid}", status_code=204)
def delete_rule(rid: str, ctx: Engineer):
    r = ctx.get(DetectionRule, rid, "Rule")
    audit(ctx.s, ctx.org_id, ctx.user, "rule.deleted", "rule", r.id, r.name)
    for a in ctx.s.scalars(select(Alert).where(Alert.rule_id == r.id, Alert.state == "active")):
        a.state, a.cleared_at = "cleared", utcnow()
    ctx.s.flush()
    ctx.s.delete(r)
    ctx.s.commit()


# ---------------------------------------------------------------- incidents
@router.get("/incidents")
def list_incidents(ctx: Viewer, status: str | None = None, severity: str | None = None, device_id: str | None = None,
                   site_id: str | None = None, owner: str | None = None, q: str | None = None, limit: Limit = 25, offset: Offset = 0):
    query = select(Incident).where(Incident.org_id == ctx.org_id).order_by(Incident.detected_at.desc())
    if status == "active":
        query = query.where(Incident.status != "resolved")
    elif status:
        query = query.where(Incident.status == status)
    if severity:
        query = query.where(Incident.severity == severity)
    if device_id:
        query = query.where(Incident.device_id == device_id)
    if site_id:
        query = query.where(Incident.device_id.in_(select(Device.id).where(Device.org_id == ctx.org_id, Device.site_id == site_id)))
    if owner == "me":
        query = query.where(Incident.owner_id == ctx.user.id)
    elif owner == "none":
        query = query.where(Incident.owner_id.is_(None))
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(Incident.ref).like(like) | func.lower(Incident.title).like(like))
    rows, total = page(ctx, query, limit, offset)
    names = user_names(ctx)
    return {"items": [z.incident(i, names) for i in rows], "total": total}


@router.get("/incidents/{iid}")
def get_incident(iid: str, ctx: Viewer):
    i, s = ctx.get(Incident, iid, "Incident"), ctx.s
    names = user_names(ctx)
    evidence = s.scalars(select(IncidentEvidence).where(IncidentEvidence.incident_id == i.id).order_by(IncidentEvidence.ts)).all()
    acts = s.scalars(select(IncidentActivity).where(IncidentActivity.incident_id == i.id).order_by(IncidentActivity.ts, IncidentActivity.id)).all()
    alerts = s.scalars(select(Alert).where(Alert.incident_id == i.id).order_by(Alert.started_at)).all()
    invs = s.scalars(select(Investigation).where(Investigation.incident_id == i.id).order_by(Investigation.created_at.desc())).all()
    reps = s.scalars(select(Report).where(Report.incident_id == i.id).order_by(Report.created_at.desc())).all()
    dels = s.scalars(select(Delivery).join(Notification).where(Notification.incident_id == i.id).order_by(Delivery.created_at.desc())).all()
    d = i.device
    return {**z.incident(i, names), "impact_note": d.impact_note, "metrics": d.metrics, "criticality": d.criticality,
            "device_status": z.DeviceView(s, ctx.org_id).status(d)[0],
            "evidence": [{"id": e.id, "kind": e.kind, "ref_id": e.ref_id, "ts": z.iso(e.ts), "summary": e.summary, "snapshot": e.snapshot} for e in evidence],
            "activity": [{"id": a.id, "ts": z.iso(a.ts), "kind": a.kind, "actor": a.actor, "text": a.text, "ref": a.ref} for a in acts],
            "alerts": [z.alert(a, {d.id: d}, {i.id: i.ref}) for a in alerts],
            "investigations": [z.investigation(v, i.ref, full=n == 0) for n, v in enumerate(invs)],
            "reports": [z.report(r) for r in reps], "deliveries": [z.delivery(x) for x in dels]}


@router.post("/incidents/{iid}/acknowledge")
def acknowledge(iid: str, ctx: Operator):
    i = ctx.get(Incident, iid, "Incident")
    if i.status != "open":
        raise HTTPException(409, f"This incident is already {i.status}.")
    i.status, i.acknowledged_at, i.acknowledged_by = "acknowledged", utcnow(), ctx.user.id
    i.owner_id = i.owner_id or ctx.user.id
    incidents.log(ctx.s, i, "acknowledged", f"Acknowledged by {ctx.user.name}.", ctx.user.name)
    audit(ctx.s, ctx.org_id, ctx.user, "incident.acknowledged", "incident", i.id, i.ref)
    notify.emit(ctx.s, ctx.org_id, "incident_acknowledged", incident=i, title=f"{i.ref} acknowledged", body=f"{ctx.user.name} acknowledged: {i.title}")
    ctx.s.commit()
    return {"ok": True}


class Assign(BaseModel):
    user_id: str | None


@router.post("/incidents/{iid}/assign")
def assign(iid: str, body: Assign, ctx: Operator):
    i, names = ctx.get(Incident, iid, "Incident"), user_names(ctx)
    if body.user_id and body.user_id not in names:
        raise HTTPException(422, "That person is not a member of this organization.")
    i.owner_id = body.user_id
    who = names.get(body.user_id) if body.user_id else None
    incidents.log(ctx.s, i, "assigned", f"Assigned to {who}." if who else "Owner removed.", ctx.user.name)
    audit(ctx.s, ctx.org_id, ctx.user, "incident.assigned", "incident", i.id, i.ref, {"owner": who})
    ctx.s.commit()
    return {"ok": True}


class Note(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/incidents/{iid}/notes", status_code=201)
def add_note(iid: str, body: Note, ctx: Operator):
    incidents.log(ctx.s, ctx.get(Incident, iid, "Incident"), "note", body.text, ctx.user.name)
    ctx.s.commit()
    return {"ok": True}


class Resolve(BaseModel):
    verification: Literal["verified", "false_alarm", "suspected"]
    confirmed_cause: str = Field("", max_length=2000)
    note: str = Field(min_length=1, max_length=4000)


@router.post("/incidents/{iid}/resolve")
def resolve(iid: str, body: Resolve, ctx: Operator):
    i = ctx.get(Incident, iid, "Incident")
    if i.status == "resolved":
        raise HTTPException(409, "This incident is already resolved.")
    if body.verification == "verified" and not body.confirmed_cause.strip():
        raise HTTPException(422, "Enter the confirmed cause, or choose “Not verified”.")
    i.status, i.resolved_at, i.verification = "resolved", utcnow(), body.verification
    i.confirmed_cause = body.confirmed_cause.strip() if body.verification == "verified" else ""
    i.resolution_note = body.note.strip()
    label = {"verified": f"Verified failure. Cause: {i.confirmed_cause}", "false_alarm": "False alarm.", "suspected": "Closed without verifying a cause."}
    incidents.log(ctx.s, i, "resolved", f"Resolved by {ctx.user.name}. {label[body.verification]}", ctx.user.name)
    audit(ctx.s, ctx.org_id, ctx.user, "incident.resolved", "incident", i.id, i.ref, {"verification": body.verification})
    notify.emit(ctx.s, ctx.org_id, "incident_resolved", incident=i, title=f"{i.ref} resolved", body=i.resolution_note)
    ctx.s.commit()
    return {"ok": True}


@router.post("/incidents/{iid}/reopen")
def reopen(iid: str, ctx: Operator):
    i = ctx.get(Incident, iid, "Incident")
    if i.status != "resolved":
        raise HTTPException(409, "Only a resolved incident can be reopened.")
    i.status, i.resolved_at, i.verification, i.confirmed_cause = "acknowledged", None, "suspected", ""
    i.last_activity_at = utcnow()
    incidents.log(ctx.s, i, "reopened", f"Reopened by {ctx.user.name}.", ctx.user.name)
    audit(ctx.s, ctx.org_id, ctx.user, "incident.reopened", "incident", i.id, i.ref)
    ctx.s.commit()
    return {"ok": True}


@router.post("/incidents/{iid}/report", status_code=201)
def make_report(iid: str, ctx: Operator):
    i = ctx.get(Incident, iid, "Incident")
    inv = ctx.s.scalar(select(Investigation).where(Investigation.incident_id == i.id, Investigation.status == "completed")
                       .order_by(Investigation.finished_at.desc()).limit(1))
    r = reports.create(ctx.s, i, inv, ctx.user.name)
    incidents.log(ctx.s, i, "report", f"Report {r.ref} generated by {ctx.user.name}.", ctx.user.name, ref=r.id)
    audit(ctx.s, ctx.org_id, ctx.user, "report.generated", "report", r.id, r.ref)
    ctx.s.commit()
    return {"id": r.id, "ref": r.ref}


# ---------------------------------------------------------------- investigations
class InvestigateIn(BaseModel):
    incident_id: str | None = None
    device_id: str | None = None
    question: str = Field("", max_length=500)
    start: datetime | None = None
    end: datetime | None = None


@router.get("/investigations")
def list_investigations(ctx: Viewer, status: str | None = None, device_id: str | None = None, site_id: str | None = None,
                        limit: Limit = 25, offset: Offset = 0):
    q = select(Investigation).where(Investigation.org_id == ctx.org_id).order_by(Investigation.created_at.desc())
    if status == "running":
        q = q.where(Investigation.status.in_(["queued", "collecting", "analyzing", "reporting"]))
    elif status:
        q = q.where(Investigation.status == status)
    if device_id:
        q = q.where(Investigation.device_id == device_id)
    if site_id:
        q = q.where(Investigation.device_id.in_(select(Device.id).where(Device.org_id == ctx.org_id, Device.site_id == site_id)))
    rows, total = page(ctx, q, limit, offset)
    refs = incident_refs(ctx, [v.incident_id for v in rows])
    return {"items": [z.investigation(v, refs.get(v.incident_id)) for v in rows], "total": total}


@router.post("/investigations", status_code=201)
def start_investigation(body: InvestigateIn, ctx: Operator):
    if body.incident_id:
        inc = ctx.get(Incident, body.incident_id, "Incident")
        busy = ctx.s.scalar(select(Investigation.ref).where(Investigation.incident_id == inc.id,
                                                            Investigation.status.in_(["queued", "collecting", "analyzing", "reporting"])).limit(1))
        if busy:
            raise HTTPException(409, f"{busy} is already running for this incident.")
        inv = incidents.queue_investigation(ctx.s, incident=inc, question=body.question, start=body.start, end=body.end, requested_by=ctx.user.name)
    else:
        if not body.device_id or not body.start or not body.end or not body.question.strip():
            raise HTTPException(422, "Choose a device, a time range and a question.")
        if body.end <= body.start or body.end - body.start > timedelta(days=7):
            raise HTTPException(422, "The time range must be positive and at most 7 days.")
        inv = incidents.queue_investigation(ctx.s, device=ctx.get(Device, body.device_id, "Device"), question=body.question.strip(),
                                            start=body.start, end=body.end, requested_by=ctx.user.name)
    audit(ctx.s, ctx.org_id, ctx.user, "investigation.requested", "investigation", inv.id, inv.ref)
    ctx.s.commit()
    return {"id": inv.id, "ref": inv.ref}


@router.get("/investigations/{vid}")
def get_investigation(vid: str, ctx: Viewer):
    v, s = ctx.get(Investigation, vid, "Investigation"), ctx.s
    ev = sorted(s.scalars(select(InvestigationEvidence).where(InvestigationEvidence.investigation_id == v.id)), key=lambda e: int(e.key[1:]))
    rep = s.scalar(select(Report).where(Report.investigation_id == v.id).order_by(Report.created_at.desc()).limit(1))
    return {**z.investigation(v, incident_refs(ctx, [v.incident_id]).get(v.incident_id), full=True), "metrics": v.device.metrics,
            "report": {"id": rep.id, "ref": rep.ref} if rep else None,
            "evidence": [{"key": e.key, "kind": e.kind, "device_id": e.device_id, "ref_id": e.ref_id, "ts": z.iso(e.ts), "title": e.title, "data": e.data} for e in ev]}


# ---------------------------------------------------------------- reports
@router.get("/reports")
def list_reports(ctx: Viewer, q: str | None = None, site_id: str | None = None, limit: Limit = 25, offset: Offset = 0):
    query = select(Report).where(Report.org_id == ctx.org_id).order_by(Report.created_at.desc())
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(Report.ref).like(like) | func.lower(Report.title).like(like))
    if site_id:
        query = query.join(Incident, Incident.id == Report.incident_id).join(Device, Device.id == Incident.device_id).where(Device.site_id == site_id)
    rows, total = page(ctx, query, limit, offset)
    return {"items": [z.report(r) for r in rows], "total": total}


@router.get("/reports/{rid}")
def get_report(rid: str, ctx: Viewer):
    r = ctx.get(Report, rid, "Report")
    dels = ctx.s.scalars(select(Delivery).join(Notification).where(
        Notification.incident_id == r.incident_id, Notification.trigger == "report_ready",
        Notification.link == f"/app/reports/{r.id}")).all()
    return {**z.report(r, full=True), "deliveries": [z.delivery(d) for d in dels]}


@router.get("/reports/{rid}/pdf")
def report_pdf(rid: str, ctx: Viewer):
    r = ctx.get(Report, rid, "Report")
    pdf = reports.render_pdf(r, ctx.org, get_settings().product_name)
    audit(ctx.s, ctx.org_id, ctx.user, "report.exported", "report", r.id, r.ref)
    ctx.s.commit()
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{r.ref}.pdf"'})


# ---------------------------------------------------------------- notifications
@router.get("/notifications")
def inbox(ctx: Viewer, unread: bool = False, limit: Limit = 30, offset: Offset = 0):
    q = (select(Delivery).where(Delivery.org_id == ctx.org_id, Delivery.user_id == ctx.user.id, Delivery.channel == "in_app")
         .order_by(Delivery.created_at.desc()))
    if unread:
        q = q.where(Delivery.read_at.is_(None))
    rows, total = page(ctx, q, limit, offset)
    n = ctx.s.scalar(select(func.count()).select_from(Delivery).where(Delivery.org_id == ctx.org_id, Delivery.user_id == ctx.user.id,
                                                                      Delivery.channel == "in_app", Delivery.read_at.is_(None)))
    return {"items": [z.delivery(d) for d in rows], "total": total, "unread": n}


class MarkRead(BaseModel):
    ids: list[str] | None = None  # None marks everything


@router.post("/notifications/read")
def mark_read(body: MarkRead, ctx: Viewer):
    q = select(Delivery).where(Delivery.org_id == ctx.org_id, Delivery.user_id == ctx.user.id, Delivery.read_at.is_(None))
    if body.ids is not None:
        q = q.where(Delivery.id.in_(body.ids))
    for d in ctx.s.scalars(q):
        d.read_at = utcnow()
    ctx.s.commit()
    return {"ok": True}


@router.get("/deliveries")
def list_deliveries(ctx: Viewer, status: str | None = None, channel: str | None = None, limit: Limit = 30, offset: Offset = 0):
    q = select(Delivery).where(Delivery.org_id == ctx.org_id).order_by(Delivery.created_at.desc())
    if status:
        q = q.where(Delivery.status == status)
    if channel:
        q = q.where(Delivery.channel == channel)
    rows, total = page(ctx, q, limit, offset)
    return {"items": [z.delivery(d) for d in rows], "total": total}


@router.post("/deliveries/{did}/retry")
def retry_delivery(did: str, ctx: Operator):
    d = ctx.get(Delivery, did, "Delivery")
    if d.status != "failed" or d.channel == "in_app":
        raise HTTPException(409, "Only a failed external delivery can be retried.")
    d.status, d.next_attempt_at, d.attempts = "pending", utcnow(), 0
    audit(ctx.s, ctx.org_id, ctx.user, "delivery.retried", "delivery", d.id, z.delivery(d)["target"])
    ctx.s.commit()
    return {"ok": True}
