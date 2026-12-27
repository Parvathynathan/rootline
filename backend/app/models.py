"""Persistent data model. Every tenant-owned row carries org_id and every query filters on it."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (JSON, BigInteger, Boolean, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, UTCDateTime, utcnow

BigId = BigInteger().with_variant(Integer, "sqlite")

SEVERITIES = ["info", "warning", "high", "critical"]
EVENT_SEVERITIES = ["debug", "info", "warning", "error", "critical"]
ROLES = ["viewer", "operator", "engineer", "admin"]


def uid() -> str:
    return uuid.uuid4().hex


def pk():
    return mapped_column(String(32), primary_key=True, default=uid)


def org_fk():
    return mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)


# ---------------------------------------------------------------- tenancy and identity
class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    ai_secret: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Site(Base):
    __tablename__ = "sites"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(120))
    location: Mapped[str] = mapped_column(String(160), default="")
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    __table_args__ = (UniqueConstraint("org_id", "name"),)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Membership(Base):
    __tablename__ = "memberships"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    notify_min_severity: Mapped[str] = mapped_column(String(20), default="info")
    notify_muted: Mapped[bool] = mapped_column(Boolean, default=False)
    user: Mapped[User] = relationship()
    __table_args__ = (UniqueConstraint("org_id", "user_id"),)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Sequence(Base):
    __tablename__ = "sequences"
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=1000)


# ---------------------------------------------------------------- integrations and devices
class Integration(Base):
    """One connection to a source: an OPC UA server, an MQTT broker, a gateway agent."""

    __tablename__ = "integrations"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(120))
    connector_type: Mapped[str] = mapped_column(String(30))
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    secrets_enc: Mapped[str | None] = mapped_column(Text)
    secrets_rotated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    poll_interval_s: Mapped[float] = mapped_column(Float, default=5)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    # Runtime state, written only by the collector or the ingest endpoint.
    state: Mapped[str] = mapped_column(String(20), default="never_connected")
    state_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), index=True)
    integration_id: Mapped[str] = mapped_column(ForeignKey("integrations.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(160))
    device_type: Mapped[str] = mapped_column(String(40))
    asset_group: Mapped[str] = mapped_column(String(120), default="")
    criticality: Mapped[str] = mapped_column(String(20), default="medium")
    impact_note: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    # [{metric, label, unit, source: {...protocol specific}}]
    metrics: Mapped[list] = mapped_column(JSON, default=list)
    source_config: Mapped[dict] = mapped_column(JSON, default=dict)
    heartbeat_timeout_s: Mapped[int] = mapped_column(Integer, default=60)
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    suppressed_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_values: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    site: Mapped[Site] = relationship()
    integration: Mapped[Integration] = relationship()
    __table_args__ = (UniqueConstraint("org_id", "external_id"),)


class TelemetrySample(Base):
    __tablename__ = "telemetry_samples"
    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = mapped_column(String(32))
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    metric: Mapped[str] = mapped_column(String(80))
    ts: Mapped[int] = mapped_column(BigInteger)  # epoch milliseconds, source time
    value: Mapped[float] = mapped_column(Float)
    __table_args__ = (Index("ix_samples_series", "device_id", "metric", "ts"), Index("ix_samples_ts", "ts"))


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = org_fk()
    device_id: Mapped[str | None] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    integration_id: Mapped[str | None] = mapped_column(ForeignKey("integrations.id", ondelete="SET NULL"))
    ts: Mapped[datetime] = mapped_column(UTCDateTime)  # as stamped by the source
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    severity: Mapped[str] = mapped_column(String(12))
    event_type: Mapped[str] = mapped_column(String(20))  # alarm | log | state | error | platform
    code: Mapped[str] = mapped_column(String(80), default="")
    message: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    correlation_id: Mapped[str | None] = mapped_column(String(120))
    fingerprint: Mapped[str] = mapped_column(String(40), index=True)
    incident_id: Mapped[str | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), index=True)
    evaluated: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("ix_events_org_ts", "org_id", "ts"), Index("ix_events_pending", "evaluated", "id"))


class IngestBatch(Base):
    """Makes gateway replays idempotent."""

    __tablename__ = "ingest_batches"
    integration_id: Mapped[str] = mapped_column(ForeignKey("integrations.id", ondelete="CASCADE"), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---------------------------------------------------------------- detection
class DetectionRule(Base):
    __tablename__ = "detection_rules"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(30))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    device_id: Mapped[str | None] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    device_type: Mapped[str | None] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(12))
    opens_incident: Mapped[bool] = mapped_column(Boolean, default=False)
    incident_title: Mapped[str] = mapped_column(String(200), default="")
    cooldown_s: Mapped[int] = mapped_column(Integer, default=60)
    muted_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    rule_id: Mapped[str | None] = mapped_column(ForeignKey("detection_rules.id", ondelete="SET NULL"), index=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    incident_id: Mapped[str | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), index=True)
    rule_name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(12))
    state: Mapped[str] = mapped_column(String(12), default="active")  # active | cleared
    summary: Mapped[str] = mapped_column(Text)
    observed: Mapped[dict] = mapped_column(JSON, default=dict)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)  # when the condition began, source time
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_at: Mapped[datetime] = mapped_column(UTCDateTime)
    cleared_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (Index("ix_alerts_org_state", "org_id", "state"),)


# ---------------------------------------------------------------- incidents
class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    ref: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(240))
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | acknowledged | resolved
    # What a person has concluded. Detection alone only ever produces "suspected".
    verification: Mapped[str] = mapped_column(String(20), default="suspected")  # suspected | verified | false_alarm
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_activity_at: Mapped[datetime] = mapped_column(UTCDateTime)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    acknowledged_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolution_note: Mapped[str] = mapped_column(Text, default="")
    confirmed_cause: Mapped[str] = mapped_column(Text, default="")
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)
    device: Mapped[Device] = relationship()
    __table_args__ = (UniqueConstraint("org_id", "ref"), Index("ix_incidents_org_status", "org_id", "status"))


class IncidentEvidence(Base):
    """Frozen copy of what triggered or fed an incident, so it survives retention."""

    __tablename__ = "incident_evidence"
    id: Mapped[str] = pk()
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # event | telemetry | alert
    ref_id: Mapped[str] = mapped_column(String(40))
    ts: Mapped[datetime] = mapped_column(UTCDateTime)
    summary: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)


class IncidentActivity(Base):
    __tablename__ = "incident_activity"
    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(120), default="System")
    text: Mapped[str] = mapped_column(Text)
    ref: Mapped[str | None] = mapped_column(String(40))


# ---------------------------------------------------------------- investigations and reports
class Investigation(Base):
    __tablename__ = "investigations"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    ref: Mapped[str] = mapped_column(String(20))
    incident_id: Mapped[str | None] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    window_start: Mapped[datetime] = mapped_column(UTCDateTime)
    window_end: Mapped[datetime] = mapped_column(UTCDateTime)
    # queued | collecting | analyzing | reporting | completed | failed
    status: Mapped[str] = mapped_column(String(20), default="queued")
    steps: Mapped[list] = mapped_column(JSON, default=list)
    engine: Mapped[dict] = mapped_column(JSON, default=dict)
    findings: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[str] = mapped_column(String(120), default="Automatic")
    not_before: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    device: Mapped[Device] = relationship()
    __table_args__ = (UniqueConstraint("org_id", "ref"),)


class InvestigationEvidence(Base):
    __tablename__ = "investigation_evidence"
    id: Mapped[str] = pk()
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(8))  # E1, E2 … cited by findings
    kind: Mapped[str] = mapped_column(String(20))
    device_id: Mapped[str | None] = mapped_column(String(32))
    ref_id: Mapped[str | None] = mapped_column(String(40))
    ts: Mapped[datetime | None] = mapped_column(UTCDateTime)
    title: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    ref: Mapped[str] = mapped_column(String(20))
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    investigation_id: Mapped[str | None] = mapped_column(ForeignKey("investigations.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(240))
    content: Mapped[dict] = mapped_column(JSON)
    generated_by: Mapped[str] = mapped_column(String(120), default="Automatic")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    incident: Mapped[Incident] = relationship()
    __table_args__ = (UniqueConstraint("org_id", "ref"),)


# ---------------------------------------------------------------- manuals
class Manual(Base):
    __tablename__ = "manuals"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int] = mapped_column(Integer)
    empty_pages: Mapped[int] = mapped_column(Integer, default=0)  # pictures without text, which search cannot see
    device_ids: Mapped[list] = mapped_column(JSON, default=list)
    uploaded_by: Mapped[str] = mapped_column(String(120), default="")
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)  # the PDF as it was uploaded
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("org_id", "sha256"),)


class ManualPage(Base):
    __tablename__ = "manual_pages"
    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = org_fk()
    manual_id: Mapped[str] = mapped_column(ForeignKey("manuals.id", ondelete="CASCADE"))
    page: Mapped[int] = mapped_column(Integer)  # position in the file, from 1
    label: Mapped[str] = mapped_column(String(20), default="")  # the page number the file declares, such as "3-7"
    section: Mapped[str] = mapped_column(String(160), default="")  # bookmark carried over from earlier pages
    headings: Mapped[list] = mapped_column(JSON, default=list)  # bookmarks that start on this page
    text: Mapped[str] = mapped_column(Text)
    terms: Mapped[str] = mapped_column(Text)  # searchable words between spaces; empty for a table of contents
    length: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("manual_id", "page"),)


# ---------------------------------------------------------------- service desk
class ServiceRequest(Base):
    """A question or issue someone on the floor put to the engineers and administrators, with its own conversation."""

    __tablename__ = "service_requests"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    ref: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(12))  # question | issue
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default="new")  # new | in_progress | waiting | solved | closed
    device_id: Mapped[str | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"), index=True)
    incident_id: Mapped[str | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"))
    opened_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    solution: Mapped[str] = mapped_column(Text, default="")
    solved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_activity_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    solved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Since when the person has been waiting for the team, and how often the team was reminded of it.
    awaiting_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    reminded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    reminders: Mapped[int] = mapped_column(Integer, default=0)
    device: Mapped[Device | None] = relationship()
    opener: Mapped[User] = relationship(foreign_keys=[opened_by])
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])
    __table_args__ = (UniqueConstraint("org_id", "ref"), Index("ix_service_requests_org_status", "org_id", "status"))


class ServiceMessage(Base):
    __tablename__ = "service_messages"
    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = org_fk()
    request_id: Mapped[str] = mapped_column(ForeignKey("service_requests.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(10))  # message | photo | event
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    author: Mapped[str] = mapped_column(String(120), default="System")
    from_team: Mapped[bool] = mapped_column(Boolean, default=False)
    text: Mapped[str] = mapped_column(Text, default="")


class ServicePhoto(Base):
    __tablename__ = "service_photos"
    message_id: Mapped[int] = mapped_column(BigId, ForeignKey("service_messages.id", ondelete="CASCADE"), primary_key=True)
    org_id: Mapped[str] = org_fk()
    data: Mapped[bytes] = mapped_column(LargeBinary)  # always a JPEG made by imagetool, never the uploaded file


# ---------------------------------------------------------------- notifications
class NotificationChannel(Base):
    __tablename__ = "notification_channels"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))  # webhook | email | whatsapp
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    secret_enc: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class NotificationRule(Base):
    __tablename__ = "notification_rules"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    name: Mapped[str] = mapped_column(String(160))
    triggers: Mapped[list] = mapped_column(JSON, default=list)
    min_severity: Mapped[str] = mapped_column(String(12), default="warning")
    site_id: Mapped[str | None] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"))
    device_id: Mapped[str | None] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    incident_kind: Mapped[str | None] = mapped_column(String(30))
    roles: Mapped[list] = mapped_column(JSON, default=list)  # in-app recipients by role
    channel_ids: Mapped[list] = mapped_column(JSON, default=list)
    escalate_after_min: Mapped[int | None] = mapped_column(Integer)
    escalate_roles: Mapped[list] = mapped_column(JSON, default=list)
    escalate_channel_ids: Mapped[list] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    trigger: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(12))
    title: Mapped[str] = mapped_column(String(240))
    body: Mapped[str] = mapped_column(Text)
    link: Mapped[str] = mapped_column(String(200), default="")
    incident_id: Mapped[str | None] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    rule_name: Mapped[str] = mapped_column(String(160), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class Delivery(Base):
    __tablename__ = "deliveries"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = org_fk()
    notification_id: Mapped[str] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(20))  # in_app | webhook | email | whatsapp
    channel_id: Mapped[str | None] = mapped_column(ForeignKey("notification_channels.id", ondelete="SET NULL"))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    target: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | retrying | delivered | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    detail: Mapped[str] = mapped_column(Text, default="")
    delivered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    notification: Mapped[Notification] = relationship()
    __table_args__ = (Index("ix_deliveries_due", "status", "next_attempt_at"),)


# ---------------------------------------------------------------- platform
class AuditEntry(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = org_fk()
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    actor_id: Mapped[str | None] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(80))
    target_type: Mapped[str] = mapped_column(String(40), default="")
    target_id: Mapped[str] = mapped_column(String(40), default="")
    target: Mapped[str] = mapped_column(String(240), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (Index("ix_audit_org_ts", "org_id", "ts"),)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeat"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    beat_at: Mapped[datetime] = mapped_column(UTCDateTime)
