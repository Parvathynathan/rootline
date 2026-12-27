"""Members, organisation settings, AI configuration, notification routing, audit, demonstration controls."""
from __future__ import annotations

import re
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select

from ..ai.investigator import ai_config
from ..ai.providers import PROVIDERS, AIConfig, ProviderError
from ..config import get_settings
from ..models import (AuditEntry, AuthSession, Device, Membership, NotificationChannel, NotificationRule, Organization, Site,
                      User)
from ..security import decrypt_json, encrypt_json, hash_password
from ..services import notify, status
from ..services.common import audit
from ..services.incidents import org_settings
from . import serialize as z
from .deps import Admin, Ctx, Operator, Viewer

router = APIRouter(prefix="/api", tags=["admin"])
Sev = Literal["info", "warning", "high", "critical"]
Role = Literal["viewer", "operator", "engineer", "admin"]


# ---------------------------------------------------------------- members
@router.get("/members")
def members(ctx: Viewer):
    return [{"id": m.id, "user_id": m.user_id, "name": m.user.name, "email": m.user.email, "role": m.role, "is_active": m.user.is_active}
            for m in ctx.s.scalars(select(Membership).join(User).where(Membership.org_id == ctx.org_id).order_by(User.name))]


class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    role: Role
    password: str = Field(min_length=12, max_length=200)


@router.post("/members", status_code=201)
def add_member(body: MemberIn, ctx: Admin):
    email = body.email.lower()
    if ctx.s.scalar(select(User.id).where(User.email == email)):
        # Adding someone else's existing account would let one tenant pull in another tenant's user.
        raise HTTPException(409, "This email address cannot be added. It may already have an account.")
    user = User(email=email, name=body.name, password_hash=hash_password(body.password))
    ctx.s.add(user)
    ctx.s.flush()
    ctx.s.add(Membership(org_id=ctx.org_id, user_id=user.id, role=body.role))
    audit(ctx.s, ctx.org_id, ctx.user, "member.added", "user", user.id, email, {"role": body.role})
    ctx.s.commit()
    return {"ok": True}


class RoleIn(BaseModel):
    role: Role


def _last_admin(ctx: Ctx, m: Membership) -> bool:
    return m.role == "admin" and ctx.s.scalar(select(func.count()).select_from(Membership).where(
        Membership.org_id == ctx.org_id, Membership.role == "admin")) == 1


@router.patch("/members/{mid}")
def change_role(mid: str, body: RoleIn, ctx: Admin):
    m = ctx.get(Membership, mid, "Member")
    if body.role != "admin" and _last_admin(ctx, m):
        raise HTTPException(409, "An organization needs at least one admin.")
    old, m.role = m.role, body.role
    audit(ctx.s, ctx.org_id, ctx.user, "member.role_changed", "user", m.user_id, m.user.email, {"from": old, "to": body.role})
    ctx.s.commit()
    return {"ok": True}


@router.delete("/members/{mid}", status_code=204)
def remove_member(mid: str, ctx: Admin):
    m = ctx.get(Membership, mid, "Member")
    if _last_admin(ctx, m):
        raise HTTPException(409, "An organization needs at least one admin.")
    audit(ctx.s, ctx.org_id, ctx.user, "member.removed", "user", m.user_id, m.user.email)
    ctx.s.execute(delete(AuthSession).where(AuthSession.user_id == m.user_id))
    ctx.s.delete(m)
    ctx.s.commit()


class Prefs(BaseModel):
    notify_min_severity: Sev
    notify_muted: bool


@router.put("/preferences")
def set_preferences(body: Prefs, ctx: Viewer):
    ctx.member.notify_min_severity, ctx.member.notify_muted = body.notify_min_severity, body.notify_muted
    ctx.s.commit()
    return {"ok": True}


