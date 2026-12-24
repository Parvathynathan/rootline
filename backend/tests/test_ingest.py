import math
import uuid
from datetime import timedelta

from sqlalchemy import func, select

from app.db import session_scope
from app.main import app
from app.models import Device, Event, Integration, TelemetrySample
from fastapi.testclient import TestClient


def post(w, token=None, **body):
    return TestClient(app).post("/api/ingest", json={"batch_id": uuid.uuid4().hex, **body}, headers={"Authorization": f"Bearer {token or w.token}"})


def count(model, w):
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(model).where(model.device_id == w.dev))


def test_replayed_batch_is_stored_once(world, now):
    body = {"batch_id": uuid.uuid4().hex, "samples": [{"device": "M-1", "metric": "vibration", "ts": now.isoformat(), "value": 2.0}],
            "events": [{"device": "M-1", "ts": now.isoformat(), "severity": "error", "message": "x"}]}
    assert post(world, **body).json()["accepted_samples"] == 1
    assert post(world, **body).json()["duplicate"] is True
    assert (count(TelemetrySample, world), count(Event, world)) == (1, 1)


def test_bad_readings_are_rejected_and_good_ones_kept(world, now):
    ts = now.isoformat()
    r = post(world, samples=[
        {"device": "M-1", "metric": "vibration", "ts": ts, "value": 2.0},
        {"device": "M-1", "metric": "vibration", "ts": ts, "value": "not a number"},
        {"device": "M-1", "metric": "vibration", "ts": "yesterday-ish", "value": 1},
        {"device": "M-1", "metric": "vibration", "ts": (now + timedelta(hours=1)).isoformat(), "value": 1},
        {"device": "M-1", "metric": "undeclared", "ts": ts, "value": 1},
        {"device": "NOPE", "metric": "vibration", "ts": ts, "value": 1}]).json()
    assert (r["accepted_samples"], r["rejected"], len(r["issues"])) == (1, 5, 5)
    with session_scope() as s:
        assert s.get(Integration, world.gw).stats["rejected"] == 5
        assert s.scalar(select(Event).where(Event.org_id == world.org, Event.code == "READ_ISSUE"))


def test_non_finite_values_never_reach_storage(world, now):
    out = world.feed(now, [("vibration", math.nan), ("vibration", math.inf), ("vibration", 1.0)])
    assert (out["accepted_samples"], out["rejected"]) == (1, 2)


def test_hostile_text_does_not_break_the_batch(world, now):
    nasty = "bad\x00byte \ud800 <script>alert(1)</script>"
    with session_scope() as s:
        from app.connectors.base import RawEvent
        from app.services.ingest import ingest
        ingest(s, s.get(Integration, world.gw), [], [RawEvent(world.dev, now, "error", "log" * 20, "C" * 500, nasty, {"line": nasty, "path": "C:\\u0000x", "ok": "é😀"}, "r" * 900)], [], now)
    with session_scope() as s:
        e = s.scalar(select(Event).where(Event.device_id == world.dev))
        assert "\x00" not in e.message and "<script>" in e.message
        assert e.raw["path"] == "C:\\u0000x" and e.raw["ok"] == "é😀" and "\x00" not in e.raw["line"]
        assert len(e.code) == 80 and len(e.correlation_id) == 120


def test_late_data_does_not_replace_the_latest_value(world, now):
    world.feed(now, [("vibration", 3.0)])
    world.feed(now - timedelta(minutes=10), [("vibration", 9.0)])
    with session_scope() as s:
        d = s.get(Device, world.dev)
        assert d.last_values["vibration"]["v"] == 3.0 and abs((d.last_seen_at - now).total_seconds()) < 1


def test_unknown_token_and_disabled_gateway(world):
    assert post(world, token="wrong").status_code == 401
    with session_scope() as s:
        s.get(Integration, world.gw).enabled = False
    assert post(world).status_code == 403


def test_gateway_cannot_write_to_another_organisation(world, now):
    from tests.conftest import World
    other = World()
    with session_scope() as s:
        s.get(Device, other.dev).external_id = "ONLY-THERE"
    r = post(world, samples=[{"device": "ONLY-THERE", "metric": "vibration", "ts": now.isoformat(), "value": 1}]).json()
    assert r["accepted_samples"] == 0 and count(TelemetrySample, other) == 0
    assert world.feed(now, [("vibration", 1.0)], dev=other.dev)["accepted_samples"] == 0
