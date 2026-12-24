"""Decides who hears about what, then tracks every delivery to its real outcome."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import smtplib
import socket
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage
from urllib.parse import urlparse

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import utcnow
from ..models import (Alert, Delivery, Device, Incident, Membership, Notification, NotificationChannel, NotificationRule,
                      Organization)
from ..security import decrypt_json
from .common import SEV_RANK

TRIGGERS = {
    "incident_opened": "Incident opened",
    "incident_severity_raised": "Incident severity raised",
    "report_ready": "Failure report ready",
    "investigation_failed": "Investigation failed",
    "incident_acknowledged": "Incident acknowledged",
    "incident_resolved": "Incident resolved",
    "early_warning": "Early warning: a reading is heading for its limit",
}
BACKOFF_S = [30, 120, 600, 1800]  # after attempts 1 to 4; the fifth failure is final
MAX_ATTEMPTS = len(BACKOFF_S) + 1


class PermanentError(Exception):
    """Retrying cannot help."""


def _matches(rule: NotificationRule, incident: Incident | Subject, trigger: str | None) -> bool:
    return (rule.enabled and (trigger is None or trigger in rule.triggers)
            and SEV_RANK[incident.severity] >= SEV_RANK[rule.min_severity]
            and (not rule.site_id or rule.site_id == incident.device.site_id)
            and (not rule.device_id or rule.device_id == incident.device_id)
            and (not rule.incident_kind or rule.incident_kind == incident.kind))


@dataclass
class Subject:
    """What a notification is about when there is no incident yet. Has the incident fields that routing reads."""
    org_id: str
    severity: str
    kind: str
    device_id: str
    device: Device
    id: None = None
    owner_id: None = None


def emit_early_warning(s: Session, alert: Alert, device: Device, now: datetime) -> Notification | None:
    return emit(s, alert.org_id, "early_warning", now=now, link=f"/app/devices/{device.id}?metric={alert.observed['metric']}",
                incident=Subject(alert.org_id, alert.severity, alert.kind, device.id, device),
                title=f"Early warning: {device.external_id} {alert.observed['label'].lower()}", body=alert.summary)


def _send(s: Session, incident: Incident | Subject, trigger: str, title: str, body: str, rule_name: str, roles: set[str],
          channel_ids: set[str], now: datetime, link: str = "") -> Notification | None:
    members = [m for m in s.scalars(select(Membership).where(Membership.org_id == incident.org_id)) if m.role in roles]
    if incident.owner_id:
        members += [m for m in s.scalars(select(Membership).where(
            Membership.org_id == incident.org_id, Membership.user_id == incident.owner_id)) if m not in members]
    members = [m for m in members if m.user.is_active and not m.notify_muted
               and SEV_RANK[incident.severity] >= SEV_RANK[m.notify_min_severity]]
    channels = [c for c in s.scalars(select(NotificationChannel).where(
        NotificationChannel.org_id == incident.org_id, NotificationChannel.enabled.is_(True)))
        if c.id in channel_ids]
    if not members and not channels:
        return None
    n = Notification(org_id=incident.org_id, trigger=trigger, severity=incident.severity, title=title[:240], body=body,
                     link=link or f"/app/incidents/{incident.id}", incident_id=incident.id, rule_name=rule_name,
                     created_at=now)
    s.add(n)
    s.flush()
    for m in members:
        # Storing the row is the delivery: it is what the inbox reads.
        s.add(Delivery(org_id=n.org_id, notification_id=n.id, channel="in_app", user_id=m.user_id, target=m.user.name,
                       status="delivered", attempts=1, delivered_at=now, created_at=now, detail="Stored in inbox"))
    for c in channels:
        targets = c.config.get("recipients", []) if c.kind == "email" else [c.config.get("url", "")]
        for t in targets:
            s.add(Delivery(org_id=n.org_id, notification_id=n.id, channel=c.kind, channel_id=c.id, target=t,
                           status="pending", next_attempt_at=now, created_at=now))
    return n


def emit(s: Session, org_id: str, trigger: str, *, incident: Incident | Subject, title: str, body: str, link: str = "",
         now: datetime | None = None) -> Notification | None:
    rules = [r for r in s.scalars(select(NotificationRule).where(NotificationRule.org_id == org_id))
             if _matches(r, incident, trigger)]
    if not rules:
        return None
    return _send(s, incident, trigger, title, body, ", ".join(r.name for r in rules),
                 {x for r in rules for x in r.roles}, {x for r in rules for x in r.channel_ids}, now or utcnow(), link)


def run_escalations(s: Session, now: datetime | None = None) -> int:
    now, count = now or utcnow(), 0
    rules = s.scalars(select(NotificationRule).where(NotificationRule.enabled.is_(True),
                                                     NotificationRule.escalate_after_min.is_not(None))).all()
    for r in rules:
        due = now - timedelta(minutes=r.escalate_after_min)
        for inc in s.scalars(select(Incident).where(Incident.org_id == r.org_id, Incident.status == "open",
                                                    Incident.detected_at <= due)):
            if not _matches(r, inc, None):
                continue
            if s.scalar(select(Notification.id).where(Notification.incident_id == inc.id, Notification.rule_name == r.name,
                                                      Notification.trigger == "escalation").limit(1)):
                continue
            sent = _send(s, inc, "escalation", f"Unacknowledged for {r.escalate_after_min} min: {inc.ref}",
                         inc.title, r.name, set(r.escalate_roles), set(r.escalate_channel_ids), now)
            if sent:
                from .incidents import log
                inc.escalation_level += 1
                log(s, inc, "escalated", f"Escalated by “{r.name}” after {r.escalate_after_min} min without "
                                         "acknowledgement.", ts=now)
                count += 1
    return count


# ---------------------------------------------------------------- external delivery
def check_webhook_url(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise PermanentError("The webhook address must be an http or https URL.")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise OSError(f"Cannot resolve {u.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise PermanentError(f"{ip} is not an allowed destination.")
        if not ip.is_global and not get_settings().allow_private_webhooks:
            raise PermanentError(f"{ip} is a private address. Set ROOTLINE_ALLOW_PRIVATE_WEBHOOKS to permit it.")


def payload_for(n: Notification, incident: Incident | None) -> dict:
    out = {"id": n.id, "trigger": n.trigger, "severity": n.severity, "title": n.title, "body": n.body,
           "created_at": n.created_at.isoformat(), "path": n.link}
    if incident:
        out["incident"] = {"id": incident.id, "ref": incident.ref, "status": incident.status,
                           "severity": incident.severity, "device": incident.device.external_id,
                           "detected_at": incident.detected_at.isoformat()}
    return out


def deliver_webhook(url: str, secret: str, payload: dict) -> str:
    check_webhook_url(url)
    body = json.dumps(payload, separators=(",", ":")).encode()
    ts = str(int(time.time()))
    headers = {"Content-Type": "application/json", "User-Agent": "observability-webhook", "X-Timestamp": ts}
    if secret:
        headers["X-Signature-256"] = "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    # trust_env is off so an ambient proxy cannot be used to sidestep the address check above.
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as c:
        r = c.post(url, content=body, headers=headers)
    if 200 <= r.status_code < 300:
        return f"Receiver answered HTTP {r.status_code}"
    if 400 <= r.status_code < 500 and r.status_code not in (408, 425, 429):
        raise PermanentError(f"Receiver rejected it with HTTP {r.status_code}")
    raise OSError(f"Receiver answered HTTP {r.status_code}")


def deliver_email(to: str, n: Notification) -> str:
    cfg = get_settings()
    if not cfg.smtp_host or not cfg.smtp_from:
        raise PermanentError("No SMTP server is configured.")
    msg = EmailMessage()
    msg["Subject"] = f"[{n.severity}] {n.title}".replace("\n", " ").replace("\r", " ")
    msg["From"], msg["To"] = cfg.smtp_from, to
    msg.set_content(f"{n.body}\n\nOpen in the application: {n.link}\n")
    with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=15) as smtp:
        if cfg.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if cfg.smtp_username:
            smtp.login(cfg.smtp_username, cfg.smtp_password)
        smtp.send_message(msg)
    return "Accepted by SMTP server"  # which is not proof that it reached the mailbox


def attempt(s: Session, d: Delivery, now: datetime | None = None) -> None:
    now = now or utcnow()
    d.attempts += 1
    try:
        channel = s.get(NotificationChannel, d.channel_id) if d.channel_id else None
        if channel is None:
            raise PermanentError("The channel was removed.")
        if d.channel == "webhook":
            incident = s.get(Incident, d.notification.incident_id) if d.notification.incident_id else None
            d.detail = deliver_webhook(d.target, decrypt_json(channel.secret_enc).get("signing_secret", ""),
                                       payload_for(d.notification, incident))
        else:
            d.detail = deliver_email(d.target, d.notification)
        d.status, d.delivered_at, d.next_attempt_at = "delivered", now, None
    except PermanentError as exc:
        d.status, d.detail, d.next_attempt_at = "failed", str(exc)[:500], None
    except Exception as exc:  # network and SMTP failures are worth retrying
        d.detail = (str(exc) or type(exc).__name__)[:500]
        if d.attempts >= MAX_ATTEMPTS:
            d.status, d.next_attempt_at = "failed", None
        else:
            d.status, d.next_attempt_at = "retrying", now + timedelta(seconds=BACKOFF_S[d.attempts - 1])


def run_deliveries(s: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    due = s.scalars(select(Delivery).where(Delivery.status.in_(["pending", "retrying"]),
                                           or_(Delivery.next_attempt_at.is_(None), Delivery.next_attempt_at <= now))
                    .order_by(Delivery.created_at).limit(20)).all()
    for d in due:
        attempt(s, d, now)
        s.commit()  # each outcome is recorded even if a later one crashes
    return len(due)


def email_available() -> bool:
    cfg = get_settings()
    return bool(cfg.smtp_host and cfg.smtp_from)


__all__ = ["TRIGGERS", "Organization", "emit", "run_deliveries", "run_escalations", "email_available"]
