"""Collector behaviour when storage or the source fails, and the gateway's buffer."""
import asyncio
from collections import deque

import httpx
from sqlalchemy.exc import DataError, OperationalError

from app.connectors.base import Sample
from app.services import collector
from edge import gateway


def test_readings_are_held_during_an_outage_and_written_in_order(monkeypatch):
    up, wrote = [False], []

    def store(iid, samples, events, issues):
        if not up[0]:
            raise OperationalError("insert", {}, Exception("server closed the connection"))
        wrote.extend(x.value for x in samples)
    monkeypatch.setattr(collector, "_store", store)
    held = deque(([Sample("d", "m", i, i)], [], []) for i in range(5))
    assert asyncio.run(collector._flush("i", held)) is False and len(held) == 5
    up[0] = True
    assert asyncio.run(collector._flush("i", held)) is True and wrote == [0, 1, 2, 3, 4]


def test_a_batch_the_database_refuses_does_not_block_the_next(monkeypatch):
    wrote = []

    def store(iid, samples, events, issues):
        if samples[0].value == 1:
            raise DataError("insert", {}, Exception("bad value"))
        wrote.append(samples[0].value)
    monkeypatch.setattr(collector, "_store", store)
    held = deque(([Sample("d", "m", i, i)], [], []) for i in range(3))
    assert asyncio.run(collector._flush("i", held)) is True and wrote == [0, 2]


def test_held_records_are_capped_oldest_first(monkeypatch):
    def store(*a):
        raise OperationalError("insert", {}, Exception("down"))
    monkeypatch.setattr(collector, "_store", store)
    monkeypatch.setattr(collector, "MAX_HELD", 10)
    held = deque(([Sample("d", "m", i, i)], [], []) for i in range(25))
    asyncio.run(collector._flush("i", held))
    assert [b[0][0].value for b in held] == list(range(15, 25))


def test_gateway_keeps_rows_until_confirmed_and_reuses_the_batch_id(tmp_path):
    b = gateway.Buffer(str(tmp_path / "b.db"))
    b.add("sample", [{"n": i} for i in range(3)])
    first, body = b.next_batch()
    b.add("sample", [{"n": 99}])
    reopened = gateway.Buffer(str(tmp_path / "b.db"))  # as after a crash
    again, body2 = reopened.next_batch()
    assert again == first and body2 == body and reopened.size() == 4
    reopened.confirm(first)
    assert reopened.next_batch()[1]["samples"] == [{"n": 99}]


def test_gateway_sends_again_after_a_lost_reply(tmp_path, monkeypatch):
    seen, sleep = [], asyncio.sleep

    def handler(req):
        import json
        seen.append(json.loads(req.content)["batch_id"])
        if len(seen) < 3:
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200, json={"issues": []})
    real = httpx.AsyncClient
    monkeypatch.setattr(gateway.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(gateway.asyncio, "sleep", lambda s: sleep(0))
    b = gateway.Buffer(str(tmp_path / "b.db"))
    b.add("sample", [{"n": 1}])

    async def go():
        t = asyncio.create_task(gateway.send("http://x", "t", b, 1))
        while b.size():
            await sleep(0.01)
        t.cancel()
    asyncio.run(asyncio.wait_for(go(), 5))
    assert len(seen) == 3 and len(set(seen)) == 1


def test_log_tail_handles_partial_lines_and_rotation(tmp_path):
    p = tmp_path / "a.log"
    p.write_text("old\n")
    t = gateway.LogTail(str(p))
    assert t.read() == []
    with p.open("a") as f:
        f.write("ERROR one\nhalf")
    assert t.read() == ["ERROR one"]
    p.rename(tmp_path / "a.1")
    p.write_text("fresh\n")
    assert t.read() == ["fresh"]
    p.unlink()
    assert t.read() == []