# ---------------------------------------------------------------- organisation settings
class OrgSettings(BaseModel):
    auto_investigate: bool
    auto_investigate_min_severity: Sev
    retention_telemetry_days: int = Field(ge=1, le=3650)
    retention_events_days: int = Field(ge=1, le=3650)
    retention_audit_days: int = Field(ge=30, le=3650)
    service_remind_urgent_min: int = Field(5, ge=1, le=1440)
    service_remind_normal_min: int = Field(30, ge=1, le=1440)


class AISettings(BaseModel):
    provider: Literal["none", "ollama", "openai_compatible", "anthropic"]
    model: str = Field("", max_length=120)
    base_url: str = Field("", max_length=300)
    api_key: str | None = Field(None, max_length=500)  # None keeps the stored key
    timeout_s: float = Field(180, ge=5, le=600)
    max_attempts: int = Field(2, ge=1, le=4)


@router.get("/settings")
def get_org_settings(ctx: Viewer):
    cfg, eff = org_settings(ctx.org), ai_config(ctx.org)
    return {"organization": {"id": ctx.org.id, "name": ctx.org.name, "is_demo": ctx.org.is_demo},
            **{k: v for k, v in cfg.items() if k != "ai"},
            "ai": {"provider": eff.provider, "model": eff.model, "base_url": eff.base_url, "has_key": bool(eff.api_key),
                   "timeout_s": eff.timeout_s, "max_attempts": eff.max_attempts, "source": "organization" if cfg["ai"].get("provider") else "server default"},
            "email_available": notify.email_available(), "whatsapp_template": notify.WHATSAPP_TEMPLATE, "read_only": True}


@router.put("/settings")
def put_org_settings(body: OrgSettings, ctx: Admin):
    ctx.org.settings = {**(ctx.org.settings or {}), **body.model_dump()}
    audit(ctx.s, ctx.org_id, ctx.user, "settings.updated", "organization", ctx.org_id, ctx.org.name, body.model_dump())
    ctx.s.commit()
    return {"ok": True}


@router.put("/settings/ai")
def put_ai(body: AISettings, ctx: Admin):
    if body.provider in ("ollama", "openai_compatible") and not body.model.strip():
        raise HTTPException(422, "Enter the model name.")
    if body.provider == "openai_compatible" and not body.base_url.startswith(("http://", "https://")):
        raise HTTPException(422, "Enter the base URL of the service.")
    ai = body.model_dump(exclude={"api_key"})
    old = org_settings(ctx.org)["ai"]
    if body.api_key is not None:
        ctx.org.ai_secret = encrypt_json({"api_key": body.api_key}) if body.api_key else None
    elif old.get("provider") != body.provider or old.get("base_url") != body.base_url:
        # Never send a stored key to a destination it was not entered for.
        ctx.org.ai_secret = None
    ctx.org.settings = {**(ctx.org.settings or {}), "ai": ai}
    audit(ctx.s, ctx.org_id, ctx.user, "settings.ai_updated", "organization", ctx.org_id, ctx.org.name, ai)
    ctx.s.commit()
    return {"ok": True}


@router.post("/settings/ai/test")
def test_ai(ctx: Admin):
    cfg: AIConfig = ai_config(ctx.org)
    if cfg.provider not in PROVIDERS:
        return {"ok": True, "detail": "No language model is configured. Investigations use the built-in rules."}
    try:
        return {"ok": True, "detail": PROVIDERS[cfg.provider](cfg).check()}
    except ProviderError as exc:
        return {"ok": False, "detail": str(exc)}


# ---------------------------------------------------------------- notification channels and rules
class ChannelIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["webhook", "email", "whatsapp"]
    url: str = Field("", max_length=300)
    signing_secret: str = Field("", max_length=200)
    recipients: list[EmailStr] = Field([], max_length=50)
    phone_number_id: str = Field("", max_length=40)
    access_token: str = Field("", max_length=2000)
    template: str = Field("", max_length=512)
    language: str = Field("en", max_length=10)
    numbers: list[str] = Field([], max_length=20)
    consent: bool = False


