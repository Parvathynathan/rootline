from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select

from ..config import get_settings
from ..db import utcnow
from ..models import AuthSession, Membership, Organization, User
from ..security import DUMMY_HASH, hash_password, new_token, token_hash, verify_password
from ..services.common import audit
from .deps import COOKIE, DB, CurrentUser

router = APIRouter(prefix="/api", tags=["auth"])
MAX_FAILURES, LOCK_FOR = 5, timedelta(minutes=15)


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


@router.get("/meta")
def meta():
    cfg = get_settings()
    return {"product": cfg.product_name, "demo_mode": cfg.demo_mode}


@router.post("/auth/login")
def login(body: Login, response: Response, s: DB):
    cfg, now = get_settings(), utcnow()
    user = s.scalar(select(User).where(User.email == body.email.lower()))
    if user and user.locked_until and user.locked_until > now:
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if not user or not ok or not user.is_active:
        if user:
            user.failed_logins += 1
            if user.failed_logins >= MAX_FAILURES:
                user.locked_until, user.failed_logins = now + LOCK_FOR, 0
            s.commit()
        raise HTTPException(401, "Email or password is incorrect.")
    user.failed_logins, user.locked_until = 0, None
    token = new_token()
    s.add(AuthSession(token_hash=token_hash(token), user_id=user.id, expires_at=now + timedelta(hours=cfg.session_hours)))
    for m in s.scalars(select(Membership).where(Membership.user_id == user.id)):
        audit(s, m.org_id, user, "auth.signed_in", "user", user.id, user.email)
    s.commit()
    response.set_cookie(COOKIE, token, max_age=cfg.session_hours * 3600, httponly=True, samesite="strict",
                        secure=cfg.cookie_secure or cfg.environment == "production", path="/")
    return {"ok": True}


@router.post("/auth/logout")
def logout(request: Request, response: Response, s: DB):
    token = request.cookies.get(COOKIE)
    if token:
        s.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(token)))
        s.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(user: CurrentUser, s: DB):
    rows = s.execute(select(Membership, Organization).join(Organization, Organization.id == Membership.org_id)
                     .where(Membership.user_id == user.id).order_by(Organization.name)).all()
    return {"id": user.id, "name": user.name, "email": user.email, "organizations": [
        {"id": o.id, "name": o.name, "role": m.role, "is_demo": o.is_demo, "notify_min_severity": m.notify_min_severity,
         "notify_muted": m.notify_muted} for m, o in rows]}


class PasswordChange(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=12, max_length=200)


@router.post("/auth/password")
def change_password(body: PasswordChange, request: Request, user: CurrentUser, s: DB):
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(422, "The current password is incorrect.")
    user.password_hash = hash_password(body.new)
    keep = token_hash(request.cookies[COOKIE])
    s.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.token_hash != keep))
    s.commit()
    return {"ok": True}
