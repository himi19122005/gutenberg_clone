"""Volunteer tasks: allocation, claiming, resolving flags, page text history, achievements.

Allocation rules (see docs/ARCHITECTURE.md#task-allocation):
  * page with no flags and low risk     -> 1 in SPOT_CHECK_EVERY gets a 1-minute spot check
  * page with flags                     -> "verify" task sized by its flags
  * damaged / low-confidence page       -> "full_check" (read the whole page), experienced first
  * old typography or many red flags    -> required level 2
  * tables / garbage lines              -> "difficult" task for level 2+
Volunteers pick a time budget; the allocator gives the highest-priority task that fits.
"""
from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Achievement, AuditLog, Correction, DigProject, Flag, OcrResult, Page, PageTextVersion, Task, User, now
from ..ocr.engines import OcrWord, words_to_text

SPOT_CHECK_EVERY = 5


def create_tasks_for_page(db: Session, page: Page, project: DigProject, pa) -> list[Task]:
    flags = pa.flags
    q = page.quality or {}
    damage = float(q.get("damage_score", 0))
    mean_conf = float(pa.summary.get("mean_conf", 100))
    red = pa.summary.get("red", 0)
    tasks: list[Task] = []
    hard_type = project.difficulty in ("historical", "hard")
    difficult_struct = [f for f in flags if f["kind"] == "structure" and any(r.get("check") in ("garbage",) for r in f["reasons"])]
    if damage > 0.5 or mean_conf < 60:
        tasks.append(Task(project_id=project.id, page_id=page.id, kind="full_check", required_level=2, priority=90 + pa.risk_score * 10, estimated_minutes=6, flag_count=len(flags)))
    elif flags:
        level = 2 if (hard_type or red > 15) else 1
        est = round(0.5 + 0.25 * len(flags), 1)
        tasks.append(Task(project_id=project.id, page_id=page.id, kind="verify", required_level=level, priority=50 + pa.risk_score * 40, estimated_minutes=min(est, 15), flag_count=len(flags)))
    elif page.seq % SPOT_CHECK_EVERY == 0:
        tasks.append(Task(project_id=project.id, page_id=page.id, kind="spot_check", required_level=1, priority=10, estimated_minutes=1, flag_count=0))
    else:
        page.status = "reviewed"  # high confidence, nothing flagged; 1 in SPOT_CHECK_EVERY is spot-checked instead
    if difficult_struct and not any(t.kind == "full_check" for t in tasks):
        tasks.append(Task(project_id=project.id, page_id=page.id, kind="difficult", required_level=2, priority=70, estimated_minutes=5, flag_count=len(difficult_struct)))
    # Token layer for flag-level fixes
    res = db.scalar(select(OcrResult).where(OcrResult.page_id == page.id).order_by(OcrResult.id.desc()))
    if res is not None and page.tokens is None:
        page.tokens = [w["text"] for w in res.words]
    info = pa.summary.get("structure", {})
    if info.get("page_number"):
        page.label = info["page_number"]
    for t in tasks:
        db.add(t)
    return tasks


# ---------------------------------------------------------------- allocation


def expire_claims(db: Session) -> int:
    res = db.execute(update(Task).where(Task.status == "claimed", Task.expires_at < now()).values(status="open", claimed_by=None, claimed_at=None, expires_at=None))
    db.commit()
    return res.rowcount or 0


def next_task(db: Session, user: User, minutes: float | None = None, project_id: int | None = None, kind: str | None = None) -> Task | None:
    expire_claims(db)
    mine = db.scalar(select(Task).where(Task.claimed_by == user.id, Task.status == "claimed").order_by(Task.claimed_at.desc()))
    if mine and (project_id is None or mine.project_id == project_id):
        return mine
    stmt = (
        select(Task)
        .join(DigProject, DigProject.id == Task.project_id)
        .where(Task.status == "open", Task.required_level <= user.volunteer_level, DigProject.status == "proofreading")
    )
    if project_id:
        stmt = stmt.where(Task.project_id == project_id)
    if kind:
        stmt = stmt.where(Task.kind == kind)
    if minutes:
        stmt = stmt.where(Task.estimated_minutes <= max(minutes, 1))
    # Prefer pages this volunteer has not touched, highest priority first, then book order.
    touched = select(Correction.page_id).where(Correction.user_id == user.id)
    stmt = stmt.order_by(Task.page_id.in_(touched).asc(), Task.priority.desc(), Task.page_id).limit(1).with_for_update(skip_locked=True)
    task = db.scalar(stmt)
    if task is None:
        return None
    task.status = "claimed"
    task.claimed_by = user.id
    task.claimed_at = now()
    task.expires_at = now() + dt.timedelta(minutes=get_settings().task_claim_minutes)
    db.commit()
    return task