def _phone(raw: str) -> str:
    n = re.sub(r"[\s().-]", "", raw)
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", n):
        raise HTTPException(422, f"“{raw.strip()[:30]}” is not a full phone number. Start with + and the country code, such as +91 98765 43210.")
    return n


def _channel(body: ChannelIn, saved: dict) -> tuple[dict, dict]:
    """The checked configuration and secrets. Secrets left empty keep their saved values."""
    if body.kind == "webhook":
        try:
            notify.check_webhook_url(body.url)
        except (notify.PermanentError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"url": body.url}, {"signing_secret": body.signing_secret} if body.signing_secret else saved
    if body.kind == "email":
        if not notify.email_available():
            raise HTTPException(409, "Email is unavailable until an SMTP server is configured on the server.")
        if not body.recipients:
            raise HTTPException(422, "Add at least one recipient.")
        return {"recipients": [str(r) for r in body.recipients]}, {}
    if not re.fullmatch(r"[0-9]{5,40}", body.phone_number_id.strip()):
        raise HTTPException(422, "The phone number ID is the long number Meta shows under API Setup, not the phone number itself.")
    if not re.fullmatch(r"[a-z0-9_]+", body.template.strip()):
        raise HTTPException(422, "A template name has only small letters, digits and underscores.")
    if not re.fullmatch(r"[a-z]{2,3}(_[A-Z]{2,3})?", body.language.strip()):
        raise HTTPException(422, "The language is a code such as en or en_US.")
    numbers = list(dict.fromkeys(_phone(n) for n in body.numbers if n.strip()))
    if not numbers:
        raise HTTPException(422, "Add at least one phone number.")
    token = body.access_token.strip()
    if not (token or saved.get("access_token")):
        raise HTTPException(422, "Add the access token.")
    if token and not re.fullmatch(r"[!-~]+", token):
        raise HTTPException(422, "The access token has spaces or unusual characters in it. Copy it again.")
    if not body.consent:
        raise HTTPException(422, "Confirm that these people agreed to get WhatsApp alerts.")
    return ({"phone_number_id": body.phone_number_id.strip(), "template": body.template.strip(), "language": body.language.strip(),
             "recipients": numbers}, {"access_token": token} if token else saved)


def _config(c: NotificationChannel, ctx: Ctx) -> dict:
    if c.kind == "whatsapp" and ctx.role != "admin":
        return {**c.config, "recipients": [notify.mask_phone(n) for n in c.config["recipients"]]}
    return c.config


@router.get("/channels")
def channels(ctx: Viewer):
    return [{"id": c.id, "name": c.name, "kind": c.kind, "config": _config(c, ctx), "signed": bool(c.secret_enc), "enabled": c.enabled}
            for c in ctx.s.scalars(select(NotificationChannel).where(NotificationChannel.org_id == ctx.org_id).order_by(NotificationChannel.name))]


@router.post("/channels", status_code=201)
def add_channel(body: ChannelIn, ctx: Admin):
    config, secret = _channel(body, {})
    c = NotificationChannel(org_id=ctx.org_id, name=body.name, kind=body.kind, config=config, secret_enc=encrypt_json(secret) if secret else None)
    ctx.s.add(c)
    ctx.s.flush()
    audit(ctx.s, ctx.org_id, ctx.user, "channel.created", "channel", c.id, c.name)
    ctx.s.commit()
    return {"id": c.id}


@router.put("/channels/{cid}")
def edit_channel(cid: str, body: ChannelIn, ctx: Admin):
    c = ctx.get(NotificationChannel, cid, "Channel")
    if body.kind != c.kind:
        raise HTTPException(422, "The type of a channel cannot change. Add a new channel instead.")
    saved = decrypt_json(c.secret_enc) if c.secret_enc else {}
    config, secret = _channel(body, saved)
    audit(ctx.s, ctx.org_id, ctx.user, "channel.updated", "channel", c.id, body.name, {"secret_replaced": bool(secret) and secret != saved})
    c.name, c.config, c.secret_enc = body.name, config, encrypt_json(secret) if secret else None
    ctx.s.commit()
    return {"id": c.id}


