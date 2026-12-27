"""Service Desk: ask for help, talk about it, and record what solved it. It never sends anything to equipment."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import case, func, or_, select

from ..db import utcnow
from ..models import Delivery, Device, Incident, Membership, Notification, ServiceMessage, ServicePhoto, ServiceRequest, User
from ..services import service as desk
from ..services.common import audit, next_ref
from . import serialize as z
from .deps import Admin, Ctx, Engineer, Operator, Viewer

router = APIRouter(prefix="/api/service", tags=["service desk"])
OPEN = ("new", "in_progress", "waiting")


def _said(x: str) -> str:
    x = x.replace("\x00", "").strip()
    if not x:
        raise ValueError("write something first")
    return x


Text = Annotated[str, Field(max_length=4000), AfterValidator(_said)]


def _person(u: User | None) -> dict | None:
    return {"id": u.id, "name": u.name} if u else None


def _out(r: ServiceRequest) -> dict:
    return {"id": r.id, "ref": r.ref, "title": r.title, "kind": r.kind, "urgent": r.urgent, "status": r.status, "opened_by": _person(r.opener),
            "assignee": _person(r.assignee), "device": {"id": r.device.id, "external_id": r.device.external_id, "name": r.device.name} if r.device else None,
            "created_at": z.iso(r.created_at), "last_activity_at": z.iso(r.last_activity_at), "awaiting_since": z.iso(r.awaiting_since),
            "solved_at": z.iso(r.solved_at), "closed_at": z.iso(r.closed_at), "solution": r.solution}


def _lock(ctx: Ctx, rid: str, *states: str) -> ServiceRequest:
    """Two people often act on a request at the same moment, so every change starts by holding it."""
    r = ctx.s.scalar(select(ServiceRequest).where(ServiceRequest.id == rid, ServiceRequest.org_id == ctx.org_id)
                     .with_for_update(of=ServiceRequest).execution_options(populate_existing=True))
    if r is None:
        raise HTTPException(404, "Request not found.")
    if states and r.status not in states:
        raise HTTPException(409, {"solved": "This request is already solved.", "closed": "This request is closed. Reopen it first."}
                            .get(r.status, "This request is not solved yet."))
    return r


def _done(ctx: Ctx, r: ServiceRequest, action: str = "", detail: dict | None = None) -> dict:
    if action:
        audit(ctx.s, ctx.org_id, ctx.user, f"service.{action}", "service_request", r.id, f"{r.ref} {r.title}", detail)
    ctx.s.commit()
    return _out(r)


# ---------------------------------------------------------------- reading
@router.get("/summary")
def summary(ctx: Viewer):
    """How many requests need this person: unanswered ones for the team, answered ones for whoever asked."""
    mine = ServiceRequest.opened_by == ctx.user.id
    need = mine & ServiceRequest.status.in_(["waiting", "solved"])
    if ctx.role in desk.TEAM:
        need = need | (ServiceRequest.status == "new") & ~mine | (ServiceRequest.assignee_id == ctx.user.id) & ServiceRequest.awaiting_since.is_not(None)
    return {"attention": ctx.s.scalar(select(func.count()).select_from(ServiceRequest).where(ServiceRequest.org_id == ctx.org_id, need))}


@router.get("/requests")
def list_requests(ctx: Viewer, status: Literal["open", "new", "in_progress", "waiting", "solved", "closed", "all"] = "open", who: Literal["", "opened", "assigned"] = "",
                  device_id: str | None = None, site_id: str | None = None, q: str | None = None,
                  limit: Annotated[int, Query(ge=1, le=200)] = 25, offset: Annotated[int, Query(ge=0)] = 0):
    query = select(ServiceRequest).where(ServiceRequest.org_id == ctx.org_id)
    if status != "all":
        query = query.where(ServiceRequest.status.in_(OPEN if status == "open" else [status]))
    if who:
        query = query.where((ServiceRequest.opened_by if who == "opened" else ServiceRequest.assignee_id) == ctx.user.id)
    if device_id:
        query = query.where(ServiceRequest.device_id == device_id)
    if site_id:  # a request about no particular machine belongs to every site
        query = query.outerjoin(Device, Device.id == ServiceRequest.device_id).where(or_(Device.site_id == site_id, ServiceRequest.device_id.is_(None)))
    if q:
        like = f"%{q.lower()}%"
        said = select(ServiceMessage.request_id).where(ServiceMessage.org_id == ctx.org_id, ServiceMessage.kind != "event", func.lower(ServiceMessage.text).like(like))
        query = query.where(or_(func.lower(ServiceRequest.ref).like(like), func.lower(ServiceRequest.title).like(like),
                                func.lower(ServiceRequest.solution).like(like), ServiceRequest.id.in_(said)))
    total = ctx.s.scalar(select(func.count()).select_from(query.subquery()))
    first = case((ServiceRequest.status == "new", 0), (ServiceRequest.status.in_(OPEN), 1), else_=2)
    rows = ctx.s.scalars(query.order_by(first, case((ServiceRequest.status.in_(OPEN) & ServiceRequest.urgent, 0), else_=1),
                                        ServiceRequest.last_activity_at.desc()).limit(limit).offset(offset))
    return {"items": [_out(r) for r in rows], "total": total}


@router.get("/requests/{rid}")
def get_request(rid: str, ctx: Viewer):
    r = ctx.get(ServiceRequest, rid, "Request")
    inc = ctx.s.get(Incident, r.incident_id) if r.incident_id else None
    rows = ctx.s.scalars(select(ServiceMessage).where(ServiceMessage.request_id == r.id).order_by(ServiceMessage.id)).all()
    return {**_out(r), "incident": {"id": inc.id, "ref": inc.ref, "title": inc.title, "status": inc.status} if inc else None,
            "on_team": desk.is_team(r, ctx.user, ctx.role), "messages": [
                {"id": m.id, "ts": z.iso(m.ts), "kind": m.kind, "author_id": m.author_id, "author": m.author, "from_team": m.from_team, "text": m.text} for m in rows]}


@router.get("/photos/{mid}")
def photo(mid: int, ctx: Viewer):
    p = ctx.s.get(ServicePhoto, mid)
    if p is None or p.org_id != ctx.org_id:
        raise HTTPException(404, "Photo not found.")
    return Response(p.data, media_type="image/jpeg")


@router.post("/requests/{rid}/read")
def mark_read(rid: str, ctx: Viewer):
    r = ctx.get(ServiceRequest, rid, "Request")
    for d in ctx.s.scalars(select(Delivery).join(Notification).where(Delivery.org_id == ctx.org_id, Delivery.user_id == ctx.user.id, Delivery.read_at.is_(None),
                                                                     Notification.link == desk.link(r))):
        d.read_at = utcnow()
    ctx.s.commit()
    return {"ok": True}


# ---------------------------------------------------------------- asking and talking
class RequestIn(BaseModel):
    title: Annotated[str, Field(max_length=160), AfterValidator(lambda x: _said(" ".join(x.split())))]
    text: str = Field("", max_length=4000)
    kind: Literal["question", "issue"] = "issue"
    urgent: bool = False
    device_id: str | None = None
    incident_id: str | None = None


@router.post("/requests", status_code=201)
def ask(b: RequestIn, ctx: Operator):
    s, now = ctx.s, utcnow()
    inc = ctx.get(Incident, b.incident_id, "Incident") if b.incident_id else None
    device = ctx.get(Device, b.device_id, "Device") if b.device_id else inc.device if inc else None
    if inc and device.id != inc.device_id:
        raise HTTPException(422, "This incident belongs to another device.")
    r = ServiceRequest(org_id=ctx.org_id, ref=next_ref(s, ctx.org_id, "service", "REQ"), title=b.title, kind=b.kind, urgent=b.urgent, device_id=device.id if device else None,
                       incident_id=inc.id if inc else None, opened_by=ctx.user.id, created_at=now, last_activity_at=now)
    desk.await_team(r, now)
    s.add(r)
    s.flush()
    if text := b.text.replace("\x00", "").strip():
        desk.say(s, r, text, now, user=ctx.user, kind="message")
    told = desk.call_team(s, r, ctx.user, f"{'Urgent: ' if b.urgent else ''}{ctx.user.name} asks for help", f"{r.ref}: {r.title}", now)
    desk.say(s, r, f"{told} {'person was' if told == 1 else 'people were'} notified: engineers and administrators." if told else
             "Nobody could be notified. No other engineer or administrator is active with notifications on. Contact someone directly.", now)
    return {**_done(ctx, r, "opened", {"urgent": b.urgent}), "notified": told}


def _spoke(ctx: Ctx, r: ServiceRequest, kind: str, text: str, needs_answer: bool = False) -> ServiceMessage:
    """What a new message means for the request, whichever side wrote it."""
    now, helping = utcnow(), desk.is_team(r, ctx.user, ctx.role)
    m = desk.say(ctx.s, r, text, now, user=ctx.user, kind=kind, from_team=helping)
    if helping:
        if r.assignee_id is None and r.status in OPEN:
            r.assignee_id = ctx.user.id
            desk.say(ctx.s, r, f"{ctx.user.name} is helping with this.", now)
            audit(ctx.s, ctx.org_id, ctx.user, "service.taken", "service_request", r.id, f"{r.ref} {r.title}")
        if r.status in OPEN:
            r.status = "waiting" if needs_answer else "in_progress"
            desk.await_team(r, None)
    elif r.status in OPEN:
        r.status = "in_progress" if r.assignee_id else "new"
        if r.awaiting_since is None:  # a second message does not restart the clock
            desk.await_team(r, now)
    what = "sent a photo" if kind == "photo" else "needs an answer from you" if helping and needs_answer else "replied"
    desk.tell_other_side(ctx.s, r, ctx.user, helping, f"{ctx.user.name} {what}: {r.ref}", text[:500] or r.title, now)
    return m


class MessageIn(BaseModel):
    text: Text
    needs_answer: bool = False


@router.post("/requests/{rid}/messages", status_code=201)
def send(rid: str, b: MessageIn, ctx: Operator):
    r = _lock(ctx, rid, *OPEN, "solved")
    _spoke(ctx, r, "message", b.text, b.needs_answer)
    return _done(ctx, r)


@router.post("/requests/{rid}/photos", status_code=201)
async def send_photo(rid: str, request: Request, ctx: Operator):
    """The request body is the picture itself."""
    too_big = HTTPException(413, f"The photo is larger than {desk.MAX_PHOTO_BYTES // 1024 // 1024} MB. Take it at a lower resolution.")
    if int(request.headers.get("content-length") or 0) > desk.MAX_PHOTO_BYTES:
        raise too_big
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > desk.MAX_PHOTO_BYTES:
            raise too_big

    def store():
        ctx.get(ServiceRequest, rid, "Request")
        try:
            jpeg = desk.clean_photo(bytes(data))
        except desk.PhotoError as exc:
            raise HTTPException(422, str(exc)) from exc
        r = _lock(ctx, rid, *OPEN, "solved")
        if ctx.s.scalar(select(func.count()).select_from(ServiceMessage).where(ServiceMessage.request_id == r.id, ServiceMessage.kind == "photo")) >= desk.MAX_PHOTOS:
            raise HTTPException(409, f"A request can hold {desk.MAX_PHOTOS} photos.")
        desk.add_photo(ctx.s, _spoke(ctx, r, "photo", ""), jpeg)
        return _done(ctx, r)
    return await run_in_threadpool(store)


class UrgentIn(BaseModel):
    urgent: bool


@router.put("/requests/{rid}/urgent")
def set_urgent(rid: str, b: UrgentIn, ctx: Operator):
    r = _lock(ctx, rid, *OPEN)
    if r.urgent == b.urgent:
        return _out(r)
    now, r.urgent = utcnow(), b.urgent
    desk.say(ctx.s, r, f"{ctx.user.name} marked this as {'urgent' if b.urgent else 'not urgent'}.", now)
    if b.urgent:
        desk.call_team(ctx.s, r, ctx.user, f"Now urgent: {r.ref}", r.title, now)
    return _done(ctx, r, "urgency_changed", {"urgent": b.urgent})


# ---------------------------------------------------------------- helping
class TakeIn(BaseModel):
    from_id: str | None = None  # who the person saw as the owner when they pressed the button


def _hand_to(ctx: Ctx, r: ServiceRequest, user: User, event: str, action: str) -> dict:
    now = utcnow()
    r.assignee_id = user.id
    if r.status == "new":
        r.status = "in_progress"
    if r.awaiting_since:  # taking it is not an answer yet, so the clock starts again for the new owner
        desk.await_team(r, now)
    desk.say(ctx.s, r, event, now)
    if r.opened_by != user.id:
        desk.tell_other_side(ctx.s, r, ctx.user, True, f"{user.name} is helping you: {r.ref}", r.title, now)
    ctx.s.flush()
    ctx.s.refresh(r, ["assignee"])
    return _done(ctx, r, action, {"to": user.email})


@router.post("/requests/{rid}/take")
def take(rid: str, b: TakeIn, ctx: Engineer):
    r = _lock(ctx, rid, *OPEN)
    if r.assignee_id == ctx.user.id:
        return _out(r)
    if r.assignee_id != b.from_id:
        raise HTTPException(409, f"{r.assignee.name} has just taken this request." if r.assignee else "This request has changed. Try again.")
    return _hand_to(ctx, r, ctx.user, f"{ctx.user.name} {'took this over from ' + r.assignee.name if r.assignee else 'is helping with this'}.", "taken")


class AssignIn(BaseModel):
    user_id: str


@router.put("/requests/{rid}/assignee")
def assign(rid: str, b: AssignIn, ctx: Admin):
    r = _lock(ctx, rid, *OPEN)
    m = ctx.s.scalar(select(Membership).where(Membership.org_id == ctx.org_id, Membership.user_id == b.user_id))
    if m is None or m.role not in desk.TEAM or not m.user.is_active:
        raise HTTPException(422, "Choose an active engineer or administrator.")
    if r.assignee_id == m.user_id:
        return _out(r)
    out = _hand_to(ctx, r, m.user, f"{ctx.user.name} asked {m.user.name} to help with this.", "assigned")
    if m.user_id != ctx.user.id:
        desk.tell_other_side(ctx.s, r, ctx.user, False, f"{ctx.user.name} asked you to help: {r.ref}", r.title, utcnow())
        ctx.s.commit()
    return out


class SolveIn(BaseModel):
    solution: Text


@router.post("/requests/{rid}/solve")
def solve(rid: str, b: SolveIn, ctx: Engineer):
    r, now = _lock(ctx, rid, *OPEN), utcnow()
    r.status, r.solution, r.solved_by, r.solved_at = "solved", b.solution, ctx.user.id, now
    r.assignee_id = r.assignee_id or ctx.user.id
    desk.await_team(r, None)
    desk.say(ctx.s, r, f"{ctx.user.name} marked this as solved.", now)
    desk.tell_other_side(ctx.s, r, ctx.user, True, f"Solved? Please check: {r.ref}", b.solution[:500], now)
    return _done(ctx, r, "solved")


# ---------------------------------------------------------------- the floor has the last word
@router.post("/requests/{rid}/confirm")
def confirm(rid: str, ctx: Operator):
    r, now = _lock(ctx, rid, "solved"), utcnow()
    if r.solved_by == ctx.user.id and r.opened_by != ctx.user.id:
        raise HTTPException(403, "Someone other than the person who solved it has to confirm.")
    r.status, r.closed_at = "closed", now
    desk.say(ctx.s, r, f"{ctx.user.name} confirmed that it works.", now)
    if r.assignee_id and r.assignee_id != ctx.user.id:
        desk.tell_other_side(ctx.s, r, ctx.user, False, f"{ctx.user.name} confirmed it works: {r.ref}", r.title, now)
    return _done(ctx, r, "confirmed")


class ReopenIn(BaseModel):
    text: Text


@router.post("/requests/{rid}/reopen")
def reopen(rid: str, b: ReopenIn, ctx: Operator):
    r, now = _lock(ctx, rid, "solved", "closed"), utcnow()
    r.status, r.solved_at, r.closed_at, r.solved_by = "in_progress" if r.assignee_id else "new", None, None, None
    desk.await_team(r, now)
    desk.say(ctx.s, r, f"{ctx.user.name} reopened this.", now)
    desk.say(ctx.s, r, b.text, now, user=ctx.user, kind="message", from_team=desk.is_team(r, ctx.user, ctx.role))
    desk.tell_other_side(ctx.s, r, ctx.user, False, f"Not solved yet: {r.ref}", b.text[:500], now)
    return _done(ctx, r, "reopened")