def release_task(db: Session, task: Task, user: User) -> None:
    if task.claimed_by == user.id and task.status == "claimed":
        open_flags = db.scalar(select(func.count()).select_from(Flag).where(Flag.page_id == task.page_id, Flag.status == "open"))
        if open_flags == 0 and task.kind in ("verify", "difficult"):
            _complete(db, task, user)
        else:
            task.status = "open"
            task.claimed_by = None
            task.claimed_at = None
            task.expires_at = None
            task.flag_count = open_flags
        db.commit()


def _complete(db: Session, task: Task, user: User) -> None:
    task.status = "submitted"
    task.submitted_at = now()
    page = db.get(Page, task.page_id)
    remaining = db.scalar(select(func.count()).select_from(Task).where(Task.page_id == page.id, Task.status.in_(("open", "claimed")), Task.id != task.id))
    open_flags = db.scalar(select(func.count()).select_from(Flag).where(Flag.page_id == page.id, Flag.status == "open"))
    if remaining == 0 and open_flags == 0:
        page.status = "reviewed"
        db.flush()
        _maybe_finish_project(db, page.project_id)
    db.add(AuditLog(user_id=user.id, action="task.submit", entity="task", entity_id=str(task.id)))
    award_achievements(db, user)


def _maybe_finish_project(db: Session, project_id: int) -> None:
    """When the last page of a book is reviewed, move it on to automatic quality checks."""
    from ..jobs import enqueue

    project = db.get(DigProject, project_id)
    if project is None or project.status != "proofreading":
        return
    left = db.scalar(select(func.count()).select_from(Page).where(Page.project_id == project_id, Page.status.notin_(("reviewed", "approved"))))
    busy = db.scalar(select(func.count()).select_from(Task).where(Task.project_id == project_id, Task.status.in_(("open", "claimed"))))
    if left == 0 and busy == 0:
        enqueue(db, "pipeline.qa", {"project_id": project_id, "auto_build": True}, dedupe=True)


def submit_task(db: Session, task: Task, user: User, *, page_ok: bool = True) -> Task:
    """Spot checks / full checks are submitted explicitly; verify tasks finish when flags are resolved."""
    if task.claimed_by != user.id or task.status != "claimed":
        raise PermissionError("This task is not assigned to you any more.")
    if task.kind in ("verify", "difficult"):
        open_flags = db.scalar(select(func.count()).select_from(Flag).where(Flag.page_id == task.page_id, Flag.status == "open"))
        if open_flags:
            raise ValueError(f"{open_flags} highlighted passages still need a decision.")
    if not page_ok:
        # Volunteer saw a problem they couldn't fix: send the page to experienced volunteers.
        db.add(Task(project_id=task.project_id, page_id=task.page_id, kind="full_check", required_level=2, priority=95, estimated_minutes=6))
    _complete(db, task, user)
    db.commit()
    return task


# ---------------------------------------------------------------- page text


def current_text(db: Session, page: Page) -> str:
    v = db.get(PageTextVersion, page.current_version_id) if page.current_version_id else None
    return v.text if v else ""


def _words(db: Session, page: Page) -> list[dict]:
    res = db.scalar(select(OcrResult).where(OcrResult.page_id == page.id).order_by(OcrResult.id.desc()))
    return res.words if res else []


def render_tokens(words: list[dict], tokens: list[str]) -> str:
    ws = [OcrWord(**{**w, "text": tokens[i]}) for i, w in enumerate(words) if i < len(tokens) and tokens[i] != ""]
    return words_to_text(ws)


def _new_version(db: Session, page: Page, text: str, source: str, user: User | None, note: str | None = None) -> PageTextVersion:
    last = db.scalar(select(func.max(PageTextVersion.version)).where(PageTextVersion.page_id == page.id)) or 0
    v = PageTextVersion(page_id=page.id, version=last + 1, text=text, source=source, parent_id=page.current_version_id, author_id=user.id if user else None, note=note)
    db.add(v)
    db.flush()
    page.current_version_id = v.id
    return v


