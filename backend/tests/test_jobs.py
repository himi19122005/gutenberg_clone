"""Background jobs: failure with retries and back-off, manual retry from the admin API,
and recovery of jobs whose worker died."""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import jobs
from app.main import app
from app.models import Job, User, now


def test_failed_job_backoff_and_manual_retry(db):
    j = jobs.enqueue(db, "no.such.kind", {"x": 1}, max_attempts=2)
    db.commit()
    jobs.drain()
    db.expire_all()
    j = db.get(Job, j.id)
    assert j.status == "queued" and j.run_after > now() and "no handler" in j.last_error  # first failure: retried later
    j.run_after = now() - dt.timedelta(seconds=1)
    db.commit()
    jobs.drain()
    db.expire_all()
    j = db.get(Job, j.id)
    assert j.status == "failed" and j.attempts == 2

    c = TestClient(app)
    c.post("/api/auth/register", json={"email": "jobs-admin@example.org", "password": "password-123", "display_name": "Admin"})
    u = db.scalar(select(User).where(User.email == "jobs-admin@example.org"))
    u.role = "admin"
    db.commit()
    failed = c.get("/api/admin/jobs", params={"status": "failed"}).json()
    rows = failed["jobs"] if isinstance(failed, dict) else failed
    assert any(r["id"] == j.id for r in rows)
    assert c.post(f"/api/admin/jobs/{j.id}/retry").status_code == 200
    db.expire_all()
    j = db.get(Job, j.id)
    assert j.status == "queued" and j.attempts == 0
    assert c.post(f"/api/admin/jobs/{j.id}/cancel").status_code == 200


def test_stale_running_job_is_recovered(db):
    j = jobs.enqueue(db, "no.such.kind.2", {})
    db.commit()
    j.status, j.locked_by = "running", "dead-worker"
    j.heartbeat_at = now() - dt.timedelta(hours=1)
    db.commit()
    assert jobs.recover_stale(db) >= 1
    db.expire_all()
    j = db.get(Job, j.id)
    assert j.status == "queued" and j.locked_by is None
    j.status = "cancelled"
    db.commit()
