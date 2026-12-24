"""The simulated plant, as a pure function of time.

Readings are deterministic: the same device, metric and second always give the same value. The
live simulator and the history seeder both use this, so there is one documented scenario set.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field


def _noise(key: str, t: float) -> float:
    h = hashlib.blake2b(f"{key}:{int(t)}".encode(), digest_size=4).digest()
    return int.from_bytes(h) / 2**31 - 1


def _wave(key: str, t: float, base: float, swing: float, jitter: float) -> float:
    phase = _noise(key, 0) * math.pi
    slow = math.sin(2 * math.pi * t / 5400 + phase) * 0.6 + math.sin(2 * math.pi * t / 1130 + phase * 2) * 0.4
    return base + swing * slow + jitter * _noise(key, t)


# device -> metric -> (normal, slow swing, jitter)
NORMAL: dict[str, dict[str, tuple[float, float, float]]] = {
    "M-204": {"winding_temperature": (62, 1.6, 0.3), "vibration": (2.1, 0.12, 0.06), "current": (41.5, 0.7, 0.3), "speed": (1480, 3, 1.5), "running": (1, 0, 0)},
    "M-205": {"winding_temperature": (58, 1.4, 0.3), "vibration": (1.8, 0.1, 0.05), "current": (38.2, 0.6, 0.3), "speed": (1482, 3, 1.5), "running": (1, 0, 0)},
    "P-117": {"flow": (118, 2.0, 0.8), "discharge_pressure": (5.2, 0.08, 0.03), "vibration": (2.4, 0.12, 0.07), "current": (22.4, 0.4, 0.2)},
    "P-118": {"flow": (96, 1.8, 0.7), "discharge_pressure": (4.9, 0.07, 0.03), "vibration": (2.0, 0.1, 0.06), "current": (19.8, 0.4, 0.2)},
    "C-301": {"discharge_pressure": (7.4, 0.15, 0.04), "oil_temperature": (74, 2.0, 0.3), "load": (68, 6, 1.0)},
    "APP-ORDERS": {"latency_p95": (92, 9, 4), "error_rate": (0.3, 0.1, 0.08), "memory": (640, 25, 6), "requests": (210, 45, 8)},
    "APP-BILLING": {"latency_p95": (138, 12, 5), "error_rate": (0.2, 0.08, 0.06), "memory": (512, 20, 5), "requests": (74, 16, 4)},
}


@dataclass
class SimEvent:
    at: float  # seconds after the scenario starts
    severity: str
    code: str
    message: str
    type: str = "alarm"
    raw: dict = field(default_factory=dict)


@dataclass
class Scenario:
    id: str
    title: str
    device: str
    summary: str
    headline_at: float  # when the main failure happens
    duration: float
    events: list[SimEvent] = field(default_factory=list)
    silent: tuple[float, float] | None = None  # no answer from the device between these times
    bad_payload: tuple[float, float] | None = None
    http_503: tuple[float, float] | None = None


SCENARIOS: dict[str, Scenario] = {s.id: s for s in [
    Scenario("motor-thermal-trip", "Motor M-204 thermal trip", "M-204",
             "Vibration and current climb, the winding overheats, and the PLC trips the motor.", 95, 420, [
                 SimEvent(55, "warning", "VIB_ADVISORY", "Vibration above advisory level on drive-end bearing"),
                 SimEvent(95, "critical", "THERMAL_TRIP", "Winding temperature reached the 85 °C trip limit"),
                 SimEvent(96, "warning", "DRIVE_STOPPED", "Drive stopped by protection relay"),
                 SimEvent(415, "info", "DRIVE_STARTED", "Drive restarted", "state")]),
    Scenario("pump-suction-loss", "Pump P-117 loses suction", "P-117",
             "The suction strainer clogs, flow and pressure fall, and the pump cavitates.", 80, 360, [
                 SimEvent(30, "warning", "STRAINER_DP_HIGH", "Suction strainer differential pressure high"),
                 SimEvent(80, "critical", "CAVITATION", "Cavitation detected at pump inlet"),
                 SimEvent(355, "info", "STRAINER_CLEARED", "Suction strainer changed over", "state")]),
    Scenario("app-memory-exhaustion", "Order service runs out of memory", "APP-ORDERS",
             "Memory grows until requests time out, the process is killed, and the service returns 503.", 90, 240, [
                 SimEvent(35, "warning", "GC_PAUSE", "GC pause of 840 ms exceeded threshold", "log"),
                 *[SimEvent(55 + 5 * i, "error", "REQ_TIMEOUT", f"Request timeout after 5000 ms on POST /orders (worker {i + 1})", "error") for i in range(6)],
                 SimEvent(90, "critical", "OOM_KILLED", "Out of memory: process 4127 killed at 2048 MB limit", "error"),
                 SimEvent(130, "info", "SERVICE_RESTART", "order-service restarted by supervisor", "state")],
             http_503=(90, 130)),
    Scenario("compressor-comms-loss", "Compressor C-301 stops answering", "C-301",
             "The Modbus unit stops responding while the rest of the network stays up.", 0, 240, silent=(0, 240)),
    Scenario("compressor-cooler-fouling", "Compressor C-301 slowly overheats", "C-301",
             "The oil cooler clogs. Oil temperature creeps up for several minutes with no alarm from the machine itself.", 410, 620),
    Scenario("pump-bad-payload", "Pump P-118 sends malformed data", "P-118",
             "The gateway publishes invalid JSON for a minute. Readings are rejected and logged.", 0, 60, bad_payload=(0, 60)),
]}


def _ramp(e: float, a: float, b: float) -> float:
    """0 before a, 1 after b, smooth in between."""
    x = min(1.0, max(0.0, (e - a) / (b - a)))
    return x * x * (3 - 2 * x)


def value(device: str, metric: str, t: float, active: dict[str, float] | None = None) -> float:
    """Reading at unix time t. `active` maps scenario id to its start time."""
    v = _wave(f"{device}.{metric}", t, *NORMAL[device][metric])
    for sid, began in (active or {}).items():
        sc, e = SCENARIOS[sid], t - began
        if sc.device != device or not 0 <= e <= sc.duration:
            continue
        if sid == "motor-thermal-trip":
            tripped = 95 <= e < 415
            heat = _ramp(e, 10, 95) * 23.6 if e < 95 else 23.6 * math.exp(-(e - 95) / 260)
            if metric == "winding_temperature":
                v += heat
            elif metric == "vibration":
                v = 0.05 + abs(_noise("still", t)) * 0.03 if tripped else v + _ramp(e, 5, 85) * 4.9 * (e < 95)
            elif metric == "current":
                v = 0.0 if tripped else v + _ramp(e, 5, 80) * 6.4 * (e < 95)
            elif metric == "speed":
                v = 0.0 if e >= 100 and tripped else (v * (1 - (e - 95) / 5) if tripped else v - _ramp(e, 30, 90) * 14 * (e < 95))
            elif metric == "running":
                v = 0.0 if tripped else 1.0
        elif sid == "pump-suction-loss":
            k = _ramp(e, 10, 85) * (1 - _ramp(e, 330, 355))
            v += {"flow": -56, "discharge_pressure": -2.3, "vibration": 4.6, "current": -4.0}[metric] * k
        elif sid == "compressor-cooler-fouling" and metric == "oil_temperature":
            v += 26 * min(1.0, e / 480) * (1 - _ramp(e, 560, 620))
        elif sid == "app-memory-exhaustion":
            k = _ramp(e, 0, 90) if e < 90 else 0
            v += {"memory": 1380, "latency_p95": 1450, "error_rate": 17, "requests": -70}[metric] * (k if metric == "memory" else k * k)
    return round(max(0.0, v), 3)
