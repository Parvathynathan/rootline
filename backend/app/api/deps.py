from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal, utcnow
from ..models import ROLES, AuthSession, Membership, Organization, User
from ..security import token_hash

COOKIE = "rl_session"


def get_db():
    s = SessionLocal()
    try:
        yield s
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


DB = Annotated[Session, Depends(get_db)]


def get_user(request: Request, s: DB) -> User:
    token = request.cookies.get(COOKIE)
    row = s.get(AuthSession, token_hash(token)) if token else None
    if row is None or row.expires_at < utcnow():
        raise HTTPException(401, "Sign in to continue.")
    user = s.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "This account is disabled.")
    return user


CurrentUser = Annotated[User, Depends(get_user)]


@dataclass
class Ctx:
    """The caller, resolved to one organisation. Every query below filters on ctx.org_id."""

    s: Session
    user: User
    org: Organization
    member: Membership

    @property
    def org_id(self) -> str:
        return self.org.id

    @property
    def role(self) -> str:
        return self.member.role

    def get(self, model, id_: str, what: str = "Record"):
        """Fetch by id inside this tenant. Another tenant's id looks exactly like a missing one."""
        row = s_get(self.s, model, id_)
        if row is None or row.org_id != self.org_id:
            raise HTTPException(404, f"{what} not found.")
        return row


def s_get(s: Session, model, id_):
    return s.scalar(select(model).where(model.id == id_))


def get_ctx(s: DB, user: CurrentUser, x_org_id: Annotated[str | None, Header()] = None) -> Ctx:
    q = select(Membership).where(Membership.user_id == user.id)
    if x_org_id:
        q = q.where(Membership.org_id == x_org_id)
    member = s.scalar(q.order_by(Membership.org_id).limit(1))
    if member is None:
        raise HTTPException(403, "You do not have access to this organization.")
    return Ctx(s, user, s.get(Organization, member.org_id), member)


def require(role: str):
    def check(ctx: Annotated[Ctx, Depends(get_ctx)]) -> Ctx:
        if ROLES.index(ctx.role) < ROLES.index(role):
            raise HTTPException(403, f"This needs the {role} role. You are signed in as {ctx.role}.")
        return ctx
    return check


Viewer = Annotated[Ctx, Depends(get_ctx)]
Operator = Annotated[Ctx, Depends(require("operator"))]
Engineer = Annotated[Ctx, Depends(require("engineer"))]
Admin = Annotated[Ctx, Depends(require("admin"))]
