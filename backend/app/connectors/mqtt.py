from __future__ import annotations

import asyncio
import json
import ssl
from collections import deque

import aiomqtt
from pydantic import BaseModel, Field

from .base import (Capabilities, Connector, ConnectorError, DiscoveredPoint, RawEvent, Sample, as_number,
                   assert_host_allowed, normalize_severity, parse_ts)

MAX_PAYLOAD = 256 * 1024


class MqttConfig(BaseModel):
    host: str = Field(title="Broker host", min_length=1)
    port: int = Field(1883, title="Port", ge=1, le=65535)
    tls: bool = Field(False, title="Use TLS")
    username: str = Field("", title="Username")
    client_id: str = Field("", title="Client ID", description="Leave blank to let the broker assign one")
    discovery_topic: str = Field("#", title="Discovery topic filter", description="Listened to when you run discovery")


class MqttConnector(Connector):
    type = "mqtt"
    label = "MQTT"
    description = "Sensors, gateways and controllers that publish JSON to an MQTT broker."
    mode = "subscription"
    capabilities = Capabilities(telemetry=True, events=True, logs=True, discovery=True)
    Config = MqttConfig
    secret_fields = ["password"]

    def __init__(self, config, secrets, bindings):
        super().__init__(config, secrets, bindings)
        self.client: aiomqtt.Client | None = None
        self.task: asyncio.Task | None = None
        self.samples: deque[Sample] = deque(maxlen=50_000)
        self.events: deque[RawEvent] = deque(maxlen=5000)
        self.telemetry_topics = {b.source["telemetry_topic"]: b for b in bindings if b.source.get("telemetry_topic")}
        self.event_topics = {b.source["events_topic"]: b for b in bindings if b.source.get("events_topic")}

    async def _open(self):
        await asyncio.to_thread(assert_host_allowed, self.config.host)
        client = aiomqtt.Client(
            self.config.host, self.config.port, username=self.config.username or None,
            password=self.secrets.get("password") or None, identifier=self.config.client_id or None,
            tls_context=ssl.create_default_context() if self.config.tls else None, timeout=8)
        try:
            await client.__aenter__()
        except Exception as exc:
            raise ConnectorError(f"Cannot connect to {self.config.host}:{self.config.port}: {exc}") from exc
        return client

    async def connect(self) -> None:
        self.client = await self._open()
        try:
            for topic in {*self.telemetry_topics, *self.event_topics}:
                await self.client.subscribe(topic, qos=1)
        except Exception as exc:
            raise ConnectorError(f"Subscribe failed: {exc}") from exc
        self.task = asyncio.create_task(self._pump())

    async def _pump(self):
        async for msg in self.client.messages:
            self.handle(str(msg.topic), msg.payload)

    def handle(self, topic: str, payload: bytes) -> None:
        binding = self.telemetry_topics.get(topic) or self.event_topics.get(topic)
        if binding is None:
            return
        if not isinstance(payload, (bytes, bytearray)) or len(payload) > MAX_PAYLOAD:
            self.issue(binding.device_id, f"{topic}: payload missing or larger than {MAX_PAYLOAD // 1024} KB")
            return
        try:
            body = json.loads(payload)
            if not isinstance(body, dict):
                raise ValueError("payload is not a JSON object")
            ts = parse_ts(body.get("ts"))
        except (ValueError, OverflowError, OSError) as exc:
            self.issue(binding.device_id, f"{topic}: invalid payload ({exc})")
            return
        if topic in self.event_topics:
            self.events.append(RawEvent(
                binding.device_id, ts, normalize_severity(body.get("severity")), str(body.get("type") or "alarm")[:20],
                str(body.get("code") or ""), str(body.get("message") or "(no message)"), body,
                str(body["correlation_id"]) if body.get("correlation_id") else None))
            return
        values = body.get("values") if isinstance(body.get("values"), dict) else body
        for m in binding.metrics:
            key = m.get("source", {}).get("key") or m["metric"]
            if key not in values:
                continue
            try:
                self.samples.append(Sample(binding.device_id, m["metric"], int(ts.timestamp() * 1000), as_number(values[key])))
            except ValueError as exc:
                self.issue(binding.device_id, f"{topic}: {key}: {exc}")

    async def read_telemetry(self):
        out = list(self.samples)
        self.samples.clear()
        return out

    async def read_events(self):
        out = list(self.events)
        self.events.clear()
        return out

    async def health_check(self) -> None:
        if self.task and self.task.done():
            exc = None if self.task.cancelled() else self.task.exception()
            raise ConnectorError(f"Broker connection lost: {exc or 'closed'}")

    async def disconnect(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.client:
            try:
                await asyncio.wait_for(self.client.__aexit__(None, None, None), 5)
            except Exception:
                pass
            self.client = None

    async def discover(self) -> list[DiscoveredPoint]:
        found: dict[str, DiscoveredPoint] = {}

        async def listen():
            async for msg in self.client.messages:
                topic = str(msg.topic)
                try:
                    body = json.loads(msg.payload)
                    values = body.get("values") if isinstance(body.get("values"), dict) else body
                    items = list(values.items())
                except (ValueError, AttributeError, TypeError):
                    continue
                for key, value in items[:100]:
                    if key == "ts" or len(found) >= 500:
                        continue
                    try:
                        number = as_number(value)
                    except ValueError:
                        continue
                    found[f"{topic}#{key}"] = DiscoveredPoint(f"{topic}#{key}", key, {"key": key, "topic": topic},
                                                              "", number, topic)

        if self.task:
            self.task.cancel()
        await self.client.subscribe(self.config.discovery_topic, qos=0)
        try:
            await asyncio.wait_for(listen(), 6)
        except asyncio.TimeoutError:
            pass
        return sorted(found.values(), key=lambda p: p.path)
