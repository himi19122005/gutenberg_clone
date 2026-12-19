"""Administration API (admins; some read endpoints are open to reviewers)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from ..auth import require_admin, require_reviewer
from ..db import get_db
from ..catalog.sync import ADMIN_HIDDEN
from ..jobs import enqueue
from ..models import AuditLog, Book, BookChange, Correction, DigProject, Job, Page, Publication, QaRun, SourceFile, SyncError, SyncRun, Task, User, now
from ..pipeline import ingest, publish
from ..pipeline import tasks as T
from .volunteer import project_card

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/overview")
def overview(db: Session = Depends(get_db), _: User = Depends(require_reviewer)):
    r = db.execute(text("""
        SELECT (SELECT count(*) FROM users), (SELECT count(*) FROM users WHERE last_seen > now() - interval '30 days'),
               (SELECT count(DISTINCT user_id) FROM corrections WHERE created_at > now() - interval '30 days'),
               (SELECT count(*) FROM books), (SELECT count(*) FROM books WHERE is_available),
               (SELECT count(*) FROM dig_projects), (SELECT count(*) FROM pages), (SELECT count(*) FROM pages WHERE status IN ('reviewed','approved')),
               (SELECT count(*) FROM flags WHERE status='open'), (SELECT count(*) FROM corrections),
               (SELECT count(*) FROM jobs WHERE status='queued'), (SELECT count(*) FROM jobs WHERE status='running'), (SELECT count(*) FROM jobs WHERE status='failed')""")).one()
    keys = ["users", "active_users_30d", "active_volunteers_30d", "books", "books_available", "projects", "pages", "pages_reviewed", "open_flags", "corrections", "jobs_queued", "jobs_running", "jobs_failed"]
    return dict(zip(keys, r))


# ---------------------------------------------------------------- catalogue sync


@router.get("/catalog")
def catalog_status(db: Session = Depends(get_db), _: User = Depends(require_reviewer)):
    totals = db.execute(text("""
        SELECT count(*), count(*) FILTER (WHERE is_available), count(*) FILTER (WHERE NOT is_available),
               count(*) FILTER (WHERE source='gutenberg'), count(*) FILTER (WHERE source='community'),
               count(DISTINCT duplicate_group)
        FROM books""")).one()
    fmt = db.execute(text("SELECT status, count(*) FROM book_formats GROUP BY status")).all()
    runs = db.scalars(select(SyncRun).order_by(SyncRun.id.desc()).limit(20)).all()
    last_verify = db.scalar(select(SyncRun).where(SyncRun.kind == "verify").order_by(SyncRun.id.desc()))
    errors = db.scalars(select(SyncError).where(SyncError.resolved.is_(False)).order_by(SyncError.id.desc()).limit(100)).all()
    changes = db.execute(text("""
        SELECT c.book_id, c.change, c.detail, c.created_at, b.title FROM catalog_changes c LEFT JOIN books b ON b.id=c.book_id
        WHERE c.change <> 'new' OR c.created_at > now() - interval '30 days' ORDER BY c.id DESC LIMIT 50""")).all()
    recent_new = db.execute(text("SELECT id, title, author_names, first_seen FROM books WHERE source='gutenberg' ORDER BY issued DESC NULLS LAST, id DESC LIMIT 20")).all()
    missing = db.execute(text("""
        SELECT f.book_id, b.title, f.kind, f.url, f.http_status, f.last_checked FROM book_formats f JOIN books b ON b.id=f.book_id
        WHERE f.status='missing' ORDER BY f.last_checked DESC NULLS LAST LIMIT 50""")).all()
    pending = db.scalar(select(func.count()).select_from(Job).where(Job.kind.like("catalog.%"), Job.status.in_(("queued", "running"))))
    return {
        "totals": {"records": totals[0], "available": totals[1], "unavailable": totals[2], "from_gutenberg": totals[3], "community": totals[4], "duplicate_groups": totals[5]},
        "formats": dict(fmt),
        "pending_sync_jobs": pending,
        "last_verification": _run_out(last_verify) if last_verify else None,
        "runs": [_run_out(r) for r in runs],
        "errors": [{"id": e.id, "book_id": e.book_id, "stage": e.stage, "message": e.message, "attempts": e.attempts, "at": e.created_at.isoformat()} for e in errors],
        "changes": [{"book_id": a, "change": b, "detail": c, "at": d.isoformat(), "title": e} for a, b, c, d, e in changes],
        "recently_added": [{"id": a, "title": b, "authors": c, "first_seen": d.isoformat()} for a, b, c, d in recent_new],
        "missing_files": [{"book_id": a, "title": b, "kind": c, "url": d, "http_status": e, "checked": f.isoformat() if f else None} for a, b, c, d, e, f in missing],
    }


def _run_out(r: SyncRun) -> dict:
    return {
        "id": r.id, "kind": r.kind, "status": r.status, "started_at": r.started_at.isoformat(), "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "source_records": r.source_records, "inserted": r.inserted, "updated": r.updated, "unchanged": r.unchanged, "failed": r.failed,
        "withdrawn": r.withdrawn, "duplicates": r.duplicates, "format_changes": r.format_changes, "stats": r.stats, "source_last_modified": r.source_last_modified,
    }


class SyncIn(BaseModel):
    kind: str = Field(pattern="^(full|incremental|retry|availability|verify|ids)$")
    ids: list[int] | None = None


@router.post("/catalog/sync")
def trigger_sync(body: SyncIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    payload = {"ids": body.ids} if body.kind == "ids" else {}
    if body.kind == "ids" and not body.ids:
        raise HTTPException(422, "Give the ebook numbers to refresh.")
    job = enqueue(db, f"catalog.{body.kind}", payload, priority=30, dedupe=True)
    db.add(AuditLog(user_id=user.id, action="catalog.sync", entity="job", entity_id=str(job.id), data={"kind": body.kind}))
    db.commit()
    return {"job_id": job.id}


class BookAdminIn(BaseModel):
    is_available: bool
    reason: str | None = Field(None, max_length=500)


@router.get("/books/{book_id}")
def admin_book(book_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    b = db.get(Book, book_id)
    if b is None:
        raise HTTPException(404, "No book with that number")
    return {"id": b.id, "title": b.title, "authors": b.author_names, "available": b.is_available, "reason": b.unavailable_reason,
            "source": b.source, "duplicate_group": b.duplicate_group, "updated_at": b.updated_at.isoformat() if b.updated_at else None,
            "formats": [{"kind": f.kind, "status": f.status, "http_status": f.http_status} for f in b.formats if not f.kind.startswith(("cover", "audio"))]}


@router.patch("/books/{book_id}")
def admin_set_book(book_id: int, body: BookAdminIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Hide a book (e.g. a takedown request or a broken record) or show it again. The next
    catalogue sync does not undo a hide made here: the reason is kept and shown to admins."""
    b = db.get(Book, book_id)
    if b is None:
        raise HTTPException(404, "No book with that number")
    if not body.is_available and not (body.reason or "").strip():
        raise HTTPException(422, "Please give a reason for hiding the book.")
    b.is_available = body.is_available
    b.unavailable_reason = None if body.is_available else f"{ADMIN_HIDDEN}: {body.reason.strip()}"
    db.add(AuditLog(user_id=user.id, action="book.show" if body.is_available else "book.hide", entity="book", entity_id=str(book_id), data={"reason": body.reason}))
    db.commit()
    return {"ok": True, "available": b.is_available}


