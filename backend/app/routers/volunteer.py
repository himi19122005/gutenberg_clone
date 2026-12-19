"""Volunteer API: browse projects, get a task that fits your time, fix highlighted passages."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..auth import current_user, current_user_optional
from ..db import get_db
from ..models import Achievement, Correction, DigProject, Flag, OcrResult, Page, PageTextVersion, Task, User
from ..ocr import preprocess
from ..pipeline import tasks as T

router = APIRouter(prefix="/api/volunteer", tags=["volunteer"])

KIND_LABELS = {
    "verify": "Check highlighted words",
    "spot_check": "Quick look at a clean page",
    "full_check": "Read a difficult page",
    "difficult": "Tricky passage for experienced volunteers",
    "formatting": "Formatting",
}


def project_card(db: Session, p: DigProject) -> dict:
    stats = db.execute(text("""
        SELECT count(*) pages,
               count(*) FILTER (WHERE status IN ('reviewed','approved')) done,
               (SELECT count(*) FROM tasks t WHERE t.project_id=:p AND t.status='open') open_tasks,
               (SELECT count(*) FROM flags f JOIN pages pg ON pg.id=f.page_id WHERE pg.project_id=:p AND f.status='open') open_flags,
               (SELECT count(DISTINCT c.user_id) FROM corrections c JOIN pages pg ON pg.id=c.page_id WHERE pg.project_id=:p) volunteers
        FROM pages WHERE project_id=:p"""), {"p": p.id}).one()
    return {
        "id": p.id, "title": p.title, "author": p.author_name, "language": p.language, "year": p.original_year,
        "description": p.description, "status": p.status, "difficulty": p.difficulty,
        "pages": stats[0], "pages_done": stats[1], "open_tasks": stats[2], "open_flags": stats[3], "volunteers": stats[4],
        "cover_page_id": db.scalar(select(Page.id).where(Page.project_id == p.id).order_by(Page.seq).limit(1)),
    }


@router.get("/projects")
def projects(db: Session = Depends(get_db)):
    rows = db.scalars(select(DigProject).where(DigProject.status.in_(("proofreading", "formatting", "qc", "published"))).order_by(DigProject.status, DigProject.updated_at.desc())).all()
    return [project_card(db, p) for p in rows]


@router.get("/projects/{pid}")
def project(pid: int, db: Session = Depends(get_db)):
    p = db.get(DigProject, pid)
    if p is None or p.status in ("setup",):
        raise HTTPException(404, "Unknown project")
    pages = db.execute(text("""
        SELECT pg.id, pg.seq, pg.status, pg.risk_score, pg.label,
          (SELECT count(*) FROM flags f WHERE f.page_id=pg.id AND f.status='open') open_flags,
          (SELECT count(*) FROM flags f WHERE f.page_id=pg.id AND f.status='open' AND f.severity='red') red
        FROM pages pg WHERE pg.project_id=:p ORDER BY pg.seq"""), {"p": pid}).all()
    return {**project_card(db, p), "page_list": [dict(id=a, seq=b, status=c, risk=d, label=e, open_flags=f, red=g) for a, b, c, d, e, f, g in pages]}


class NextIn(BaseModel):
    minutes: float | None = Field(None, ge=1, le=240)
    project_id: int | None = None
    kind: str | None = None


@router.post("/next")
def get_next(body: NextIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = T.next_task(db, user, body.minutes, body.project_id, body.kind)
    if task is None:
        return {"task": None, "message": "Nothing fits right now. Try a longer time or another book."}
    return {"task": task_payload(db, task)}


@router.post("/pages/{page_id}/claim")
def claim_page(page_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Pick a specific page from a project's page list."""
    t = db.scalar(select(Task).where(Task.page_id == page_id, Task.status == "open", Task.required_level <= user.volunteer_level).order_by(Task.priority.desc()).with_for_update(skip_locked=True))
    if t is None:
        raise HTTPException(409, "This page has no open task for you right now.")
    import datetime as dt

    from ..config import get_settings
    from ..models import now

    t.status, t.claimed_by, t.claimed_at = "claimed", user.id, now()
    t.expires_at = now() + dt.timedelta(minutes=get_settings().task_claim_minutes)
    db.commit()
    return {"task": task_payload(db, t)}


def task_payload(db: Session, task: Task) -> dict:
    page = db.get(Page, task.page_id)
    project = db.get(DigProject, task.project_id)
    return {
        "id": task.id, "kind": task.kind, "kind_label": KIND_LABELS.get(task.kind, task.kind), "status": task.status,
        "estimated_minutes": task.estimated_minutes, "expires_at": task.expires_at.isoformat() if task.expires_at else None,
        "project": {"id": project.id, "title": project.title, "author": project.author_name, "language": project.language},
        "page": page_payload(db, page),
    }


