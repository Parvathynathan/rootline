"""Device status is derived from evidence each time it is read. It is never stored, so a stopped
collector cannot leave a device showing green."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Alert, Device, WorkerHeartbeat

WORKER_STALE = timedelta(seconds=30)


def worker_state(s: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    hb = s.get(WorkerHeartbeat, 1)
    alive = bool(hb and now - hb.beat_at < WORKER_STALE)
    return {"alive": alive, "beat_at": hb.beat_at if hb else None, "started_at": hb.started_at if hb else None}


def serious_alerts(s: Session, org_id: str) -> dict[str, int]:
    rows = s.execute(select(Alert.device_id, func.count()).where(
        Alert.org_id == org_id, Alert.state == "active", Alert.severity.in_(["high", "critical"]))
        .group_by(Alert.device_id))
    return dict(rows.all())


def derive(device: Device, now: datetime, worker_alive: bool, serious: int) -> tuple[str, str]:
    """Return (status, plain-language reason)."""
    integ = device.integration
    if not device.monitoring_enabled:
        return "unknown", "Monitoring is paused for this device."
    if not integ.enabled:
        return "unknown", f"The integration “{integ.name}” is disabled."
    if device.last_seen_at is None:
        why = f" The integration reports: {integ.last_error}" if integ.state == "error" and integ.last_error else ""
        return "unknown", "No data has been received yet." + why
    if not worker_alive and integ.connector_type != "agent":
        return "unknown", "The collection service is not running, so current state cannot be determined."
    age = (now - device.last_seen_at).total_seconds()
    if age > device.heartbeat_timeout_s:
        cause = f"the integration is not connected ({integ.last_error})" if integ.state == "error" else \
            "the integration is connected but this device has gone quiet"
        return "offline", f"No data for longer than {device.heartbeat_timeout_s} s; {cause}."
    if integ.state == "error":
        return "degraded", f"Recent data exists but the integration just failed: {integ.last_error}"
    if serious:
        return "degraded", f"{serious} active high or critical alert{'s' if serious > 1 else ''}."
    return "online", "Communicating normally."
