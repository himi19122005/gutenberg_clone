"""Quality assurance, ebook builds and publication.

    proofreading done -> automated QA (run_qa) -> formatting build (build_publication)
    -> human QC review (approve / reject) -> published into the library
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess
from collections import Counter
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..catalog.taxonomy import sort_title
from ..config import get_settings
from ..models import AuditLog, Book, BookFormat, Correction, DigProject, Flag, Page, PageTextVersion, Publication, QaRun, Task, User, now
from ..ocr.analysis import load_resources
from ..reader import content as reader_content
from . import ebook, formatting

COMMUNITY_ID_BASE = 10_000_000  # library ids for books published here, far above PG's numbers


def run_qa(db: Session, project: DigProject) -> QaRun:
    pages = db.scalars(select(Page).where(Page.project_id == project.id).order_by(Page.seq)).all()
    checks: list[dict] = []

    def check(code: str, ok: bool, message: str, detail=None, blocking: bool = True):
        checks.append({"code": code, "ok": ok, "blocking": blocking, "message": message, "detail": detail})

    unreviewed = [p.seq for p in pages if p.status not in ("reviewed", "approved")]
    check("pages_reviewed", not unreviewed, "Every page has been reviewed." if not unreviewed else f"{len(unreviewed)} pages still need review.", unreviewed[:50])
    open_red = db.scalar(select(func.count()).select_from(Flag).join(Page).where(Page.project_id == project.id, Flag.status == "open", Flag.severity == "red")) or 0
    check("no_open_red_flags", open_red == 0, "No strong error signals are left open." if open_red == 0 else f"{open_red} red highlights are still open.")
    escalated_open = db.scalar(select(func.count()).select_from(Task).where(Task.project_id == project.id, Task.kind.in_(("difficult", "full_check")), Task.status.in_(("open", "claimed")))) or 0
    check("escalations_resolved", escalated_open == 0, "All escalated pages are done." if escalated_open == 0 else f"{escalated_open} escalated pages are waiting for experienced volunteers.")
    texts = {}
    for p in pages:
        v = db.get(PageTextVersion, p.current_version_id) if p.current_version_id else None
        texts[p.seq] = v.text if v else ""
    empty = [s for s, t in texts.items() if not t.strip()]
    check("empty_pages", not empty, "No empty pages." if not empty else f"{len(empty)} pages have no text (blank or illustration pages are fine; please confirm).", empty[:50], blocking=False)
    dup = [s for s in sorted(texts) if s - 1 in texts and len(texts[s]) > 200 and texts[s] == texts[s - 1]]
    check("duplicate_pages", not dup, "No duplicated pages." if not dup else f"Pages {dup[:10]} repeat the page before them (scanned twice?).", dup)
    labels = [(p.seq, p.label) for p in pages if p.label and p.label.isdigit()]
    gaps = []
    for (s1, l1), (s2, l2) in zip(labels, labels[1:]):
        if int(l2) - int(l1) != s2 - s1:
            gaps.append({"after_page": s1, "printed": [l1, l2]})
    check("page_order", not gaps, "Printed page numbers run in order." if not gaps else f"{len(gaps)} places where printed page numbers jump (missing, extra or out-of-order scans?).", gaps[:20], blocking=False)
    res = load_resources((project.language or "en")[:2])
    words = Counter(w for t in texts.values() for w in re.findall(r"[A-Za-zÀ-ÿ']+", t))
    unknown = [(w, c) for w, c in words.items() if len(w) > 2 and not res.known(w) and not w[:1].isupper()]
    unknown.sort(key=lambda x: -x[1])
    check("unknown_words", len(unknown) < max(20, sum(words.values()) // 500), f"{len(unknown)} distinct words are not in the dictionary (old spellings are expected).", unknown[:80], blocking=False)
    hyph = Counter()
    for w in words:
        if "-" in w:
            joined = w.replace("-", "")
            if joined in words:
                hyph[(w, joined)] = words[w] + words[joined]
    check("spelling_consistency", True, f"{len(hyph)} words appear both with and without a hyphen; check these were printed that way.", [list(k) for k, _ in hyph.most_common(30)], blocking=False)
    corrections = db.scalar(select(func.count()).select_from(Correction).join(Page).where(Page.project_id == project.id)) or 0
    passed = all(c["ok"] for c in checks if c["blocking"])
    run = QaRun(project_id=project.id, passed=passed, results={"checks": checks, "pages": len(pages), "corrections": corrections})
    db.add(run)
    if passed and project.status == "proofreading":
        project.status = "formatting"
        project.updated_at = now()
    db.commit()
    return run


def build_publication(db: Session, project: DigProject, user: User | None) -> Publication:
    blocks = formatting.assemble(db, project)
    if not blocks:
        raise ValueError("There is no text to publish yet.")
    version = (db.scalar(select(func.max(Publication.version)).where(Publication.project_id == project.id)) or 0) + 1
    out_dir = get_settings().data_dir / "publications" / str(project.id)
    contributors = db.scalar(select(func.count(func.distinct(Correction.user_id))).join(Page).where(Page.project_id == project.id)) or 0
    credits = f"Transcribed from page scans{' (' + project.source_notes + ')' if project.source_notes else ''} with OCR and corrected by {contributors} volunteer{'s' if contributors != 1 else ''}."
    files = ebook.build_outputs(project, blocks, out_dir, version, credits)
    checks = verify_outputs(files)
    checks["structure"] = formatting.detect_markup_stats(blocks)
    pub = Publication(project_id=project.id, version=version, status="draft", files={k: files[k] for k in ("epub", "html", "txt")}, toc=files["toc"], checks=checks)
    db.add(pub)
    if project.status in ("proofreading", "formatting"):
        project.status = "qc"
    db.add(AuditLog(user_id=user.id if user else None, action="publication.build", entity="project", entity_id=str(project.id), data={"version": version}))
    db.commit()
    return pub


def verify_outputs(files: dict) -> dict:
    """Open what we generated: parse the EPUB with the reader, run epubcheck if installed."""
    out: dict = {}
    import zipfile

    try:
        z = zipfile.ZipFile(files["epub"])
        names = z.namelist()
        out["epub_files"] = len(names)
        out["epub_mimetype_first"] = names[0] == "mimetype" and z.read("mimetype") == b"application/epub+zip"
        chapters, toc = reader_content._epub_chapters(0, Path(files["epub"]))
        out["epub_reader_chapters"] = len(chapters)
        out["epub_reader_toc"] = len(toc)
    except Exception as e:
        out["epub_error"] = repr(e)
    try:
        import shutil
        import sys

        exe = shutil.which("epubcheck") or shutil.which("epubcheck", path=str(Path(sys.executable).parent))
        if exe is None:
            raise FileNotFoundError
        r = subprocess.run([exe, files["epub"]], capture_output=True, text=True, timeout=300)
        out["epubcheck"] = {"returncode": r.returncode, "output": (r.stdout + r.stderr)[-3000:]}
    except FileNotFoundError:
        out["epubcheck"] = "not installed"
    except subprocess.TimeoutExpired:
        out["epubcheck"] = "timed out"
    from lxml import html as lhtml

    try:
        doc = lhtml.fromstring(Path(files["html"]).read_bytes())
        out["html_sections"] = len(doc.findall(".//section"))
    except Exception as e:
        out["html_error"] = repr(e)
    t = Path(files["txt"]).read_text(encoding="utf-8")
    out["txt_chars"] = len(t)
    out["ok"] = "epub_error" not in out and "html_error" not in out and out.get("epub_mimetype_first", False) and (not isinstance(out.get("epubcheck"), dict) or out["epubcheck"]["returncode"] == 0)
    return out


def review_publication(db: Session, pub: Publication, reviewer: User, approve: bool, note: str | None) -> Publication:
    if pub.status != "draft":
        raise ValueError("Only drafts can be reviewed.")
    pub.reviewed_by = reviewer.id
    pub.review_note = note
    project = db.get(DigProject, pub.project_id)
    if not approve:
        pub.status = "rejected"
        project.status = "formatting"
        db.add(AuditLog(user_id=reviewer.id, action="publication.reject", entity="publication", entity_id=str(pub.id), data={"note": note}))
        db.commit()
        return pub
    if reviewer.id is not None and not pub.checks.get("ok", False):
        raise ValueError("The generated files failed their automatic checks; rebuild before approving.")
    pub.status = "published"
    pub.published_at = now()
    project.status = "published"
    for other in db.scalars(select(Publication).where(Publication.project_id == project.id, Publication.id != pub.id, Publication.status.in_(("draft", "published")))):
        other.status = "superseded"
    _publish_to_library(db, project, pub)
    db.add(AuditLog(user_id=reviewer.id, action="publication.publish", entity="publication", entity_id=str(pub.id)))
    db.commit()
    return pub


def _publish_to_library(db: Session, project: DigProject, pub: Publication) -> Book:
    book_id = COMMUNITY_ID_BASE + project.id
    b = db.get(Book, book_id)
    if b is None:
        b = Book(id=book_id, title=project.title, sort_title=sort_title(project.title), content_hash="", first_seen=now())
        db.add(b)
    b.title = project.title
    b.sort_title = sort_title(project.title)
    b.author_names = project.author_name or "Anonymous"
    b.languages = [project.language or "en"]
    b.summary = project.description
    b.source = "community"
    b.media_type = "Text"
    b.issued = dt.date.today()
    b.rights = "Public domain in the USA (clearance: " + (project.clearance_note or "see project record") + ")"
    b.copyright_status = "public_domain_usa"
    b.is_available = True
    b.credits = f"Digitised by volunteers (project #{project.id}, publication v{pub.version})"
    b.content_hash = f"community-{pub.id}"
    b.updated_at = now()
    db.flush()
    db.query(BookFormat).filter(BookFormat.book_id == book_id).delete()
    for kind, key, mime in (("epub3", "epub", "application/epub+zip"), ("html", "html", "text/html"), ("txt", "txt", "text/plain; charset=utf-8")):
        p = Path(pub.files[key])
        db.add(BookFormat(book_id=book_id, url=f"local://{p}", kind=kind, mime=mime, size=p.stat().st_size, status="ok"))
    db.flush()
    from ..catalog.sync import refresh_search_vectors

    refresh_search_vectors(db, [book_id])
    # drop any cached reading edition of an earlier version
    for f in reader_content.book_dir(book_id).glob("*"):
        f.unlink()
    return b