def resolve_flag(db: Session, flag: Flag, user: User, action: str, new_text: str | None = None, seconds: float | None = None, task: Task | None = None) -> Correction:
    """action: confirm (text is right) | correct (replace span) | escalate (needs someone experienced)."""
    if flag.status != "open":
        raise ValueError("This passage has already been handled.")
    page = db.get(Page, flag.page_id)
    before = flag.text
    version = None
    if action == "correct":
        if new_text is None:
            raise ValueError("Please type the corrected text.")
        new_text = new_text.replace("\r", "").strip("\n")
        if len(new_text) > 5000:
            raise ValueError("That correction is too long for one passage. Use the full-page editor instead.")
        if page.edit_mode == "tokens" and page.tokens is not None and flag.kind == "word":
            tokens = list(page.tokens)
            stray = not any(ch.isalnum() for ch in "".join(tokens[flag.word_start: flag.word_end + 1]))
            tokens[flag.word_start] = new_text
            for i in range(flag.word_start + 1, flag.word_end + 1):
                tokens[i] = ""
            if stray:
                _absorb_neighbours(tokens, flag.word_start, flag.word_end, new_text)
            page.tokens = tokens
            text = render_tokens(_words(db, page), tokens)
        else:
            text = _replace_near(current_text(db, page), flag, new_text)
        version = _new_version(db, page, text, "volunteer" if user.role == "member" else "reviewer", user, note=f"flag {flag.id}")
        flag.status = "corrected"
        flag.resolution_text = new_text
    elif action == "confirm":
        flag.status = "confirmed"
        flag.resolution_text = flag.text
    elif action == "escalate":
        flag.status = "escalated"
        db.add(Task(project_id=page.project_id, page_id=page.id, kind="difficult", required_level=2, priority=85, estimated_minutes=3, flag_count=1))
    else:
        raise ValueError("Unknown action")
    flag.resolved_by = user.id
    flag.resolved_at = now()
    c = Correction(page_id=page.id, flag_id=flag.id, task_id=task.id if task else None, user_id=user.id, action=action, before_text=before, after_text=new_text if action == "correct" else before, version_id=version.id if version else None, seconds_spent=seconds)
    db.add(c)
    if page.status == "analysed":
        page.status = "in_review"
    db.flush()
    if task is not None:
        task.flag_count = db.scalar(select(func.count()).select_from(Flag).where(Flag.page_id == page.id, Flag.status == "open"))
    db.commit()
    return c


_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})


def _q(s: str) -> str:
    return s.translate(_QUOTES)


def _absorb_neighbours(tokens: list[str], start: int, end: int, new_text: str) -> None:
    """OCR often splits a word from its quote mark ("‘ Well,"), so a highlight may cover only
    the stray mark. When a volunteer types the whole printed word, glued to the mark with no
    space ("‘Well,"), the next (or previous) word is already part of their correction and is
    removed from the page so it doesn't appear twice. Only used when the highlight held no letters
    or digits, and only an exact, space-free match counts."""
    t = _q(new_text)
    j = end + 1
    while j < len(tokens) and tokens[j] == "":
        j += 1
    if j < len(tokens) and tokens[j] and len(t) > len(tokens[j]) and t.endswith(_q(tokens[j])) and not t[: -len(tokens[j])].endswith(" "):
        tokens[j] = ""
    k = start - 1
    while k >= 0 and tokens[k] == "":
        k -= 1
    if k >= 0 and tokens[k] and len(t) > len(tokens[k]) and t.startswith(_q(tokens[k])) and not t[len(tokens[k]):].startswith(" "):
        tokens[k] = ""


def _replace_near(text: str, flag: Flag, new: str) -> str:
    """Replace flag.text in free-edited text, choosing the occurrence nearest the original offset."""
    old = flag.text
    hits = [m.start() for m in re.finditer(re.escape(old), text)]
    if not hits:
        raise ValueError("The highlighted words were already changed in the page text. Please edit the page directly.")
    pos = min(hits, key=lambda h: abs(h - flag.char_start))
    return text[:pos] + new + text[pos + len(old):]


def edit_page(db: Session, page: Page, user: User, text: str, seconds: float | None = None) -> PageTextVersion:
    """Free-form edit of the whole page (the 'inspect entire page' view)."""
    text = text.replace("\r\n", "\n")
    if len(text) > 200_000:
        raise ValueError("Page text is too long.")
    before = current_text(db, page)
    if text == before:
        raise ValueError("No changes to save.")
    v = _new_version(db, page, text, "volunteer" if user.role == "member" else "reviewer", user, note="page edit")
    page.edit_mode = "free"
    # Open flags whose text no longer appears are superseded by the edit.
    for f in db.scalars(select(Flag).where(Flag.page_id == page.id, Flag.status == "open")):
        if f.text not in text:
            f.status = "superseded"
            f.resolved_by = user.id
            f.resolved_at = now()
    db.add(Correction(page_id=page.id, user_id=user.id, action="page_edit", before_text=before[:20000], after_text=text[:20000], version_id=v.id, seconds_spent=seconds))
    if page.status == "analysed":
        page.status = "in_review"
    db.commit()
    return v


