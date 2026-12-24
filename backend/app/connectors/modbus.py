from __future__ import annotations

import asyncio

from pydantic import BaseModel, Field
from pymodbus import ModbusException
from pymodbus.client import AsyncModbusTcpClient

from .base import Capabilities, Connector, ConnectorError, Sample, as_number, assert_host_allowed, now_ms

WIDTH = {"int16": 1, "uint16": 1, "int32": 2, "uint32": 2, "float32": 2}


class ModbusConfig(BaseModel):
    host: str = Field(title="Host", min_length=1)
    port: int = Field(502, title="Port", ge=1, le=65535)
    timeout_s: float = Field(3, title="Timeout (seconds)", gt=0, le=30)


class ModbusConnector(Connector):
    type = "modbus"
    label = "Modbus TCP"
    description = "Drives, meters and controllers with a documented Modbus register map."
    mode = "polling"
    # The protocol has no events and no way to browse, so neither is claimed.
    capabilities = Capabilities(telemetry=True)
    Config = ModbusConfig

    def __init__(self, config, secrets, bindings):
        super().__init__(config, secrets, bindings)
        self.client: AsyncModbusTcpClient | None = None

    async def connect(self) -> None:
        await asyncio.to_thread(assert_host_allowed, self.config.host)
        self.client = AsyncModbusTcpClient(self.config.host, port=self.config.port, timeout=self.config.timeout_s,
                                           retries=1, reconnect_delay=0)
        if not await self.client.connect():
            raise ConnectorError(f"Cannot connect to {self.config.host}:{self.config.port}.")

    async def read_telemetry(self) -> list[Sample]:
        out: list[Sample] = []
        for b in self.bindings:
            unit = int(b.source.get("unit_id", 1))
            for m in b.metrics:
                src = m.get("source", {})
                if "address" not in src:
                    continue
                dtype = src.get("type", "uint16")
                read = (self.client.read_input_registers if src.get("kind") == "input"
                        else self.client.read_holding_registers)
                try:
                    rr = await read(int(src["address"]), count=WIDTH[dtype], device_id=unit)
                except ModbusException as exc:
                    if not self.client.connected:
                        raise ConnectorError(f"Connection lost: {exc}") from exc
                    # No answer from this unit; the others on the bus may be fine.
                    self.issue(b.device_id, f"Unit {unit} did not respond.")
                    break
                if rr.isError():
                    self.issue(b.device_id, f"{m['metric']}: register {src['address']} returned {rr}")
                    continue
                raw = self.client.convert_from_registers(rr.registers, getattr(self.client.DATATYPE, dtype.upper()))
                try:
                    out.append(Sample(b.device_id, m["metric"], now_ms(),
                                      round(as_number(raw) * float(src.get("scale", 1)), 6)))
                except ValueError as exc:
                    self.issue(b.device_id, f"{m['metric']}: {exc}")
        return out

    async def health_check(self) -> None:
        if not self.client or not self.client.connected:
            raise ConnectorError("Connection lost.")

    async def disconnect(self) -> None:
        if self.client:
            self.client.close()
            self.client = None
