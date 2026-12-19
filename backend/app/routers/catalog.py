"""Public library API: home page sections, search, book and author pages, covers, downloads."""
from __future__ import annotations

import math
import random
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..catalog.taxonomy import CURATED_MOVEMENTS, PERIOD_LABELS, PERIODS
from ..config import get_settings
from ..db import get_db
from ..jobs import enqueue
from ..models import Author, Book, BookAuthor, BookBookshelf, BookFormat, Bookshelf, Subject
from ..reader import content

router = APIRouter(prefix="/api", tags=["library"])

LANG_NAMES = {
    "en": "English", "fr": "French", "fi": "Finnish", "de": "German", "nl": "Dutch", "it": "Italian",
    "es": "Spanish", "pt": "Portuguese", "hu": "Hungarian", "zh": "Chinese", "sv": "Swedish", "el": "Greek",
    "la": "Latin", "eo": "Esperanto", "da": "Danish", "tl": "Tagalog", "ca": "Catalan", "pl": "Polish",
    "ja": "Japanese", "no": "Norwegian", "ru": "Russian", "cy": "Welsh", "cs": "Czech", "ga": "Irish",
    "he": "Hebrew", "ro": "Romanian", "is": "Icelandic", "ang": "Old English", "af": "Afrikaans", "ko": "Korean",
    "sr": "Serbian", "ar": "Arabic", "fy": "Frisian", "enm": "Middle English", "oc": "Occitan", "sa": "Sanskrit",
    "gl": "Galician", "ia": "Interlingua", "yi": "Yiddish", "bg": "Bulgarian", "lt": "Lithuanian", "et": "Estonian",
}
DOWNLOAD_LABELS = {
    "epub3": ("EPUB 3", "Best for most e-readers and phones", "application/epub+zip", "epub"),
    "epub": ("EPUB (older readers)", "With images, EPUB 2", "application/epub+zip", "epub"),
    "epub_noimages": ("EPUB, no images", "Smallest EPUB", "application/epub+zip", "epub"),
    "kf8": ("Kindle", "KF8/AZW3 for newer Kindles", "application/x-mobipocket-ebook", "azw3"),
    "kindle": ("Kindle (older)", "MOBI for older Kindles", "application/x-mobipocket-ebook", "mobi"),
    "html": ("HTML", "Read in any browser", "text/html", "html"),
    "txt": ("Plain text", "UTF-8 text", "text/plain; charset=utf-8", "txt"),
}

NOT_PEOPLE = ("Various", "Anonymous", "Unknown", "Unknown author")

# Hand-picked editorial selections; only ids present in the catalogue are shown.
FEATURED_IDS = [1342, 84, 2701, 1513, 11, 98, 2600, 1080, 74, 345, 1260, 174, 64317, 2554, 768, 43]
COLLECTIONS = [
    {"slug": "harvard-classics", "title": "The Harvard Classics", "shelf": "Harvard Classics", "blurb": "Charles W. Eliot's 'five-foot shelf' of essential reading."},
    {"slug": "best-books", "title": "Best Books Ever", "shelf": "Best Books Ever Listings", "blurb": "Titles that recur on lists of the greatest books."},
    {"slug": "science-fiction", "title": "Early Science Fiction", "shelf": "Category: Science-Fiction & Fantasy", "blurb": "Rockets, time machines and lost worlds from the genre's first century."},
    {"slug": "mystery", "title": "Crime & Detection", "shelf": "Category: Crime, Thrillers and Mystery", "blurb": "Locked rooms, master detectives and penny dreadfuls."},
    {"slug": "children", "title": "For Young Readers", "shelf": "Category: Children & Young Adult Reading", "blurb": "Fairy tales, adventure stories and school stories."},
    {"slug": "poetry", "title": "Poetry", "shelf": "Category: Poetry", "blurb": "From ballads to the modernists."},
    {"slug": "travel", "title": "Travel & Exploration", "shelf": "Category: Travel Writing", "blurb": "Journeys, expeditions and distant places."},
    {"slug": "philosophy", "title": "Philosophy", "shelf": "Category: Philosophy & Ethics", "blurb": "The long argument about how to live."},
]


