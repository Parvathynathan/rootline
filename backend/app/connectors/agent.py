from __future__ import annotations

from pydantic import BaseModel, Field

from .base import Capabilities, Connector, ConnectorError


class AgentConfig(BaseModel):
    note: str = Field("", title="Where it runs", description="For example: plant network, rack 4")


class AgentConnector(Connector):
    """Push source. The gateway or host agent dials out to /api/ingest with its own token, so
    nothing inside the customer network has to accept inbound connections."""

    type = "agent"
    label = "Edge gateway / host agent"
    description = "Outbound-only agent for Windows and Linux hosts, and for equipment on a private network."
    mode = "push"
    capabilities = Capabilities(telemetry=True, events=True, logs=True)
    Config = AgentConfig

    async def connect(self):
        raise ConnectorError("Agents connect to the platform; the platform does not connect to them.")

    async def read_telemetry(self):
        return []

    async def health_check(self):
        return None

    async def disconnect(self):
        return None