@router.post("/channels/{cid}/test")
def test_channel(cid: str, ctx: Admin):
    """Sends a real message and reports what the receiver said."""
    c = ctx.get(NotificationChannel, cid, "Channel")
    from ..models import Notification
    n = Notification(severity="info", title=f"Test from {ctx.org.name}", body="This is a test message.", link="/app/notifications")
    secret = decrypt_json(c.secret_enc) if c.secret_enc else {}
    try:
        if c.kind == "webhook":
            detail = notify.deliver_webhook(c.config["url"], secret.get("signing_secret", ""), {"trigger": "test", "title": n.title})
        elif c.kind == "whatsapp":
            failed = []
            for to in c.config["recipients"]:
                try:
                    notify.deliver_whatsapp(to, c.config, secret.get("access_token", ""), n)
                except notify.PermanentError as exc:  # may concern this person only, so try the others
                    failed.append(f"{to}: {exc}")
            if failed:
                return {"ok": False, "detail": f"{len(failed)} of {len(c.config['recipients'])} refused. " + " ".join(failed[:3])}
            detail = f"WhatsApp accepted it for {len(c.config['recipients'])}. Check the phones to be sure it arrived."
        else:
            detail = "; ".join(notify.deliver_email(r, n) for r in c.config["recipients"])
    except Exception as exc:
        return {"ok": False, "detail": str(exc) or type(exc).__name__}
    return {"ok": True, "detail": detail}


@router.delete("/channels/{cid}", status_code=204)
def delete_channel(cid: str, ctx: Admin):
    c = ctx.get(NotificationChannel, cid, "Channel")
    for r in ctx.s.scalars(select(NotificationRule).where(NotificationRule.org_id == ctx.org_id)):
        r.channel_ids = [x for x in r.channel_ids if x != cid]
        r.escalate_channel_ids = [x for x in r.escalate_channel_ids if x != cid]
    audit(ctx.s, ctx.org_id, ctx.user, "channel.deleted", "channel", c.id, c.name)
    ctx.s.delete(c)
    ctx.s.commit()


class NRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    triggers: list[str] = Field(min_length=1)
    min_severity: Sev = "warning"
    site_id: str | None = None
    device_id: str | None = None
    incident_kind: str | None = None
    roles: list[Role] = []
    channel_ids: list[str] = []
    escalate_after_min: int | None = Field(None, ge=1, le=1440)
    escalate_roles: list[Role] = []
    escalate_channel_ids: list[str] = []
    enabled: bool = True


def _nrule(ctx: Ctx, b: NRuleIn) -> dict:
    if set(b.triggers) - set(notify.TRIGGERS):
        raise HTTPException(422, "Unknown trigger.")
    if not b.roles and not b.channel_ids:
        raise HTTPException(422, "Choose at least one role or channel to notify.")
    if b.escalate_after_min and not b.escalate_roles and not b.escalate_channel_ids:
        raise HTTPException(422, "Choose who to escalate to.")
    if b.site_id:
        ctx.get(Site, b.site_id, "Site")
    if b.device_id:
        ctx.get(Device, b.device_id, "Device")
    for c in {*b.channel_ids, *b.escalate_channel_ids}:
        ctx.get(NotificationChannel, c, "Channel")
    return {**b.model_dump(), "site_id": b.site_id or None, "device_id": b.device_id or None, "incident_kind": b.incident_kind or None}


@router.get("/notification-rules")
def nrules(ctx: Viewer):
    keys = NRuleIn.model_fields.keys()
    return {"triggers": notify.TRIGGERS, "items": [{"id": r.id, **{k: getattr(r, k) for k in keys}} for r in ctx.s.scalars(
        select(NotificationRule).where(NotificationRule.org_id == ctx.org_id).order_by(NotificationRule.name))]}