def _book_card(b: Book) -> dict:
    return {
        "id": b.id,
        "title": b.title,
        "authors": b.author_names,
        "languages": b.languages,
        "downloads": b.downloads,
        "cover": f"/api/covers/{b.id}" if b.cover_medium else None,
        "media_type": b.media_type,
        "issued": b.issued.isoformat() if b.issued else None,
        "genres": b.genres[:3],
        "available": b.is_available,
    }


def _cards(db: Session, stmt) -> list[dict]:
    return [_book_card(b) for b in db.scalars(stmt)]


# ---------------------------------------------------------------- home


@router.get("/home")
def home(db: Session = Depends(get_db)):
    base = select(Book).where(Book.is_available.is_(True), Book.media_type == "Text")
    featured = {b.id: b for b in db.scalars(base.where(Book.id.in_(FEATURED_IDS)))}
    popular = _cards(db, base.order_by(Book.downloads.desc()).limit(18))
    recent = _cards(db, base.where(Book.issued.is_not(None)).order_by(Book.issued.desc(), Book.id.desc()).limit(18))
    genres = db.execute(text("""
        SELECT g, count(*) FROM books, unnest(genres) g WHERE is_available AND media_type='Text'
        GROUP BY g ORDER BY count(*) DESC LIMIT 24""")).all()
    periods = dict(db.execute(text("SELECT period, count(*) FROM books WHERE period IS NOT NULL AND is_available GROUP BY period")).all())
    langs = db.execute(text("""
        SELECT l, count(*) FROM books, unnest(languages) l WHERE is_available GROUP BY l ORDER BY count(*) DESC LIMIT 16""")).all()
    authors = db.scalars(select(Author).where(Author.book_count > 0, Author.name.not_in(NOT_PEOPLE)).order_by(Author.total_downloads.desc()).limit(16)).all()
    collections = []
    for c in COLLECTIONS:
        shelf = db.scalar(select(Bookshelf).where(Bookshelf.name == c["shelf"]))
        if not shelf:
            continue
        books = _cards(db, base.join(BookBookshelf, BookBookshelf.book_id == Book.id).where(BookBookshelf.bookshelf_id == shelf.id).order_by(Book.downloads.desc()).limit(8))
        collections.append({**c, "count": shelf.book_count, "books": books})
    return {
        "featured": [_book_card(featured[i]) for i in FEATURED_IDS if i in featured],
        "popular": popular,
        "recent": recent,
        "collections": collections,
        "genres": [{"name": g, "count": n} for g, n in genres],
        "periods": [{"key": k, "label": label, "count": periods.get(k, 0)} for k, label, _, _ in PERIODS],
        "languages": [{"code": l, "name": LANG_NAMES.get(l, l), "count": n} for l, n in langs],
        "authors": [_author_card(a) for a in authors],
        "movements": sorted(CURATED_MOVEMENTS),
        "stats": catalogue_stats(db),
    }


def catalogue_stats(db: Session) -> dict:
    row = db.execute(text("""
        SELECT count(*) FILTER (WHERE is_available),
               count(*) FILTER (WHERE is_available AND media_type='Text'),
               count(*) FILTER (WHERE is_available AND media_type='Sound'),
               (SELECT count(DISTINCT l) FROM books, unnest(languages) l WHERE is_available),
               (SELECT count(*) FROM authors WHERE book_count > 0),
               (SELECT max(finished_at) FROM catalog_sync_runs WHERE status='done' AND kind IN ('full','incremental'))
        FROM books""")).one()
    return {"books": row[0], "texts": row[1], "audiobooks": row[2], "languages": row[3], "authors": row[4], "last_sync": row[5].isoformat() if row[5] else None}


