from __future__ import annotations

import asyncio
from collections import deque
from datetime import UTC, datetime
from urllib.parse import urlparse

from asyncua import Client, ua
from pydantic import BaseModel, Field, field_validator

from .base import (Binding, Capabilities, Connector, ConnectorError, DiscoveredPoint, RawEvent, Sample, as_number,
                   assert_host_allowed, now_ms)


class OpcUaConfig(BaseModel):
    endpoint: str = Field(title="Endpoint URL", description="opc.tcp://host:4840/path")
    username: str = Field("", title="Username")
    security: str = Field("", title="Security string",
                          description="Optional, for example Basic256Sha256,SignAndEncrypt,cert.der,key.pem")
    event_type_node: str = Field("", title="Alarm event type node",
                                 description="Optional node id of a custom event type that carries AlarmCode")

    @field_validator("endpoint")
    @classmethod
    def _scheme(cls, v: str) -> str:
        if not v.startswith("opc.tcp://") or not urlparse(v).hostname:
            raise ValueError("must look like opc.tcp://host:port")
        return v


def opc_severity(value: int) -> str:
    """OPC UA severity is 1 to 1000."""
    return "critical" if value >= 900 else "error" if value >= 667 else "warning" if value >= 334 else "info"


class _Handler:
    def __init__(self, owner: "OpcUaConnector"):
        self.owner = owner

    def event_notification(self, event):
        self.owner.on_event(event)

    def datachange_notification(self, node, val, data):  # pragma: no cover - not subscribed
        pass

    def status_change_notification(self, status):
        self.owner.subscription_lost = True


class OpcUaConnector(Connector):
    type = "opcua"
    label = "OPC UA"
    description = "PLCs, SCADA servers and industrial gateways that expose an OPC UA endpoint."
    mode = "polling values, subscribed to events"
    capabilities = Capabilities(telemetry=True, events=True, discovery=True)
    Config = OpcUaConfig
    secret_fields = ["password"]

    def __init__(self, config, secrets, bindings: list[Binding]):
        super().__init__(config, secrets, bindings)
        self.client: Client | None = None
        self.events: deque[RawEvent] = deque(maxlen=5000)
        self.subscription_lost = False
        self._by_source = {b.source.get("event_source") or b.external_id: b.device_id for b in bindings}

    async def connect(self) -> None:
        await asyncio.to_thread(assert_host_allowed, urlparse(self.config.endpoint).hostname)
        client = Client(self.config.endpoint, timeout=5)
        try:
            if self.config.username:
                client.set_user(self.config.username)
                client.set_password(self.secrets.get("password", ""))
            if self.config.security:
                await client.set_security_string(self.config.security)
            await client.connect()
        except Exception as exc:
            raise ConnectorError(f"Cannot connect to {self.config.endpoint}: {_reason(exc)}") from exc
        self.client = client
        if not self.bindings:
            return
        try:
            sub = await client.create_subscription(500, _Handler(self))
            etype = self.config.event_type_node
            await sub.subscribe_events(
                ua.NodeIds.Server, (ua.NodeId.from_string(etype) if etype else ua.NodeIds.BaseEventType,))
        except Exception as exc:  # telemetry still works without events, so report and continue
            self.issue(None, f"Event subscription refused by server: {_reason(exc)}")

    def on_event(self, event) -> None:
        source = str(getattr(event, "SourceName", "") or "")
        device_id = self._by_source.get(source)
        if device_id is None:
            return
        message = getattr(event, "Message", None)
        ts = getattr(event, "Time", None) or datetime.now(UTC)
        sev = int(getattr(event, "Severity", 1) or 1)
        code = str(getattr(event, "AlarmCode", "") or "")
        self.events.append(RawEvent(
            device_id=device_id, ts=ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts,
            severity=opc_severity(sev), event_type="alarm" if sev >= 334 else "state", code=code,
            message=str(getattr(message, "Text", message) or ""),
            raw={"SourceName": source, "Severity": sev, "Time": ts.isoformat(), "AlarmCode": code,
                 "Message": str(getattr(message, "Text", message) or "")}))

    async def read_telemetry(self) -> list[Sample]:
        points = [(b, m) for b in self.bindings for m in b.metrics if m.get("source", {}).get("node_id")]
        if not points:
            return []
        try:
            nodes = [self.client.get_node(ua.NodeId.from_string(m["source"]["node_id"])) for _, m in points]
            values = await self.client.read_attributes(nodes, ua.AttributeIds.Value)
        except Exception as exc:
            raise ConnectorError(f"Read failed: {_reason(exc)}") from exc
        out, now = [], now_ms()
        for (b, m), dv in zip(points, values):
            if not dv.StatusCode.is_good():
                self.issue(b.device_id, f"{m['metric']}: node {m['source']['node_id']} returned {dv.StatusCode.name}")
                continue
            try:
                out.append(Sample(b.device_id, m["metric"], now, as_number(dv.Value.Value)))
            except ValueError as exc:
                self.issue(b.device_id, f"{m['metric']}: {exc}")
        return out

    async def read_events(self) -> list[RawEvent]:
        out = list(self.events)
        self.events.clear()
        return out

    async def health_check(self) -> None:
        if self.subscription_lost:
            raise ConnectorError("The server dropped the event subscription.")
        try:
            await self.client.get_node(ua.NodeIds.Server_ServerStatus_State).read_value()
        except Exception as exc:
            raise ConnectorError(f"Connection lost: {_reason(exc)}") from exc

    async def disconnect(self) -> None:
        if self.client:
            try:
                await asyncio.wait_for(self.client.disconnect(), 5)
            except Exception:
                pass
            self.client = None

    async def discover(self) -> list[DiscoveredPoint]:
        found: list[DiscoveredPoint] = []

        async def walk(node, trail: list[str], depth: int):
            if depth > 5 or len(found) >= 500:
                return
            for child in await node.get_children():
                name = (await child.read_browse_name()).Name
                if depth == 0 and name in ("Server", "Aliases", "Locations"):
                    continue
                cls = await child.read_node_class()
                if cls == ua.NodeClass.Variable:
                    try:
                        value = as_number(await child.read_value())
                    except Exception:
                        continue
                    unit = ""
                    for prop in await child.get_properties():
                        if (await prop.read_browse_name()).Name == "EngineeringUnits":
                            unit = (await prop.read_value()).DisplayName.Text or ""
                    found.append(DiscoveredPoint("/".join([*trail, name]), name, {"node_id": child.nodeid.to_string()},
                                                 unit, value, trail[-1] if trail else ""))
                elif cls == ua.NodeClass.Object:
                    await walk(child, [*trail, name], depth + 1)

        try:
            await walk(self.client.nodes.objects, [], 0)
        except Exception as exc:
            raise ConnectorError(f"Browse failed: {_reason(exc)}") from exc
        return found


def _reason(exc: BaseException) -> str:
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "timed out"
    return str(exc) or type(exc).__name__