# ---------------------------------------------------------------- jobs


@router.get("/jobs")
def jobs(db: Session = Depends(get_db), _: User = Depends(require_reviewer), status: str | None = None, kind: str | None = None, limit: int = 100):
    stmt = select(Job)
    if status:
        stmt = stmt.where(Job.status == status)
    if kind:
        stmt = stmt.where(Job.kind.like(f"{kind}%"))
    counts = db.execute(text("SELECT kind, status, count(*) FROM jobs GROUP BY kind, status ORDER BY kind")).all()
    rows = db.scalars(stmt.order_by(Job.id.desc()).limit(min(limit, 500))).all()
    return {
        "counts": [{"kind": a, "status": b, "count": c} for a, b, c in counts],
        "jobs": [{"id": j.id, "kind": j.kind, "status": j.status, "attempts": j.attempts, "max_attempts": j.max_attempts, "payload": j.payload, "last_error": (j.last_error or "")[:2000],
                  "result": j.result, "created_at": j.created_at.isoformat(), "finished_at": j.finished_at.isoformat() if j.finished_at else None, "locked_by": j.locked_by,
                  "heartbeat_at": j.heartbeat_at.isoformat() if j.heartbeat_at else None} for j in rows],
    }


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    j = db.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "Unknown job")
    if j.status not in ("failed", "cancelled", "running"):
        raise HTTPException(409, "Only failed, cancelled or stuck jobs can be retried.")
    j.status, j.attempts, j.run_after, j.locked_by, j.last_error = "queued", 0, now(), None, (j.last_error or "") + "\n[manually re-queued]"
    db.add(AuditLog(user_id=user.id, action="job.retry", entity="job", entity_id=str(job_id)))
    db.commit()
    return {"ok": True}