def _author_card(a: Author) -> dict:
    return {"id": a.id, "name": a.display_name, "sort_name": a.name, "birth": a.birth_year, "death": a.death_year, "books": a.book_count, "movement": a.movement}


@router.get("/random")
def random_book(db: Session = Depends(get_db), language: str | None = None, genre: str | None = None):
    q = select(Book.id).where(Book.is_available.is_(True), Book.media_type == "Text")
    if language:
        q = q.where(Book.languages.any(language))
    if genre:
        q = q.where(Book.genres.any(genre))
    # Bias towards books people actually read: sample from the 20,000 most downloaded.
    ids = db.scalars(q.order_by(Book.downloads.desc()).limit(20000)).all()
    if not ids:
        raise HTTPException(404, "No books match.")
    return {"id": random.choice(ids)}


# ---------------------------------------------------------------- search

SORTS = {
    "relevance": None,
    "popular": "b.downloads DESC, b.id",
    "title": "b.sort_title ASC, b.id",
    "newest": "b.issued DESC NULLS LAST, b.id DESC",
    "oldest": "b.issued ASC NULLS LAST, b.id",
    "author": "b.author_names ASC, b.sort_title",
}


def _tsquery(q: str) -> str:
    """Build a prefix-aware tsquery string from user input."""
    words = re.findall(r"[\w'’]+", q.lower())
    words = [w.replace("'", "").replace("’", "") for w in words if w not in ("'",)]
    words = [w for w in words if w]
    if not words:
        return ""
    parts = [f"{w}:*" if i == len(words) - 1 and len(w) >= 2 else w for i, w in enumerate(words)]
    return " & ".join(parts)


