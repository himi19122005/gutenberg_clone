"""Database models.

Three groups:
  * Library: books, authors, subjects, bookshelves, formats, catalogue sync runs.
  * Readers: users, personal libraries, collections, bookmarks, progress, history.
  * Digitisation: projects, source files, pages, OCR results, flags, text versions,
    corrections, tasks, QA runs, publications.

Original scans, raw OCR output, machine suggestions, volunteer corrections and the
approved text are stored separately. Page text is append-only (page_text_versions),
so every change is traceable and reversible.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


TS = DateTime(timezone=True)

# ---------------------------------------------------------------- library


class Author(Base):
    __tablename__ = "authors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # PG agent id
    name: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    birth_year: Mapped[int | None] = mapped_column(Integer)
    death_year: Mapped[int | None] = mapped_column(Integer)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    webpage: Mapped[str | None] = mapped_column(Text)
    book_count: Mapped[int] = mapped_column(Integer, default=0)
    total_downloads: Mapped[int] = mapped_column(BigInteger, default=0)
    movement: Mapped[str | None] = mapped_column(Text)  # curated, see catalog/taxonomy.py
    __table_args__ = (
        Index("ix_authors_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
        Index("ix_authors_display_trgm", "display_name", postgresql_using="gin", postgresql_ops={"display_name": "gin_trgm_ops"}),
    )


class Book(Base):
    __tablename__ = "books"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # PG ebook number
    title: Mapped[str] = mapped_column(Text)
    sort_title: Mapped[str] = mapped_column(Text, index=True)
    media_type: Mapped[str] = mapped_column(String(32), default="Text", index=True)
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    issued: Mapped[dt.date | None] = mapped_column(Date, index=True)
    summary: Mapped[str | None] = mapped_column(Text)  # marc520 (PG auto summary)
    notes: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)  # dcterms:description
    credits: Mapped[str | None] = mapped_column(Text)  # marc508
    publication_info: Mapped[str | None] = mapped_column(Text)  # marc260 / original publication
    edition_info: Mapped[str | None] = mapped_column(Text)  # marc250
    reading_ease: Mapped[str | None] = mapped_column(Text)  # marc908
    rights: Mapped[str | None] = mapped_column(Text)
    copyright_status: Mapped[str] = mapped_column(String(32), default="public_domain_usa")
    loc_classes: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    downloads: Mapped[int] = mapped_column(Integer, default=0, index=True)  # last 30 days per PG
    cover_small: Mapped[str | None] = mapped_column(Text)
    cover_medium: Mapped[str | None] = mapped_column(Text)
    period: Mapped[str | None] = mapped_column(String(48), index=True)
    genres: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    author_names: Mapped[str] = mapped_column(Text, default="")  # denormalised for search/display
    is_available: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    unavailable_reason: Mapped[str | None] = mapped_column(Text)
    duplicate_group: Mapped[str | None] = mapped_column(Text, index=True)
    related_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    content_hash: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32), default="gutenberg")
    first_seen: Mapped[dt.datetime] = mapped_column(TS, default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    search_vector: Mapped[Any | None] = mapped_column(TSVECTOR, nullable=True)

    authors: Mapped[list["BookAuthor"]] = relationship(back_populates="book", cascade="all, delete-orphan", order_by="BookAuthor.position")
    formats: Mapped[list["BookFormat"]] = relationship(back_populates="book", cascade="all, delete-orphan")
    subjects: Mapped[list["Subject"]] = relationship(secondary="book_subjects", lazy="selectin")
    bookshelves: Mapped[list["Bookshelf"]] = relationship(secondary="book_bookshelves", lazy="selectin")

    __table_args__ = (
        Index("ix_books_search", "search_vector", postgresql_using="gin"),
        Index("ix_books_title_trgm", "title", postgresql_using="gin", postgresql_ops={"title": "gin_trgm_ops"}),
        Index("ix_books_languages", "languages", postgresql_using="gin"),
        Index("ix_books_genres", "genres", postgresql_using="gin"),
    )


class BookAuthor(Base):
    __tablename__ = "book_authors"
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(16), primary_key=True, default="aut")  # MARC relator code
    position: Mapped[int] = mapped_column(Integer, default=0)
    book: Mapped[Book] = relationship(back_populates="authors")
    author: Mapped[Author] = relationship(lazy="joined")


class Subject(Base):
    __tablename__ = "subjects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    scheme: Mapped[str] = mapped_column(String(16), default="LCSH")
    book_count: Mapped[int] = mapped_column(Integer, default=0)


class Bookshelf(Base):
    __tablename__ = "bookshelves"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    book_count: Mapped[int] = mapped_column(Integer, default=0)


class BookSubject(Base):
    __tablename__ = "book_subjects"
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"), primary_key=True, index=True)


class BookBookshelf(Base):
    __tablename__ = "book_bookshelves"
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    bookshelf_id: Mapped[int] = mapped_column(ForeignKey("bookshelves.id", ondelete="CASCADE"), primary_key=True, index=True)


class BookFormat(Base):
    __tablename__ = "book_formats"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))  # epub3, epub, epub_noimages, html, html_zip, txt, kindle, kf8, cover_small, ...
    mime: Mapped[str] = mapped_column(Text)
    size: Mapped[int | None] = mapped_column(BigInteger)
    modified: Mapped[dt.datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(16), default="listed")  # listed | ok | missing | error
    http_status: Mapped[int | None] = mapped_column(Integer)
    last_checked: Mapped[dt.datetime | None] = mapped_column(TS)
    book: Mapped[Book] = relationship(back_populates="formats")
    __table_args__ = (UniqueConstraint("book_id", "url"),)


class SyncRun(Base):
    __tablename__ = "catalog_sync_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # full | incremental | availability | verify
    status: Mapped[str] = mapped_column(String(16), default="running")
    started_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    finished_at: Mapped[dt.datetime | None] = mapped_column(TS)
    source_url: Mapped[str | None] = mapped_column(Text)
    source_last_modified: Mapped[str | None] = mapped_column(Text)
    source_records: Mapped[int] = mapped_column(Integer, default=0)
    inserted: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    unchanged: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    withdrawn: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    format_changes: Mapped[int] = mapped_column(Integer, default=0)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)


class SyncError(Base):
    __tablename__ = "catalog_sync_errors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_sync_runs.id", ondelete="SET NULL"), index=True)
    book_id: Mapped[int | None] = mapped_column(Integer, index=True)
    stage: Mapped[str] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class BookChange(Base):
    """What changed for a book in a sync (new, metadata, formats, withdrawn)."""
    __tablename__ = "catalog_changes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("catalog_sync_runs.id", ondelete="CASCADE"), index=True)
    book_id: Mapped[int] = mapped_column(Integer, index=True)
    change: Mapped[str] = mapped_column(String(24))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


# ---------------------------------------------------------------- jobs


class Job(Base):
    """Postgres-backed job queue (SELECT ... FOR UPDATE SKIP LOCKED)."""
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued|running|done|failed|cancelled
    priority: Mapped[int] = mapped_column(Integer, default=100)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[dt.datetime] = mapped_column(TS, default=now)
    locked_by: Mapped[str | None] = mapped_column(Text)
    locked_at: Mapped[dt.datetime | None] = mapped_column(TS)
    heartbeat_at: Mapped[dt.datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSONB)
    progress: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    finished_at: Mapped[dt.datetime | None] = mapped_column(TS)


# ---------------------------------------------------------------- users & reading


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16), default="member")  # member | reviewer | admin
    # Volunteer level: 1 newcomer, 2 experienced (historical typography), 3 formatting/QA
    volunteer_level: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    show_on_leaderboard: Mapped[bool] = mapped_column(Boolean, default=False)
    reader_prefs: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    last_seen: Mapped[dt.datetime | None] = mapped_column(TS)


class LibraryItem(Base):
    __tablename__ = "library_items"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    shelf: Mapped[str] = mapped_column(String(16), default="saved")  # saved | reading | finished
    added_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class Collection(Base):
    __tablename__ = "collections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class CollectionItem(Base):
    __tablename__ = "collection_items"
    collection_id: Mapped[int] = mapped_column(ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    added_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class Bookmark(Base):
    __tablename__ = "bookmarks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"))
    chapter: Mapped[int] = mapped_column(Integer)
    offset: Mapped[float] = mapped_column(Float, default=0.0)  # fraction 0..1 within chapter
    excerpt: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class ReadingProgress(Base):
    __tablename__ = "reading_progress"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    chapter: Mapped[int] = mapped_column(Integer, default=0)
    offset: Mapped[float] = mapped_column(Float, default=0.0)
    percent: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class ReadingHistory(Base):
    __tablename__ = "reading_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"))
    opened_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class FavoriteAuthor(Base):
    __tablename__ = "favorite_authors"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True)
    added_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


# ---------------------------------------------------------------- digitisation


class DigProject(Base):
    __tablename__ = "dig_projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    author_name: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16), default="en")
    ocr_lang: Mapped[str] = mapped_column(String(32), default="eng")
    original_year: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    source_notes: Mapped[str | None] = mapped_column(Text)  # where scans came from
    clearance_note: Mapped[str | None] = mapped_column(Text)  # public-domain clearance reference
    status: Mapped[str] = mapped_column(String(24), default="setup", index=True)
    # setup -> processing -> proofreading -> formatting -> qc -> published (or archived)
    difficulty: Mapped[str] = mapped_column(String(16), default="normal")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    formatting: Mapped[dict] = mapped_column(JSONB, default=dict)  # chapter map, front matter etc.


class SourceFile(Base):
    __tablename__ = "source_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("dig_projects.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(Text)
    mime: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(BigInteger)
    page_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="uploaded")  # uploaded|extracted|failed
    error: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    __table_args__ = (UniqueConstraint("project_id", "sha256"),)


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("dig_projects.id", ondelete="CASCADE"), index=True)
    source_file_id: Mapped[int | None] = mapped_column(ForeignKey("source_files.id", ondelete="SET NULL"))
    seq: Mapped[int] = mapped_column(Integer)
    label: Mapped[str | None] = mapped_column(Text)  # printed page number if detected
    image_path: Mapped[str] = mapped_column(Text)  # original page image (never modified)
    processed_path: Mapped[str | None] = mapped_column(Text)  # deskewed/binarised copy used for OCR
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="pending_ocr", index=True)
    # pending_ocr | ocr_failed | analysed | in_review | reviewed | approved
    quality: Mapped[dict] = mapped_column(JSONB, default=dict)  # skew, contrast, damage score, columns
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    current_version_id: Mapped[int | None] = mapped_column(Integer)
    # Editable token layer (one entry per OCR word) used while volunteers fix flagged words.
    # After a free-form page edit, edit_mode becomes "free" and fixes apply to the text itself.
    tokens: Mapped[list | None] = mapped_column(JSONB)
    edit_mode: Mapped[str] = mapped_column(String(8), default="tokens")
    __table_args__ = (UniqueConstraint("project_id", "seq"),)


class OcrResult(Base):
    """Raw OCR output. Immutable once written."""
    __tablename__ = "ocr_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    engine: Mapped[str] = mapped_column(String(64))
    engine_version: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    words: Mapped[list] = mapped_column(JSONB)  # [{i, text, conf, box:[x,y,w,h], block, par, line}]
    mean_conf: Mapped[float | None] = mapped_column(Float)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class Flag(Base):
    """A highlighted span that may need human attention."""
    __tablename__ = "flags"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    ocr_result_id: Mapped[int | None] = mapped_column(ForeignKey("ocr_results.id", ondelete="SET NULL"))
    word_start: Mapped[int] = mapped_column(Integer)  # index into ocr words (inclusive)
    word_end: Mapped[int] = mapped_column(Integer)  # inclusive
    char_start: Mapped[int] = mapped_column(Integer)  # offsets into the OCR text
    char_end: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    box: Mapped[list | None] = mapped_column(JSONB)  # [x, y, w, h] on original image
    severity: Mapped[str] = mapped_column(String(8))  # red | yellow
    score: Mapped[float] = mapped_column(Float)
    kind: Mapped[str] = mapped_column(String(16), default="word")  # word | structure | page
    reasons: Mapped[list] = mapped_column(JSONB, default=list)  # [{signal, message, weight}]
    suggestion: Mapped[str | None] = mapped_column(Text)  # machine suggestion: shown, never auto-applied
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    # open | confirmed | corrected | escalated | superseded
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[dt.datetime | None] = mapped_column(TS)
    resolution_text: Mapped[str | None] = mapped_column(Text)


class PageTextVersion(Base):
    """Append-only history of a page's text."""
    __tablename__ = "page_text_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))  # ocr | volunteer | reviewer | formatter | revert
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("page_text_versions.id"))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    __table_args__ = (UniqueConstraint("page_id", "version"),)


