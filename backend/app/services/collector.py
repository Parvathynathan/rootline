"""Runs one supervised task per pull integration and restarts it when its configuration changes."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import deque
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError

from ..connectors import CONNECTORS, Binding, Connector, ConnectorError
from ..db import session_scope, utcnow
from ..models import Device, Integration
from ..security import decrypt_json
from .ingest import ingest, platform_event

log = logging.getLogger("rootline.collector")
CONNECT_TIMEOUT = 15
MAX_BACKOFF = 30
MAX_HELD = 20_000  # samples and events kept per integration while the database is unavailable


def bindings_for(devices: list[Device]) -> list[Binding]:
    return [Binding(d.id, d.external_id, d.metrics, d.source_config) for d in devices]


def build(integration: Integration, devices: list[Device]) -> Connector:
    return CONNECTORS[integration.connector_type](integration.config, decrypt_json(integration.secrets_enc),
                                                  bindings_for(devices))


def set_state(integration_id: str, state: str, error: str | None = None) -> None:
    with session_scope() as s:
        i = s.get(Integration, integration_id)
        if i is None:
            return
        now = utcnow()
        if i.state != state:
            # Log transitions, not every retry.
            if state == "error":
                platform_event(s, i.org_id, i.id, None, "error", "INTEGRATION_DOWN", f"{i.name}: {error}")
            elif state == "connected" and i.state == "error":
                platform_event(s, i.org_id, i.id, None, "info", "INTEGRATION_RESTORED", f"{i.name}: connection restored.")
                i.stats = {**i.stats, "reconnects": i.stats.get("reconnects", 0) + 1}
            i.state, i.state_since = state, now
        if error:
            i.last_error, i.last_error_at = error, now
        elif state == "connected":
            i.last_error = None


def _store(integration_id: str, samples, events, issues, now: datetime | None = None):
    with session_scope() as s:
        i = s.get(Integration, integration_id)
        if i and i.enabled:
            ingest(s, i, samples, events, issues, now)


def _load(integration_id: str) -> tuple[Connector, float] | None:
    with session_scope() as s:
        i = s.get(Integration, integration_id)
        if i is None or not i.enabled:
            return None
        devices = s.scalars(select(Device).where(Device.integration_id == i.id, Device.monitoring_enabled.is_(True))).all()
        return build(i, list(devices)), i.poll_interval_s


async def _report(integration_id: str, state: str, error: str | None = None) -> bool:
    """Record connection state. A database outage must never stop collection."""
    try:
        await asyncio.to_thread(set_state, integration_id, state, error)
        return True
    except DBAPIError:
        log.warning("integration %s: could not record state %r, database unavailable", integration_id, state)
        return False


async def _flush(integration_id: str, held: deque) -> bool:
    """Write batches in order. Each is one transaction, so a failed batch is safe to try again."""
    while held:
        try:
            await asyncio.to_thread(_store, integration_id, *held[0])
        except (OperationalError, InterfaceError):
            dropped = 0
            while len(held) > 1 and sum(len(b[0]) + len(b[1]) for b in held) > MAX_HELD:
                old = held.popleft()
                dropped += len(old[0]) + len(old[1])
            if dropped:
                log.error("integration %s: storage still unavailable, dropped the %d oldest records", integration_id, dropped)
            return False
        except Exception:
            # The database is up and refuses this batch. Keeping it would block everything behind it.
            log.exception("integration %s: discarded a batch the database refused", integration_id)
        held.popleft()
    return True


async def run_integration(integration_id: str) -> None:
    backoff = 1.0
    held: deque = deque()
    while True:
        connector = None
        try:
            loaded = await asyncio.to_thread(_load, integration_id)
            if loaded is None:
                return
            connector, interval = loaded
            await asyncio.wait_for(connector.connect(), CONNECT_TIMEOUT)
            reported = await _report(integration_id, "connected")
            backoff, storing = 1.0, True
            while True:
                samples = await connector.read_telemetry()
                events = await connector.read_events()
                issues = connector.drain_issues()
                if samples or events or issues:
                    held.append((samples, events, issues))
                if held:
                    ok = await _flush(integration_id, held)
                    if ok != storing:
                        log.warning("integration %s: %s", integration_id, "storage is back, held records written" if ok
                                    else "storage unavailable, holding records in memory")
                        storing = ok
                if not reported:
                    reported = await _report(integration_id, "connected")
                await connector.health_check()
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if isinstance(exc, (ConnectorError, RuntimeError, ValueError)):
                reason = str(exc)
            elif isinstance(exc, TimeoutError):
                reason = "Connection timed out."
            else:
                log.exception("integration %s", integration_id)
                reason = f"{type(exc).__name__}: {exc}"
            # A database failure says nothing about the equipment, so it is not reported as a connection error.
            if not isinstance(exc, DBAPIError):
                await _report(integration_id, "error", reason[:1000])
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF)
        finally:
            if connector:
                try:
                    await connector.disconnect()
                except Exception:
                    log.warning("integration %s: disconnect failed", integration_id, exc_info=True)


def _desired() -> dict[str, str]:
    """Integration id -> fingerprint of everything that should cause a reconnect."""
    with session_scope() as s:
        out = {}
        for i in s.scalars(select(Integration).where(Integration.enabled.is_(True), Integration.connector_type != "agent")):
            devs = s.scalars(select(Device).where(Device.integration_id == i.id).order_by(Device.id)).all()
            blob = json.dumps([i.revision, i.poll_interval_s,
                               [[d.id, d.external_id, d.metrics, d.source_config, d.monitoring_enabled] for d in devs]],
                              sort_keys=True)
            out[i.id] = hashlib.sha1(blob.encode()).hexdigest()
        return out


async def supervise() -> None:
    running: dict[str, tuple[str, asyncio.Task]] = {}
    try:
        while True:
            try:
                desired = await asyncio.to_thread(_desired)
            except DBAPIError:
                log.warning("cannot read integrations, database unavailable; keeping current collectors running")
                await asyncio.sleep(3)
                continue
            for iid, (fp, task) in list(running.items()):
                if desired.get(iid) != fp or task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    del running[iid]
            for iid, fp in desired.items():
                if iid not in running:
                    running[iid] = (fp, asyncio.create_task(run_integration(iid)))
            await asyncio.sleep(3)
    finally:
        for _, task in running.values():
            task.cancel()
        await asyncio.gather(*(t for _, t in running.values()), return_exceptions=True)
