"""Pushes changes to open screens as they are saved, and serves the live insights."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Annotated

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from ..db import session_scope, to_ms, utcnow
from ..models import Alert, Delivery, Device, Incident, Investigation, ServiceRequest, TelemetrySample
from ..services import insights
from .deps import Viewer, get_ctx, get_user

router = APIRouter(prefix="/api", tags=["live"])
log = logging.getLogger("live")
EVERY_S = 1.0
RECHECK_S = 30     # how often an open stream proves its session and membership are still valid
KEEPALIVE_S = 10


def snapshot(org_id: str) -> tuple[dict, dict]:
    """Latest readings per device, and a fingerprint per topic that changes whenever the topic does."""
    with session_scope() as s:
        devices = {i: {"seen": seen.isoformat() if seen else None, "values": values} for i, seen, values in s.execute(
            select(Device.id, Device.last_seen_at, Device.last_values).where(Device.org_id == org_id))}
        one = lambda *cols, where: tuple(str(x) for x in s.execute(select(*cols).where(where)).one())  # noqa: E731
        topics = {
            "alerts": one(func.count(), func.max(Alert.last_at), func.max(Alert.cleared_at), where=Alert.org_id == org_id),
            "incidents": one(func.count(), func.max(Incident.last_activity_at), func.max(Incident.detected_at), func.max(Incident.acknowledged_at),
                             func.max(Incident.resolved_at), where=Incident.org_id == org_id),
            "notifications": one(func.count(), func.max(Delivery.created_at), func.max(Delivery.delivered_at), func.max(Delivery.read_at),
                                 where=Delivery.org_id == org_id),
            "service": one(func.count(), func.max(ServiceRequest.last_activity_at), where=ServiceRequest.org_id == org_id),
            "investigations": tuple(sorted((i, st) for i, st in s.execute(select(Investigation.id, Investigation.status).where(
                Investigation.org_id == org_id).order_by(Investigation.created_at.desc()).limit(20)))),
        }
        return devices, topics


class Hub:
    """One database look a second for each organisation someone is watching, however many screens are open."""

    def __init__(self):
        self.watchers: dict[str, set[asyncio.Queue]] = {}
        self.tasks: dict[str, asyncio.Task] = {}

    def join(self, org_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=30)
        self.watchers.setdefault(org_id, set()).add(q)
        if org_id not in self.tasks:
            self.tasks[org_id] = asyncio.create_task(self._watch(org_id))
        return q

    def leave(self, org_id: str, q: asyncio.Queue) -> None:
        left = self.watchers.get(org_id, set())
        left.discard(q)
        if not left:
            self.watchers.pop(org_id, None)
            if task := self.tasks.pop(org_id, None):
                task.cancel()

    async def _watch(self, org_id: str) -> None:
        before = None
        while True:
            begun = time.monotonic()
            try:
                now = await asyncio.to_thread(snapshot, org_id)
                if before:
                    devices = {k: v for k, v in now[0].items() if before[0].get(k) != v}
                    changed = [t for t, v in now[1].items() if before[1][t] != v]
                    if devices or changed:
                        self._send(org_id, {"devices": devices, "changed": changed})
                before = now
            except Exception:
                log.warning("live update failed, trying again", exc_info=True)
            await asyncio.sleep(max(0.2, EVERY_S - (time.monotonic() - begun)))

    def _send(self, org_id: str, message: dict) -> None:
        text = f"data: {json.dumps(message, separators=(',', ':'))}\n\n"
        for q in list(self.watchers.get(org_id, ())):
            try:
                q.put_nowait(text)
            except asyncio.QueueFull:  # a screen that stopped reading: end it, and it reconnects with fresh data
                while not q.empty():
                    q.get_nowait()
                q.put_nowait(None)


hub = Hub()


def _allowed(request: Request, org_id: str | None) -> str:
    with session_scope() as s:
        return get_ctx(s, get_user(request, s), org_id).org_id


@router.get("/live")
async def live(request: Request, x_org_id: Annotated[str | None, Header()] = None):
    # Not a normal dependency: that would hold a database connection for as long as the screen stays open.
    org_id = await asyncio.to_thread(_allowed, request, x_org_id)

    async def stream():
        q, checked = hub.join(org_id), time.monotonic()
        try:
            yield "data: {\"hello\":true}\n\n"
            while True:
                try:
                    text = await asyncio.wait_for(q.get(), KEEPALIVE_S)
                except TimeoutError:
                    text = ": still here\n\n"
                if text is None:
                    return
                if time.monotonic() - checked > RECHECK_S:
                    try:
                        await asyncio.to_thread(_allowed, request, org_id)
                    except Exception:
                        return  # signed out, removed or disabled; the client's next request says why
                    checked = time.monotonic()
                yield text
        finally:
            hub.leave(org_id, q)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


@router.get("/insights")
def get_insights(ctx: Viewer, site_id: str | None = None):
    return insights.build(ctx.s, ctx.org_id, site_id)


@router.get("/insights/series")
def get_series(ctx: Viewer, site_id: str | None = None):
    """The last ten minutes of every reading in 15 s averages, for the small charts."""
    q = select(Device.id).where(Device.org_id == ctx.org_id)
    if site_id:
        q = q.where(Device.site_id == site_id)
    now = to_ms(utcnow())
    bucket = (TelemetrySample.ts - TelemetrySample.ts % 15_000).label("b")
    out: dict[str, dict[str, list]] = {}
    for d, m, t, v in ctx.s.execute(select(TelemetrySample.device_id, TelemetrySample.metric, bucket, func.avg(TelemetrySample.value)).where(
            TelemetrySample.device_id.in_(q), TelemetrySample.ts >= now - 600_000, TelemetrySample.ts <= now)
            .group_by(TelemetrySample.device_id, TelemetrySample.metric, bucket).order_by(bucket)):
        out.setdefault(d, {}).setdefault(m, []).append([int(t), round(float(v), 4)])
    return {"start": now - 600_000, "end": now, "devices": out}