@router.post("/notification-rules", status_code=201)
def add_nrule(body: NRuleIn, ctx: Admin):
    r = NotificationRule(org_id=ctx.org_id, **_nrule(ctx, body))
    ctx.s.add(r)
    ctx.s.flush()
    audit(ctx.s, ctx.org_id, ctx.user, "notification_rule.created", "notification_rule", r.id, r.name)
    ctx.s.commit()
    return {"id": r.id}


@router.put("/notification-rules/{rid}")
def put_nrule(rid: str, body: NRuleIn, ctx: Admin):
    r = ctx.get(NotificationRule, rid, "Notification rule")
    for k, v in _nrule(ctx, body).items():
        setattr(r, k, v)
    audit(ctx.s, ctx.org_id, ctx.user, "notification_rule.updated", "notification_rule", r.id, r.name)
    ctx.s.commit()
    return {"ok": True}


@router.delete("/notification-rules/{rid}", status_code=204)
def delete_nrule(rid: str, ctx: Admin):
    r = ctx.get(NotificationRule, rid, "Notification rule")
    audit(ctx.s, ctx.org_id, ctx.user, "notification_rule.deleted", "notification_rule", r.id, r.name)
    ctx.s.delete(r)
    ctx.s.commit()


# ---------------------------------------------------------------- audit and system
@router.get("/audit")
def audit_log(ctx: Admin, q: str | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    query = select(AuditEntry).where(AuditEntry.org_id == ctx.org_id)
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(AuditEntry.action).like(like) | func.lower(AuditEntry.actor).like(like) | func.lower(AuditEntry.target).like(like))
    total = ctx.s.scalar(select(func.count()).select_from(query.subquery()))
    rows = ctx.s.scalars(query.order_by(AuditEntry.ts.desc(), AuditEntry.id.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [{"id": a.id, "ts": z.iso(a.ts), "actor": a.actor, "action": a.action, "target_type": a.target_type,
                                       "target": a.target, "detail": a.detail} for a in rows]}


@router.get("/system")
def system(ctx: Viewer):
    w = status.worker_state(ctx.s)
    return {"version": get_settings().version, "collector": {"alive": w["alive"], "beat_at": z.iso(w["beat_at"]), "started_at": z.iso(w["started_at"])},
            "simulator": bool(get_settings().simulator_control_url) and ctx.org.is_demo}


# ---------------------------------------------------------------- demonstration controls: these reach the simulator only
def _simulator(ctx: Ctx, method: str, path: str):
    url = get_settings().simulator_control_url
    if not url or not ctx.org.is_demo:
        raise HTTPException(404, "The simulator is not available in this workspace.")
    try:
        r = httpx.request(method, url.rstrip("/") + path, timeout=5, trust_env=False)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(exc.response.status_code, exc.response.json().get("detail", "The simulator refused.")) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "The simulator is not running.") from exc


@router.get("/simulator/scenarios")
def scenarios(ctx: Viewer):
    return _simulator(ctx, "GET", "/scenarios")


@router.post("/simulator/scenarios/{sid}")
def start_scenario(sid: str, ctx: Operator):
    if not sid.replace("-", "").isalnum():
        raise HTTPException(404, "Unknown scenario.")
    out = _simulator(ctx, "POST", f"/scenarios/{sid}/start")
    audit(ctx.s, ctx.org_id, ctx.user, "simulator.scenario_started", "scenario", sid, out.get("title", sid))
    ctx.s.commit()
    return out


@router.post("/simulator/reset")
def reset_simulator(ctx: Operator):
    out = _simulator(ctx, "POST", "/reset")
    audit(ctx.s, ctx.org_id, ctx.user, "simulator.reset", "scenario")
    ctx.s.commit()
    return out


__all__ = ["router", "Organization"]