@router.post("/jobs/retry-failed")
def retry_all(db: Session = Depends(get_db), user: User = Depends(require_admin), kind: str | None = None):
    stmt = update(Job).where(Job.status == "failed").values(status="queued", attempts=0, run_after=now(), locked_by=None)
    if kind:
        stmt = stmt.where(Job.kind.like(f"{kind}%"))
    n = db.execute(stmt).rowcount
    db.add(AuditLog(user_id=user.id, action="job.retry_all", entity="job", data={"count": n, "kind": kind}))
    db.commit()
    return {"requeued": n}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    j = db.get(Job, job_id)
    if j is None or j.status not in ("queued",):
        raise HTTPException(409, "Only queued jobs can be cancelled.")
    j.status = "cancelled"
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- users


@router.get("/users")
def users(db: Session = Depends(get_db), _: User = Depends(require_admin), q: str | None = None):
    stmt = select(User)
    if q:
        stmt = stmt.where((User.email.ilike(f"%{q}%")) | (User.display_name.ilike(f"%{q}%")))
    rows = db.scalars(stmt.order_by(User.id.desc()).limit(200)).all()
    counts = dict(db.execute(text("SELECT user_id, count(*) FROM corrections GROUP BY user_id")).all())
    return [{"id": u.id, "email": u.email, "name": u.display_name, "role": u.role, "level": u.volunteer_level, "active": u.is_active, "created_at": u.created_at.isoformat(),
             "last_seen": u.last_seen.isoformat() if u.last_seen else None, "corrections": counts.get(u.id, 0)} for u in rows]


class UserPatch(BaseModel):
    role: str | None = Field(None, pattern="^(member|reviewer|admin)$")
    volunteer_level: int | None = Field(None, ge=1, le=3)
    is_active: bool | None = None


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "Unknown user")
    if u.id == admin.id and (body.role not in (None, "admin") or body.is_active is False):
        raise HTTPException(409, "You can't remove your own admin access.")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(u, k, v)
    db.add(AuditLog(user_id=admin.id, action="user.update", entity="user", entity_id=str(uid), data=changes))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- digitisation projects


class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    author_name: str | None = Field(None, max_length=300)
    language: str = Field("en", max_length=16)
    ocr_lang: str = Field("eng", pattern=r"^[a-z_+]{3,40}$")
    original_year: int | None = Field(None, ge=0, le=2100)
    description: str | None = Field(None, max_length=5000)
    source_notes: str | None = Field(None, max_length=2000)
    clearance_note: str | None = Field(None, max_length=2000)
    difficulty: str = Field("normal", pattern="^(easy|normal|historical|hard)$")


@router.get("/projects")
def list_projects(db: Session = Depends(get_db), _: User = Depends(require_reviewer)):
    rows = db.scalars(select(DigProject).order_by(DigProject.id.desc())).all()
    return [project_card(db, p) for p in rows]