def revert_to_version(db: Session, page: Page, version_id: int, user: User) -> PageTextVersion:
    old = db.get(PageTextVersion, version_id)
    if old is None or old.page_id != page.id:
        raise ValueError("Unknown version")
    v = _new_version(db, page, old.text, "revert", user, note=f"revert to v{old.version}")
    page.edit_mode = "free" if old.source != "ocr" else page.edit_mode
    if old.source == "ocr":
        page.tokens = [w["text"] for w in _words(db, page)]
        page.edit_mode = "tokens"
    db.add(AuditLog(user_id=user.id, action="page.revert", entity="page", entity_id=str(page.id), data={"to_version": old.version}))
    db.commit()
    return v


def revert_correction(db: Session, correction: Correction, user: User) -> None:
    """Undo one flag correction (reviewers). Re-opens the flag; history is kept."""
    if correction.reverted:
        raise ValueError("Already reverted")
    page = db.get(Page, correction.page_id)
    flag = db.get(Flag, correction.flag_id) if correction.flag_id else None
    if correction.action == "correct" and flag is not None:
        if page.edit_mode == "tokens" and page.tokens is not None and flag.kind == "word":
            words = _words(db, page)
            tokens = list(page.tokens)
            for i in range(flag.word_start, flag.word_end + 1):
                tokens[i] = words[i]["text"]
            page.tokens = tokens
            text = render_tokens(words, tokens)
        else:
            cur = current_text(db, page)
            text = cur.replace(correction.after_text or "", correction.before_text or "", 1)
        _new_version(db, page, text, "revert", user, note=f"revert correction {correction.id}")
    if flag is not None:
        flag.status = "open"
        flag.resolution_text = None
    correction.reverted = True
    db.add(AuditLog(user_id=user.id, action="correction.revert", entity="correction", entity_id=str(correction.id)))
    db.commit()


# ---------------------------------------------------------------- recognition

ACHIEVEMENTS = {
    "first_fix": ("First fix", "Corrected your first passage."),
    "first_page": ("First page", "Finished your first page."),
    "ten_pages": ("Ten pages", "Finished ten pages."),
    "hundred_fixes": ("Sharp eye", "Handled one hundred highlighted passages."),
    "three_books": ("Bookworm", "Helped with three different books."),
    "night_owl": ("Night owl", "Proofread after midnight."),
    "escalator": ("Knows when to ask", "Passed a tricky passage to experienced volunteers."),
}


def award_achievements(db: Session, user: User) -> list[str]:
    have = set(db.scalars(select(Achievement.code).where(Achievement.user_id == user.id)))
    fixes = db.scalar(select(func.count()).select_from(Correction).where(Correction.user_id == user.id, Correction.reverted.is_(False))) or 0
    corrected = db.scalar(select(func.count()).select_from(Correction).where(Correction.user_id == user.id, Correction.action == "correct")) or 0
    pages = db.scalar(select(func.count()).select_from(Task).where(Task.claimed_by == user.id, Task.status == "submitted")) or 0
    books = db.scalar(select(func.count(func.distinct(Page.project_id))).select_from(Correction).join(Page, Page.id == Correction.page_id).where(Correction.user_id == user.id)) or 0
    escal = db.scalar(select(func.count()).select_from(Correction).where(Correction.user_id == user.id, Correction.action == "escalate")) or 0
    earned = []
    checks = {
        "first_fix": corrected >= 1,
        "first_page": pages >= 1,
        "ten_pages": pages >= 10,
        "hundred_fixes": fixes >= 100,
        "three_books": books >= 3,
        "night_owl": now().hour < 4 and fixes >= 1,
        "escalator": escal >= 1,
    }
    for code, ok in checks.items():
        if ok and code not in have:
            db.add(Achievement(user_id=user.id, code=code))
            earned.append(code)
    # Experienced volunteers unlock harder pages: 25 pages with few reverted fixes.
    if user.volunteer_level < 2 and pages >= 25:
        reverted = db.scalar(select(func.count()).select_from(Correction).where(Correction.user_id == user.id, Correction.reverted.is_(True))) or 0
        if reverted <= max(1, fixes // 20):
            user.volunteer_level = 2
    return earned