@router.get("/books")
def search_books(
    db: Session = Depends(get_db),
    q: str | None = Query(None, max_length=200),
    title: str | None = Query(None, max_length=200),
    author: str | None = Query(None, max_length=200),
    author_id: int | None = None,
    subject: str | None = Query(None, max_length=200),
    shelf: str | None = Query(None, max_length=200),
    genre: str | None = None,
    language: str | None = None,
    period: str | None = None,
    movement: str | None = None,
    media_type: str | None = "Text",
    format: str | None = None,
    min_downloads: int | None = None,
    include_unavailable: bool = False,
    sort: str = "relevance",
    page: int = Query(1, ge=1, le=10000),
    per_page: int = Query(24, ge=1, le=100),
):
    where = ["TRUE"]
    params: dict = {}
    rank = "0"
    if not include_unavailable:
        where.append("b.is_available")
    if media_type and media_type != "any":
        where.append("b.media_type = :media_type")
        params["media_type"] = media_type
    if q and q.strip():
        tsq = _tsquery(q)
        if tsq:
            where.append("b.search_vector @@ to_tsquery('simple', unaccent(:tsq))")
            params["tsq"] = tsq
            params["qraw"] = q.strip().lower()
            rank = ("ts_rank_cd(b.search_vector, to_tsquery('simple', unaccent(:tsq)), 32) * 10"
                    " + CASE WHEN lower(b.title) = :qraw THEN 5 WHEN lower(b.title) LIKE :qraw || '%' THEN 2 ELSE 0 END"
                    " + ln(1 + b.downloads) / 4")
    if title:
        where.append("unaccent(b.title) ILIKE unaccent(:title)")
        params["title"] = f"%{title.strip()}%"
    if author:
        where.append("EXISTS (SELECT 1 FROM book_authors ba JOIN authors a ON a.id=ba.author_id WHERE ba.book_id=b.id AND (unaccent(a.name) ILIKE unaccent(:author) OR unaccent(a.display_name) ILIKE unaccent(:author)))")
        params["author"] = f"%{author.strip()}%"
    if author_id:
        where.append("EXISTS (SELECT 1 FROM book_authors ba WHERE ba.book_id=b.id AND ba.author_id=:author_id)")
        params["author_id"] = author_id
    if subject:
        where.append("EXISTS (SELECT 1 FROM book_subjects bs JOIN subjects s ON s.id=bs.subject_id WHERE bs.book_id=b.id AND s.name ILIKE :subject)")
        params["subject"] = f"%{subject.strip()}%"
    if shelf:
        where.append("EXISTS (SELECT 1 FROM book_bookshelves bb JOIN bookshelves s ON s.id=bb.bookshelf_id WHERE bb.book_id=b.id AND s.name = :shelf)")
        params["shelf"] = shelf
    if genre:
        where.append(":genre = ANY(b.genres)")
        params["genre"] = genre
    if language:
        where.append(":language = ANY(b.languages)")
        params["language"] = language
    if period:
        where.append("b.period = :period")
        params["period"] = period
    if movement:
        where.append("EXISTS (SELECT 1 FROM book_authors ba JOIN authors a ON a.id=ba.author_id WHERE ba.book_id=b.id AND a.movement = :movement)")
        params["movement"] = movement
    if format:
        where.append("EXISTS (SELECT 1 FROM book_formats f WHERE f.book_id=b.id AND f.kind = :format)")
        params["format"] = format
    if min_downloads:
        where.append("b.downloads >= :min_downloads")
        params["min_downloads"] = min_downloads
    w = " AND ".join(where)
    order = SORTS.get(sort) or (f"({rank}) DESC, b.downloads DESC, b.id" if rank != "0" else "b.downloads DESC, b.id")
    params.update(limit=per_page, offset=(page - 1) * per_page)
    total = db.execute(text(f"SELECT count(*) FROM books b WHERE {w}"), params).scalar_one()
    ids = [r[0] for r in db.execute(text(f"SELECT b.id FROM books b WHERE {w} ORDER BY {order} LIMIT :limit OFFSET :offset"), params)]
    books = {b.id: b for b in db.scalars(select(Book).where(Book.id.in_(ids)))} if ids else {}
    results = [_book_card(books[i]) for i in ids if i in books]

    facets = {}
    for name, sql in {
        "languages": f"SELECT l, count(*) FROM books b, unnest(b.languages) l WHERE {w} GROUP BY l ORDER BY count(*) DESC LIMIT 30",
        "genres": f"SELECT g, count(*) FROM books b, unnest(b.genres) g WHERE {w} GROUP BY g ORDER BY count(*) DESC LIMIT 30",
        "periods": f"SELECT b.period, count(*) FROM books b WHERE {w} AND b.period IS NOT NULL GROUP BY b.period",
    }.items():
        rows = db.execute(text(sql), params).all() if total <= 100000 else []
        if name == "languages":
            facets[name] = [{"value": v, "label": LANG_NAMES.get(v, v), "count": n} for v, n in rows]
        elif name == "periods":
            counts = dict(rows)
            facets[name] = [{"value": k, "label": PERIOD_LABELS[k], "count": counts[k]} for k, *_ in PERIODS if counts.get(k)]
        else:
            facets[name] = [{"value": v, "label": v, "count": n} for v, n in rows]

    suggestion = None
    if q and total == 0:
        row = db.execute(text("""
            SELECT title FROM books WHERE is_available AND :q <% title
            ORDER BY word_similarity(:q, title) DESC, downloads DESC LIMIT 1"""), {"q": q}).first()
        if row is None:
            row = db.execute(text("SELECT display_name FROM authors WHERE :q <% display_name ORDER BY word_similarity(:q, display_name) DESC LIMIT 1"), {"q": q}).first()
        suggestion = row[0] if row else None
    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": math.ceil(total / per_page) if total else 0,
        "results": results,
        "facets": facets,
        "did_you_mean": suggestion,
    }


