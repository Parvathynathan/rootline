"""Plant simulator. Serves the simulated equipment over the real wire protocols:

    OPC UA      opc.tcp://127.0.0.1:4840   motors M-204, M-205 (values and alarm events)
    MQTT        127.0.0.1:1883             pumps P-117, P-118 (telemetry and alarms)
    Modbus TCP  127.0.0.1:5020             compressor C-301 (input registers, unit 1)
    HTTP        http://127.0.0.1:9101      order and billing services (metrics and logs)
    Control     http://127.0.0.1:9100      start a failure scenario, or reset

The platform connects exactly as it would to equipment. Only the control port is simulator-specific.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import struct
import time
from datetime import UTC, datetime

import uvicorn
from asyncua import Server, ua
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from .model import NORMAL, SCENARIOS, SimEvent, value

HOST = os.environ.get("SIM_BIND", "127.0.0.1")
EMBED_BROKER = os.environ.get("SIM_EMBED_BROKER", "1") == "1"
MQTT_HOST = os.environ.get("SIM_MQTT_HOST", "127.0.0.1")
PORTS = {k: int(os.environ.get(f"SIM_{k.upper()}_PORT", v)) for k, v in
         {"opcua": 4840, "mqtt": 1883, "modbus": 5020, "http": 9101, "control": 9100}.items()}
OPC_SEVERITY = {"info": 200, "warning": 500, "error": 750, "critical": 950}
UNITS = {"winding_temperature": "°C", "vibration": "mm/s", "current": "A", "speed": "rpm", "running": ""}
NAMES = {"winding_temperature": "WindingTemperature", "vibration": "Vibration", "current": "Current", "speed": "Speed", "running": "Running"}

log = logging.getLogger("simulator")


class Plant:
    def __init__(self):
        self.active: dict[str, float] = {}
        self.fired: set[tuple[str, int]] = set()
        self.queues: dict[str, asyncio.Queue] = {d: asyncio.Queue() for d in NORMAL}
        self.app_log: dict[str, list[dict]] = {"APP-ORDERS": [], "APP-BILLING": []}

    def read(self, device: str, metric: str) -> float:
        return value(device, metric, time.time(), self.active)

    def in_window(self, device: str, attr: str) -> bool:
        now = time.time()
        for sid, began in self.active.items():
            sc = SCENARIOS[sid]
            w = getattr(sc, attr)
            if sc.device == device and w and w[0] <= now - began < w[1]:
                return True
        return False

    async def tick(self):
        """Fire scenario events when they fall due and retire finished scenarios."""
        while True:
            now = time.time()
            for sid, began in list(self.active.items()):
                sc = SCENARIOS[sid]
                for i, ev in enumerate(sc.events):
                    if now - began >= ev.at and (sid, i) not in self.fired:
                        self.fired.add((sid, i))
                        await self.queues[sc.device].put(ev)
                if now - began > sc.duration:
                    self.stop(sid)
            await asyncio.sleep(0.25)

    def stop(self, sid: str):
        self.active.pop(sid, None)
        self.fired = {f for f in self.fired if f[0] != sid}


async def serve_opcua(plant: Plant):
    server = Server()
    await server.init()
    server.set_endpoint(f"opc.tcp://{HOST}:{PORTS['opcua']}")
    server.set_server_name("Packing line PLC (simulated)")
    server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
    ns = await server.register_namespace("urn:simulated:packing-line")
    etype = await server.create_custom_event_type(ns, "EquipmentAlarm", ua.NodeIds.BaseEventType, [("AlarmCode", ua.VariantType.String)])
    log.info("OPC UA alarm event type node: %s", etype.nodeid.to_string())
    nodes, gens = {}, {}
    line = await server.nodes.objects.add_object(ns, "PackingLine2")
    for dev in ("M-204", "M-205"):
        obj = await line.add_object_with_id(ua.NodeId(dev, ns), ua.QualifiedName(dev, ns))
        for metric in NORMAL[dev]:
            var = await obj.add_variable_with_id(ua.NodeId(f"{dev}.{NAMES[metric]}", ns), ua.QualifiedName(NAMES[metric], ns), ua.Variant(0.0, ua.VariantType.Double))
            if UNITS[metric]:
                await var.add_property(ns, "EngineeringUnits", ua.EUInformation(DisplayName=ua.LocalizedText(UNITS[metric])))
            nodes[dev, metric] = var
        gens[dev] = await server.get_event_generator(etype.nodeid)
    async with server:
        while True:
            for (dev, metric), var in nodes.items():
                await var.write_value(plant.read(dev, metric))
            for dev, gen in gens.items():
                while not plant.queues[dev].empty():
                    ev: SimEvent = plant.queues[dev].get_nowait()
                    gen.event.SourceName, gen.event.Severity, gen.event.AlarmCode = dev, OPC_SEVERITY[ev.severity], ev.code
                    await gen.trigger(message=ev.message)
            await asyncio.sleep(0.5)


async def serve_mqtt(plant: Plant):
    import aiomqtt
    broker = None
    if EMBED_BROKER:
        from amqtt.broker import Broker
        logging.getLogger("amqtt").setLevel(logging.ERROR)
        logging.getLogger("transitions").setLevel(logging.ERROR)
        broker = Broker({"listeners": {"default": {"type": "tcp", "bind": f"{HOST}:{PORTS['mqtt']}"}},
                         "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}})
        await broker.start()
    try:
        while True:
            try:
                async with aiomqtt.Client(MQTT_HOST, PORTS["mqtt"], identifier="cooling-gateway") as client:
                    while True:
                        ts = datetime.now(UTC).isoformat()
                        for dev in ("P-117", "P-118"):
                            topic = f"plant/cooling/{dev.lower()}"
                            if plant.in_window(dev, "bad_payload"):
                                await client.publish(f"{topic}/telemetry", b'{"ts": "' + ts.encode() + b'", "values": {"flow": 9')
                            else:
                                body = {"ts": ts, "values": {m: plant.read(dev, m) for m in NORMAL[dev]}}
                                await client.publish(f"{topic}/telemetry", json.dumps(body), qos=1)
                            while not plant.queues[dev].empty():
                                ev = plant.queues[dev].get_nowait()
                                await client.publish(f"{topic}/events", json.dumps({
                                    "ts": ts, "severity": ev.severity, "type": ev.type, "code": ev.code, "message": ev.message}), qos=1)
                        await asyncio.sleep(1)
            except aiomqtt.MqttError as exc:
                log.warning("mqtt publisher: %s", exc)
                await asyncio.sleep(2)
    finally:
        if broker:
            await broker.shutdown()


async def serve_modbus(plant: Plant):
    """Just enough Modbus TCP to serve input and holding registers (function codes 3 and 4)."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            while True:
                tid, _, length, unit = struct.unpack(">HHHB", await reader.readexactly(7))
                pdu = await reader.readexactly(length - 1)
                if plant.in_window("C-301", "silent") or unit != 1:
                    continue  # like a unit that is powered off: the request goes unanswered
                fc = pdu[0]
                addr, count = struct.unpack(">HH", pdu[1:5])
                regs = [round(plant.read("C-301", "discharge_pressure") * 100), round(plant.read("C-301", "oil_temperature") * 10),
                        round(plant.read("C-301", "load") * 10)]
                if fc not in (3, 4):
                    out = bytes([fc | 0x80, 1])
                elif addr + count > len(regs):
                    out = bytes([fc | 0x80, 2])
                else:
                    out = bytes([fc, count * 2]) + struct.pack(f">{count}H", *regs[addr:addr + count])
                writer.write(struct.pack(">HHHB", tid, 0, len(out) + 1, unit) + out)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, HOST, PORTS["modbus"])
    async with server:
        await server.serve_forever()


