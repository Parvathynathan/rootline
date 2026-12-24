"""Every connector against a real server speaking its protocol (the simulator, on its own ports)."""
import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from app.connectors import CONNECTORS, Binding, ConnectorError


def free_ports(n):
    socks = [socket.socket() for _ in range(n)]
    for s in socks:
        s.bind(("127.0.0.1", 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


@pytest.fixture(scope="module")
def plant():
    names = ("opcua", "mqtt", "modbus", "http", "control")
    ports = dict(zip(names, free_ports(5)))
    env = {**os.environ, **{f"SIM_{k.upper()}_PORT": str(v) for k, v in ports.items()}}
    p = subprocess.Popen([sys.executable, "-m", "simulator.plant"], cwd=Path(__file__).parent.parent, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                for k in names:
                    socket.create_connection(("127.0.0.1", ports[k]), 1).close()
                break
            except OSError:
                time.sleep(0.2)
        else:
            pytest.fail("simulator did not start")
        yield ports
    finally:
        p.terminate()
        p.wait(10)


def m(metric, **source):
    return {"metric": metric, "label": metric, "unit": "", "source": source}


CASES = {
    "opcua": (lambda p: {"endpoint": f"opc.tcp://127.0.0.1:{p['opcua']}", "event_type_node": "ns=2;i=1"},
              m("t", node_id="ns=2;s=M-204.WindingTemperature"), m("bad", node_id="ns=2;s=NOPE"), {"event_source": "M-204"}, (50, 70)),
    "mqtt": (lambda p: {"host": "127.0.0.1", "port": p["mqtt"], "discovery_topic": "plant/#"},
             m("f", key="flow"), None, {"telemetry_topic": "plant/cooling/p-117/telemetry", "events_topic": "plant/cooling/p-117/events"}, (105, 130)),
    "modbus": (lambda p: {"host": "127.0.0.1", "port": p["modbus"], "timeout_s": 2},
               m("p", address=0, kind="input", type="uint16", scale=0.01), m("bad", address=9000, kind="input", type="uint16"), {"unit_id": 1}, (6.5, 8.5)),
    "http": (lambda p: {"base_url": f"http://127.0.0.1:{p['http']}", "discovery_path": "/orders/metrics.json"},
             m("l", pointer="/latency/p95_ms"), m("bad", pointer="/nope"), {"path": "/orders/metrics.json", "events_path": "/orders/logs.json"}, (60, 130)),
}


@pytest.mark.parametrize("kind", CASES)
def test_reads_real_values_and_isolates_a_bad_point(plant, kind):
    cfg, good, bad, source, (lo, hi) = CASES[kind]

    async def go():
        c = CONNECTORS[kind](cfg(plant), {}, [Binding("d1", "D1", [x for x in (good, bad) if x], source)])
        await c.connect()
        try:
            for _ in range(20):
                samples = await c.read_telemetry()
                if samples:
                    break
                await asyncio.sleep(0.3)
            await c.health_check()
            return samples, c.drain_issues()
        finally:
            await c.disconnect()
    samples, issues = asyncio.run(go())
    assert samples and all(s.device_id == "d1" and s.metric == good["metric"] and lo < s.value < hi for s in samples)
    assert abs(samples[-1].ts_ms / 1000 - time.time()) < 5
    assert bool(issues) == bool(bad)


@pytest.mark.parametrize("kind", ["opcua", "mqtt", "http"])
def test_discovery(plant, kind):
    async def go():
        c = CONNECTORS[kind](CASES[kind][0](plant), {}, [])
        await c.connect()
        try:
            return await c.discover()
        finally:
            await c.disconnect()
    points = asyncio.run(go())
    assert len(points) >= 4 and all(p.source for p in points)


@pytest.mark.parametrize("kind", CASES)
def test_nothing_listening_is_an_explained_error(kind):
    cfg, good, _, source, _ = CASES[kind]
    dead = dict.fromkeys(("opcua", "mqtt", "modbus", "http"), free_ports(1)[0])

    async def go():
        c = CONNECTORS[kind](cfg(dead), {}, [Binding("d1", "D1", [good], source)])
        try:
            await asyncio.wait_for(c.connect(), 10)
            await c.read_telemetry()
            await c.health_check()
        finally:
            await c.disconnect()
    with pytest.raises(ConnectorError) as e:
        asyncio.run(go())
    assert len(str(e.value)) > 10


def test_mqtt_survives_malformed_payloads():
    cfg, good, _, source, _ = CASES["mqtt"]
    c = CONNECTORS["mqtt"](cfg({"mqtt": 1}), {}, [Binding("d1", "D1", [good], source)])
    topic = source["telemetry_topic"]
    for payload in (b"{not json", b"\xff\xfe", b"[]", b'{"flow": "abc"}', b'{"flow": 1e999}', b"", b'{"flow": 118.5}'):
        c.handle(topic, payload)
    samples = asyncio.run(c.read_telemetry())
    assert [s.value for s in samples] == [118.5] and c.drain_issues()


def test_no_connector_can_write_to_equipment():
    for c in CONNECTORS.values():
        assert c.capabilities.commands is False
        assert not [n for n in dir(c) if any(w in n.lower() for w in ("write", "command", "send", "publish"))]


def test_simulator_scenarios_can_be_reset(plant):
    base = f"http://127.0.0.1:{plant['control']}"
    assert httpx.post(f"{base}/scenarios/motor-thermal-trip/start", trust_env=False).status_code == 200
    assert httpx.post(f"{base}/reset", trust_env=False).status_code == 200
