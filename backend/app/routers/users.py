"""Accounts and personal libraries: saved books, collections, bookmarks, progress, history."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..auth import clear_session_cookie, create_user, current_user, current_user_optional, make_token, set_session_cookie, verify_password
from ..db import get_db
from ..models import (
    Author,
    Book,
    Bookmark,
    Collection,
    CollectionItem,
    Correction,
    FavoriteAuthor,
    LibraryItem,
    ReadingHistory,
    ReadingProgress,
    User,
    now,
)
from .catalog import _author_card, _book_card

router = APIRouter(prefix="/api", tags=["accounts"])


class RegisterIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    display_name: str = Field(max_length=80)


class LoginIn(BaseModel):
    email: str
    password: str


def user_out(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "display_name": u.display_name,
        "role": u.role,
        "volunteer_level": u.volunteer_level,
        "show_on_leaderboard": u.show_on_leaderboard,
        "reader_prefs": u.reader_prefs or {},
        "created_at": u.created_at.isoformat(),
    }


@router.post("/auth/register")
def register(body: RegisterIn, response: Response, db: Session = Depends(get_db)):
    u = create_user(db, body.email, body.display_name, body.password)
    set_session_cookie(response, make_token(u))
    return user_out(u)


_FAILED: dict[str, list[float]] = {}
LOGIN_WINDOW_S, LOGIN_MAX_FAILURES = 15 * 60, 8


@router.post("/auth/login")
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    """Per-account throttle against password guessing (per process; nginx also limits per IP,
    see deploy/nginx.conf)."""
    import time

    key = body.email.strip().lower()
    recent = [t for t in _FAILED.get(key, []) if time.time() - t < LOGIN_WINDOW_S]
    if len(recent) >= LOGIN_MAX_FAILURES:
        raise HTTPException(429, "Too many attempts. Please wait 15 minutes and try again.")
    u = db.scalar(select(User).where(func.lower(User.email) == key))
    if u is None or not verify_password(body.password, u.password_hash) or not u.is_active:
        _FAILED[key] = [*recent, time.time()]
        raise HTTPException(401, "That email and password don't match an account.")
    _FAILED.pop(key, None)
    u.last_seen = now()
    db.commit()
    set_session_cookie(response, make_token(u))
    return user_out(u)


@router.post("/auth/logout")
def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


class PrefsIn(BaseModel):
    display_name: str | None = Field(None, max_length=80)
    show_on_leaderboard: bool | None = None
    reader_prefs: dict | None = None


@router.patch("/me")
def update_me(body: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.display_name is not None and body.display_name.strip():
        user.display_name = body.display_name.strip()
    if body.show_on_leaderboard is not None:
        user.show_on_leaderboard = body.show_on_leaderboard
    if body.reader_prefs is not None:
        allowed = {"theme", "font", "size", "line_height", "width", "align", "mode"}
        user.reader_prefs = {k: v for k, v in body.reader_prefs.items() if k in allowed}
    db.commit()
    return user_out(user)


# ---------------------------------------------------------------- library


def _require_book(db: Session, book_id: int) -> Book:
    b = db.get(Book, book_id)
    if b is None:
        raise HTTPException(404, "Unknown book")
    return b


@router.get("/me/library")
def my_library(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(LibraryItem, Book).join(Book, Book.id == LibraryItem.book_id).where(LibraryItem.user_id == user.id).order_by(LibraryItem.added_at.desc())
    ).all()
    progress = {p.book_id: p for p in db.scalars(select(ReadingProgress).where(ReadingProgress.user_id == user.id))}
    return [
        {**_book_card(b), "shelf": li.shelf, "added_at": li.added_at.isoformat(), "percent": progress[b.id].percent if b.id in progress else 0}
        for li, b in rows
    ]


class ShelfIn(BaseModel):
    shelf: str = "saved"


@router.put("/me/library/{book_id}")
def save_book(book_id: int, body: ShelfIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.shelf not in ("saved", "reading", "finished"):
        raise HTTPException(422, "Unknown shelf")
    _require_book(db, book_id)
    stmt = pg_insert(LibraryItem).values(user_id=user.id, book_id=book_id, shelf=body.shelf)
    db.execute(stmt.on_conflict_do_update(index_elements=["user_id", "book_id"], set_={"shelf": body.shelf}))
    db.commit()
    return {"book_id": book_id, "shelf": body.shelf}


@router.delete("/me/library/{book_id}")
def unsave_book(book_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(LibraryItem).where(LibraryItem.user_id == user.id, LibraryItem.book_id == book_id))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- collections


class CollectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(None, max_length=1000)
    is_public: bool = False


def _own_collection(db: Session, user: User, cid: int) -> Collection:
    c = db.get(Collection, cid)
    if c is None or c.user_id != user.id:
        raise HTTPException(404, "Unknown list")
    return c


def _collection_out(db: Session, c: Collection, with_books: bool = False) -> dict:
    n = db.scalar(select(func.count()).select_from(CollectionItem).where(CollectionItem.collection_id == c.id))
    out = {"id": c.id, "name": c.name, "description": c.description, "is_public": c.is_public, "count": n, "created_at": c.created_at.isoformat()}
    if with_books:
        books = db.scalars(
            select(Book).join(CollectionItem, CollectionItem.book_id == Book.id).where(CollectionItem.collection_id == c.id).order_by(CollectionItem.position, CollectionItem.added_at)
        ).all()
        out["books"] = [_book_card(b) for b in books]
    else:
        out["preview"] = [
            _book_card(b)
            for b in db.scalars(select(Book).join(CollectionItem, CollectionItem.book_id == Book.id).where(CollectionItem.collection_id == c.id).limit(4))
        ]
    return out


@router.get("/me/collections")
def my_collections(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [_collection_out(db, c) for c in db.scalars(select(Collection).where(Collection.user_id == user.id).order_by(Collection.created_at.desc()))]


@router.post("/me/collections")
def create_collection(body: CollectionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = Collection(user_id=user.id, name=body.name.strip(), description=body.description, is_public=body.is_public)
    db.add(c)
    db.commit()
    return _collection_out(db, c)


@router.get("/collections/user/{cid}")
def get_collection(cid: int, db: Session = Depends(get_db), user: User | None = Depends(current_user_optional)):
    c = db.get(Collection, cid)
    if c is None or (not c.is_public and (user is None or user.id != c.user_id)):
        raise HTTPException(404, "Unknown list")
    owner = db.get(User, c.user_id)
    return {**_collection_out(db, c, with_books=True), "owner": owner.display_name if owner else None, "is_owner": bool(user and user.id == c.user_id)}


@router.patch("/me/collections/{cid}")
def update_collection(cid: int, body: CollectionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _own_collection(db, user, cid)
    c.name, c.description, c.is_public = body.name.strip(), body.description, body.is_public
    db.commit()
    return _collection_out(db, c)


@router.delete("/me/collections/{cid}")
def delete_collection(cid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _own_collection(db, user, cid)
    db.delete(c)
    db.commit()
    return {"ok": True}


@router.put("/me/collections/{cid}/books/{book_id}")
def add_to_collection(cid: int, book_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _own_collection(db, user, cid)
    _require_book(db, book_id)
    pos = db.scalar(select(func.coalesce(func.max(CollectionItem.position), 0)).where(CollectionItem.collection_id == cid)) + 1
    db.execute(pg_insert(CollectionItem).values(collection_id=cid, book_id=book_id, position=pos).on_conflict_do_nothing())
    db.commit()
    return {"ok": True}


@router.delete("/me/collections/{cid}/books/{book_id}")
def remove_from_collection(cid: int, book_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _own_collection(db, user, cid)
    db.execute(delete(CollectionItem).where(CollectionItem.collection_id == cid, CollectionItem.book_id == book_id))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- reading state


class ProgressIn(BaseModel):
    chapter: int = Field(ge=0)
    offset: float = Field(ge=0, le=1)
    percent: float = Field(ge=0, le=100)


@router.get("/me/progress/{book_id}")
def get_progress(book_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(ReadingProgress, (user.id, book_id))
    if p is None:
        return {"chapter": 0, "offset": 0, "percent": 0, "updated_at": None}
    return {"chapter": p.chapter, "offset": p.offset, "percent": p.percent, "updated_at": p.updated_at.isoformat()}


@router.put("/me/progress/{book_id}")
def put_progress(book_id: int, body: ProgressIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _require_book(db, book_id)
    stmt = pg_insert(ReadingProgress).values(user_id=user.id, book_id=book_id, chapter=body.chapter, offset=body.offset, percent=body.percent, updated_at=now())
    db.execute(stmt.on_conflict_do_update(index_elements=["user_id", "book_id"], set_={"chapter": body.chapter, "offset": body.offset, "percent": body.percent, "updated_at": now()}))
    # Opening a book puts it on the "reading" shelf unless the reader already shelved it.
    db.execute(pg_insert(LibraryItem).values(user_id=user.id, book_id=book_id, shelf="finished" if body.percent >= 99.5 else "reading").on_conflict_do_nothing())
    if body.percent >= 99.5:
        db.execute(LibraryItem.__table__.update().where(LibraryItem.user_id == user.id, LibraryItem.book_id == book_id).values(shelf="finished"))
    db.commit()
    return {"ok": True}


@router.post("/me/history/{book_id}")
def add_history(book_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _require_book(db, book_id)
    last = db.scalar(select(ReadingHistory).where(ReadingHistory.user_id == user.id).order_by(ReadingHistory.opened_at.desc()).limit(1))
    if last is None or last.book_id != book_id:
        db.add(ReadingHistory(user_id=user.id, book_id=book_id))
        db.commit()
    return {"ok": True}


@router.get("/me/history")
def history(user: User = Depends(current_user), db: Session = Depends(get_db), limit: int = 50):
    rows = db.execute(
        select(ReadingHistory, Book).join(Book, Book.id == ReadingHistory.book_id).where(ReadingHistory.user_id == user.id).order_by(ReadingHistory.opened_at.desc()).limit(min(limit, 200))
    ).all()
    progress = {p.book_id: p.percent for p in db.scalars(select(ReadingProgress).where(ReadingProgress.user_id == user.id))}
    return [{**_book_card(b), "opened_at": h.opened_at.isoformat(), "percent": progress.get(b.id, 0)} for h, b in rows]


@router.delete("/me/history")
def clear_history(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(ReadingHistory).where(ReadingHistory.user_id == user.id))
    db.commit()
    return {"ok": True}


class BookmarkIn(BaseModel):
    chapter: int = Field(ge=0)
    offset: float = Field(ge=0, le=1)
    excerpt: str | None = Field(None, max_length=400)
    note: str | None = Field(None, max_length=2000)


@router.get("/me/bookmarks")
def all_bookmarks(user: User = Depends(current_user), db: Session = Depends(get_db), book_id: int | None = None):
    stmt = select(Bookmark, Book.title).join(Book, Book.id == Bookmark.book_id).where(Bookmark.user_id == user.id)
    if book_id:
        stmt = stmt.where(Bookmark.book_id == book_id)
    return [
        {"id": m.id, "book_id": m.book_id, "book_title": title, "chapter": m.chapter, "offset": m.offset, "excerpt": m.excerpt, "note": m.note, "created_at": m.created_at.isoformat()}
        for m, title in db.execute(stmt.order_by(Bookmark.book_id, Bookmark.chapter, Bookmark.offset))
    ]


@router.post("/me/bookmarks/{book_id}")
def add_bookmark(book_id: int, body: BookmarkIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _require_book(db, book_id)
    m = Bookmark(user_id=user.id, book_id=book_id, chapter=body.chapter, offset=body.offset, excerpt=body.excerpt, note=body.note)
    db.add(m)
    db.commit()
    return {"id": m.id}


@router.delete("/me/bookmarks/{bookmark_id}")
def delete_bookmark(bookmark_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m = db.get(Bookmark, bookmark_id)
    if m is None or m.user_id != user.id:
        raise HTTPException(404, "Unknown bookmark")
    db.delete(m)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- favourite authors


@router.get("/me/authors")
def fav_authors(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Author).join(FavoriteAuthor, FavoriteAuthor.author_id == Author.id).where(FavoriteAuthor.user_id == user.id).order_by(FavoriteAuthor.added_at.desc()))
    return [_author_card(a) for a in rows]


@router.put("/me/authors/{author_id}")
def fav_author(author_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if db.get(Author, author_id) is None:
        raise HTTPException(404, "Unknown author")
    db.execute(pg_insert(FavoriteAuthor).values(user_id=user.id, author_id=author_id).on_conflict_do_nothing())
    db.commit()
    return {"ok": True}


@router.delete("/me/authors/{author_id}")
def unfav_author(author_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(FavoriteAuthor).where(FavoriteAuthor.user_id == user.id, FavoriteAuthor.author_id == author_id))
    db.commit()
    return {"ok": True}


@router.get("/me/book-state/{book_id}")
def book_state(book_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    li = db.get(LibraryItem, (user.id, book_id))
    p = db.get(ReadingProgress, (user.id, book_id))
    cols = db.scalars(select(CollectionItem.collection_id).join(Collection).where(Collection.user_id == user.id, CollectionItem.book_id == book_id)).all()
    return {"shelf": li.shelf if li else None, "percent": p.percent if p else 0, "collections": cols}
