import asyncio
import time
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.api import live
from app.db import session_scope
from app.models import AuthSession, Device
from app.services import insights


@pytest.fixture(autouse=True)
def fresh():
    insights._usual.clear()


def build(w, now):
    with session_scope() as s:
        return insights.build(s, w.org, now=now)


def normal(w, now, minutes=100, step=30, until=0):
    """A hundred minutes of ordinary running, with ripple."""
    for i, t in enumerate(range(-minutes * 60, until + 1, step)):
        r = (i % 5 - 2) / 2
        w.feed(now + timedelta(seconds=t), [("winding_temperature", 62 + r), ("vibration", 2.1 + r * 0.05), ("current", 41.5 + r * 0.4)])


def alive(now):
    from app.models import WorkerHeartbeat
    with session_scope() as s:
        s.merge(WorkerHeartbeat(id=1, beat_at=now, started_at=now))


def test_a_normal_machine_scores_100_and_the_feed_is_empty(world, now):
    alive(now)
    normal(world, now)
    r = build(world, now)
    m, = r["machines"]
    assert (m["score"], m["band"], m["reasons"], r["feed"]) == (100, "good", [], [])
    temp = next(x for x in m["readings"] if x["metric"] == "winding_temperature")
    assert 60 < temp["usual"]["low"] <= 62 <= temp["usual"]["high"] < 64 and temp["limit"]["value"] == 78 and temp["limit"]["used"] < 0.1


def test_unusual_readings_are_told_together_and_cost_points(world, now):
    alive(now)
    normal(world, now, until=-120)
    for t in range(-60, 1, 5):
        world.feed(now + timedelta(seconds=t), [("winding_temperature", 62), ("vibration", 3.4), ("current", 50)])
    r = build(world, now)
    f, = r["feed"]
    assert f["kind"] == "unusual" and "Vibration is 3.4 mm/s, above its usual 2.1 mm/s" in f["text"] and "50 A" in f["text"]
    m, = r["machines"]
    assert m["score"] == 100 - sum(x["points"] for x in m["reasons"]) and m["score"] < 85
    assert not world.client("viewer").get("/api/alerts").json()["items"], "describing must never raise an alert"


def test_a_new_machine_is_learning_not_unusual(world, now):
    alive(now)
    normal(world, now, minutes=15)
    m, = build(world, now)["machines"]
    assert m["learning"] and m["score"] == 100 and all(x["usual"] is None for x in m["readings"])


def test_an_incident_drives_the_score_and_recovery_shows_in_recent(world, now):
    alive(now)
    world.trip(now)
    r = build(world, now)
    m, = r["machines"]
    assert m["band"] == "act" and "incident" in m["reasons"][0]["text"] and r["feed"][0]["kind"] == "incident"
    assert any("opened" in x["text"] for x in r["recent"])
    assert [x["ts"] for x in r["recent"]] == sorted((x["ts"] for x in r["recent"]), reverse=True)


def test_silence_has_no_score(world, now):
    alive(now)
    normal(world, now - timedelta(minutes=5))
    m, = build(world, now)["machines"]
    assert m["score"] is None and m["band"] == "unknown" and m["status"] == "offline"


def test_other_organisations_see_nothing(world, now):
    from tests.conftest import World
    normal(world, now)
    other = World().client()
    body = other.get("/api/insights").json()
    assert world.dev not in str(body) and world.dev not in other.get("/api/insights/series").text
    assert world.client("viewer").get("/api/insights/series").json()["devices"][world.dev]["vibration"]


def test_changes_are_pushed_within_seconds_and_only_what_changed(world, now, monkeypatch):
    normal(world, now, minutes=5)

    async def go():
        q = live.hub.join(world.org)
        try:
            await asyncio.sleep(1.3)  # first look, nothing to compare with yet
            begun = time.monotonic()
            await asyncio.to_thread(world.feed, now + timedelta(seconds=5), [("vibration", 2.77)])
            msg = await asyncio.wait_for(q.get(), 5)
            assert world.dev in msg and "2.77" in msg and '"changed":[]' in msg
            assert time.monotonic() - begun < 3
            await asyncio.to_thread(world.trip, now + timedelta(seconds=10))
            seen = ""
            while "incidents" not in seen:
                seen += await asyncio.wait_for(q.get(), 5)
        finally:
            live.hub.leave(world.org, q)
        assert world.org not in live.hub.tasks and world.org not in live.hub.watchers
    asyncio.run(go())


def test_the_stream_needs_a_valid_session(world):
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/live").status_code == 401
    c = world.client("viewer")

    class R:
        cookies = dict(c.cookies)
    assert live._allowed(R, world.org) == world.org
    with session_scope() as s:
        for row in s.scalars(select(AuthSession).where(AuthSession.user_id == world.users["viewer"])):
            s.delete(row)
        assert s.get(Device, world.dev)
    with pytest.raises(Exception, match="Sign in"):
        live._allowed(R, world.org)
