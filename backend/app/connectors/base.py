"""Connector SDK.

A connector owns one connection to one source (an OPC UA server, an MQTT broker, …) and serves
every device bound to it. It reads; it never writes to equipment. There is deliberately no
write or command method on this interface.

Lifecycle, driven by services/collector.py:

    connect() -> repeated [read_telemetry(), read_events(), health_check()] -> disconnect()

Subscription protocols buffer what arrives between reads; polling protocols fetch on demand.
Either way the collector sees the same interface. Raise ConnectorError when the connection
itself has failed. Report per-value problems with self.issue() so that one bad register does
not take the other devices down.
"""
from __future__ import annotations

import ipaddress
import math
import socket
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import BaseModel


class ConnectorError(Exception):
    """The connection is unusable. The message is shown to operators."""


@dataclass(frozen=True)
class Capabilities:
    telemetry: bool = False
    events: bool = False
    logs: bool = False
    discovery: bool = False
    # No connector implements commands. The flag exists so the UI can state it explicitly.
    commands: bool = False


@dataclass
class Binding:
    device_id: str
    external_id: str
    metrics: list[dict]
    source: dict


@dataclass
class Sample:
    device_id: str
    metric: str
    ts_ms: int
    value: float


@dataclass
class RawEvent:
    device_id: str | None
    ts: datetime
    severity: str
    event_type: str
    code: str
    message: str
    raw: dict = field(default_factory=dict)
    correlation_id: str | None = None


@dataclass
class Issue:
    device_id: str | None
    reason: str


@dataclass
class DiscoveredPoint:
    path: str
    label: str
    source: dict
    unit: str = ""
    value: float | None = None
    group: str = ""


class Connector(ABC):
    type: ClassVar[str]
    label: ClassVar[str]
    description: ClassVar[str]
    mode: ClassVar[str]  # polling | subscription | push
    capabilities: ClassVar[Capabilities]
    Config: ClassVar[type[BaseModel]]
    secret_fields: ClassVar[list[str]] = []

    def __init__(self, config: dict, secrets: dict, bindings: list[Binding]):
        self.config = self.Config.model_validate(config)
        self.secrets = secrets
        self.bindings = bindings
        self._issues: list[Issue] = []

    @abstractmethod
    async def connect(self) -> None: ...

    async def discover(self) -> list[DiscoveredPoint]:
        raise ConnectorError(f"{self.label} does not support discovery.")

    @abstractmethod
    async def read_telemetry(self) -> list[Sample]: ...

    async def read_events(self) -> list[RawEvent]:
        return []

    @abstractmethod
    async def health_check(self) -> None:
        """Raise ConnectorError if the connection is no longer usable."""

    @abstractmethod
    async def disconnect(self) -> None: ...

    def issue(self, device_id: str | None, reason: str) -> None:
        if len(self._issues) < 200:
            self._issues.append(Issue(device_id, reason))

    def drain_issues(self) -> list[Issue]:
        out, self._issues = self._issues, []
        return out


def now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def parse_ts(value: Any) -> datetime:
    """Accept ISO 8601 or epoch seconds/milliseconds. Missing means now; malformed raises."""
    if value is None:
        return datetime.now(UTC)
    if isinstance(value, bool):
        raise ValueError("timestamp is not a time")
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def as_number(value: Any) -> float:
    """Numeric or boolean only. Strings that look like numbers are rejected on purpose."""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    raise ValueError(f"{value!r} is not a finite number")


SEVERITY_ALIASES = {
    "debug": "debug", "trace": "debug", "info": "info", "notice": "info", "information": "info",
    "warn": "warning", "warning": "warning", "err": "error", "error": "error", "alarm": "error",
    "crit": "critical", "critical": "critical", "fatal": "critical", "alert": "critical", "emergency": "critical",
}


def normalize_severity(value: Any) -> str:
    return SEVERITY_ALIASES.get(str(value or "info").strip().lower(), "info")


def assert_host_allowed(host: str) -> None:
    """Connectors legitimately reach private networks, but never cloud metadata endpoints."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ConnectorError(f"Cannot resolve host {host}.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ConnectorError(f"Address {ip} is not allowed.")
