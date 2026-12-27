"""Background work: collection, detection, investigation, delivery and retention.

Runs inside the API process by default, or on its own with `python -m app.worker`.
On PostgreSQL an advisory lock guarantees a single active worker.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta

from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError

from .ai.investigator import run_investigation
from .config import get_settings
from .db import engine, session_scope, to_ms, utcnow
from .models import (AuditEntry, AuthSession, Event, IngestBatch, Investigation, Organization, TelemetrySample,
                     WorkerHeartbeat)
from .services.collector import supervise
from .services.detection import run_detection
from .services.incidents import org_settings
from .services.notify import run_deliveries, run_escalations
from .services.service import run_service_desk

log = logging.getLogger("rootline.worker")
LOCK_KEY = 7_281_104


def beat(started_at) -> None:
    with session_scope() as s:
        row = s.get(WorkerHeartbeat, 1)
        if row is None:
            row = WorkerHeartbeat(id=1, started_at=started_at, beat_at=utcnow())
            s.add(row)
        row.started_at, row.beat_at = started_at, utcnow()


class Detector:
    """Remembers since when data could actually be seen, so time the platform itself was blind
    (just started, database down, machine asleep) is never blamed on a device."""

    BLIND_AFTER = 20

    def __init__(self, started_at):
        self.since, self.last_ok = started_at, utcnow()

    def detect(self) -> None:
        now = utcnow()
        if (now - self.last_ok).total_seconds() > self.BLIND_AFTER:
            self.since = now
        with session_scope() as s:
            run_detection(s, watching_since=self.since)
        self.last_ok = utcnow()


def escalate_and_deliver() -> None:
    with session_scope() as s:
        run_escalations(s)
    with session_scope() as s:
        run_service_desk(s)
    with session_scope() as s:
        run_deliveries(s)


def next_investigation() -> None:
    with session_scope() as s:
        inv_id = s.scalar(select(Investigation.id).where(Investigation.status == "queued",
                                                         Investigation.not_before <= utcnow())
                          .order_by(Investigation.created_at).limit(1))
    if inv_id:
        run_investigation(inv_id)


def requeue_interrupted() -> None:
    """A restart mid-investigation must not leave one showing progress forever."""
    with session_scope() as s:
        for inv in s.scalars(select(Investigation).where(Investigation.status.in_(["collecting", "analyzing", "reporting"]))):
            inv.status, inv.steps = "queued", []


def apply_retention() -> None:
    with session_scope() as s:
        now = utcnow()
        for org in s.scalars(select(Organization)):
            cfg = org_settings(org)
            s.execute(delete(TelemetrySample).where(
                TelemetrySample.org_id == org.id,
                TelemetrySample.ts < to_ms(now - timedelta(days=cfg["retention_telemetry_days"]))))
            s.execute(delete(Event).where(Event.org_id == org.id,
                                          Event.ts < now - timedelta(days=cfg["retention_events_days"])))
            s.execute(delete(AuditEntry).where(AuditEntry.org_id == org.id,
                                               AuditEntry.ts < now - timedelta(days=cfg["retention_audit_days"])))
        s.execute(delete(AuthSession).where(AuthSession.expires_at < now))
        s.execute(delete(IngestBatch).where(IngestBatch.received_at < now - timedelta(days=14)))


async def _every(seconds: float, fn, *args) -> None:
    while True:
        begun = time.monotonic()
        try:
            await asyncio.to_thread(fn, *args)
        except Exception:
            log.exception("%s failed", fn.__name__)
        await asyncio.sleep(max(0.2, seconds - (time.monotonic() - begun)))


class LostLeadership(Exception):
    pass


class Leader:
    """Holds the PostgreSQL advisory lock. The lock dies with its connection, so it is checked and retaken."""

    def __init__(self):
        self.conn = None

    def acquire(self) -> bool:
        if self.conn is None:
            self.conn = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        return bool(self.conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar())

    def drop(self) -> None:
        if self.conn is not None:
            conn, self.conn = self.conn, None
            try:
                conn.invalidate()  # closes the real connection, which releases the lock
                conn.close()
            except Exception:
                log.debug("closing lock connection", exc_info=True)

    def _alive(self) -> None:
        self.conn.execute(text("SELECT 1"))

    async def keep(self) -> None:
        while True:
            await asyncio.sleep(3)
            try:
                if self.conn is None:
                    if not await asyncio.to_thread(self.acquire):
                        raise LostLeadership
                    log.warning("database is back, worker lock retaken")
                else:
                    await asyncio.to_thread(self._alive)
            except DBAPIError:
                log.warning("worker lock connection lost, retrying")
                await asyncio.to_thread(self.drop)


async def _work(leader: Leader | None) -> None:
    started = utcnow()
    await asyncio.to_thread(beat, started)
    await asyncio.to_thread(requeue_interrupted)
    async with asyncio.TaskGroup() as g:
        g.create_task(supervise())
        g.create_task(_every(5, beat, started))
        g.create_task(_every(get_settings().detection_interval_s, Detector(started).detect))
        g.create_task(_every(3, escalate_and_deliver))
        g.create_task(_every(2, next_investigation))
        g.create_task(_every(3600, apply_retention))
        if leader:
            g.create_task(leader.keep())


async def run_worker() -> None:
    """Never returns until cancelled. If any part fails unexpectedly, all of it restarts."""
    leader = Leader() if engine.dialect.name == "postgresql" else None
    try:
        while True:
            try:
                if leader and not await asyncio.to_thread(leader.acquire):
                    log.info("another worker holds the lock; standing by")
                    await asyncio.sleep(10)
                    continue
                await _work(leader)
            except* LostLeadership:
                log.warning("another worker took over; standing by")
            except* Exception:
                log.exception("worker failed, restarting in 5 s")
                if leader:
                    await asyncio.to_thread(leader.drop)
            await asyncio.sleep(5)
    finally:
        if leader:
            leader.drop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
