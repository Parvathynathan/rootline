from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditEntry, Sequence, User

SEV_RANK = {"debug": 0, "info": 1, "warning": 2, "error": 3, "high": 3, "critical": 4}


def next_ref(s: Session, org_id: str, name: str, prefix: str) -> str:
    row = s.scalar(select(Sequence).where(Sequence.org_id == org_id, Sequence.name == name).with_for_update())
    if row is None:
        row = Sequence(org_id=org_id, name=name, value=1000)
        s.add(row)
    row.value += 1
    s.flush()
    return f"{prefix}-{row.value}"


def audit(s: Session, org_id: str, user: User | None, action: str, target_type: str = "", target_id: str = "",
          target: str = "", detail: dict | None = None) -> None:
    s.add(AuditEntry(org_id=org_id, actor_id=user.id if user else None, actor=user.name if user else "System",
                     action=action, target_type=target_type, target_id=str(target_id), target=target,
                     detail=detail or {}))


def metric_def(device, metric: str) -> dict:
    return next((m for m in device.metrics if m["metric"] == metric), {"metric": metric, "label": metric, "unit": ""})


def fmt(value: float) -> str:
    if value == 0:
        return "0"
    a = abs(value)
    text = f"{value:,.0f}" if a >= 1000 else f"{value:.1f}" if a >= 10 else f"{value:.2f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def with_unit(value: float, unit: str) -> str:
    return fmt(value) + (unit if unit == "%" else f" {unit}" if unit else "")
