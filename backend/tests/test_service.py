import io
from datetime import timedelta

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.db import session_scope
from app.models import AuditEntry, Delivery, Incident, Membership, Notification, NotificationChannel, NotificationRule, Organization, ServiceRequest, User
from app.services.service import run_service_desk

A = "/api/service"


def ask(c, **kw):
    r = c.post(f"{A}/requests", json={"title": "Loud noise from the motor", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def inbox(c):
    return [d["notification"] | {"read": bool(d["read_at"])} for d in c.get("/api/notifications").json()["items"]]


def detail(c, r):
    return c.get(f"{A}/requests/{r['id']}").json()


def picture(size=(3000, 1500), fmt="JPEG", **kw):
    b = io.BytesIO()
    Image.new("RGB", size, "red").save(b, fmt, **kw)
    return b.getvalue()


def tick(world, at):
    """Reminders sent to this organization. The work itself covers every organization in the test database."""
    count = select(func.count()).select_from(Notification).where(Notification.org_id == world.org, Notification.trigger == "service_reminder")
    with session_scope() as s:
        before = s.scalar(count)
        run_service_desk(s, at)
        return s.scalar(count) - before


def test_from_question_to_confirmed(world):
    op, eng, adm = (world.client(r) for r in ("operator", "engineer", "admin"))
    r = ask(op, text="It started this morning.", urgent=True, device_id=world.dev)
    assert r["ref"] == "REQ-1001" and r["status"] == "new" and r["notified"] == 2 and r["device"]["external_id"] == "M-1"
    for c in (eng, adm):  # both teams are told, without any routing rule for it
        n = inbox(c)[0]
        assert n["title"] == "Urgent: Operator asks for help (M-1)" and n["severity"] == "high" and n["link"] == f"/app/service/{r['id']}"
        assert c.get(f"{A}/summary").json() == {"attention": 1}
    assert not inbox(op) and op.get(f"{A}/summary").json() == {"attention": 0}

    assert eng.post(f"{A}/requests/{r['id']}/take", json={}).json()["assignee"]["name"] == "Engineer"
    late = adm.post(f"{A}/requests/{r['id']}/take", json={})
    assert late.status_code == 409 and late.json()["detail"] == "Engineer has just taken this request."
    assert inbox(op)[0]["title"] == f"Engineer is helping you: {r['ref']}" and adm.get(f"{A}/summary").json() == {"attention": 0}

    assert eng.post(f"{A}/requests/{r['id']}/messages", json={"text": "Does it stop at low speed?", "needs_answer": True}).json()["status"] == "waiting"
    assert op.get(f"{A}/summary").json() == {"attention": 1} and "needs an answer from you" in inbox(op)[0]["title"]
    assert len(inbox(op)) == 1, "several unread messages about one request stay one line"
    assert op.post(f"{A}/requests/{r['id']}/messages", json={"text": "Yes"}).json()["status"] == "in_progress"
    assert inbox(eng)[0]["title"] == f"Operator replied: {r['ref']}" and len(inbox(adm)) == 1, "a reply goes to the person helping"

    assert op.post(f"{A}/requests/{r['id']}/confirm").status_code == 409
    done = eng.post(f"{A}/requests/{r['id']}/solve", json={"solution": "Tightened the coupling."}).json()
    assert done["status"] == "solved" and done["awaiting_since"] is None
    assert eng.post(f"{A}/requests/{r['id']}/confirm").status_code == 403, "whoever solved it cannot also confirm it"
    back = op.post(f"{A}/requests/{r['id']}/reopen", json={"text": "The noise is back."}).json()
    assert back["status"] == "in_progress" and back["awaiting_since"] and inbox(eng)[0]["title"] == f"Not solved yet: {r['ref']}"
    eng.post(f"{A}/requests/{r['id']}/solve", json={"solution": "Replaced the coupling."})
    assert op.post(f"{A}/requests/{r['id']}/confirm").json()["status"] == "closed"
    assert op.post(f"{A}/requests/{r['id']}/messages", json={"text": "hello"}).status_code == 409

    d = detail(op, r)
    assert [m["text"] for m in d["messages"] if m["kind"] == "message"] == ["It started this morning.", "Does it stop at low speed?", "Yes", "The noise is back."]
    assert [m["from_team"] for m in d["messages"] if m["kind"] == "message"] == [False, True, False, False] and d["solution"] == "Replaced the coupling."
    op.post(f"{A}/requests/{r['id']}/read")
    assert all(n["read"] for n in inbox(op)) and not all(n["read"] for n in inbox(eng))
    with session_scope() as s:
        acts = set(s.scalars(select(AuditEntry.action).where(AuditEntry.org_id == world.org, AuditEntry.action.like("service.%"))))
    assert acts == {"service.opened", "service.taken", "service.solved", "service.reopened", "service.confirmed"}


def test_roles(world):
    view, op, eng, adm = (world.client(r) for r in ("viewer", "operator", "engineer", "admin"))
    assert view.post(f"{A}/requests", json={"title": "x"}).status_code == 403
    r = ask(op)
    u = f"{A}/requests/{r['id']}"
    assert view.get(u).status_code == 200 and view.post(f"{u}/messages", json={"text": "x"}).status_code == 403
    for c, path, body in ((op, "take", {}), (op, "solve", {"solution": "x"})):
        assert c.post(f"{u}/{path}", json=body).status_code == 403
    assert op.put(f"{u}/assignee", json={"user_id": world.users["engineer"]}).status_code == 403
    assert eng.put(f"{u}/assignee", json={"user_id": world.users["engineer"]}).status_code == 403
    assert adm.put(f"{u}/assignee", json={"user_id": world.users["operator"]}).status_code == 422
    assert adm.put(f"{u}/assignee", json={"user_id": world.users["engineer"]}).json()["assignee"]["name"] == "Engineer"
    assert inbox(eng)[0]["title"] == f"Admin asked you to help: {r['ref']}" and inbox(op)[0]["title"].startswith("Engineer is helping you")
    assert adm.post(f"{u}/take", json={"from_id": world.users["engineer"]}).json()["assignee"]["name"] == "Admin", "taking over on purpose is fine"
    for bad in ({"title": "  "}, {"title": "x" * 161}, {"title": "x", "kind": "order"}):
        assert op.post(f"{A}/requests", json=bad).status_code == 422
    assert op.post(f"{u}/messages", json={"text": " \x00 "}).status_code == 422


def test_another_organization_sees_nothing(world):
    from tests.conftest import World
    other = World()
    mine, theirs = world.client("operator"), other.client("admin")
    r = ask(mine)
    mine.post(f"{A}/requests/{r['id']}/photos", content=picture())
    mid = detail(mine, r)["messages"][-1]["id"]
    assert mine.get(f"{A}/photos/{mid}").status_code == 200 and theirs.get(f"{A}/photos/{mid}").status_code == 404
    u = f"{A}/requests/{r['id']}"
    assert theirs.get(u).status_code == 404 and theirs.get(f"{A}/requests").json()["total"] == 0 and not inbox(theirs)
    for path, body in (("messages", {"text": "x"}), ("take", {}), ("solve", {"solution": "x"}), ("reopen", {"text": "x"}), ("confirm", None), ("read", None)):
        assert theirs.post(f"{u}/{path}", json=body).status_code == 404
    assert theirs.post(f"{u}/photos", content=picture()).status_code == 404
    assert theirs.put(f"{u}/urgent", json={"urgent": True}).status_code == 404
    assert mine.post(f"{A}/requests", json={"title": "x", "device_id": other.dev}).status_code == 404


def test_reminders_go_to_the_owner_then_everyone_and_stop(world, now):
    op, eng, adm = (world.client(r) for r in ("operator", "engineer", "admin"))
    r = ask(op, urgent=True)
    calm = ask(op, title="How do I read this chart?", kind="question")
    n = lambda c: sum(x["title"].startswith("Still waiting") for x in inbox(c))  # noqa: E731
    assert tick(world, now + timedelta(minutes=4)) == 0
    assert tick(world, now + timedelta(minutes=6)) == 1 and tick(world, now + timedelta(minutes=7)) == 0 and (n(eng), n(adm), n(op)) == (1, 1, 0)
    eng.post(f"{A}/requests/{r['id']}/take", json={})  # taking is not answering: the clock starts again
    assert tick(world, now + timedelta(minutes=6)) == 1 and (n(eng), n(adm)) == (2, 1), "the owner is reminded first"
    assert tick(world, now + timedelta(minutes=12)) == 1 and (n(eng), n(adm)) == (3, 2), "then everyone"
    eng.post(f"{A}/requests/{r['id']}/messages", json={"text": "On my way"})
    assert tick(world, now + timedelta(minutes=29)) == 0
    assert [tick(world, now + timedelta(minutes=m)) for m in (31, 62, 93, 200, 999)] == [1, 1, 1, 0, 0], "it gives up after three"
    assert "Still waiting after 30 min" in [x for x in inbox(adm) if calm["ref"] in x["title"]][-1]["title"]
    adm.put("/api/settings", json={"auto_investigate": True, "auto_investigate_min_severity": "high", "retention_telemetry_days": 9, "retention_events_days": 9, "retention_audit_days": 90,
                                   "service_remind_urgent_min": 1, "service_remind_normal_min": 2})
    op.post(f"{A}/requests/{r['id']}/messages", json={"text": "Still here"})
    assert tick(world, now + timedelta(minutes=1, seconds=30)) == 1


def test_an_owner_who_left_does_not_swallow_messages(world, now):
    op, eng, adm = (world.client(r) for r in ("operator", "engineer", "admin"))
    r = ask(op)
    eng.post(f"{A}/requests/{r['id']}/take", json={})
    with session_scope() as s:
        s.get(User, world.users["engineer"]).is_active = False
    op.post(f"{A}/requests/{r['id']}/messages", json={"text": "Anyone?"})
    assert inbox(adm)[0]["title"].startswith("Operator replied")
    assert tick(world, now + timedelta(minutes=31)) == 1 and inbox(adm)[0]["title"].startswith("Still waiting")


def test_says_so_when_nobody_can_be_told(world):
    with session_scope() as s:
        for m in s.scalars(select(Membership).where(Membership.org_id == world.org, Membership.role.in_(["engineer", "admin"]))):
            m.notify_muted = True
    op = world.client("operator")
    r = ask(op)
    assert r["notified"] == 0 and "Nobody could be notified" in detail(op, r)["messages"][-1]["text"]


def test_engineers_can_ask_too(world):
    eng, adm = world.client("engineer"), world.client("admin")
    r = ask(eng)
    assert r["notified"] == 1 and eng.get(f"{A}/summary").json() == {"attention": 0}
    eng.post(f"{A}/requests/{r['id']}/messages", json={"text": "More detail"})
    assert detail(eng, r)["status"] == "new" and not detail(eng, r)["on_team"], "asking does not take the request"
    out = adm.post(f"{A}/requests/{r['id']}/messages", json={"text": "Try this"}).json()
    assert out["assignee"]["name"] == "Admin" and out["status"] == "in_progress", "the first answer takes it"


def test_outside_channels_follow_the_routing_rules(world):
    with session_scope() as s:
        c = NotificationChannel(org_id=world.org, name="Hook", kind="webhook", config={"url": "https://example.com/x"})
        s.add(c)
        s.flush()
        rule = dict(org_id=world.org, min_severity="warning", triggers=["service_request"], channel_ids=[c.id], roles=[])
        s.add_all([NotificationRule(name="Help", **rule), NotificationRule(name="Other site", **rule | {"roles": ["operator"]}, site_id=world.site)])
    op = world.client("operator")
    ask(op)
    sent = lambda: s.scalar(select(func.count()).select_from(Delivery).where(Delivery.org_id == world.org, Delivery.channel == "webhook"))  # noqa: E731
    with session_scope() as s:
        assert sent() == 1 and s.scalar(select(Notification.rule_name).where(Notification.org_id == world.org)) == "Help"
    ask(op, device_id=world.dev)
    with session_scope() as s:
        assert sent() == 2 and s.scalar(select(func.count()).select_from(Delivery).where(Delivery.user_id == world.users["operator"])) == 1


def test_photos_are_made_new(world):
    op = world.client("operator")
    r = ask(op)
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "SecretPhone"  # turned sideways, with a maker's name
    exif.get_ifd(0x8825)[1] = "N"
    u = f"{A}/requests/{r['id']}/photos"
    assert op.post(u, content=picture(exif=exif)).status_code == 201
    clear = io.BytesIO()
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(clear, "PNG")
    assert op.post(u, content=clear.getvalue()).status_code == 201
    a, b = [op.get(f"{A}/photos/{m['id']}") for m in detail(op, r)["messages"] if m["kind"] == "photo"]
    im = Image.open(io.BytesIO(a.content))
    assert a.headers["content-type"] == "image/jpeg" and im.size == (1000, 2000) and not im.getexif() and b"SecretPhone" not in a.content
    assert Image.open(io.BytesIO(b.content)).getpixel((5, 5)) == (255, 255, 255)
    for bad in (b"", b"not a photo", b"<svg xmlns='http://www.w3.org/2000/svg'/>", picture()[:3000], picture(fmt="GIF")):
        got = op.post(u, content=bad)
        assert got.status_code == 422 and "photo" in got.json()["detail"]
    assert op.post(u, content=b"x" * (15 * 1024 * 1024 + 1)).status_code == 413
    assert op.post(u, content=picture((9000, 7000), "PNG")).json()["detail"].startswith("This photo is too large")


def test_from_an_incident(world, now):
    world.trip(now)
    with session_scope() as s:
        iid = s.scalar(select(Incident.id).where(Incident.org_id == world.org))
    op = world.client("operator")
    r = ask(op, incident_id=iid)
    assert r["device"]["external_id"] == "M-1" and detail(op, r)["incident"]["ref"] == "INC-1001"


def test_lists_and_search(world):
    op, eng = world.client("operator"), world.client("engineer")
    a, b, c = ask(op, title="Alpha"), ask(op, title="Beta", urgent=True, device_id=world.dev), ask(eng, title="Gamma")
    eng.post(f"{A}/requests/{a['id']}/messages", json={"text": "Check the strainer"})
    get = lambda c, **p: [x["title"] for x in c.get(f"{A}/requests", params=p).json()["items"]]  # noqa: E731
    assert get(op) == ["Beta", "Gamma", "Alpha"] and get(op, who="opened") == ["Beta", "Alpha"] and get(eng, who="assigned") == ["Alpha"]
    assert get(op, q="STRAINER") == ["Alpha"] and get(op, device_id=world.dev) == ["Beta"] and get(op, status="waiting") == []
    assert get(op, site_id=world.site) == ["Beta", "Gamma", "Alpha"] and get(op, site_id="other") == ["Gamma", "Alpha"]
    assert op.get("/api/search", params={"q": "gamm"}).json()[0]["link"] == f"/app/service/{c['id']}"


def test_urgency_can_change(world):
    op, eng = world.client("operator"), world.client("engineer")
    r = ask(op)
    assert op.put(f"{A}/requests/{r['id']}/urgent", json={"urgent": True}).json()["urgent"] and inbox(eng)[0]["title"] == f"Now urgent: {r['ref']}"
    op.put(f"{A}/requests/{r['id']}/urgent", json={"urgent": False})
    assert len(inbox(eng)) == 2


def test_solved_requests_close_after_a_week(world, now):
    op, eng = world.client("operator"), world.client("engineer")
    r = ask(op)
    eng.post(f"{A}/requests/{r['id']}/solve", json={"solution": "Done"})
    tick(world, now + timedelta(days=6))
    assert detail(op, r)["status"] == "solved"
    tick(world, now + timedelta(days=7, minutes=1))
    assert detail(op, r)["status"] == "closed"


def test_deleting_the_device_keeps_the_request(world):
    op, adm = world.client("operator"), world.client("admin")
    r = ask(op, device_id=world.dev)
    assert adm.delete(f"/api/devices/{world.dev}").status_code == 204
    assert detail(op, r)["device"] is None


@pytest.mark.parametrize("key", ["service_remind_urgent_min", "service_remind_normal_min"])
def test_settings_have_defaults(world, key):
    assert world.client("viewer").get("/api/settings").json()[key] in (5, 30)
    with session_scope() as s:
        assert key not in s.get(Organization, world.org).settings
        assert s.scalar(select(func.count()).select_from(ServiceRequest).where(ServiceRequest.org_id == world.org)) == 0
