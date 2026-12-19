"""Stage 1-4 of the digitisation pipeline: project, upload, page extraction, OCR + analysis.

    admin creates project -> uploads PDF / images -> extract pages (pdftoppm)
    -> preprocess + OCR each page -> analyse -> flags -> tasks
Each heavy step is a job so it can run on any worker and be retried.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import shutil
import subprocess
import zipfile
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..jobs import enqueue
from ..models import AuditLog, DigProject, Flag, OcrResult, Page, PageTextVersion, SourceFile, Task, now
from ..ocr import analysis, engines, preprocess

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".jp2"}
MAX_UPLOAD = 1024 * 1024 * 1024  # 1 GiB per file


def project_dir(project_id: int) -> Path:
    d = get_settings().data_dir / "projects" / str(project_id)
    (d / "sources").mkdir(parents=True, exist_ok=True)
    (d / "pages").mkdir(parents=True, exist_ok=True)
    (d / "ocr").mkdir(parents=True, exist_ok=True)
    return d


def store_upload(db: Session, project: DigProject, filename: str, fileobj, user_id: int | None) -> SourceFile:
    d = project_dir(project.id) / "sources"
    tmp = d / f".upload-{now().timestamp()}"
    h = hashlib.sha256()
    size = 0
    with open(tmp, "wb") as out:
        while chunk := fileobj.read(1 << 20):
            size += len(chunk)
            if size > MAX_UPLOAD:
                out.close()
                tmp.unlink(missing_ok=True)
                raise ValueError("File is larger than 1 GB. Please split it into parts.")
            h.update(chunk)
            out.write(chunk)
    digest = h.hexdigest()
    existing = db.scalar(select(SourceFile).where(SourceFile.project_id == project.id, SourceFile.sha256 == digest))
    if existing:
        tmp.unlink(missing_ok=True)
        return existing
    safe = "".join(ch for ch in Path(filename).name if ch.isalnum() or ch in "._- ")[:120] or "upload"
    final = d / f"{digest[:12]}-{safe}"
    tmp.rename(final)
    mime = mimetypes.guess_type(safe)[0] or "application/octet-stream"
    with open(final, "rb") as fh:
        head = fh.read(8)
    if head.startswith(b"%PDF"):
        mime = "application/pdf"
    elif head.startswith(b"PK"):
        mime = "application/zip"
    elif not (mime.startswith("image/") or mime in ("application/pdf", "application/zip")):
        final.unlink(missing_ok=True)
        raise ValueError("Please upload a PDF, a ZIP of page images, or image files (PNG, JPEG, TIFF).")
    sf = SourceFile(project_id=project.id, filename=safe, sha256=digest, storage_path=str(final), mime=mime, size=size, uploaded_by=user_id)
    db.add(sf)
    db.flush()
    db.add(AuditLog(user_id=user_id, action="source.upload", entity="project", entity_id=str(project.id), data={"file": safe, "sha256": digest, "size": size}))
    enqueue(db, "pipeline.extract", {"source_file_id": sf.id}, priority=20)
    return sf


def _next_seq(db: Session, project_id: int) -> int:
    return (db.scalar(select(func.max(Page.seq)).where(Page.project_id == project_id)) or 0) + 1


def extract_pages(db: Session, source_file_id: int) -> dict:
    sf = db.get(SourceFile, source_file_id)
    if sf is None:
        return {"skipped": "missing source"}
    pdir = project_dir(sf.project_id) / "pages"
    created: list[Page] = []
    seq = _next_seq(db, sf.project_id)
    try:
        if sf.mime == "application/pdf":
            prefix = pdir / f"sf{sf.id}"
            # 300 dpi greyscale is the usual OCR sweet spot; original PDF stays in sources/.
            subprocess.run(["pdftoppm", "-r", "300", "-gray", "-png", sf.storage_path, str(prefix)], check=True, capture_output=True, timeout=3600)
            files = sorted(pdir.glob(f"sf{sf.id}-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        elif sf.mime == "application/zip":
            files = []
            with zipfile.ZipFile(sf.storage_path) as z:
                names = sorted(n for n in z.namelist() if Path(n).suffix.lower() in IMAGE_EXT and not n.startswith("__MACOSX"))
                for k, n in enumerate(names):
                    target = pdir / f"sf{sf.id}-{k + 1:05d}{Path(n).suffix.lower()}"
                    with z.open(n) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    files.append(target)
        else:
            target = pdir / f"sf{sf.id}-00001{Path(sf.filename).suffix.lower() or '.png'}"
            shutil.copyfile(sf.storage_path, target)
            files = [target]
        for f in files:
            g = preprocess.load_gray(f)
            page = Page(project_id=sf.project_id, source_file_id=sf.id, seq=seq, image_path=str(f), width=int(g.shape[1]), height=int(g.shape[0]), status="pending_ocr")
            seq += 1
            db.add(page)
            created.append(page)
        db.flush()
        sf.page_count = len(files)
        sf.status = "extracted"
        project = db.get(DigProject, sf.project_id)
        if project.status == "setup":
            project.status = "processing"
        for p in created:
            enqueue(db, "pipeline.ocr", {"page_id": p.id}, priority=40)
        db.commit()
        return {"pages": len(created)}
    except Exception as e:
        db.rollback()
        sf = db.get(SourceFile, source_file_id)
        sf.status = "failed"
        sf.error = str(e)[:2000]
        db.commit()
        raise


def ocr_page(db: Session, page_id: int, engine: str | None = None) -> dict:
    page = db.get(Page, page_id)
    if page is None:
        return {"skipped": "missing page"}
    project = db.get(DigProject, page.project_id)
    d = project_dir(project.id) / "ocr"
    processed = d / f"page-{page.id}.png"
    quality, inv = preprocess.prepare_for_ocr(page.image_path, processed)
    engine = engine or ("tesseract-best" if "tesseract-best" in engines.available_engines() else "tesseract-fast")
    out = engines.run_engine(engine, processed, lang=project.ocr_lang)
    for w in out.words:  # boxes back on the original scan
        w.box = preprocess.map_box(w.box, inv)
    words_json = [w.__dict__ for w in out.words]
    res = OcrResult(page_id=page.id, engine=out.engine, engine_version=out.engine_version, text=out.text, words=words_json, mean_conf=out.mean_conf, duration_ms=out.duration_ms)
    db.add(res)
    db.flush()
    page.processed_path = str(processed)
    page.quality = {**quality.as_dict(), "inverse_transform": inv}
    _apply_analysis(db, page, project, out, res)
    db.commit()
    _maybe_advance_project(db, project.id)
    return {"words": len(out.words), "engine": engine, "ms": out.duration_ms}


def _apply_analysis(db: Session, page: Page, project: DigProject, out: engines.OcrOutput, res: OcrResult) -> None:
    lang = (project.language or "en")[:2]
    pa = analysis.analyse_page(out, lang=lang, quality=page.quality)
    spans = analysis.char_offsets(out)
    db.execute(delete(Flag).where(Flag.page_id == page.id, Flag.status == "open"))
    for f in pa.flags:
        cs = spans[f["word_start"]][0] if spans else 0
        ce = spans[f["word_end"]][1] if spans else 0
        db.add(Flag(
            page_id=page.id, ocr_result_id=res.id, word_start=f["word_start"], word_end=f["word_end"], char_start=cs, char_end=ce,
            text=f["text"], box=f["box"], severity=f["severity"], score=f["score"], kind=f["kind"], reasons=f["reasons"], suggestion=f["suggestion"],
        ))
    if page.current_version_id is None:  # raw OCR becomes version 1; re-analysis keeps history as is
        v = PageTextVersion(page_id=page.id, version=1, text=out.text, source="ocr", note=f"{res.engine}")
        db.add(v)
        db.flush()
        page.current_version_id = v.id
    page.risk_score = pa.risk_score
    page.quality = {**(page.quality or {}), "analysis": pa.summary}
    page.status = "analysed"
    from .tasks import create_tasks_for_page

    create_tasks_for_page(db, page, project, pa)


def _maybe_advance_project(db: Session, project_id: int) -> None:
    project = db.get(DigProject, project_id)
    pending = db.scalar(select(func.count()).select_from(Page).where(Page.project_id == project_id, Page.status.in_(("pending_ocr",))))
    if pending == 0 and project.status == "processing":
        project.status = "proofreading"
        project.updated_at = now()
        db.commit()


def reanalyse_page(db: Session, page_id: int) -> dict:
    """Re-run the detector on the stored OCR (e.g. after the lexicon improves)."""
    page = db.get(Page, page_id)
    res = db.scalar(select(OcrResult).where(OcrResult.page_id == page_id).order_by(OcrResult.id.desc()))
    if page is None or res is None:
        return {"skipped": True}
    out = engines.OcrOutput(engine=res.engine, engine_version=res.engine_version or "", text=res.text, words=[engines.OcrWord(**w) for w in res.words])
    project = db.get(DigProject, page.project_id)
    db.execute(delete(Task).where(Task.page_id == page.id, Task.status == "open"))
    _apply_analysis(db, page, project, out, res)
    db.commit()
    return {"ok": True}


def page_summary_json(page: Page) -> str:
    return json.dumps({"id": page.id, "seq": page.seq, "status": page.status, "risk": page.risk_score})