@router.get("/suggest")
def suggest(q: str = Query(..., min_length=1, max_length=100), db: Session = Depends(get_db)):
    q = q.strip()
    tsq = _tsquery(q)
    books = []
    if tsq:
        books = db.execute(text("""
            SELECT id, title, author_names FROM books
            WHERE is_available AND search_vector @@ to_tsquery('simple', unaccent(:tsq))
            ORDER BY (CASE WHEN lower(title) LIKE lower(:q) || '%' THEN 1 ELSE 0 END) DESC, downloads DESC LIMIT 6"""), {"tsq": tsq, "q": q}).all()
    if len(books) < 3 and len(q) >= 3:
        more = db.execute(text("""
            SELECT id, title, author_names FROM books WHERE is_available AND title % :q
            ORDER BY similarity(title, :q) DESC, downloads DESC LIMIT 6"""), {"q": q}).all()
        seen = {b[0] for b in books}
        books += [b for b in more if b[0] not in seen][: 6 - len(books)]
    authors = db.execute(text("""
        SELECT id, display_name, book_count FROM authors
        WHERE book_count > 0 AND (unaccent(display_name) ILIKE unaccent(:p) OR unaccent(name) ILIKE unaccent(:p) OR display_name % :q)
        ORDER BY (unaccent(display_name) ILIKE unaccent(:p) OR unaccent(name) ILIKE unaccent(:p)) DESC, total_downloads DESC LIMIT 4"""), {"p": f"%{q}%", "q": q}).all()
    subjects = db.execute(text("""
        SELECT name, book_count FROM subjects WHERE name ILIKE :p ORDER BY book_count DESC LIMIT 4"""), {"p": f"%{q}%"}).all()
    return {
        "books": [{"id": i, "title": t, "authors": a} for i, t, a in books],
        "authors": [{"id": i, "name": n, "books": c} for i, n, c in authors],
        "subjects": [{"name": n, "books": c} for n, c in subjects],
    }


# ---------------------------------------------------------------- book & author pages


@router.get("/books/{book_id}")
def book_detail(book_id: int, db: Session = Depends(get_db)):
    b = db.get(Book, book_id)
    if b is None:
        raise HTTPException(404, "We couldn't find that book.")
    authors = [
        {**_author_card(ba.author), "role": ba.role}
        for ba in sorted(b.authors, key=lambda x: x.position)
    ]
    fmts = {f.kind: f for f in b.formats}
    downloads = []
    for kind, (label, hint, _mime, _ext) in DOWNLOAD_LABELS.items():
        f = fmts.get(kind)
        if f:
            downloads.append({"kind": kind, "label": label, "hint": hint, "size": f.size, "status": f.status, "url": f"/api/books/{b.id}/download/{kind}"})
    audio = [{"url": f.url, "kind": f.kind, "size": f.size} for f in b.formats if f.kind.startswith("audio")][:50]
    main_author_ids = [ba.author_id for ba in b.authors if ba.role == "aut"][:3]
    by_author = []
    if main_author_ids:
        by_author = _cards(db, select(Book).join(BookAuthor).where(BookAuthor.author_id.in_(main_author_ids), Book.id != b.id, Book.is_available.is_(True)).order_by(Book.downloads.desc()).limit(8))
    subj_ids = [s.id for s in b.subjects][:6]
    similar = _similar(db, b.id, subj_ids, main_author_ids) if subj_ids else []
    editions = []
    if b.duplicate_group:
        editions = _cards(db, select(Book).where(Book.duplicate_group == b.duplicate_group, Book.id != b.id).order_by(Book.downloads.desc()).limit(10))
    if b.related_ids:
        seen = {e["id"] for e in editions}
        editions += [c for c in _cards(db, select(Book).where(Book.id.in_(b.related_ids))) if c["id"] not in seen]
    return {
        **_book_card(b),
        "summary": b.summary,
        "summary_is_generated": bool(b.summary and "automatically generated summary" in b.summary),
        "notes": [n for n in b.notes if not n.startswith("Wikipedia page")],
        "wikipedia": next((n.split(": ", 1)[1] for n in b.notes if n.startswith("Wikipedia page") and ": " in n), None),
        "credits": b.credits,
        "publication_info": b.publication_info,
        "edition_info": b.edition_info,
        "reading_ease": b.reading_ease,
        "rights": b.rights,
        "copyright_status": b.copyright_status,
        "subjects": [s.name for s in b.subjects],
        "bookshelves": [s.name for s in b.bookshelves],
        "loc_classes": b.loc_classes,
        "period": b.period,
        "period_label": PERIOD_LABELS.get(b.period) if b.period else None,
        "authors_detail": authors,
        "downloads_list": downloads,
        "audio": audio,
        "readable": any(k in fmts for k in content.PREFERRED_KINDS),
        "unavailable_reason": b.unavailable_reason,
        "source": {"name": "Project Gutenberg", "ebook_number": b.id, "url": f"https://www.gutenberg.org/ebooks/{b.id}"},
        "more_by_author": by_author,
        "similar": similar,
        "other_editions": editions,
        "updated_at": b.updated_at.isoformat(),
    }


