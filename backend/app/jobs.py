"""A small, durable job queue on PostgreSQL.

Why not Celery/Redis: every job here is coarse (an OCR page, a catalogue sync, an
ebook build); PostgreSQL's SELECT ... FOR UPDATE SKIP LOCKED gives at-least-once
delivery, retries and an inspectable history without another service to run and
back up. Workers are plain processes (`python -m app.cli worker`); run as many as
the machine has cores for OCR.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import signal
import socket
import time
import traceback
from collections.abc import Callable

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal
from .models import Job, now

log = logging.getLogger("pgr.jobs")
HANDLERS: dict[str, Callable[[Session, Job], dict | None]] = {}
STALE_AFTER = dt.timedelta(minutes=15)


def handler(kind: str):
    def deco(fn):
        HANDLERS[kind] = fn
        return fn

    return deco


def enqueue(db: Session, kind: str, payload: dict | None = None, *, priority: int = 100, max_attempts: int = 3, run_after: dt.datetime | None = None, dedupe: bool = False) -> Job:
    if dedupe:
        existing = db.scalar(
            select(Job).where(Job.kind == kind, Job.payload == (payload or {}), Job.status.in_(("queued", "running")))
        )
        if existing:
            return existing
    job = Job(kind=kind, payload=payload or {}, priority=priority, max_attempts=max_attempts, run_after=run_after or now())
    db.add(job)
    db.flush()
    return job


def claim(db: Session, worker_id: str) -> Job | None:
    row = db.execute(
        text(
            """
            UPDATE jobs SET status='running', locked_by=:w, locked_at=now(), heartbeat_at=now(), attempts=attempts+1
            WHERE id = (
                SELECT id FROM jobs WHERE status='queued' AND run_after <= now()
                ORDER BY priority, id FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING id"""
        ),
        {"w": worker_id},
    ).first()
    db.commit()
    return db.get(Job, row[0]) if row else None


def recover_stale(db: Session) -> int:
    """Re-queue jobs whose worker died (no heartbeat for STALE_AFTER)."""
    res = db.execute(
        update(Job)
        .where(Job.status == "running", Job.heartbeat_at < now() - STALE_AFTER)
        .values(status="queued", locked_by=None, last_error="worker stopped responding; re-queued")
    )
    db.commit()
    return res.rowcount or 0


def heartbeat(db: Session, job: Job, progress: dict | None = None) -> None:
    job.heartbeat_at = now()
    if progress is not None:
        job.progress = progress
    db.commit()


def run_one(db: Session, job: Job) -> None:
    fn = HANDLERS.get(job.kind)
    try:
        if fn is None:
            raise RuntimeError(f"no handler for job kind {job.kind!r}")
        result = fn(db, job)
        job = db.merge(job)
        job.status = "done"
        job.result = result or {}
        job.finished_at = now()
        db.commit()
    except Exception as e:  # retry with backoff
        db.rollback()
        job = db.get(Job, job.id)
        job.last_error = f"{e!r}\n{traceback.format_exc()[-3000:]}"
        if job.attempts >= job.max_attempts:
            job.status = "failed"
            job.finished_at = now()
        else:
            job.status = "queued"
            job.run_after = now() + dt.timedelta(seconds=30 * 2 ** job.attempts)
        job.locked_by = None
        db.commit()
        log.warning("job %s (%s) failed: %r", job.id, job.kind, e)


_stop = False


def run_worker(once: bool = False) -> None:
    from . import job_handlers  # noqa: F401  registers handlers

    global _stop
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    signal.signal(signal.SIGTERM, lambda *_: globals().__setitem__("_stop", True))
    log.info("worker %s started with handlers: %s", worker_id, sorted(HANDLERS))
    last_recover = 0.0
    while not _stop:
        db = SessionLocal()
        try:
            if time.monotonic() - last_recover > 60:
                recover_stale(db)
                last_recover = time.monotonic()
            job = claim(db, worker_id)
            if job is None:
                if once:
                    return
                time.sleep(get_settings().worker_poll_seconds)
                continue
            log.info("running job %s %s", job.id, job.kind)
            run_one(db, job)
        finally:
            db.close()


def drain(max_jobs: int = 10_000) -> int:
    """Run queued jobs in-process until none are left (tests, small installs)."""
    from . import job_handlers  # noqa: F401

    n = 0
    while n < max_jobs:
        db = SessionLocal()
        try:
            job = claim(db, "drain")
            if job is None:
                return n
            run_one(db, job)
            n += 1
        finally:
            db.close()
    return n


def schedule_periodic(db: Session) -> list[int]:
    """Safe to call every hour from cron or the scheduler service: each job type is only
    enqueued when its period has passed. Daily: incremental sync, retries, availability batch.
    Hourly: release abandoned task claims. Weekly (Mondays, after PG rebuilds its feeds): full sync."""

    def due(kind: str, hours: float) -> bool:
        last = db.scalar(select(func.max(Job.created_at)).where(Job.kind == kind))
        return last is None or now() - last > dt.timedelta(hours=hours)

    ids = []
    for kind, payload, hours, prio in (
        ("catalog.incremental", None, 20, 100),
        ("catalog.retry", None, 20, 100),
        ("catalog.availability", {"batch": 500}, 20, 200),
        ("tasks.expire", None, 0.9, 10),
    ):
        if due(kind, hours):
            ids.append(enqueue(db, kind, payload, dedupe=True, priority=prio).id)
    if now().weekday() == 0 and due("catalog.full", 6 * 24):
        ids.append(enqueue(db, "catalog.full", dedupe=True, priority=150).id)
    db.commit()
    return ids