class Correction(Base):
    __tablename__ = "corrections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    flag_id: Mapped[int | None] = mapped_column(ForeignKey("flags.id", ondelete="SET NULL"))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))  # confirm | correct | escalate | page_edit | revert
    before_text: Mapped[str | None] = mapped_column(Text)
    after_text: Mapped[str | None] = mapped_column(Text)
    version_id: Mapped[int | None] = mapped_column(ForeignKey("page_text_versions.id"))
    seconds_spent: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    reverted: Mapped[bool] = mapped_column(Boolean, default=False)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("dig_projects.id", ondelete="CASCADE"), index=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # verify | full_check | difficult | formatting | spot_check
    required_level: Mapped[int] = mapped_column(Integer, default=1)
    priority: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_minutes: Mapped[float] = mapped_column(Float, default=2.0)
    flag_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open|claimed|submitted|cancelled
    claimed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    claimed_at: Mapped[dt.datetime | None] = mapped_column(TS)
    expires_at: Mapped[dt.datetime | None] = mapped_column(TS)
    submitted_at: Mapped[dt.datetime | None] = mapped_column(TS)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class QaRun(Base):
    __tablename__ = "qa_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("dig_projects.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    passed: Mapped[bool] = mapped_column(Boolean)
    results: Mapped[dict] = mapped_column(JSONB)


class Publication(Base):
    __tablename__ = "publications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("dig_projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | approved | published | rejected
    files: Mapped[dict] = mapped_column(JSONB, default=dict)  # {epub, html, txt: relative paths}
    checks: Mapped[dict] = mapped_column(JSONB, default=dict)
    toc: Mapped[list] = mapped_column(JSONB, default=list)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now)
    published_at: Mapped[dt.datetime | None] = mapped_column(TS)


class Achievement(Base):
    __tablename__ = "achievements"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(String(48), primary_key=True)
    earned_at: Mapped[dt.datetime] = mapped_column(TS, default=now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=now, index=True)
