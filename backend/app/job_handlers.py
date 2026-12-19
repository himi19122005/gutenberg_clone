"""Background job handlers (registered with the queue in jobs.py)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from .catalog import sync
from .config import get_settings
from .jobs import handler
from .models import Book, DigProject, Job
from .pipeline import ingest, publish
from .pipeline.tasks import expire_claims
from .services import pgclient


@handler("catalog.full")
def _full(db: Session, job: Job):
    run = sync.full_sync(db, download=job.payload.get("download", True))
    if run.status == "done":
        v = sync.verify_catalog(db)
        return {"run": run.id, "verify_run": v.id, "verify": v.status}
    raise RuntimeError(f"full sync failed: {run.stats}")


@handler("catalog.incremental")
def _incr(db: Session, job: Job):
    run = sync.incremental_sync(db)
    return {"run": run.id, "inserted": run.inserted, "updated": run.updated, "failed": run.failed}


@handler("catalog.ids")
def _ids(db: Session, job: Job):
    run = sync.sync_ids(db, [int(i) for i in job.payload["ids"]], kind="manual")
    return {"run": run.id}


@handler("catalog.retry")
def _retry(db: Session, job: Job):
    run = sync.retry_failed(db)
    return {"run": run.id if run else None}


@handler("catalog.availability")
def _avail(db: Session, job: Job):
    run = sync.check_availability(db, batch=int(job.payload.get("batch", 200)))
    return {"run": run.id, **run.stats}


@handler("catalog.verify")
def _verify(db: Session, job: Job):
    run = sync.verify_catalog(db)
    return {"run": run.id, "status": run.status}


@handler("covers.fetch")
def _cover(db: Session, job: Job):
    from .routers.catalog import cover_path

    bid, size = int(job.payload["book_id"]), job.payload.get("size", "medium")
    p = cover_path(bid, size)
    if p.exists():
        return {"cached": True}
    b = db.get(Book, bid)
    url = b.cover_medium if size == "medium" else b.cover_small
    if not url:
        return {"no_cover": True}
    mirror = get_settings().pg_files_mirror_url
    if mirror:
        url = url.replace("https://www.gutenberg.org", mirror.rstrip("/"))
    r = pgclient.get(url)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
        return {"status": r.status_code}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(r.content)
    return {"bytes": len(r.content)}


@handler("covers.warm")
def _warm(db: Session, job: Job):
    """Queue covers for the most-read books so the home page shows real covers."""
    from sqlalchemy import select

    from .jobs import enqueue
    from .routers.catalog import cover_path

    n = 0
    for (bid,) in db.execute(select(Book.id).where(Book.cover_medium.is_not(None), Book.is_available.is_(True)).order_by(Book.downloads.desc()).limit(int(job.payload.get("limit", 500)))):
        if not cover_path(bid, "medium").exists():
            enqueue(db, "covers.fetch", {"book_id": bid, "size": "medium"}, priority=150, dedupe=True)
            n += 1
    db.commit()
    return {"queued": n}


@handler("pipeline.extract")
def _extract(db: Session, job: Job):
    return ingest.extract_pages(db, int(job.payload["source_file_id"]))


@handler("pipeline.ocr")
def _ocr(db: Session, job: Job):
    return ingest.ocr_page(db, int(job.payload["page_id"]), job.payload.get("engine"))


@handler("pipeline.reanalyse")
def _reanalyse(db: Session, job: Job):
    return ingest.reanalyse_page(db, int(job.payload["page_id"]))


@handler("pipeline.qa")
def _qa(db: Session, job: Job):
    from .jobs import enqueue

    project = db.get(DigProject, int(job.payload["project_id"]))
    was = project.status
    run = publish.run_qa(db, project)
    if run.passed and job.payload.get("auto_build") and was == "proofreading":
        # all pages reviewed and checks passed: format the book and hand it to a human reviewer
        enqueue(db, "pipeline.build", {"project_id": project.id}, dedupe=True)
        db.commit()
    return {"qa_run": run.id, "passed": run.passed}


@handler("pipeline.build")
def _build(db: Session, job: Job):
    pub = publish.build_publication(db, db.get(DigProject, int(job.payload["project_id"])), None)
    return {"publication": pub.id, "ok": pub.checks.get("ok")}


@handler("tasks.expire")
def _expire(db: Session, job: Job):
    return {"released": expire_claims(db)}
