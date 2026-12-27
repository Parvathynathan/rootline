from __future__ import annotations

import asyncio
import contextlib
import logging
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from .api import admin, assets, auth, live, manuals, operations, service
from .config import get_settings
from .db import engine
from .worker import run_worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("asyncua").setLevel(logging.ERROR)
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings().encryption_keys()  # fail at startup, not on first use
    task = asyncio.create_task(run_worker()) if get_settings().run_worker else None
    yield
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title=f"{get_settings().product_name} API", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


@app.exception_handler(OperationalError)
async def database_unavailable(request: Request, exc: OperationalError):
    logging.getLogger("app").error("database unavailable: %s", str(exc.orig).splitlines()[0])
    return JSONResponse({"detail": "The database is unavailable. Try again shortly."}, 503, {"Retry-After": "5"})


@app.middleware("http")
async def guard(request: Request, call_next):
    # The session cookie is SameSite=Strict; checking Origin as well covers older browsers.
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith("/api/"):
        allowed = {o.strip() for o in get_settings().allowed_origins.split(",") if o.strip()}
        if urlparse(origin).netloc != request.headers.get("host") and origin not in allowed:
            return JSONResponse({"detail": "Request origin is not allowed."}, 403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if not request.url.path.startswith("/api/docs"):
        response.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                                       "font-src 'self' data:; frame-ancestors 'none'; base-uri 'self'")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/api/health", tags=["platform"])
def health():
    with engine.connect() as c:
        c.execute(text("SELECT 1"))
    return {"status": "ok"}


for r in (auth.router, assets.router, operations.router, live.router, manuals.router, service.router, admin.router):
    app.include_router(r)


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    dist = get_settings().frontend_dist.resolve()
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found."}, 404)
    target = (dist / path).resolve()
    if path and target.is_file() and target.is_relative_to(dist):
        return FileResponse(target, headers={"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else None)
    index = dist / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "The web client has not been built. Run npm run build in frontend/."}, 404)