def page_payload(db: Session, page: Page) -> dict:
    res = db.scalar(select(OcrResult).where(OcrResult.page_id == page.id).order_by(OcrResult.id.desc()))
    flags = db.scalars(select(Flag).where(Flag.page_id == page.id).order_by(Flag.word_start)).all()
    words = res.words if res else []
    tokens = page.tokens or [w["text"] for w in words]
    return {
        "id": page.id, "seq": page.seq, "label": page.label, "status": page.status, "width": page.width, "height": page.height,
        "image": f"/api/volunteer/pages/{page.id}/image", "edit_mode": page.edit_mode,
        "text": T.current_text(db, page),
        "words": [{"i": w["i"], "text": tokens[w["i"]] if w["i"] < len(tokens) else w["text"], "ocr": w["text"], "box": w["box"], "line": [w["block"], w["par"], w["line"]], "conf": w["conf"]} for w in words],
        "flags": [flag_out(f) for f in flags],
        "quality": {k: v for k, v in (page.quality or {}).items() if k not in ("inverse_transform",)},
        "engine": res.engine if res else None,
    }


def flag_out(f: Flag) -> dict:
    return {"id": f.id, "kind": f.kind, "word_start": f.word_start, "word_end": f.word_end, "text": f.text, "box": f.box, "severity": f.severity,
            "score": f.score, "reasons": f.reasons, "suggestion": f.suggestion, "status": f.status, "resolution": f.resolution_text}


@router.get("/pages/{page_id}")
def get_page(page_id: int, db: Session = Depends(get_db), user: User | None = Depends(current_user_optional)):
    page = db.get(Page, page_id)
    if page is None:
        raise HTTPException(404, "Unknown page")
    return page_payload(db, page)