@router.post("/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    p = DigProject(**body.model_dump(), created_by=user.id)
    db.add(p)
    db.flush()
    db.add(AuditLog(user_id=user.id, action="project.create", entity="project", entity_id=str(p.id)))
    db.commit()
    return project_card(db, p)


@router.patch("/projects/{pid}")
def update_project(pid: int, body: ProjectIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    p = db.get(DigProject, pid)
    if p is None:
        raise HTTPException(404, "Unknown project")
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    p.updated_at = now()
    db.commit()
    return project_card(db, p)


class StatusIn(BaseModel):
    status: str = Field(pattern="^(setup|processing|proofreading|formatting|qc|published|archived)$")


@router.post("/projects/{pid}/status")
def set_status(pid: int, body: StatusIn, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    p = db.get(DigProject, pid)
    if p is None:
        raise HTTPException(404, "Unknown project")
    db.add(AuditLog(user_id=user.id, action="project.status", entity="project", entity_id=str(pid), data={"from": p.status, "to": body.status}))
    p.status = body.status
    p.updated_at = now()
    db.commit()
    return {"ok": True}


@router.get("/projects/{pid}")
def project_detail(pid: int, db: Session = Depends(get_db), _: User = Depends(require_reviewer)):
    p = db.get(DigProject, pid)
    if p is None:
        raise HTTPException(404, "Unknown project")
    files = db.scalars(select(SourceFile).where(SourceFile.project_id == pid)).all()
    pages = db.execute(text("""
        SELECT pg.id, pg.seq, pg.status, pg.risk_score, pg.label, (pg.quality->>'damage_score')::float, (pg.quality->'analysis'->>'mean_conf')::float,
          (SELECT count(*) FROM flags f WHERE f.page_id=pg.id AND f.status='open'),
          (SELECT count(*) FROM flags f WHERE f.page_id=pg.id)
        FROM pages pg WHERE pg.project_id=:p ORDER BY pg.seq"""), {"p": pid}).all()
    jobs = db.execute(text("""
        SELECT status, count(*) FROM jobs WHERE kind LIKE 'pipeline.%' AND (payload->>'page_id')::int IN (SELECT id FROM pages WHERE project_id=:p) GROUP BY status"""), {"p": pid}).all()
    tasks = db.execute(text("SELECT kind, status, count(*) FROM tasks WHERE project_id=:p GROUP BY kind, status"), {"p": pid}).all()
    qa = db.scalar(select(QaRun).where(QaRun.project_id == pid).order_by(QaRun.id.desc()))
    pubs = db.scalars(select(Publication).where(Publication.project_id == pid).order_by(Publication.version.desc())).all()
    flag_stats = db.execute(text("""
        SELECT f.severity, f.status, count(*) FROM flags f JOIN pages pg ON pg.id=f.page_id WHERE pg.project_id=:p GROUP BY 1,2"""), {"p": pid}).all()
    return {
        **project_card(db, p), "ocr_lang": p.ocr_lang, "source_notes": p.source_notes, "clearance_note": p.clearance_note,
        "files": [{"id": f.id, "filename": f.filename, "size": f.size, "mime": f.mime, "pages": f.page_count, "status": f.status, "error": f.error, "sha256": f.sha256} for f in files],
        "pages_detail": [{"id": a, "seq": b, "status": c, "risk": d, "label": e, "damage": f, "mean_conf": g, "open_flags": h, "flags": i} for a, b, c, d, e, f, g, h, i in pages],
        "ocr_jobs": dict(jobs),
        "tasks": [{"kind": a, "status": b, "count": c} for a, b, c in tasks],
        "flags": [{"severity": a, "status": b, "count": c} for a, b, c in flag_stats],
        "qa": {"id": qa.id, "passed": qa.passed, "results": qa.results, "at": qa.created_at.isoformat()} if qa else None,
        "publications": [{"id": x.id, "version": x.version, "status": x.status, "checks": x.checks, "toc": x.toc, "review_note": x.review_note, "created_at": x.created_at.isoformat(),
                          "published_at": x.published_at.isoformat() if x.published_at else None} for x in pubs],
        "library_book_id": publish.COMMUNITY_ID_BASE + p.id if p.status == "published" else None,
    }


@router.post("/projects/{pid}/files")
def upload(pid: int, files: list[UploadFile] = File(...), db: Session = Depends(get_db), user: User = Depends(require_admin)):
    p = db.get(DigProject, pid)
    if p is None:
        raise HTTPException(404, "Unknown project")
    out = []
    for f in files:
        try:
            sf = ingest.store_upload(db, p, f.filename or "upload", f.file, user.id)
        except ValueError as e:
            db.rollback()
            raise HTTPException(422, str(e)) from e
        out.append({"id": sf.id, "filename": sf.filename, "status": sf.status})
    if p.status == "setup":
        p.status = "processing"
    db.commit()
    return {"files": out}


@router.post("/projects/{pid}/reprocess")
def reprocess(pid: int, db: Session = Depends(get_db), user: User = Depends(require_admin), only_failed: bool = True):
    """Recover interrupted processing, or (only_failed=false) redo OCR for every page.

    Pages that volunteers have already changed are never reset, so no human work is lost.
    """
    from ..models import Correction, Flag, PageTextVersion

    q = select(Page).where(Page.project_id == pid)
    if only_failed:
        q = q.where(Page.status.in_(("pending_ocr", "ocr_failed")))
    queued, kept = 0, []
    for page in db.scalars(q).all():
        touched = db.scalar(select(func.count()).select_from(Correction).where(Correction.page_id == page.id))
        if touched:
            kept.append(page.seq)
            continue
        if not only_failed:
            db.query(Task).filter(Task.page_id == page.id).delete()
            db.query(Flag).filter(Flag.page_id == page.id).delete()
            page.current_version_id = None
            db.flush()
            db.query(PageTextVersion).filter(PageTextVersion.page_id == page.id).delete()
            page.tokens, page.edit_mode, page.status, page.label = None, "tokens", "pending_ocr", None
        enqueue(db, "pipeline.ocr", {"page_id": page.id}, priority=40, dedupe=True)
        queued += 1
    db.add(AuditLog(user_id=user.id, action="project.reprocess", entity="project", entity_id=str(pid), data={"queued": queued, "kept": kept, "only_failed": only_failed}))
    project = db.get(DigProject, pid)
    if queued and project.status == "proofreading" and not only_failed:
        project.status = "processing"
    db.commit()
    return {"queued": queued, "kept_pages_with_volunteer_work": kept}


@router.post("/projects/{pid}/qa")
def qa(pid: int, db: Session = Depends(get_db), user: User = Depends(require_reviewer)):
    p = db.get(DigProject, pid)
    run = publish.run_qa(db, p)
    return {"id": run.id, "passed": run.passed, "results": run.results}


@router.post("/projects/{pid}/build")
def build(pid: int, db: Session = Depends(get_db), user: User = Depends(require_reviewer)):
    p = db.get(DigProject, pid)
    try:
        pub = publish.build_publication(db, p, user)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"id": pub.id, "version": pub.version, "checks": pub.checks, "toc": pub.toc}


class ReviewIn(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=4000)


@router.post("/publications/{pub_id}/review")
def review(pub_id: int, body: ReviewIn, db: Session = Depends(get_db), user: User = Depends(require_reviewer)):
    pub = db.get(Publication, pub_id)
    if pub is None:
        raise HTTPException(404, "Unknown publication")
    if pub.status == "draft":
        builder = db.scalar(select(AuditLog.user_id).where(AuditLog.action == "publication.build", AuditLog.entity_id == str(pub.project_id)).order_by(AuditLog.id.desc()))
        if builder == user.id and user.role != "admin":
            raise HTTPException(409, "Someone other than the person who built it should review this edition.")
    try:
        publish.review_publication(db, pub, user, body.approve, body.note)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"status": pub.status, "library_book_id": publish.COMMUNITY_ID_BASE + pub.project_id if pub.status == "published" else None}


@router.get("/publications/{pub_id}/files/{kind}")
def pub_file(pub_id: int, kind: str, db: Session = Depends(get_db), _: User = Depends(require_reviewer)):
    pub = db.get(Publication, pub_id)
    if pub is None or kind not in pub.files:
        raise HTTPException(404, "Unknown file")
    return FileResponse(pub.files[kind], filename=pub.files[kind].rsplit("/", 1)[-1])


# ---------------------------------------------------------------- corrections audit


@router.get("/corrections")
def corrections(db: Session = Depends(get_db), _: User = Depends(require_reviewer), project_id: int | None = None, user_id: int | None = None, limit: int = 100):
    sql = """SELECT c.id, c.action, c.before_text, c.after_text, c.created_at, c.reverted, c.seconds_spent, u.display_name, u.id, pg.id, pg.seq, p.title
             FROM corrections c JOIN users u ON u.id=c.user_id JOIN pages pg ON pg.id=c.page_id JOIN dig_projects p ON p.id=pg.project_id WHERE TRUE"""
    params: dict = {"limit": min(limit, 500)}
    if project_id:
        sql += " AND p.id=:pid"
        params["pid"] = project_id
    if user_id:
        sql += " AND u.id=:uid"
        params["uid"] = user_id
    rows = db.execute(text(sql + " ORDER BY c.id DESC LIMIT :limit"), params).all()
    return [{"id": a, "action": b, "before": c, "after": d, "at": e.isoformat(), "reverted": f, "seconds": g, "user": h, "user_id": i, "page_id": j, "page": k, "book": l}
            for a, b, c, d, e, f, g, h, i, j, k, l in rows]


@router.post("/corrections/{cid}/revert")
def revert(cid: int, db: Session = Depends(get_db), user: User = Depends(require_reviewer)):
    c = db.get(Correction, cid)
    if c is None:
        raise HTTPException(404, "Unknown correction")
    try:
        T.revert_correction(db, c, user)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"ok": True}


class RevertPageIn(BaseModel):
    version_id: int


@router.post("/pages/{page_id}/revert")
def revert_page(page_id: int, body: RevertPageIn, db: Session = Depends(get_db), user: User = Depends(require_reviewer)):
    page = db.get(Page, page_id)
    if page is None:
        raise HTTPException(404, "Unknown page")
    try:
        v = T.revert_to_version(db, page, body.version_id, user)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"version": v.version}


@router.get("/audit")
def audit(db: Session = Depends(get_db), _: User = Depends(require_admin), limit: int = 200):
    rows = db.execute(text("""SELECT a.id, a.action, a.entity, a.entity_id, a.data, a.created_at, u.display_name FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT :l"""), {"l": min(limit, 1000)}).all()
    return [{"id": a, "action": b, "entity": c, "entity_id": d, "data": e, "at": f.isoformat(), "user": g} for a, b, c, d, e, f, g in rows]