def _similar(db: Session, book_id: int, subj_ids: list[int], author_ids: list[int]) -> list[dict]:
    rows = db.execute(text("""
        SELECT b2.id FROM books b2 JOIN (
          SELECT bs.book_id, count(*) n FROM book_subjects bs WHERE bs.subject_id = ANY(:s) AND bs.book_id <> :id GROUP BY bs.book_id
        ) m ON m.book_id = b2.id
        WHERE b2.is_available AND NOT EXISTS (SELECT 1 FROM book_authors ba WHERE ba.book_id=b2.id AND ba.author_id = ANY(:a))
        ORDER BY m.n DESC, b2.downloads DESC LIMIT 8"""), {"s": subj_ids, "id": book_id, "a": author_ids or [0]}).all()
    ids = [r[0] for r in rows]
    books = {b.id: b for b in db.scalars(select(Book).where(Book.id.in_(ids)))} if ids else {}
    return [_book_card(books[i]) for i in ids if i in books]


@router.get("/authors")
def list_authors(db: Session = Depends(get_db), q: str | None = None, letter: str | None = None, movement: str | None = None, page: int = Query(1, ge=1), per_page: int = Query(60, le=200)):
    stmt = select(Author).where(Author.book_count > 0, Author.name.not_in(NOT_PEOPLE))
    if q:
        stmt = stmt.where(func.unaccent(Author.display_name).ilike(func.unaccent(f"%{q}%")) | func.unaccent(Author.name).ilike(func.unaccent(f"%{q}%")))
    if letter:
        stmt = stmt.where(Author.name.ilike(f"{letter[:1]}%"))
    if movement:
        stmt = stmt.where(Author.movement == movement)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = Author.name.asc() if letter else Author.total_downloads.desc()
    rows = db.scalars(stmt.order_by(order).offset((page - 1) * per_page).limit(per_page)).all()
    return {"total": total, "results": [_author_card(a) for a in rows]}


@router.get("/authors/{author_id}")
def author_detail(author_id: int, db: Session = Depends(get_db)):
    a = db.get(Author, author_id)
    if a is None:
        raise HTTPException(404, "We couldn't find that author.")
    roles = db.execute(text("""
        SELECT ba.role, count(*) FROM book_authors ba WHERE ba.author_id=:a GROUP BY ba.role"""), {"a": author_id}).all()
    books = _cards(db, select(Book).join(BookAuthor).where(BookAuthor.author_id == author_id, Book.is_available.is_(True)).order_by(Book.downloads.desc()).limit(200))
    return {**_author_card(a), "aliases": a.aliases, "webpage": a.webpage, "roles": dict(roles), "books_list": books, "downloads": a.total_downloads}