@router.get("/pages/{page_id}/image")
def page_image(page_id: int, db: Session = Depends(get_db), x: int | None = None, y: int | None = None, w: int | None = None, h: int | None = None, pad: int = 24, padx: int | None = None, pady: int | None = None):
    page = db.get(Page, page_id)
    if page is None:
        raise HTTPException(404, "Unknown page")
    if x is None:
        return FileResponse(page.image_path, headers={"Cache-Control": "public, max-age=86400"})
    import cv2

    img = preprocess.load_gray(page.image_path)
    H, W = img.shape
    px, py = min(padx if padx is not None else pad, 1000), min(pady if pady is not None else pad, 600)
    x0, y0 = max(0, x - px), max(0, y - py)
    x1, y1 = min(W, x + (w or 0) + px), min(H, y + (h or 0) + py)
    ok, buf = cv2.imencode(".png", img[y0:y1, x0:x1])
    return Response(buf.tobytes(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


class ResolveIn(BaseModel):
    action: str = Field(pattern="^(confirm|correct|escalate)$")
    text: str | None = Field(None, max_length=5000)
    seconds: float | None = Field(None, ge=0, le=3600)
    task_id: int | None = None


@router.post("/flags/{flag_id}")
def resolve(flag_id: int, body: ResolveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(Flag, flag_id)
    if f is None:
        raise HTTPException(404, "Unknown highlight")
    task = db.get(Task, body.task_id) if body.task_id else None
    if task is not None and (task.claimed_by != user.id or task.page_id != f.page_id):
        raise HTTPException(403, "This task belongs to someone else.")
    try:
        T.resolve_flag(db, f, user, body.action, body.text, body.seconds, task)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    earned = T.award_achievements(db, user)
    db.commit()
    page = db.get(Page, f.page_id)
    return {"flag": flag_out(f), "text": T.current_text(db, page), "earned": earned, "open_flags": db.scalar(select(func.count()).select_from(Flag).where(Flag.page_id == page.id, Flag.status == "open"))}


class PageEditIn(BaseModel):
    text: str = Field(max_length=200_000)
    seconds: float | None = None


@router.put("/pages/{page_id}/text")
def save_page(page_id: int, body: PageEditIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    page = db.get(Page, page_id)
    if page is None:
        raise HTTPException(404, "Unknown page")
    claimed = db.scalar(select(Task).where(Task.page_id == page_id, Task.claimed_by == user.id, Task.status == "claimed"))
    if claimed is None and user.role == "member":
        raise HTTPException(403, "Open this page from a task to edit it.")
    try:
        v = T.edit_page(db, page, user, body.text, body.seconds)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"version": v.version, "page": page_payload(db, page)}


class SubmitIn(BaseModel):
    page_ok: bool = True


@router.post("/tasks/{task_id}/submit")
def submit(task_id: int, body: SubmitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "Unknown task")
    try:
        T.submit_task(db, task, user, page_ok=body.page_ok)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"ok": True, "achievements": [a for a in db.scalars(select(Achievement.code).where(Achievement.user_id == user.id))]}


@router.post("/tasks/{task_id}/release")
def release(task_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "Unknown task")
    T.release_task(db, task, user)
    return {"ok": True, "status": task.status}


@router.get("/pages/{page_id}/history")
def history(page_id: int, db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT v.id, v.version, v.source, v.note, v.created_at, u.display_name, length(v.text)
        FROM page_text_versions v LEFT JOIN users u ON u.id=v.author_id WHERE v.page_id=:p ORDER BY v.version DESC"""), {"p": page_id}).all()
    return [{"id": a, "version": b, "source": c, "note": d, "created_at": e.isoformat(), "author": f, "chars": g} for a, b, c, d, e, f, g in rows]


@router.get("/versions/{version_id}")
def version_text(version_id: int, db: Session = Depends(get_db)):
    v = db.get(PageTextVersion, version_id)
    if v is None:
        raise HTTPException(404, "Unknown version")
    return {"id": v.id, "page_id": v.page_id, "version": v.version, "source": v.source, "text": v.text}


# ---------------------------------------------------------------- dashboard & recognition


@router.get("/me")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.execute(text("""
        SELECT count(*) FILTER (WHERE action='correct' AND NOT reverted),
               count(*) FILTER (WHERE action='confirm'),
               count(*) FILTER (WHERE action='escalate'),
               count(*) FILTER (WHERE action='page_edit'),
               count(DISTINCT page_id),
               coalesce(sum(seconds_spent),0)
        FROM corrections WHERE user_id=:u"""), {"u": user.id}).one()
    pages_done = db.scalar(select(func.count()).select_from(Task).where(Task.claimed_by == user.id, Task.status == "submitted")) or 0
    books = db.execute(text("""
        SELECT p.id, p.title, p.status, count(*) FROM corrections c JOIN pages pg ON pg.id=c.page_id JOIN dig_projects p ON p.id=pg.project_id
        WHERE c.user_id=:u GROUP BY p.id ORDER BY max(c.created_at) DESC"""), {"u": user.id}).all()
    recent = db.execute(text("""
        SELECT c.id, c.action, c.before_text, c.after_text, c.created_at, pg.seq, p.title, c.reverted
        FROM corrections c JOIN pages pg ON pg.id=c.page_id JOIN dig_projects p ON p.id=pg.project_id
        WHERE c.user_id=:u ORDER BY c.created_at DESC LIMIT 30"""), {"u": user.id}).all()
    ach = db.scalars(select(Achievement).where(Achievement.user_id == user.id).order_by(Achievement.earned_at)).all()
    days = db.execute(text("SELECT date_trunc('day', created_at)::date d, count(*) FROM corrections WHERE user_id=:u AND created_at > now() - interval '90 days' GROUP BY 1 ORDER BY 1"), {"u": user.id}).all()
    return {
        "user": {"id": user.id, "name": user.display_name, "level": user.volunteer_level, "on_leaderboard": user.show_on_leaderboard},
        "totals": {"corrected": row[0], "confirmed": row[1], "escalated": row[2], "page_edits": row[3], "pages_touched": row[4], "pages_completed": pages_done, "minutes": round(row[5] / 60, 1), "books": len(books)},
        "books": [{"id": a, "title": b, "status": c, "actions": d} for a, b, c, d in books],
        "recent": [{"id": a, "action": b, "before": c, "after": d, "at": e.isoformat(), "page": f, "book": g, "reverted": h} for a, b, c, d, e, f, g, h in recent],
        "achievements": [{"code": a.code, "title": T.ACHIEVEMENTS.get(a.code, (a.code, ""))[0], "description": T.ACHIEVEMENTS.get(a.code, ("", ""))[1], "earned_at": a.earned_at.isoformat()} for a in ach],
        "all_achievements": [{"code": k, "title": v[0], "description": v[1]} for k, v in T.ACHIEVEMENTS.items()],
        "activity": [{"day": d.isoformat(), "count": n} for d, n in days],
        "current_task": (lambda t: task_payload(db, t) if t else None)(db.scalar(select(Task).where(Task.claimed_by == user.id, Task.status == "claimed"))),
    }


@router.get("/community")
def community(db: Session = Depends(get_db)):
    totals = db.execute(text("""
        SELECT (SELECT count(*) FROM corrections WHERE NOT reverted),
               (SELECT count(DISTINCT user_id) FROM corrections),
               (SELECT count(*) FROM pages WHERE status IN ('reviewed','approved')),
               (SELECT count(*) FROM dig_projects WHERE status='published')""")).one()
    board = db.execute(text("""
        SELECT u.display_name, count(*) n, count(DISTINCT c.page_id) pages FROM corrections c JOIN users u ON u.id=c.user_id
        WHERE u.show_on_leaderboard AND c.created_at > now() - interval '30 days' AND NOT c.reverted
        GROUP BY u.id ORDER BY n DESC LIMIT 20""")).all()
    return {
        "totals": {"actions": totals[0], "volunteers": totals[1], "pages_reviewed": totals[2], "books_published": totals[3]},
        "leaderboard": [{"name": a, "actions": b, "pages": c} for a, b, c in board],
        "leaderboard_note": "Only volunteers who opted in are listed. Every contribution counts the same in the credits.",
    }