def services_app(plant: Plant) -> FastAPI:
    app = FastAPI(docs_url=None, openapi_url=None)

    def pull(dev):
        while not plant.queues[dev].empty():
            ev = plant.queues[dev].get_nowait()
            plant.app_log[dev].append({"id": f"{dev}-{time.time_ns()}", "ts": datetime.now(UTC).isoformat(), "severity": ev.severity,
                                       "type": ev.type, "code": ev.code, "message": ev.message, "service": dev.lower()})
        del plant.app_log[dev][:-200]

    @app.get("/")
    def root():
        return {"service": "simulated business applications"}

    @app.get("/{name}/metrics.json")
    def metrics(name: str):
        dev = {"orders": "APP-ORDERS", "billing": "APP-BILLING"}.get(name)
        if not dev:
            raise HTTPException(404)
        if plant.in_window(dev, "http_503"):
            return JSONResponse({"error": "upstream unavailable"}, 503)
        r = {m: plant.read(dev, m) for m in NORMAL[dev]}
        return {"latency": {"p95_ms": r["latency_p95"]}, "errors": {"percent": r["error_rate"]},
                "memory": {"used_mb": r["memory"]}, "requests": {"per_second": r["requests"]}}

    @app.get("/{name}/logs.json")
    def logs(name: str):
        dev = {"orders": "APP-ORDERS", "billing": "APP-BILLING"}.get(name)
        if not dev:
            raise HTTPException(404)
        pull(dev)
        return plant.app_log[dev]

    return app


def control_app(plant: Plant) -> FastAPI:
    app = FastAPI(docs_url=None, openapi_url=None)

    def view(sc):
        began = plant.active.get(sc.id)
        return {"id": sc.id, "title": sc.title, "device": sc.device, "summary": sc.summary, "failure_after_s": sc.headline_at,
                "duration_s": sc.duration, "running": began is not None, "elapsed_s": round(time.time() - began) if began else None}

    @app.get("/scenarios")
    def scenarios():
        return [view(s) for s in SCENARIOS.values()]

    @app.post("/scenarios/{sid}/start")
    def start(sid: str):
        sc = SCENARIOS.get(sid)
        if not sc:
            raise HTTPException(404, "Unknown scenario.")
        if any(SCENARIOS[a].device == sc.device for a in plant.active):
            raise HTTPException(409, f"A scenario is already running on {sc.device}. Wait for it to finish or reset the simulator.")
        plant.active[sid] = time.time()
        return view(sc)

    @app.post("/reset")
    def reset():
        for sid in list(plant.active):
            plant.stop(sid)
        return {"ok": True}

    return app


async def serve_http(app: FastAPI, port: int):
    config = uvicorn.Config(app, host=HOST, port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.capture_signals = contextlib.nullcontext  # one Ctrl+C stops everything, not just this server
    await server.serve()


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("asyncua").setLevel(logging.ERROR)
    plant = Plant()
    log.info("starting: %s", PORTS)
    await asyncio.gather(plant.tick(), serve_opcua(plant), serve_mqtt(plant), serve_modbus(plant),
                         serve_http(services_app(plant), PORTS["http"]), serve_http(control_app(plant), PORTS["control"]))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except BaseException as exc:
        # Library threads can outlive a failed start and keep ports open, so leave immediately.
        log.error("simulator stopped: %s", exc)
        os._exit(1)
