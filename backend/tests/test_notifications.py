import hashlib
import hmac
import json
import socketserver
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import Delivery, Incident, Notification, NotificationChannel, NotificationRule
from app.security import encrypt_json
from app.services import notify


def channel(w, kind="webhook", **config):
    with session_scope() as s:
        c = NotificationChannel(org_id=w.org, name="C", kind=kind, config=config, secret_enc=encrypt_json({"signing_secret": "s3cret"}))
        s.add(c)
        s.flush()
        for r in s.scalars(select(NotificationRule).where(NotificationRule.org_id == w.org)):
            r.channel_ids = [c.id]
        return c.id


def external(w):
    with session_scope() as s:
        d = s.scalar(select(Delivery).where(Delivery.org_id == w.org, Delivery.channel != "in_app").order_by(Delivery.created_at))
        s.expunge_all()
        return d


def push(w, at):
    with session_scope() as s:
        d = s.get(Delivery, external(w).id)
        assert d.next_attempt_at <= at
        notify.attempt(s, d, at)


def test_in_app_goes_to_the_chosen_roles(world, now):
    world.trip(now)
    with session_scope() as s:
        d = s.scalars(select(Delivery).where(Delivery.org_id == world.org)).all()
        assert {x.user_id for x in d} == {world.users["operator"], world.users["admin"]} and all(x.status == "delivered" for x in d)


def test_webhook_is_signed_and_marked_delivered_only_after_an_answer(world, now, http_server):
    channel(world, url=http_server.url + "/hook")
    world.trip(now)
    assert external(world).status == "pending" and external(world).delivered_at is None
    push(world, now)
    d, req = external(world), http_server.seen[0]
    assert d.status == "delivered" and "HTTP 200" in d.detail
    want = hmac.new(b"s3cret", req.headers["X-Timestamp"].encode() + b"." + req.body, hashlib.sha256).hexdigest()
    assert req.headers["X-Signature-256"] == f"sha256={want}" and json.loads(req.body)["incident"]["device"] == "M-1"


def test_webhook_retries_with_backoff_then_fails(world, now, http_server):
    http_server.reply = lambda p, b: (503, b"")
    channel(world, url=http_server.url)
    world.trip(now)
    at = now
    for n in range(notify.MAX_ATTEMPTS):
        push(world, at)
        d = external(world)
        assert d.attempts == n + 1
        if d.next_attempt_at:
            assert d.status == "retrying" and d.next_attempt_at > at
            at = d.next_attempt_at
    assert d.status == "failed" and d.next_attempt_at is None and "503" in d.detail and d.delivered_at is None


def test_webhook_recovers(world, now, http_server):
    answers = iter([500, 200])
    http_server.reply = lambda p, b: (next(answers), b"")
    channel(world, url=http_server.url)
    world.trip(now)
    push(world, now)
    push(world, external(world).next_attempt_at)
    assert (external(world).status, external(world).attempts) == ("delivered", 2)


def test_rejected_webhook_is_not_retried(world, now, http_server):
    http_server.reply = lambda p, b: (404, b"")
    channel(world, url=http_server.url)
    world.trip(now)
    push(world, now)
    assert (external(world).status, external(world).attempts) == ("failed", 1)


@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://10.1.2.3/", "http://[::1]/", "http://169.254.169.254/latest", "file:///etc/passwd", "ftp://example.com"])
def test_internal_addresses_are_blocked(settings, url):
    settings(allow_private_webhooks=False)
    with pytest.raises(notify.PermanentError):
        notify.check_webhook_url(url)


def test_metadata_address_is_blocked_even_when_private_ones_are_allowed():
    with pytest.raises(notify.PermanentError):
        notify.check_webhook_url("http://169.254.169.254/")


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        def say(x):
            self.wfile.write(x + b"\r\n")
        say(b"220 test")
        while line := self.rfile.readline():
            verb = line[:4].upper()
            if verb == b"DATA":
                say(b"354 go")
                buf = b""
                while (x := self.rfile.readline()) != b".\r\n":
                    buf += x
                self.server.mail.append(buf)
                say(b"250 queued")
            elif verb == b"QUIT":
                return say(b"221 bye")
            elif verb == b"RCPT" and self.server.refuse:
                say(b"450 try later")
            else:
                say(b"250 ok")


@pytest.mark.parametrize("refuse", [False, True])
def test_email_over_smtp(world, now, settings, refuse):
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Smtp) as srv:
        srv.daemon_threads, srv.mail, srv.refuse = True, [], refuse
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        settings(smtp_host="127.0.0.1", smtp_port=srv.server_address[1], smtp_from="alerts@example.com", smtp_starttls=False)
        channel(world, "email", recipients=["ops@example.com"])
        world.trip(now)
        push(world, now)
        d = external(world)
        if refuse:
            assert d.status == "retrying" and not srv.mail
        else:
            assert d.status == "delivered" and d.detail == "Accepted by SMTP server" and b"Subject: [critical]" in srv.mail[0]
        srv.shutdown()


def test_email_without_a_server_fails_plainly(world, now):
    channel(world, "email", recipients=["ops@example.com"])
    world.trip(now)
    push(world, now)
    assert external(world).status == "failed" and "No SMTP server" in external(world).detail


@pytest.mark.parametrize("acknowledged", [False, True])
def test_escalation_fires_once_and_only_if_nobody_acknowledged(world, now, acknowledged):
    with session_scope() as s:
        s.add(NotificationRule(org_id=world.org, name="Escalate", triggers=[], min_severity="high", roles=[], channel_ids=[], escalate_after_min=10, escalate_roles=["engineer"]))
    world.trip(now)
    if acknowledged:
        c = world.client("operator")
        assert c.post(f"/api/incidents/{c.get('/api/incidents').json()['items'][0]['id']}/acknowledge").status_code == 200
    for m in (9, 11, 30):
        with session_scope() as s:
            notify.run_escalations(s, now + timedelta(minutes=m))
    with session_scope() as s:
        sent = s.scalars(select(Notification).where(Notification.org_id == world.org, Notification.trigger == "escalation")).all()
        assert len(sent) == (0 if acknowledged else 1)
        assert s.scalar(select(Incident).where(Incident.org_id == world.org)).escalation_level == len(sent)
