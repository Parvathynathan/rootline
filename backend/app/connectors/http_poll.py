from __future__ import annotations

import asyncio
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field, field_validator

from .base import (Capabilities, Connector, ConnectorError, DiscoveredPoint, RawEvent, Sample, as_number,
                   assert_host_allowed, normalize_severity, now_ms, parse_ts)


class HttpConfig(BaseModel):
    base_url: str = Field(title="Base URL", description="https://service.example.com")
    auth_header: str = Field("", title="Auth header name", description="For example Authorization or X-Api-Key")
    discovery_path: str = Field("/metrics.json", title="Discovery path", description="JSON document to list points from")
    timeout_s: float = Field(5, title="Timeout (seconds)", gt=0, le=60)

    @field_validator("base_url")
    @classmethod
    def _url(cls, v: str) -> str:
        u = urlparse(v)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("must be an http or https URL")
        return v.rstrip("/")


def pointer(doc, path: str):
    """RFC 6901 JSON pointer."""
    cur = doc
    for part in [p.replace("~1", "/").replace("~0", "~") for p in path.lstrip("/").split("/")]:
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    return cur


class HttpConnector(Connector):
    type = "http"
    label = "HTTP / REST"
    description = "Applications and vendor software with a JSON status or metrics endpoint."
    mode = "polling"
    capabilities = Capabilities(telemetry=True, events=True, logs=True, discovery=True)
    Config = HttpConfig
    secret_fields = ["auth_value"]

    def __init__(self, config, secrets, bindings):
        super().__init__(config, secrets, bindings)
        self.client: httpx.AsyncClient | None = None
        self.pending: list[RawEvent] = []
        self.seen: dict[str, None] = {}
        self.last_status: dict[str, int] = {}

    async def connect(self) -> None:
        await asyncio.to_thread(assert_host_allowed, urlparse(self.config.base_url).hostname)
        headers = {"User-Agent": "observability-connector"}
        if self.config.auth_header and self.secrets.get("auth_value"):
            headers[self.config.auth_header] = self.secrets["auth_value"]
        self.client = httpx.AsyncClient(base_url=self.config.base_url, headers=headers, timeout=self.config.timeout_s,
                                        follow_redirects=False)
        try:
            await self.client.get("/")  # any response proves the service is reachable
        except httpx.HTTPError as exc:
            raise ConnectorError(f"Cannot reach {self.config.base_url}: {exc or type(exc).__name__}") from exc

    async def read_telemetry(self) -> list[Sample]:
        out: list[Sample] = []
        failures = 0
        for b in self.bindings:
            path = b.source.get("path") or self.config.discovery_path
            try:
                r = await self.client.get(path)
            except httpx.HTTPError as exc:
                failures += 1
                self.issue(b.device_id, f"GET {path}: {exc or type(exc).__name__}")
                continue
            if r.status_code != 200:
                # A status change is an event in its own right; repeats are only counted.
                if self.last_status.get(b.device_id) != r.status_code:
                    self.pending.append(RawEvent(
                        b.device_id, parse_ts(None), "error" if r.status_code >= 500 else "warning", "error",
                        f"HTTP_{r.status_code}", f"GET {path} returned HTTP {r.status_code}",
                        {"path": path, "status": r.status_code, "body": r.text[:500]}))
                self.last_status[b.device_id] = r.status_code
                self.issue(b.device_id, f"GET {path} returned HTTP {r.status_code}")
                continue
            self.last_status[b.device_id] = 200
            try:
                doc = r.json()
            except ValueError:
                self.issue(b.device_id, f"GET {path}: response is not JSON")
                continue
            ts = now_ms()
            for m in b.metrics:
                ptr = m.get("source", {}).get("pointer")
                if not ptr:
                    continue
                try:
                    out.append(Sample(b.device_id, m["metric"], ts, as_number(pointer(doc, ptr))))
                except (KeyError, IndexError, ValueError, TypeError):
                    self.issue(b.device_id, f"{m['metric']}: no number at {ptr}")
        if self.bindings and failures == len(self.bindings):
            raise ConnectorError(f"No response from {self.config.base_url}.")
        return out

    async def read_events(self) -> list[RawEvent]:
        out, self.pending = self.pending, []
        for b in self.bindings:
            path = b.source.get("events_path")
            if not path:
                continue
            try:
                r = await self.client.get(path)
                items = r.json() if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                continue
            for item in items[-500:] if isinstance(items, list) else []:
                key = f"{b.device_id}:{item.get('id')}" if isinstance(item, dict) else None
                if key is None or item.get("id") is None or key in self.seen:
                    continue
                self.seen[key] = None
                try:
                    out.append(RawEvent(b.device_id, parse_ts(item.get("ts")), normalize_severity(item.get("severity")),
                                        str(item.get("type") or "log")[:20], str(item.get("code") or ""),
                                        str(item.get("message") or "(no message)"), item,
                                        str(item["correlation_id"]) if item.get("correlation_id") else None))
                except (ValueError, OverflowError, OSError):
                    self.issue(b.device_id, f"{path}: event {item.get('id')} has an invalid timestamp")
        while len(self.seen) > 20_000:
            self.seen.pop(next(iter(self.seen)))
        return out

    async def health_check(self) -> None:
        if self.client is None or self.client.is_closed:
            raise ConnectorError("Client closed.")

    async def disconnect(self) -> None:
        if self.client:
            await self.client.aclose()
            self.client = None

    async def discover(self) -> list[DiscoveredPoint]:
        try:
            r = await self.client.get(self.config.discovery_path)
            r.raise_for_status()
            doc = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ConnectorError(f"GET {self.config.discovery_path} failed: {exc}") from exc
        found: list[DiscoveredPoint] = []

        def walk(node, trail):
            if len(found) >= 500 or len(trail) > 8:
                return
            items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else None
            if items is None:
                try:
                    value = as_number(node)
                except ValueError:
                    return
                ptr = "/" + "/".join(str(t).replace("~", "~0").replace("/", "~1") for t in trail)
                found.append(DiscoveredPoint(ptr, str(trail[-1]) if trail else "", {"pointer": ptr}, "", value,
                                             str(trail[0]) if len(trail) > 1 else ""))
                return
            for k, v in items:
                walk(v, [*trail, k])

        walk(doc, [])
        return found
