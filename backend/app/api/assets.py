"""Sites, integrations, devices, telemetry and gateway ingest."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select

from ..connectors import CONNECTORS, ConnectorError
from ..connectors.base import Issue, RawEvent, Sample, as_number, normalize_severity, parse_ts
from ..db import SessionLocal, to_ms, utcnow
from ..models import (Alert, Device, Event, Incident, IngestBatch, Integration, Investigation, Site, TelemetrySample)
from ..security import decrypt_json, encrypt_json, new_token, token_hash
from ..services.common import audit
from ..services.collector import build
from ..services.ingest import ingest
from . import serialize as z
from .deps import DB, Admin, Engineer, Viewer

router = APIRouter(prefix="/api", tags=["assets"])


# ---------------------------------------------------------------- sites
class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    location: str = Field("", max_length=160)
    timezone: str = "UTC"


def _tz(name: str):
    from zoneinfo import ZoneInfo
    try:
        ZoneInfo(name)
    except Exception as exc:
        raise HTTPException(422, f"“{name}” is not a known time zone.") from exc


@router.get("/sites")
def list_sites(ctx: Viewer):
    counts = dict(ctx.s.execute(select(Device.site_id, func.count()).where(Device.org_id == ctx.org_id).group_by(Device.site_id)).all())
    return [{"id": x.id, "name": x.name, "location": x.location, "timezone": x.timezone, "devices": counts.get(x.id, 0)}
            for x in ctx.s.scalars(select(Site).where(Site.org_id == ctx.org_id).order_by(Site.name))]


@router.post("/sites", status_code=201)
def create_site(body: SiteIn, ctx: Admin):
    _tz(body.timezone)
    if ctx.s.scalar(select(Site.id).where(Site.org_id == ctx.org_id, Site.name == body.name)):
        raise HTTPException(409, "A site with this name already exists.")
    site = Site(org_id=ctx.org_id, **body.model_dump())
    ctx.s.add(site)
    ctx.s.flush()
    audit(ctx.s, ctx.org_id, ctx.user, "site.created", "site", site.id, site.name)
    ctx.s.commit()
    return {"id": site.id}


@router.delete("/sites/{site_id}", status_code=204)
def delete_site(site_id: str, ctx: Admin):
    site = ctx.get(Site, site_id, "Site")
    if ctx.s.scalar(select(Device.id).where(Device.site_id == site.id).limit(1)):
        raise HTTPException(409, "Move or remove this site's devices first.")
    audit(ctx.s, ctx.org_id, ctx.user, "site.deleted", "site", site.id, site.name)
    ctx.s.delete(site)
    ctx.s.commit()


# ---------------------------------------------------------------- integrations
@router.get("/connectors")
def list_connectors(ctx: Viewer):
    return [{"type": c.type, "label": c.label, "description": c.description, "mode": c.mode, "capabilities": vars(c.capabilities),
             "schema": c.Config.model_json_schema(), "secret_fields": c.secret_fields} for c in CONNECTORS.values()]


class IntegrationIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    connector_type: str
    config: dict[str, Any] = {}
    secrets: dict[str, str] = {}
    poll_interval_s: float = Field(5, ge=1, le=3600)


class IntegrationPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None
    secrets: dict[str, str] | None = None
    poll_interval_s: float | None = Field(None, ge=1, le=3600)
    enabled: bool | None = None


def _config(connector_type: str, config: dict) -> dict:
    if connector_type not in CONNECTORS:
        raise HTTPException(422, "Unknown connector type.")
    try:
        return CONNECTORS[connector_type].Config.model_validate(config).model_dump()
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(422, f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from exc


def _secrets(connector_type: str, given: dict) -> dict:
    return {k: v for k, v in given.items() if k in CONNECTORS[connector_type].secret_fields and v}


@router.get("/integrations")
def list_integrations(ctx: Viewer):
    counts = dict(ctx.s.execute(select(Device.integration_id, func.count()).where(Device.org_id == ctx.org_id)
                                .group_by(Device.integration_id)).all())
    return [{**z.integration(i), "devices": counts.get(i.id, 0)} for i in
            ctx.s.scalars(select(Integration).where(Integration.org_id == ctx.org_id).order_by(Integration.name))]


@router.get("/integrations/{iid}")
def get_integration(iid: str, ctx: Viewer):
    i = ctx.get(Integration, iid, "Integration")
    view = z.DeviceView(ctx.s, ctx.org_id)
    devices = ctx.s.scalars(select(Device).where(Device.integration_id == i.id).order_by(Device.external_id)).all()
    log = ctx.s.scalars(select(Event).where(Event.org_id == ctx.org_id, Event.integration_id == i.id, Event.event_type == "platform")
                        .order_by(Event.ts.desc()).limit(25)).all()
    return {**z.integration(i), "devices": [view(d) for d in devices], "log": [z.event(e, {}) for e in log]}


@router.post("/integrations", status_code=201)
def create_integration(body: IntegrationIn, ctx: Engineer):
    config = _config(body.connector_type, body.config)
    i = Integration(org_id=ctx.org_id, name=body.name, connector_type=body.connector_type, config=config,
                    poll_interval_s=body.poll_interval_s)
    secrets = _secrets(body.connector_type, body.secrets)
    if secrets:
        i.secrets_enc, i.secrets_rotated_at = encrypt_json(secrets), utcnow()
    token = None
    if body.connector_type == "agent":
        token = new_token("gw_")
        i.token_hash = token_hash(token)
    ctx.s.add(i)
    ctx.s.flush()
    audit(ctx.s, ctx.org_id, ctx.user, "integration.created", "integration", i.id, i.name, {"type": i.connector_type})
    ctx.s.commit()
    return {"id": i.id, "token": token}  # the token is shown once and only its hash is kept


@router.patch("/integrations/{iid}")
def update_integration(iid: str, body: IntegrationPatch, ctx: Engineer):
    i = ctx.get(Integration, iid, "Integration")
    changed = []
    if body.name is not None and body.name != i.name:
        i.name = body.name
        changed.append("name")
    if body.config is not None:
        i.config = _config(i.connector_type, body.config)
        changed.append("connection settings")
    if body.secrets:
        fresh = _secrets(i.connector_type, body.secrets)
        if fresh:
            i.secrets_enc = encrypt_json({**decrypt_json(i.secrets_enc), **fresh})
            i.secrets_rotated_at = utcnow()
            changed.append("credentials")
    if body.poll_interval_s is not None:
        i.poll_interval_s = body.poll_interval_s
        changed.append("read interval")
    if body.enabled is not None and body.enabled != i.enabled:
        i.enabled = body.enabled
        i.state, i.state_since = "never_connected", utcnow()
        changed.append("enabled" if body.enabled else "disabled")
    i.revision += 1
    audit(ctx.s, ctx.org_id, ctx.user, "integration.updated", "integration", i.id, i.name, {"changed": changed})
    ctx.s.commit()
    return z.integration(i)


@router.delete("/integrations/{iid}", status_code=204)
def delete_integration(iid: str, ctx: Engineer):
    i = ctx.get(Integration, iid, "Integration")
    if ctx.s.scalar(select(Device.id).where(Device.integration_id == i.id).limit(1)):
        raise HTTPException(409, "Devices still use this integration. Remove or move them first.")
    audit(ctx.s, ctx.org_id, ctx.user, "integration.deleted", "integration", i.id, i.name)
    ctx.s.delete(i)
    ctx.s.commit()


@router.post("/integrations/{iid}/token")
def rotate_token(iid: str, ctx: Engineer):
    i = ctx.get(Integration, iid, "Integration")
    if i.connector_type != "agent":
        raise HTTPException(409, "Only gateways use a token.")
    token = new_token("gw_")
    i.token_hash = token_hash(token)
    audit(ctx.s, ctx.org_id, ctx.user, "integration.token_rotated", "integration", i.id, i.name)
    ctx.s.commit()
    return {"token": token}


async def _probe(iid: str, org_id: str, discover: bool):
    """Open a separate short connection, so testing never disturbs live collection."""
    def load():
        with SessionLocal() as s:
            i = s.scalar(select(Integration).where(Integration.id == iid, Integration.org_id == org_id))
            if i is None:
                raise HTTPException(404, "Integration not found.")
            if i.connector_type == "agent":
                raise HTTPException(409, "Agents dial out to the platform, so there is nothing to test from here.")
            return build(i, [])
    connector = await asyncio.to_thread(load)
    begun = asyncio.get_running_loop().time()
    try:
        await asyncio.wait_for(connector.connect(), 12)
        took = round((asyncio.get_running_loop().time() - begun) * 1000)
        points = await asyncio.wait_for(connector.discover(), 25) if discover else []
        return took, points
    except (ConnectorError, TimeoutError) as exc:
        raise HTTPException(502, str(exc) or "Timed out.") from exc
    finally:
        await connector.disconnect()


@router.post("/integrations/{iid}/test")
async def test_integration(iid: str, ctx: Engineer):
    took, _ = await _probe(iid, ctx.org_id, False)
    return {"ok": True, "connect_ms": took}


@router.post("/integrations/{iid}/discover")
async def discover_points(iid: str, ctx: Engineer):
    _, points = await _probe(iid, ctx.org_id, True)
    return [vars(p) for p in points]


# ---------------------------------------------------------------- devices
class MetricIn(BaseModel):
    metric: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=80)
    unit: str = Field("", max_length=16)
    role: str | None = Field(None, max_length=30)
    source: dict[str, Any] = {}


class DeviceIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._:/-]*$")
    name: str = Field(min_length=1, max_length=160)
    device_type: str = Field(min_length=1, max_length=40)
    site_id: str
    integration_id: str
    asset_group: str = Field("", max_length=120)
    criticality: Literal["low", "medium", "high", "critical"] = "medium"
    impact_note: str = Field("", max_length=2000)
    meta: dict[str, str] = {}
    metrics: list[MetricIn] = Field([], max_length=200)
    source_config: dict[str, Any] = {}
    heartbeat_timeout_s: int = Field(60, ge=10, le=86400)


class DevicePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=160)
    device_type: str | None = Field(None, min_length=1, max_length=40)
    site_id: str | None = None
    asset_group: str | None = Field(None, max_length=120)
    criticality: Literal["low", "medium", "high", "critical"] | None = None
    impact_note: str | None = Field(None, max_length=2000)
    meta: dict[str, str] | None = None
    metrics: list[MetricIn] | None = Field(None, max_length=200)
    source_config: dict[str, Any] | None = None
    heartbeat_timeout_s: int | None = Field(None, ge=10, le=86400)
    monitoring_enabled: bool | None = None
    suppress_minutes: int | None = Field(None, ge=0, le=10080)


def _metrics(rows: list[MetricIn]) -> list[dict]:
    names = [m.metric for m in rows]
    if len(names) != len(set(names)):
        raise HTTPException(422, "Metric keys must be unique on a device.")
    return [m.model_dump(exclude_none=True) for m in rows]


@router.get("/devices")
def list_devices(ctx: Viewer, site_id: str | None = None, status: str | None = None, device_type: str | None = None,
                 integration_id: str | None = None, q: str | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 50,
                 offset: Annotated[int, Query(ge=0)] = 0):
    query = select(Device).where(Device.org_id == ctx.org_id).order_by(Device.external_id)
    if site_id:
        query = query.where(Device.site_id == site_id)
    if device_type:
        query = query.where(Device.device_type == device_type)
    if integration_id:
        query = query.where(Device.integration_id == integration_id)
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(Device.external_id).like(like) | func.lower(Device.name).like(like) | func.lower(Device.asset_group).like(like))
    view = z.DeviceView(ctx.s, ctx.org_id)
    rows = [view(d) for d in ctx.s.scalars(query)]
    counts = {k: sum(r["status"] == k for r in rows) for k in ("online", "degraded", "offline", "unknown")}
    if status:
        rows = [r for r in rows if r["status"] == status]
    return {"items": rows[offset:offset + limit], "total": len(rows), "counts": counts,
            "types": sorted(ctx.s.scalars(select(Device.device_type).where(Device.org_id == ctx.org_id).distinct()))}


@router.post("/devices", status_code=201)
def create_device(body: DeviceIn, ctx: Engineer):
    ctx.get(Site, body.site_id, "Site")
    ctx.get(Integration, body.integration_id, "Integration")
    if ctx.s.scalar(select(Device.id).where(Device.org_id == ctx.org_id, Device.external_id == body.external_id)):
        raise HTTPException(409, f"{body.external_id} is already registered.")
    d = Device(org_id=ctx.org_id, **{**body.model_dump(), "metrics": _metrics(body.metrics)})
    ctx.s.add(d)
    ctx.s.flush()
    audit(ctx.s, ctx.org_id, ctx.user, "device.created", "device", d.id, d.external_id)
    ctx.s.commit()
    return {"id": d.id}


@router.get("/devices/{did}")
def get_device(did: str, ctx: Viewer):
    d = ctx.get(Device, did, "Device")
    s = ctx.s
    refs = {}
    incs = s.scalars(select(Incident).where(Incident.device_id == d.id).order_by(Incident.detected_at.desc()).limit(8)).all()
    refs = {i.id: i.ref for i in incs}
    invs = s.scalars(select(Investigation).where(Investigation.device_id == d.id).order_by(Investigation.created_at.desc()).limit(5)).all()
    alerts = s.scalars(select(Alert).where(Alert.device_id == d.id, Alert.state == "active").order_by(Alert.detected_at.desc())).all()
    return {**z.DeviceView(s, ctx.org_id)(d, full=True), "alerts": [z.alert(a, {d.id: d}, refs) for a in alerts],
            "incidents": [z.incident(i, {}) for i in incs], "investigations": [z.investigation(v, refs.get(v.incident_id)) for v in invs]}


@router.patch("/devices/{did}")
def update_device(did: str, body: DevicePatch, ctx: Engineer):
    d = ctx.get(Device, did, "Device")
    data = body.model_dump(exclude_unset=True)
    if data.get("site_id"):
        ctx.get(Site, data["site_id"], "Site")
    changed = []
    minutes = data.pop("suppress_minutes", None)
    if minutes is not None:
        d.suppressed_until = utcnow() + timedelta(minutes=minutes) if minutes else None
        changed.append(f"alerts suppressed for {minutes} min" if minutes else "alert suppression ended")
    if body.metrics is not None:
        data["metrics"] = _metrics(body.metrics)
    for k, v in data.items():
        if v is not None and getattr(d, k) != v:
            setattr(d, k, v)
            changed.append(k)
    if changed:
        audit(ctx.s, ctx.org_id, ctx.user, "device.updated", "device", d.id, d.external_id, {"changed": changed})
    ctx.s.commit()
    return z.DeviceView(ctx.s, ctx.org_id)(d, full=True)


@router.delete("/devices/{did}", status_code=204)
def delete_device(did: str, ctx: Admin):
    d = ctx.get(Device, did, "Device")
    audit(ctx.s, ctx.org_id, ctx.user, "device.deleted", "device", d.id, d.external_id)
    ctx.s.delete(d)
    ctx.s.commit()


@router.get("/devices/{did}/telemetry")
def telemetry(did: str, ctx: Viewer, start: datetime, end: datetime | None = None, metric: Annotated[list[str] | None, Query()] = None,
              points: Annotated[int, Query(ge=10, le=1000)] = 240):
    d = ctx.get(Device, did, "Device")
    a, b = to_ms(start), to_ms(end or utcnow())
    if b <= a:
        raise HTTPException(422, "The end of the range must be after the start.")
    if b - a > 366 * 86_400_000:
        raise HTTPException(422, "Choose a range of one year or less.")
    step = max(1000, (b - a) // points)
    bucket = (TelemetrySample.ts - TelemetrySample.ts % step).label("b")
    q = (select(TelemetrySample.metric, bucket, func.avg(TelemetrySample.value), func.min(TelemetrySample.value),
                func.max(TelemetrySample.value))
         .where(TelemetrySample.device_id == d.id, TelemetrySample.ts >= a, TelemetrySample.ts <= b)
         .group_by(TelemetrySample.metric, bucket).order_by(bucket))
    if metric:
        q = q.where(TelemetrySample.metric.in_(metric))
    series: dict[str, list] = {m["metric"]: [] for m in d.metrics if not metric or m["metric"] in metric}
    for name, t, avg, lo, hi in ctx.s.execute(q):
        if name in series:
            series[name].append([int(t), round(avg, 4), lo, hi])
    return {"start": a, "end": b, "step_ms": step, "series": series}


# ---------------------------------------------------------------- gateway ingest
class IngestSample(BaseModel):
    device: str
    metric: str
    ts: Any = None
    value: Any


class IngestEvent(BaseModel):
    device: str
    ts: Any = None
    severity: str = "info"
    type: str = "log"
    code: str = ""
    message: str
    correlation_id: str | None = None
    raw: dict[str, Any] = {}


class IngestBody(BaseModel):
    batch_id: str = Field(min_length=8, max_length=64)
    samples: list[IngestSample] = Field([], max_length=5000)
    events: list[IngestEvent] = Field([], max_length=1000)


@router.post("/ingest")
def ingest_batch(body: IngestBody, s: DB, authorization: Annotated[str, Header()] = ""):
    token = authorization.removeprefix("Bearer ").strip()
    i = s.scalar(select(Integration).where(Integration.token_hash == token_hash(token))) if token else None
    if i is None:
        raise HTTPException(401, "Unknown gateway token.")
    if not i.enabled:
        raise HTTPException(403, "This gateway is disabled.")
    if s.get(IngestBatch, (i.id, body.batch_id)):
        return {"duplicate": True, "accepted_samples": 0, "accepted_events": 0, "rejected": 0, "issues": []}
    ids = dict(s.execute(select(Device.external_id, Device.id).where(Device.integration_id == i.id)).all())
    samples, events, issues = [], [], []
    for x in body.samples:
        if x.device not in ids:
            issues.append(Issue(None, f"{x.device} is not registered on this gateway"))
            continue
        try:
            samples.append(Sample(ids[x.device], x.metric, to_ms(parse_ts(x.ts)), as_number(x.value)))
        except (ValueError, OverflowError, OSError) as exc:
            issues.append(Issue(ids[x.device], f"{x.metric}: {exc}"))
    for e in body.events:
        if e.device not in ids:
            issues.append(Issue(None, f"{e.device} is not registered on this gateway"))
            continue
        try:
            events.append(RawEvent(ids[e.device], parse_ts(e.ts), normalize_severity(e.severity), e.type[:20], e.code, e.message,
                                   e.raw or e.model_dump(mode="json", exclude={"raw"}), e.correlation_id))
        except (ValueError, OverflowError, OSError) as exc:
            issues.append(Issue(ids[e.device], f"event: {exc}"))
    s.add(IngestBatch(integration_id=i.id, batch_id=body.batch_id))
    if i.state != "connected":
        i.state, i.state_since, i.last_error = "connected", utcnow(), None
    out = ingest(s, i, samples, events, issues)
    i.last_success_at = utcnow()
    s.commit()
    return {"duplicate": False, **out}