@router.get("/subjects")
def list_subjects(db: Session = Depends(get_db), q: str | None = None, limit: int = Query(50, le=200)):
    stmt = select(Subject).where(Subject.book_count > 0)
    if q:
        stmt = stmt.where(Subject.name.ilike(f"%{q}%"))
    return [{"name": s.name, "books": s.book_count} for s in db.scalars(stmt.order_by(Subject.book_count.desc()).limit(limit))]


@router.get("/collections")
def list_collections(db: Session = Depends(get_db)):
    out = []
    for c in COLLECTIONS:
        n = db.scalar(select(Bookshelf.book_count).where(Bookshelf.name == c["shelf"]))
        if n:
            out.append({**c, "count": n})
    shelves = db.scalars(select(Bookshelf).where(~Bookshelf.name.like("Category:%"), Bookshelf.book_count >= 20).order_by(Bookshelf.book_count.desc()).limit(120)).all()
    return {"curated": out, "bookshelves": [{"name": s.name, "books": s.book_count} for s in shelves]}


@router.get("/facets")
def facets(db: Session = Depends(get_db)):
    langs = db.execute(text("SELECT l, count(*) FROM books, unnest(languages) l WHERE is_available GROUP BY l ORDER BY count(*) DESC")).all()
    genres = db.execute(text("SELECT g, count(*) FROM books, unnest(genres) g WHERE is_available GROUP BY g ORDER BY count(*) DESC")).all()
    return {
        "languages": [{"value": l, "label": LANG_NAMES.get(l, l), "count": n} for l, n in langs],
        "genres": [{"value": g, "label": g, "count": n} for g, n in genres],
        "periods": [{"value": k, "label": label} for k, label, *_ in PERIODS],
        "movements": sorted(CURATED_MOVEMENTS),
        "formats": [{"value": k, "label": v[0]} for k, v in DOWNLOAD_LABELS.items()],
        "media_types": ["Text", "Sound", "Image", "Dataset", "MovingImage", "StillImage", "Collection"],
    }


# ---------------------------------------------------------------- covers & downloads


def cover_path(book_id: int, size: str) -> Path:
    return get_settings().data_dir / "covers" / size / f"{book_id}.jpg"


@router.get("/covers/{book_id}")
def cover(book_id: int, size: str = "medium", db: Session = Depends(get_db)):
    """Covers are copied to our own storage (PG asks sites not to hot-link its images).

    Missing covers are queued for fetching and a 404 is returned; the front end shows a
    typographic cover meanwhile.
    """
    if size not in ("small", "medium"):
        size = "medium"
    p = cover_path(book_id, size)
    if p.exists():
        return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})
    b = db.get(Book, book_id)
    if b is None or not (b.cover_medium if size == "medium" else b.cover_small):
        raise HTTPException(404, "No cover")
    enqueue(db, "covers.fetch", {"book_id": book_id, "size": size}, priority=50, dedupe=True)
    db.commit()
    return Response(status_code=404, headers={"Cache-Control": "no-store", "X-Cover-Status": "queued"})


@router.get("/books/{book_id}/download/{kind}")
def download(book_id: int, kind: str, db: Session = Depends(get_db)):
    if kind not in DOWNLOAD_LABELS:
        raise HTTPException(404, "Unknown format")
    b = db.get(Book, book_id)
    if b is None:
        raise HTTPException(404, "Unknown book")
    try:
        fmt, path = content.fetch_format(db, book_id, kinds=(kind,))
    except content.ContentUnavailable as e:
        raise HTTPException(502, f"This file is not available right now: {e}") from e
    label, _hint, mime, ext = DOWNLOAD_LABELS[kind]
    safe = re.sub(r"[^\w\- ]+", "", b.title)[:60].strip().replace(" ", "_") or f"book_{book_id}"
    return FileResponse(path, media_type=mime, filename=f"{safe}-pg{book_id}.{ext}")
