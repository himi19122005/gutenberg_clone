from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .config import get_settings
from .db import SessionLocal
from .routers import admin, catalog, reader, users, volunteer

log = logging.getLogger("pgr.api")
settings = get_settings()

app = FastAPI(title="Gutenberg Reimagined API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def timing(request: Request, call_next):
    t = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - t) * 1000
    response.headers["Server-Timing"] = f"app;dur={ms:.1f}"
    if ms > 1500:
        log.warning("slow request %s %s %.0fms", request.method, request.url.path, ms)
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Something went wrong on our side. Please try again."}, status_code=500)


@app.get("/api/health")
def health():
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        queued = db.execute(text("SELECT count(*) FROM jobs WHERE status='queued'")).scalar_one()
        return {"ok": True, "db": "up", "queued_jobs": queued}
    finally:
        db.close()


for r in (catalog.router, reader.router, users.router, volunteer.router, admin.router):
    app.include_router(r)
