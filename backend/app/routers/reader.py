"""Reader API: normalised reading editions, in-book search and embedded images."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..reader import content

router = APIRouter(prefix="/api/books", tags=["reader"])


@router.get("/{book_id}/edition")
def edition(book_id: int, db: Session = Depends(get_db)):
    try:
        ed = content.build_edition(db, book_id)
    except content.ContentUnavailable as e:
        raise HTTPException(502, f"We couldn't load this book's text: {e}") from e
    return {k: v for k, v in ed.items() if k != "chapters"} | {
        "chapters": [{"index": c["index"], "title": c["title"], "words": c["words"]} for c in ed["chapters"]]
    }


@router.get("/{book_id}/edition/chapters/{index}")
def chapter(book_id: int, index: int, db: Session = Depends(get_db)):
    try:
        ed = content.build_edition(db, book_id)
    except content.ContentUnavailable as e:
        raise HTTPException(502, f"We couldn't load this book's text: {e}") from e
    if not 0 <= index < len(ed["chapters"]):
        raise HTTPException(404, "No such chapter")
    return ed["chapters"][index]


@router.get("/{book_id}/edition/search")
def search(book_id: int, q: str = Query(..., min_length=2, max_length=200), db: Session = Depends(get_db)):
    try:
        ed = content.build_edition(db, book_id)
    except content.ContentUnavailable as e:
        raise HTTPException(502, str(e)) from e
    hits = content.search_edition(ed, q)
    return {"query": q, "count": len(hits), "results": hits}


@router.get("/{book_id}/asset")
def asset(book_id: int, path: str = Query(..., max_length=500)):
    try:
        data, mime = content.epub_asset(book_id, path)
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "No such image") from None
    return Response(data, media_type=mime, headers={"Cache-Control": "public, max-age=2592000"})
