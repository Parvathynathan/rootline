"""The Service Desk: people on the floor ask, engineers and administrators answer.

A request is waiting for the team whenever `awaiting_since` is set. The worker reminds the team until someone answers.
"""
from __future__ import annotations

import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Delivery, Membership, Notification, Organization, ServiceMessage, ServicePhoto, ServiceRequest, User
from . import notify
from .incidents import org_settings

TEAM = ("engineer", "admin")
MAX_PHOTO_BYTES = 15 * 1024 * 1024
MAX_PHOTOS = 20          # per request
MAX_REMINDERS = 3        # for each time the person is left waiting
CLOSE_AFTER = timedelta(days=7)
_slots = threading.BoundedSemaphore(3)


class PhotoError(Exception):
    """The reason, in words for the person who sent the photo."""


def link(r: ServiceRequest) -> str:
    return f"/app/service/{r.id}"


def team(s: Session, org_id: str) -> list[Membership]:
    return [m for m in s.scalars(select(Membership).where(Membership.org_id == org_id, Membership.role.in_(TEAM))) if m.user.is_active]


def is_team(r: ServiceRequest, user: User, role: str) -> bool:
    """An engineer who asks is the one being helped, until they take the request themselves."""
    return role in TEAM and (user.id != r.opened_by or user.id == r.assignee_id)


def say(s: Session, r: ServiceRequest, text: str, now: datetime, *, user: User | None = None, kind: str = "event", from_team: bool = False) -> ServiceMessage:
    m = ServiceMessage(org_id=r.org_id, request_id=r.id, ts=now, kind=kind, author_id=user.id if user else None,
                       author=user.name if user else "System", from_team=from_team, text=text)
    s.add(m)
    r.last_activity_at = now
    s.flush()
    return m


def await_team(r: ServiceRequest, since: datetime | None) -> None:
    r.awaiting_since, r.reminded_at, r.reminders = since, None, 0


def _subject(r: ServiceRequest) -> notify.Subject:
    return notify.Subject(r.org_id, "high" if r.urgent else "warning", "service", r.device_id, r.device)


def _place(r: ServiceRequest) -> str:
    return f" ({r.device.external_id})" if r.device else ""


def call_team(s: Session, r: ServiceRequest, actor: User, title: str, body: str, now: datetime) -> int:
    """Tells every engineer and administrator except the person asking. Returns how many people were told."""
    people = [m for m in team(s, r.org_id) if m.user_id != actor.id and notify.wants(m, _subject(r).severity)]
    notify.emit_to(s, "service_request", subject=_subject(r), members=people, title=title + _place(r), body=body, link=link(r), now=now)
    return len(people)


def tell_other_side(s: Session, r: ServiceRequest, actor: User, from_team: bool, title: str, body: str, now: datetime) -> None:
    """A new message goes to whoever is on the other end. Several unread ones about a request stay one line in the inbox."""
    if from_team:
        ids = {r.opened_by}
    else:
        crew = {m.user_id for m in team(s, r.org_id)}
        ids = {r.assignee_id} if r.assignee_id in crew else crew
    ids.discard(actor.id)
    severity = _subject(r).severity
    for m in s.scalars(select(Membership).where(Membership.org_id == r.org_id, Membership.user_id.in_(ids))):
        if not notify.wants(m, severity):
            continue
        old = s.scalar(select(Delivery).join(Notification).where(
            Delivery.org_id == r.org_id, Delivery.user_id == m.user_id, Delivery.read_at.is_(None), Notification.trigger == "service_message", Notification.link == link(r)).limit(1))
        if old:
            old.notification.title, old.notification.body, old.notification.created_at = title[:240], body, now
            old.created_at = old.delivered_at = now
            continue
        n = Notification(org_id=r.org_id, trigger="service_message", severity=severity, title=title[:240], body=body, link=link(r), created_at=now)
        s.add(n)
        s.flush()
        s.add(Delivery(org_id=r.org_id, notification_id=n.id, channel="in_app", user_id=m.user_id, target=m.user.name, status="delivered",
                       attempts=1, delivered_at=now, created_at=now, detail="Stored in inbox"))


def clean_photo(data: bytes) -> bytes:
    with _slots:
        try:
            r = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("imagetool.py"))], input=data, env={},
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
        except subprocess.TimeoutExpired as exc:
            raise PhotoError("This photo took too long to read. Take it at a lower resolution.") from exc
    if r.returncode == 3:
        raise PhotoError(r.stdout.decode())
    if r.returncode or not r.stdout:
        raise PhotoError("This photo could not be read. It may be damaged or too large.")
    return r.stdout


def add_photo(s: Session, m: ServiceMessage, jpeg: bytes) -> None:
    s.add(ServicePhoto(message_id=m.id, org_id=m.org_id, data=jpeg))


# ---------------------------------------------------------------- background work
def run_service_desk(s: Session, now: datetime | None = None) -> int:
    """Reminds the team of people still waiting, and closes solved requests nobody came back to. Returns the reminders sent."""
    now, count, settings = now or utcnow(), 0, {}
    for r in s.scalars(select(ServiceRequest).where(ServiceRequest.awaiting_since.is_not(None), ServiceRequest.reminders < MAX_REMINDERS)
                       .with_for_update(skip_locked=True, of=ServiceRequest)):
        cfg = settings.setdefault(r.org_id, org_settings(s.get(Organization, r.org_id)))
        wait = timedelta(minutes=cfg["service_remind_urgent_min" if r.urgent else "service_remind_normal_min"])
        if (r.reminded_at or r.awaiting_since) + wait > now:
            continue
        crew = team(s, r.org_id)
        owner = [m for m in crew if m.user_id == r.assignee_id]
        # The owner first. If that does not help, or there is no owner, everyone.
        people = owner if owner and r.reminders == 0 else [m for m in crew if m.user_id != r.opened_by or m.user_id == r.assignee_id]
        minutes = int((now - r.awaiting_since).total_seconds() // 60)
        waited = f"{minutes} min" if minutes < 120 else f"{minutes // 60} h"
        notify.emit_to(s, "service_reminder", subject=_subject(r), members=[m for m in people if notify.wants(m, _subject(r).severity)], now=now, link=link(r),
                       title=f"Still waiting after {waited}: {r.ref}{_place(r)}", body=r.title)
        r.reminders, r.reminded_at = r.reminders + 1, now
        say(s, r, f"No answer for {waited}. {owner[0].user.name if people is owner else 'The whole team'} was reminded.", now)
        count += 1
    for r in s.scalars(select(ServiceRequest).where(ServiceRequest.status == "solved", ServiceRequest.solved_at <= now - CLOSE_AFTER)
                       .with_for_update(skip_locked=True, of=ServiceRequest)):
        r.status, r.closed_at = "closed", now
        say(s, r, "Closed automatically, because nobody reported a problem for 7 days.", now)
    return count
