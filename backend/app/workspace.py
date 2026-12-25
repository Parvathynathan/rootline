"""Creates real workspaces and looks after their accounts.

    python -m app.workspace admin EMAIL "ORGANIZATION"   an empty organization with one administrator
    python -m app.workspace password EMAIL               a new password for someone who is locked out
    python -m app.workspace status                       whether the first administrator exists yet

Passwords are read from the terminal, or from ROOTLINE_ADMIN_PASSWORD.
"""
from __future__ import annotations

import getpass
import os
import sys

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from .db import session_scope
from .models import AuthSession, DetectionRule, Membership, NotificationRule, Organization, Site, User
from .security import hash_password
from .services.common import audit
from .services.detection import validate_params

MIN_PASSWORD = 12


def early_warnings(org_id: str) -> list[DetectionRule]:
    def r(name, device_type, metric, op, limit, window=600, horizon=3600):
        return DetectionRule(org_id=org_id, name=name, kind="forecast", severity="warning", device_type=device_type, cooldown_s=600,
                             params=validate_params("forecast", {"metric": metric, "op": op, "value": limit, "window_s": window, "horizon_s": horizon}))
    return [r("Winding temperature heading for its limit", "motor", "winding_temperature", ">", 78),
            r("Motor vibration heading for its limit", "motor", "vibration", ">", 5),
            r("Pump flow heading for its minimum", "pump", "flow", "<", 75),
            r("Compressor oil temperature heading for its limit", "compressor", "oil_temperature", ">", 95),
            r("Host disk filling up", "host", "disk", ">", 92, 21600, 86400)]


def early_warning_notice(org_id: str) -> NotificationRule:
    return NotificationRule(org_id=org_id, name="Early warnings", triggers=["early_warning"], min_severity="warning",
                            roles=["operator", "engineer", "admin"], channel_ids=[], escalate_roles=[], escalate_channel_ids=[])


def default_rules(org_id: str) -> list[DetectionRule]:
    def r(name, kind, severity, params, device_type=None, opens=False, title="", cooldown=60):
        return DetectionRule(org_id=org_id, name=name, kind=kind, severity=severity, params=validate_params(kind, params),
                             device_type=device_type, opens_incident=opens, incident_title=title, cooldown_s=cooldown)
    return [
        r("Protective trip", "alarm_pattern", "critical", {"codes": ["*_TRIP", "EMERGENCY_STOP"]}, "motor", True, "{device} stopped on a protective trip"),
        r("Winding temperature high", "threshold", "warning", {"metric": "winding_temperature", "op": ">", "value": 78, "clear_value": 74, "duration_s": 5}, "motor"),
        r("Motor vibration high", "threshold", "warning", {"metric": "vibration", "op": ">", "value": 5, "clear_value": 4, "duration_s": 5}, "motor"),
        r("Pump cavitation alarm", "alarm_pattern", "critical", {"codes": ["CAVITATION"]}, "pump", True, "{device} is cavitating"),
        r("Pump flow low", "threshold", "high", {"metric": "flow", "op": "<", "value": 75, "clear_value": 85, "duration_s": 8}, "pump", True, "{device} flow is below its minimum"),
        r("Compressor oil temperature high", "threshold", "high", {"metric": "oil_temperature", "op": ">", "value": 95, "clear_value": 90, "duration_s": 20}, "compressor", True),
        r("Process killed: out of memory", "alarm_pattern", "critical", {"codes": ["OOM_KILLED"]}, "application", True, "{device} ran out of memory"),
        r("Repeated application errors", "repeated_error", "high", {"count": 5, "window_s": 300, "min_severity": "error"}, "application", True, "{device} is returning repeated errors"),
        r("Latency above its baseline", "rate_of_change", "warning", {"metric": "latency_p95", "window_s": 20, "baseline_s": 600, "change_pct": 80, "min_change": 60, "direction": "up"}, "application"),
        r("Host disk nearly full", "threshold", "high", {"metric": "disk", "op": ">", "value": 92, "clear_value": 90, "duration_s": 60}, "host", True, "{device} disk is nearly full"),
        *early_warnings(org_id),
        r("Device stopped reporting", "heartbeat", "high", {}, None, True, "{device} stopped reporting"),
    ]


def make_user(s, email, name, password):
    u = s.scalar(select(User).where(User.email == email))
    if not u:
        u = User(email=email, name=name, password_hash=hash_password(password))
        s.add(u)
        s.flush()
    return u


def is_empty(s: Session) -> bool:
    return not s.scalar(select(func.count()).select_from(User))


def create_workspace(s: Session, org_name: str, email: str, name: str, password: str) -> tuple[Organization, User]:
    org_name = " ".join(org_name.split())
    slug = "".join(c if c.isascii() and c.isalnum() else "-" for c in org_name.lower()).strip("-")[:50] or "organization"
    org = Organization(name=org_name, slug=slug, settings={})
    s.add(org)
    s.flush()
    u = make_user(s, email.lower(), name, password)
    s.add_all([Membership(org_id=org.id, user_id=u.id, role="admin"), Site(org_id=org.id, name="Main site"), *default_rules(org.id), early_warning_notice(org.id),
               NotificationRule(org_id=org.id, name="High and critical incidents", triggers=["incident_opened", "incident_severity_raised", "report_ready"],
                                min_severity="high", roles=["operator", "engineer", "admin"], channel_ids=[], escalate_roles=[], escalate_channel_ids=[])])
    return org, u


def lock_setup(s: Session) -> None:
    """Two people opening the setup link at once must not both create an administrator."""
    if s.get_bind().dialect.name == "postgresql":
        s.execute(text("SELECT pg_advisory_xact_lock(7203115)"))


def _ask_password() -> str:
    given = os.environ.get("ROOTLINE_ADMIN_PASSWORD")
    password = given or getpass.getpass(f"New password ({MIN_PASSWORD} characters or more): ")
    if len(password) < MIN_PASSWORD:
        sys.exit(f"The password must have at least {MIN_PASSWORD} characters.")
    if not given and getpass.getpass("The same password again: ") != password:
        sys.exit("The two passwords are different. Nothing was changed.")
    return password


def set_password(email: str) -> None:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.email == email.lower()))
        if not u:
            sys.exit(f"There is no account for {email}.")
        u.password_hash, u.failed_logins, u.locked_until = hash_password(_ask_password()), 0, None
        s.execute(delete(AuthSession).where(AuthSession.user_id == u.id))
        for org_id in s.scalars(select(Membership.org_id).where(Membership.user_id == u.id)):
            audit(s, org_id, u, "auth.password_reset_on_server", "user", u.id, u.email)
    print(f"New password saved for {email}. Any open sessions were signed out.")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["admin", email, org_name]:
            password = _ask_password()
            with session_scope() as session:
                create_workspace(session, org_name, email, email.split("@")[0], password)
            print(f"Created {org_name} with administrator {email}.")
        case ["password", email]:
            set_password(email)
        case ["status"]:
            with session_scope() as session:
                print("setup-needed" if is_empty(session) else "ready")
        case _:
            sys.exit(__doc__)
