"""Runs on SQLite by default. Set TEST_DATABASE_URL to run the same tests on PostgreSQL."""
import os
import tempfile
import uuid

_dir = tempfile.mkdtemp(prefix="platform-tests-")
os.environ.update(ROOTLINE_DATA_DIR=_dir, ROOTLINE_DATABASE_URL=os.environ.get("TEST_DATABASE_URL", ""), ROOTLINE_RUN_WORKER="false",
                  ROOTLINE_DEMO_MODE="false", ROOTLINE_ALLOW_PRIVATE_WEBHOOKS="true", ROOTLINE_SECRET_KEYS="test-key", ROOTLINE_AI_PROVIDER="none",
                  ROOTLINE_SMTP_HOST="", ROOTLINE_SMTP_FROM="")

import threading  # noqa: E402
from datetime import timedelta  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.connectors.base import RawEvent, Sample  # noqa: E402
from app.db import Base, engine, session_scope, to_ms, utcnow  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Device, Integration, Membership, NotificationRule, Organization, Site, User  # noqa: E402
from app.security import hash_password, token_hash  # noqa: E402
from app.workspace import default_rules  # noqa: E402
from app.services.detection import run_detection  # noqa: E402
from app.services.ingest import ingest  # noqa: E402

PASSWORD = "correct-horse-battery"
HASH = hash_password(PASSWORD)
METRICS = [{"metric": "winding_temperature", "label": "Winding temperature", "unit": "°C", "role": "temperature", "source": {}},
           {"metric": "vibration", "label": "Vibration", "unit": "mm/s", "role": "vibration", "source": {}},
           {"metric": "current", "label": "Motor current", "unit": "A", "role": "current", "source": {}}]


@pytest.fixture(scope="session", autouse=True)
def schema():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


class World:
    """One organisation with a site, a gateway integration, a motor and one person per role."""

    def __init__(self):
        tag = uuid.uuid4().hex[:8]
        self.token, self.emails = f"gw-{tag}", {}
        with session_scope() as s:
            org = Organization(name=f"Org {tag}", slug=f"org-{tag}")
            s.add(org)
            s.flush()
            site = Site(org_id=org.id, name="Plant")
            gw = Integration(org_id=org.id, name="Gateway", connector_type="agent", token_hash=token_hash(self.token))
            s.add_all([site, gw, *default_rules(org.id)])
            s.flush()
            d = Device(org_id=org.id, site_id=site.id, integration_id=gw.id, external_id="M-1", name="Test motor", device_type="motor", metrics=METRICS)
            s.add(d)
            self.users = {}
            for role in ("viewer", "operator", "engineer", "admin"):
                u = User(email=f"{role}-{tag}@example.com", name=role.title(), password_hash=HASH)
                s.add(u)
                s.flush()
                s.add(Membership(org_id=org.id, user_id=u.id, role=role))
                self.emails[role], self.users[role] = u.email, u.id
            s.add(NotificationRule(org_id=org.id, name="Everything", triggers=["incident_opened", "incident_acknowledged", "report_ready", "incident_resolved"],
                                   min_severity="info", roles=["operator", "admin"], channel_ids=[]))
            s.flush()
            self.org, self.site, self.gw, self.dev = org.id, site.id, gw.id, d.id

    def client(self, role="admin") -> TestClient:
        c = TestClient(app, headers={"X-Org-Id": self.org})
        assert c.post("/api/auth/login", json={"email": self.emails[role], "password": PASSWORD}).status_code == 200
        return c

    def feed(self, now, samples=(), events=(), dev=None):
        """samples: (metric, value); events: (severity, code, message)."""
        with session_scope() as s:
            return ingest(s, s.get(Integration, self.gw), [Sample(dev or self.dev, m, to_ms(now), v) for m, v in samples],
                          [RawEvent(dev or self.dev, now, sev, "alarm", code, msg, {"code": code}) for sev, code, msg in events], [], now)

    def detect(self, now, **kw):
        with session_scope() as s:
            run_detection(s, now=now, org_id=self.org, **kw)

    def trip(self, now):
        """A believable overload: current, then heat, then a trip."""
        for t in range(-600, 1, 10):
            k = max(0, (t + 120) / 120)
            self.feed(now + timedelta(seconds=t), [("winding_temperature", 60 + 28 * k), ("vibration", 2.1 + 5 * k), ("current", 42 + 19 * k)])
        self.feed(now, events=[("critical", "THERMAL_TRIP", "Winding temperature reached the trip limit")])
        self.detect(now)


@pytest.fixture
def world():
    return World()


@pytest.fixture
def now():
    return utcnow()


@pytest.fixture
def settings(monkeypatch):
    cfg = get_settings()
    return lambda **kw: [monkeypatch.setattr(cfg, k, v) for k, v in kw.items()]


@pytest.fixture
def http_server():
    """A real HTTP server. server.reply(path, body) -> (status, bytes) decides the answers; server.seen records requests."""
    state = SimpleNamespace(seen=[], reply=lambda path, body: (200, b"{}"))

    class H(BaseHTTPRequestHandler):
        def _go(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            state.seen.append(SimpleNamespace(path=self.path, headers=dict(self.headers), body=body))
            code, out = state.reply(self.path, body)
            try:
                self.send_response(code)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            except OSError:
                pass  # the client gave up, which is what a timeout test wants
        do_GET = do_POST = _go

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{srv.server_port}"
    yield state
    srv.shutdown()
