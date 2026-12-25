import json

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import Delivery, NotificationChannel, NotificationRule
from app.services import notify

TOKEN = "EAAtest-token-1"
FORM = {"name": "Night shift", "kind": "whatsapp", "phone_number_id": "106540352242922", "access_token": TOKEN, "template": "machine_alert",
        "language": "en", "numbers": ["+91 98765 43210", "+91-98765-43210", "+44 (20) 7946 0000"], "consent": True}
OK = json.dumps({"messaging_product": "whatsapp", "messages": [{"id": "wamid.X1", "message_status": "accepted"}]}).encode()


@pytest.fixture
def meta(http_server, settings):
    http_server.reply = lambda p, b: (200, OK)
    settings(whatsapp_api_url=http_server.url + "/v26.0")
    return http_server


def refuse(code, status=400, **more):
    return lambda p, b: (status, json.dumps({"error": {"message": "Meta text", "code": code, **more}}).encode())


def ready(world, **change):
    r = world.client().post("/api/channels", json={**FORM, **change})
    assert r.status_code == 201, r.text
    with session_scope() as s:
        s.scalar(select(NotificationRule).where(NotificationRule.org_id == world.org)).channel_ids = [r.json()["id"]]
    return r.json()["id"]


def rows(world):
    with session_scope() as s:
        out = s.scalars(select(Delivery).where(Delivery.org_id == world.org, Delivery.channel == "whatsapp").order_by(Delivery.target)).all()
        s.expunge_all()
        return out


def send(world, at):
    with session_scope() as s:
        for d in rows(world):
            notify.attempt(s, s.get(Delivery, d.id), at)


def test_an_incident_reaches_each_number_once_in_the_approved_format(world, now, meta):
    ready(world)
    world.trip(now)
    send(world, now)
    assert [d.target for d in rows(world)] == ["+442079460000", "+919876543210"]  # the repeated number was dropped
    assert all(d.status == "delivered" and "wamid.X1" in d.detail for d in rows(world))
    req = meta.seen[1]
    body = json.loads(req.body)
    assert req.path == "/v26.0/106540352242922/messages" and req.headers["Authorization"] == f"Bearer {TOKEN}"
    assert (body["messaging_product"], body["to"], body["type"]) == ("whatsapp", "919876543210", "template")
    assert body["template"]["name"] == "machine_alert" and body["template"]["language"] == {"code": "en"}
    [part] = body["template"]["components"]
    assert part["type"] == "body" and len(part["parameters"]) == notify.WHATSAPP_TEMPLATE.count("{{") == 3
    assert part["parameters"][0]["text"] in ("Info", "Warning", "High", "Critical")


def test_values_never_break_metas_rules():
    n = notify.Notification(severity="high", title="a\n\tb      c", body="")
    assert notify.whatsapp_values(n) == ["High", "a b c", "-"]
    n.body = "x" * 5000
    assert len(notify.whatsapp_values(n)[2]) == 500
    assert not notify.WHATSAPP_TEMPLATE.startswith("{{") and not notify.WHATSAPP_TEMPLATE.endswith("}}")


@pytest.mark.parametrize("reply,status", [
    (refuse(130429), "retrying"), (refuse(131056), "retrying"), (refuse(9999, is_transient=True), "retrying"), (lambda p, b: (502, b"<html>"), "retrying"),
    (refuse(190, 401), "failed"), (refuse(132001, 404), "failed"), (refuse(131042), "failed"), (lambda p, b: (200, b"[]"), "failed"),
    (lambda p, b: (200, b'{"messages":[{"id":"a","message_status":"paused"}]}'), "failed")])
def test_only_temporary_problems_are_retried(world, now, meta, reply, status):
    ready(world, numbers=["+919876543210"])
    world.trip(now)
    meta.reply = reply
    send(world, now)
    [d] = rows(world)
    assert d.status == status and d.delivered_at is None and TOKEN not in d.detail


def test_an_expired_token_says_what_to_do_and_can_be_replaced_without_losing_rules(world, now, meta):
    cid, c = ready(world, numbers=["+919876543210"]), world.client()
    world.trip(now)
    meta.reply = refuse(190, 401)
    send(world, now)
    [d] = rows(world)
    assert "paste a new one" in d.detail
    assert c.put(f"/api/channels/{cid}", json={**FORM, "access_token": "EAAnew"}).status_code == 200
    meta.reply = lambda p, b: (200, OK)
    assert c.post(f"/api/deliveries/{d.id}/retry").status_code < 300
    send(world, now)
    assert rows(world)[0].status == "delivered" and meta.seen[-1].headers["Authorization"] == "Bearer EAAnew"
    assert cid in str(c.get("/api/notification-rules").json())


def test_editing_keeps_the_token_unless_a_new_one_is_given(world, meta):
    cid, c = ready(world), world.client()
    assert c.put(f"/api/channels/{cid}", json={**FORM, "name": "Days", "access_token": ""}).status_code == 200
    assert c.post(f"/api/channels/{cid}/test").json()["ok"] and meta.seen[-1].headers["Authorization"] == f"Bearer {TOKEN}"
    assert c.put(f"/api/channels/{cid}", json={"name": "x", "kind": "webhook", "url": "http://10.0.0.1"}).status_code == 422


def test_the_test_message_reports_each_refusal(world, meta):
    cid = ready(world)
    meta.reply = lambda p, b: refuse(131030)(p, b) if b"9198" in b else (200, OK)
    r = world.client().post(f"/api/channels/{cid}/test").json()
    assert not r["ok"] and "1 of 2 refused" in r["detail"] and "test list" in r["detail"]


@pytest.mark.parametrize("change,says", [
    ({"numbers": ["9876543210"]}, "country code"), ({"numbers": []}, "at least one"), ({"consent": False}, "agreed"), ({"access_token": ""}, "access token"),
    ({"access_token": "a\nb"}, "Copy it again"), ({"phone_number_id": "+91 98765"}, "API Setup"), ({"phone_number_id": "1/../me"}, "API Setup"), ({"template": "Machine Alert"}, "small letters")])
def test_mistakes_are_explained(world, change, says):
    r = world.client().post("/api/channels", json={**FORM, **change})
    assert r.status_code == 422 and says in r.json()["detail"]


def test_token_and_phone_numbers_stay_private(world, now, meta):
    cid = ready(world)
    world.trip(now)
    send(world, now)
    admin, viewer = world.client(), world.client("viewer")
    assert "+919876543210" in admin.get("/api/channels").text
    for page in ("/api/channels", "/api/deliveries"):
        assert "919876543210" not in viewer.get(page).text and "+91•••••3210" in viewer.get(page).text
    assert TOKEN not in admin.get("/api/channels").text + admin.get("/api/audit").text
    with session_scope() as s:
        assert TOKEN not in s.get(NotificationChannel, cid).secret_enc
    for who in ("viewer", "operator", "engineer"):
        assert world.client(who).put(f"/api/channels/{cid}", json=FORM).status_code == 403
    assert type(world)().client().put(f"/api/channels/{cid}", json=FORM).status_code == 404
