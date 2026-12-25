from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.ai.investigator import run_investigation
from app.db import session_scope
from app.main import app
from app.models import AuthSession, Investigation, User
from tests.conftest import PASSWORD, World


def incident(c):
    return c.get("/api/incidents").json()["items"][0]["id"]


def test_everything_needs_a_session(world):
    paths = [r for r in app.openapi()["paths"].items() if r[0] not in ("/api/meta", "/api/setup", "/api/health", "/api/auth/login", "/api/auth/logout", "/api/ingest")]
    c, checked = TestClient(app, headers={"X-Org-Id": world.org}), 0
    for path, ops in paths:
        for method in ops:
            r = c.request(method, path.replace("{", "").replace("}", ""), json={})
            assert r.status_code == 401, (method, path, r.status_code)
            checked += 1
    assert checked > 60


def test_other_organisations_look_empty_and_their_ids_do_not_exist(world, now):
    other = World()
    other.trip(now)
    with session_scope() as s:
        run_investigation(s.scalar(select(Investigation.id).where(Investigation.device_id == other.dev)))
    mine, theirs = world.client(), other.client()
    ids = {p: theirs.get(f"/api/{p}").json() for p in ("devices", "incidents", "events", "investigations", "reports", "integrations", "rules", "alerts", "sites")}
    for p, body in ids.items():
        rows = body["items"] if isinstance(body, dict) else body
        assert rows, p
        listed = mine.get(f"/api/{p}").json()
        listed = listed["items"] if isinstance(listed, dict) else listed
        assert not {r["id"] for r in rows} & {r["id"] for r in listed}, p
        if p not in ("rules", "alerts", "sites"):
            assert mine.get(f"/api/{p}/{rows[0]['id']}").status_code == 404, p
    inc = ids["incidents"]["items"][0]["id"]
    for verb in ("acknowledge", "reopen", "report"):
        assert mine.post(f"/api/incidents/{inc}/{verb}", json={}).status_code == 404
    assert mine.patch(f"/api/devices/{other.dev}", json={"name": "Hijack"}).status_code == 404
    assert mine.delete(f"/api/integrations/{other.gw}").status_code == 404
    assert mine.get(f"/api/reports/{ids['reports']['items'][0]['id']}/pdf").status_code == 404
    # A signed-in user cannot switch into an organisation they do not belong to.
    assert mine.get("/api/devices", headers={"X-Org-Id": other.org}).status_code in (403, 404)
    # Nor attach a device to its site or integration.
    body = {"external_id": "X-1", "name": "X", "device_type": "motor", "site_id": other.site, "integration_id": other.gw}
    assert mine.post("/api/devices", json=body).status_code in (404, 422)


@pytest.mark.parametrize("role,ack,device,member", [("viewer", 403, 403, 403), ("operator", 200, 403, 403), ("engineer", 200, 201, 403), ("admin", 200, 201, 201)])
def test_roles(world, now, role, ack, device, member):
    world.trip(now)
    c = world.client(role)
    assert c.post(f"/api/incidents/{incident(c)}/acknowledge").status_code == ack
    r = c.post("/api/devices", json={"external_id": f"N-{role}", "name": "N", "device_type": "pump", "site_id": world.site, "integration_id": world.gw})
    assert r.status_code == device, r.text
    r = c.post("/api/members", json={"email": f"new-{world.org[:8]}@example.com", "name": "New", "role": "viewer", "password": "long-enough-password"})
    assert r.status_code == member, r.text


def test_acknowledge_resolve_and_audit(world, now):
    world.trip(now)
    c = world.client("operator")
    i = incident(c)
    assert c.post(f"/api/incidents/{i}/acknowledge").status_code == 200
    d = c.get(f"/api/incidents/{i}").json()
    assert d["status"] == "acknowledged" and d["acknowledged_at"]
    assert c.post(f"/api/incidents/{i}/resolve", json={"verification": "verified", "confirmed_cause": "", "note": ""}).status_code == 422
    r = c.post(f"/api/incidents/{i}/resolve", json={"verification": "verified", "confirmed_cause": "Seized idler", "note": "Replaced"})
    assert r.status_code == 200, r.text
    d = c.get(f"/api/incidents/{i}").json()
    assert d["status"] == "resolved" and d["confirmed_cause"] == "Seized idler"
    actions = [a["action"] for a in world.client().get("/api/audit").json()["items"]]
    assert {"incident.acknowledged", "incident.resolved"} <= set(actions)


def test_lockout_after_repeated_failures(world):
    c = TestClient(app)
    codes = [c.post("/api/auth/login", json={"email": world.emails["viewer"], "password": "wrong"}).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429
    assert c.post("/api/auth/login", json={"email": world.emails["viewer"], "password": PASSWORD}).status_code == 429


def test_disabled_expired_and_logged_out_sessions(world, now):
    a, b, c = world.client("viewer"), world.client("operator"), world.client("engineer")
    with session_scope() as s:
        s.get(User, world.users["viewer"]).is_active = False
        for x in s.scalars(select(AuthSession).where(AuthSession.user_id == world.users["operator"])):
            x.expires_at = now - timedelta(seconds=1)
    token = c.cookies["rl_session"]
    c.post("/api/auth/logout")
    c.cookies.set("rl_session", token)
    assert [x.get("/api/devices").status_code for x in (a, b, c)] == [401, 401, 401]


def test_report_pdf(world, now):
    world.trip(now)
    with session_scope() as s:
        run_investigation(s.scalar(select(Investigation.id).where(Investigation.device_id == world.dev)))
    c = world.client("viewer")
    rid = c.get("/api/reports").json()["items"][0]["id"]
    r = c.get(f"/api/reports/{rid}/pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-" and len(r.content) > 5000


def test_secrets_never_come_back(world):
    c = world.client()
    r = c.post("/api/integrations", json={"name": "Broker", "connector_type": "mqtt", "config": {"host": "10.0.0.9"}, "secrets": {"password": "hunter2-secret"}})
    assert r.status_code == 201, r.text
    assert "hunter2-secret" not in r.text + c.get("/api/integrations").text + c.get(f"/api/integrations/{r.json()['id']}").text + c.get("/api/audit").text


def test_form_errors_are_explained(world):
    c = world.client()
    dup = {"external_id": "M-1", "name": "Dup", "device_type": "motor", "site_id": world.site, "integration_id": world.gw}
    assert c.post("/api/devices", json=dup).status_code == 409
    assert c.post("/api/integrations", json={"name": "Bad", "connector_type": "opcua", "config": {"endpoint": "http://x"}}).status_code == 422
    assert c.post("/api/channels", json={"name": "E", "kind": "email", "recipients": ["a@example.com"]}).status_code == 409


def test_telemetry_ranges(world, now):
    for t in range(0, 60, 5):
        world.feed(now - timedelta(seconds=60 - t), [("vibration", 2 + t / 60)])
    c, start = world.client("viewer"), (now - timedelta(minutes=5)).isoformat()
    url = f"/api/devices/{world.dev}/telemetry"
    live = c.get(url, params={"start": start}).json()  # an open-ended range runs to the present
    assert len(live["series"]["vibration"]) >= 10 and live["series"]["current"] == [] and live["end"] > live["start"]
    assert c.get(url, params={"start": start, "end": start}).status_code == 422
    assert c.get(url, params={"start": "2001-01-01T00:00:00Z"}).status_code == 422
