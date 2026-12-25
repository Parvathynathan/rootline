"""Machine manuals: add, search, and look at the exact page."""
from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ..models import Device, Manual, ManualPage
from ..services import manuals
from ..services.common import audit
from . import serialize as z
from .deps import Ctx, Engineer, Viewer

router = APIRouter(prefix="/api/manuals", tags=["manuals"])


def _out(m: Manual, devices: dict[str, Device]) -> dict:
    return {"id": m.id, "title": m.title, "filename": m.filename, "size": m.size, "pages": m.page_count, "empty_pages": m.empty_pages,
            "uploaded_by": m.uploaded_by, "created_at": z.iso(m.created_at),
            "devices": [{"id": i, "external_id": devices[i].external_id, "name": devices[i].name} for i in m.device_ids if i in devices]}


def _devices(ctx: Ctx) -> dict[str, Device]:
    return {d.id: d for d in ctx.s.scalars(select(Device).where(Device.org_id == ctx.org_id))}


def _check(ctx: Ctx, title: str, device_ids: list[str]) -> tuple[str, list[str]]:
    title = " ".join(title.split())
    if not title:
        raise HTTPException(422, "Give the manual a title.")
    known, ids = _devices(ctx), list(dict.fromkeys(device_ids))
    if any(i not in known for i in ids):
        raise HTTPException(404, "Device not found.")
    return title, ids


@router.get("")
def list_manuals(ctx: Viewer, device_id: str | None = None):
    known = _devices(ctx)
    rows = manuals.for_device(ctx.s, ctx.org_id, device_id) if device_id else ctx.s.scalars(
        select(Manual).where(Manual.org_id == ctx.org_id).order_by(Manual.title))
    return [_out(m, known) for m in rows]


@router.post("", status_code=201)
async def add_manual(request: Request, ctx: Engineer, title: Annotated[str, Query(max_length=200)], filename: Annotated[str, Query(max_length=200)] = "manual.pdf",
                     device_id: Annotated[list[str] | None, Query(max_length=500)] = None):
    """The request body is the PDF itself."""
    title, ids = await run_in_threadpool(_check, ctx, title, device_id or [])
    too_big = HTTPException(413, f"The file is larger than {manuals.MAX_BYTES // 1024 // 1024} MB. Split it into parts.")
    if int(request.headers.get("content-length") or 0) > manuals.MAX_BYTES:
        raise too_big
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > manuals.MAX_BYTES:
            raise too_big

    def store():
        try:
            m = manuals.add(ctx.s, ctx.org_id, title, re.sub(r"[^\w .()-]", "_", filename) or "manual.pdf", bytes(data), ids, ctx.user.name)
        except manuals.ManualError as exc:
            raise HTTPException(422, str(exc)) from exc
        audit(ctx.s, ctx.org_id, ctx.user, "manual.added", "manual", m.id, m.title, {"pages": m.page_count})
        ctx.s.commit()
        return _out(m, _devices(ctx))
    return await run_in_threadpool(store)


@router.get("/search")
def search(ctx: Viewer, q: Annotated[str, Query(min_length=2, max_length=300)], device_id: str | None = None, manual_id: str | None = None,
           limit: Annotated[int, Query(ge=1, le=50)] = 15):
    ids = None
    if device_id:
        ids = [m.id for m in manuals.for_device(ctx.s, ctx.org_id, ctx.get(Device, device_id, "Device").id)]
    if manual_id:
        ids = [ctx.get(Manual, manual_id, "Manual").id]
    return [h.public() for h in manuals.search(ctx.s, ctx.org_id, q, ids, limit)]


@router.get("/{mid}")
def get_manual(mid: str, ctx: Viewer):
    m = ctx.get(Manual, mid, "Manual")
    rows = ctx.s.execute(select(ManualPage.page, ManualPage.headings).where(ManualPage.manual_id == m.id).order_by(ManualPage.page)).all()
    return {**_out(m, _devices(ctx)), "contents": [{"page": p, "title": h} for p, hs in rows for h in hs][:400]}


class ManualIn(BaseModel):
    title: str = Field(max_length=200)
    device_ids: list[str] = Field([], max_length=500)


@router.put("/{mid}")
def edit_manual(mid: str, body: ManualIn, ctx: Engineer):
    m = ctx.get(Manual, mid, "Manual")
    m.title, m.device_ids = _check(ctx, body.title, body.device_ids)
    audit(ctx.s, ctx.org_id, ctx.user, "manual.updated", "manual", m.id, m.title, {"devices": len(m.device_ids)})
    ctx.s.commit()
    return _out(m, _devices(ctx))


@router.delete("/{mid}", status_code=204)
def delete_manual(mid: str, ctx: Engineer):
    m = ctx.get(Manual, mid, "Manual")
    audit(ctx.s, ctx.org_id, ctx.user, "manual.deleted", "manual", m.id, m.title)
    ctx.s.execute(delete(ManualPage).where(ManualPage.manual_id == m.id))
    ctx.s.delete(m)
    ctx.s.commit()


@router.get("/{mid}/pages/{number}")
def get_page(mid: str, number: int, ctx: Viewer):
    m = ctx.get(Manual, mid, "Manual")
    p = ctx.s.scalar(select(ManualPage).where(ManualPage.manual_id == m.id, ManualPage.page == number))
    if p is None:
        raise HTTPException(404, "There is no such page.")
    return {"page": p.page, "label": p.label, "section": p.headings[0] if p.headings else p.section, "text": p.text}


@router.get("/{mid}/pages/{number}/image")
def page_image(mid: str, number: int, ctx: Viewer, mark: Annotated[str, Query(max_length=600)] = ""):
    """The page as a picture, with the quoted words highlighted."""
    m = ctx.get(Manual, mid, "Manual")
    if not 1 <= number <= m.page_count:
        raise HTTPException(404, "There is no such page.")
    try:
        return Response(manuals.render_page(m.data, number, mark), media_type="image/png")
    except manuals.ManualError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{mid}/file")
def download(mid: str, ctx: Viewer):
    m = ctx.get(Manual, mid, "Manual")
    name = m.filename.encode("ascii", "replace").decode().replace("?", "_")
    return Response(m.data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})
