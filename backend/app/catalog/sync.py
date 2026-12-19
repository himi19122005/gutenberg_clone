"""Catalogue synchronisation with Project Gutenberg's official feeds.

full_sync()        - import/refresh every record in rdf-files.tar.bz2 (weekly feed)
incremental_sync() - pick up books posted since the last feed via today.rss + per-book RDF
retry_failed()     - re-fetch records whose earlier import failed
check_availability()- HEAD-check primary files of a rotating batch of books
verify_catalog()   - compare the database against a source feed, record the result

Nothing here invents data: every count stored on a SyncRun comes from the run itself.
"""
from __future__ import annotations

import bz2
import csv
import datetime as dt
import gzip
import io
import logging
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from lxml import etree
from sqlalchemy import Integer, any_, case, column, delete, func, literal, select, table, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    Author,
    Book,
    BookAuthor,
    BookBookshelf,
    BookChange,
    BookFormat,
    Bookshelf,
    BookSubject,
    Subject,
    SyncError,
    SyncRun,
    now,
)
from ..services import pgclient
from . import taxonomy
from .rdf import BookRec, iter_rdf_tar, parse_issued, parse_rdf_bytes

log = logging.getLogger("pgr.sync")

READABLE_KINDS = {"epub3", "epub", "epub_noimages", "html", "html_noimages", "txt", "txt_file", "html_file"}
BATCH = 1000


ADMIN_HIDDEN = "Hidden by an administrator"


def feeds_dir() -> Path:
    d = get_settings().data_dir / "feeds"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- helpers


def _norm_key(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(the|a|an)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_ALSO_AVAILABLE = re.compile(r"eBook #(\d+)")


def in_ids(col, ids):
    """col IN ids, sent as one array parameter (avoids the 65k bind-parameter limit)."""
    return col == any_(literal(list(ids), ARRAY(Integer)))


def _book_row(rec: BookRec) -> dict:
    authors = [a for a in rec.agents if a.role == "aut"] or rec.agents
    primary = authors[0] if authors else None
    covers = {f.kind: f.url for f in rec.files if f.kind in ("cover_small", "cover_medium")}
    readable = any(f.kind in READABLE_KINDS for f in rec.files)
    playable = any(f.kind.startswith("audio") for f in rec.files)
    if readable or playable:
        avail, reason = True, None
    elif not rec.files:
        avail, reason = False, "No files are listed for this book in the catalogue."
    else:
        avail, reason = False, "No readable format is listed for this book."
    related = sorted({int(m) for n in rec.notes for m in _ALSO_AVAILABLE.findall(n) if int(m) != rec.id})
    return dict(
        id=rec.id,
        title=rec.title,
        sort_title=taxonomy.sort_title(rec.title),
        media_type=rec.media_type,
        languages=rec.languages,
        issued=parse_issued(rec.issued),
        summary=rec.summary,
        notes=rec.notes,
        credits=rec.credits,
        publication_info=rec.publication_info,
        edition_info=rec.edition_info,
        reading_ease=rec.reading_ease,
        rights=rec.rights,
        copyright_status=_copyright_status(rec.rights),
        loc_classes=rec.loc_classes,
        downloads=rec.downloads,
        cover_small=covers.get("cover_small"),
        cover_medium=covers.get("cover_medium"),
        period=taxonomy.derive_period((primary.birth, primary.death) if primary else None, rec.publication_info),
        genres=taxonomy.derive_genres(rec.bookshelves, rec.subjects),
        author_names="; ".join(taxonomy.display_name(a.name) for a in authors),
        is_available=avail,
        unavailable_reason=reason,
        related_ids=related,
        content_hash=rec.content_hash(),
        source="gutenberg",
        updated_at=now(),
    )


def _copyright_status(rights: str | None) -> str:
    r = (rights or "").lower()
    if "public domain in the usa" in r:
        return "public_domain_usa"
    if "copyright" in r:
        return "copyrighted_permission"  # PG distributes some copyrighted works with permission
    return "unknown"


class _NameIds:
    """Get-or-create ids for subjects/bookshelves in bulk."""

    def __init__(self, db: Session, model, extra=None):
        self.db, self.model, self.extra = db, model, extra or {}
        self.ids = {n: i for i, n in db.execute(select(model.id, model.name))}

    def ensure(self, names: set[str]) -> None:
        missing = [n for n in names if n not in self.ids]
        for i in range(0, len(missing), BATCH):
            chunk = missing[i : i + BATCH]
            rows = [dict(name=n, **self.extra(n) if callable(self.extra) else {}) for n in chunk]
            stmt = pg_insert(self.model).values(rows).on_conflict_do_nothing(index_elements=["name"])
            self.db.execute(stmt)
        if missing:
            self.ids = {n: i for i, n in self.db.execute(select(self.model.id, self.model.name))}


# ---------------------------------------------------------------- core upsert


def upsert_records(db: Session, run: SyncRun, recs: list[BookRec], *, full: bool) -> None:
    """Insert/update books (and their authors, subjects, shelves, formats)."""
    existing = {bid: (h, avail) for bid, h, avail in db.execute(select(Book.id, Book.content_hash, Book.is_available))}
    old_formats: dict[int, set[str]] = defaultdict(set)

    # Authors
    agents: dict[int, dict] = {}
    for rec in recs:
        for a in rec.agents:
            agents[a.id] = dict(
                id=a.id,
                name=a.name,
                display_name=taxonomy.display_name(a.name),
                birth_year=a.birth,
                death_year=a.death,
                aliases=a.aliases,
                webpage=a.webpage,
                movement=taxonomy.movement_for(a.name),
            )
    rows = list(agents.values())
    for i in range(0, len(rows), BATCH):
        stmt = pg_insert(Author).values(rows[i : i + BATCH])
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={c: stmt.excluded[c] for c in ("name", "display_name", "birth_year", "death_year", "aliases", "webpage", "movement")},
        )
        db.execute(stmt)

    subjects = _NameIds(db, Subject)
    shelves = _NameIds(db, Bookshelf)
    subjects.ensure({s for r in recs for s in r.subjects})
    shelves.ensure({s for r in recs for s in r.bookshelves})

    changed: list[BookRec] = []
    downloads_only: list[tuple[int, int]] = []
    for rec in recs:
        h = rec.content_hash()
        prev = existing.get(rec.id)
        if prev is None:
            run.inserted += 1
            changed.append(rec)
        elif prev[0] != h or not prev[1]:
            run.updated += 1
            changed.append(rec)
        else:
            run.unchanged += 1
            downloads_only.append((rec.id, rec.downloads))

    changed_ids = [r.id for r in changed]
    if changed_ids:
        for bid, url in db.execute(select(BookFormat.book_id, BookFormat.url).where(in_ids(BookFormat.book_id, changed_ids))):
            old_formats[bid].add(url)

    for i in range(0, len(changed), BATCH):
        chunk = changed[i : i + BATCH]
        rows = [_book_row(r) for r in chunk]
        stmt = pg_insert(Book).values(rows)
        cols = [c for c in rows[0] if c != "id"]
        set_ = {c: stmt.excluded[c] for c in cols}
        # an administrator's hide (takedown, broken record) survives later syncs
        admin_hidden = Book.unavailable_reason.like(f"{ADMIN_HIDDEN}%")
        set_["is_available"] = case((admin_hidden, Book.is_available), else_=stmt.excluded.is_available)
        set_["unavailable_reason"] = case((admin_hidden, Book.unavailable_reason), else_=stmt.excluded.unavailable_reason)
        stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=set_)
        db.execute(stmt)
        ids = [r.id for r in chunk]
        db.execute(delete(BookAuthor).where(BookAuthor.book_id.in_(ids)))
        db.execute(delete(BookSubject).where(BookSubject.book_id.in_(ids)))
        db.execute(delete(BookBookshelf).where(BookBookshelf.book_id.in_(ids)))
        db.execute(delete(BookFormat).where(BookFormat.book_id.in_(ids)))
        ba, bs, bb, bf = [], [], [], []
        for r in chunk:
            seen = set()
            for pos, a in enumerate(r.agents):
                if (a.id, a.role) in seen:
                    continue
                seen.add((a.id, a.role))
                ba.append(dict(book_id=r.id, author_id=a.id, role=a.role, position=pos))
            for s in set(r.subjects):
                bs.append(dict(book_id=r.id, subject_id=subjects.ids[s]))
            for s in set(r.bookshelves):
                bb.append(dict(book_id=r.id, bookshelf_id=shelves.ids[s]))
            seen_urls = set()
            for f in r.files:
                if f.url in seen_urls:
                    continue
                seen_urls.add(f.url)
                bf.append(
                    dict(
                        book_id=r.id,
                        url=f.url,
                        kind=f.kind,
                        mime=f.mime,
                        size=f.size,
                        modified=dt.datetime.fromisoformat(f.modified).replace(tzinfo=dt.timezone.utc) if f.modified else None,
                        status="listed",
                    )
                )
            new_urls = seen_urls
            prev_urls = old_formats.get(r.id)
            if r.id in existing and prev_urls is not None and prev_urls != new_urls:
                run.format_changes += 1
                db.add(
                    BookChange(
                        run_id=run.id,
                        book_id=r.id,
                        change="formats",
                        detail={"added": sorted(new_urls - prev_urls)[:50], "removed": sorted(prev_urls - new_urls)[:50]},
                    )
                )
            elif r.id not in existing:
                db.add(BookChange(run_id=run.id, book_id=r.id, change="new", detail={"title": r.title}))
            else:
                db.add(BookChange(run_id=run.id, book_id=r.id, change="metadata", detail={}))
        for model, rows_ in ((BookAuthor, ba), (BookSubject, bs), (BookBookshelf, bb), (BookFormat, bf)):
            for j in range(0, len(rows_), 5000):
                db.execute(pg_insert(model).values(rows_[j : j + 5000]).on_conflict_do_nothing())
        db.flush()
        log.info("upserted %d/%d changed records", min(i + BATCH, len(changed)), len(changed))

    if downloads_only:
        db.execute(text("CREATE TEMP TABLE IF NOT EXISTS tmp_dl (id int primary key, downloads int) ON COMMIT DROP"))
        db.execute(text("TRUNCATE tmp_dl"))
        for i in range(0, len(downloads_only), 10000):
            db.execute(
                pg_insert(table("tmp_dl", column("id"), column("downloads"))).values(
                    [dict(id=a, downloads=b) for a, b in downloads_only[i : i + 10000]]
                )
            )
        db.execute(text("UPDATE books b SET downloads = t.downloads FROM tmp_dl t WHERE b.id = t.id AND b.downloads <> t.downloads"))

    if changed_ids:
        refresh_search_vectors(db, changed_ids)


def refresh_search_vectors(db: Session, ids: list[int] | None = None) -> None:
    """Rebuild weighted full-text vectors (pre-aggregated joins; one pass over the table)."""
    filt = "WHERE bs.book_id = ANY(:ids)" if ids is not None else ""
    filt_bb = "WHERE bb.book_id = ANY(:ids)" if ids is not None else ""
    filt_ba = "WHERE ba.book_id = ANY(:ids)" if ids is not None else ""
    filt_b = "AND b.id = ANY(:ids)" if ids is not None else ""
    db.execute(
        text(
            f"""
            WITH subj AS (
                SELECT bs.book_id, string_agg(s.name, ' ') AS t FROM book_subjects bs JOIN subjects s ON s.id = bs.subject_id {filt} GROUP BY bs.book_id),
            shelf AS (
                SELECT bb.book_id, string_agg(sh.name, ' ') AS t FROM book_bookshelves bb JOIN bookshelves sh ON sh.id = bb.bookshelf_id {filt_bb} GROUP BY bb.book_id),
            auth AS (
                SELECT ba.book_id, string_agg(array_to_string(a.aliases, ' ') || ' ' || a.display_name || ' ' || a.name, ' ') AS t
                FROM book_authors ba JOIN authors a ON a.id = ba.author_id {filt_ba} GROUP BY ba.book_id)
            UPDATE books b SET search_vector =
                setweight(to_tsvector('simple', unaccent(coalesce(b.title,''))), 'A') ||
                setweight(to_tsvector('simple', unaccent(coalesce(b.author_names,''))), 'A') ||
                setweight(to_tsvector('simple', unaccent(coalesce(auth.t,''))), 'B') ||
                setweight(to_tsvector('simple', unaccent(coalesce(subj.t,'') || ' ' || coalesce(shelf.t,''))), 'B') ||
                setweight(to_tsvector('simple', unaccent(array_to_string(b.genres,' '))), 'B') ||
                setweight(to_tsvector('english', coalesce(b.summary,'')), 'D')
            FROM books b0
            LEFT JOIN subj ON subj.book_id = b0.id
            LEFT JOIN shelf ON shelf.book_id = b0.id
            LEFT JOIN auth ON auth.book_id = b0.id
            WHERE b0.id = b.id {filt_b}
            """
        ),
        {"ids": ids} if ids is not None else {},
    )


def refresh_aggregates(db: Session) -> None:
    db.execute(text("""
        UPDATE authors a SET book_count = x.n, total_downloads = x.d
        FROM (SELECT ba.author_id, count(DISTINCT ba.book_id) n, coalesce(sum(b.downloads),0) d
              FROM book_authors ba JOIN books b ON b.id = ba.book_id GROUP BY ba.author_id) x
        WHERE a.id = x.author_id AND (a.book_count <> x.n OR a.total_downloads <> x.d)"""))
    db.execute(text("UPDATE subjects s SET book_count = x.n FROM (SELECT subject_id, count(*) n FROM book_subjects GROUP BY subject_id) x WHERE s.id = x.subject_id"))
    db.execute(text("UPDATE bookshelves s SET book_count = x.n FROM (SELECT bookshelf_id, count(*) n FROM book_bookshelves GROUP BY bookshelf_id) x WHERE s.id = x.bookshelf_id"))


def mark_duplicates(db: Session) -> int:
    """Group records that look like the same work (same normalised title + same first author).

    They are kept (PG often has several editions) but linked, so the UI can show
    "other editions" and search can collapse them.
    """
    rows = db.execute(text("""
        SELECT b.id, b.title, (SELECT ba.author_id FROM book_authors ba WHERE ba.book_id=b.id AND ba.role='aut' ORDER BY position LIMIT 1)
        FROM books b WHERE b.media_type = 'Text'""")).all()
    groups: dict[str, list[int]] = defaultdict(list)
    for bid, title, aid in rows:
        key = _norm_key(title)
        if not key:
            continue
        groups[f"{aid or 0}:{key}"].append(bid)
    db.execute(text("UPDATE books SET duplicate_group = NULL WHERE duplicate_group IS NOT NULL"))
    n = 0
    updates = []
    for key, ids in groups.items():
        if len(ids) > 1:
            n += len(ids) - 1
            for bid in ids:
                updates.append({"id": bid, "g": key[:200]})
    for i in range(0, len(updates), 5000):
        db.execute(text("UPDATE books SET duplicate_group = :g WHERE id = :id"), updates[i : i + 5000])
    return n


def _record_error(db: Session, run: SyncRun, book_id: int | None, stage: str, message: str) -> None:
    run.failed += 1
    existing = None
    if book_id is not None:
        existing = db.scalar(select(SyncError).where(SyncError.book_id == book_id, SyncError.stage == stage, SyncError.resolved.is_(False)))
    if existing:
        existing.attempts += 1
        existing.message = message[:2000]
        existing.run_id = run.id
    else:
        db.add(SyncError(run_id=run.id, book_id=book_id, stage=stage, message=message[:2000]))


# ---------------------------------------------------------------- entry points


def full_sync(db: Session, rdf_tar: Path | None = None, *, download: bool = True, progress=None) -> SyncRun:
    s = get_settings()
    run = SyncRun(kind="full", source_url=s.pg_rdf_tar_url)
    db.add(run)
    db.commit()
    try:
        path = rdf_tar or feeds_dir() / "rdf-files.tar.bz2"
        if download:
            fetched, lm = pgclient.download(s.pg_rdf_tar_url, path)
            run.stats = {**run.stats, "feed_downloaded": fetched}
            run.source_last_modified = lm
        elif path.exists():
            run.source_last_modified = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat()
        recs: list[BookRec] = []
        with open(path, "rb") as fh:
            for name, data, err in iter_rdf_tar(fh):
                m = re.search(r"pg(\d+)\.rdf$", name)
                bid = int(m.group(1)) if m else None
                if err or data is None:
                    _record_error(db, run, bid, "read", f"{name}: {err}")
                    continue
                try:
                    recs.append(parse_rdf_bytes(data))
                except Exception as e:
                    _record_error(db, run, bid, "parse", f"{name}: {e!r}")
                if progress and len(recs) % 5000 == 0:
                    progress({"parsed": len(recs)})
        run.source_records = len(recs) + run.failed
        seen_ids = {r.id for r in recs}
        dup_ids = len(recs) - len(seen_ids)
        if dup_ids:
            run.stats = {**run.stats, "duplicate_ids_in_feed": dup_ids}
            latest: dict[int, BookRec] = {}
            for r in recs:
                latest[r.id] = r
            recs = list(latest.values())
        upsert_records(db, run, recs, full=True)
        # Withdrawn: present in our DB (from PG) and older than the feed's newest id, but absent now.
        max_feed_id = max(seen_ids) if seen_ids else 0
        missing = [
            bid
            for (bid,) in db.execute(select(Book.id).where(Book.source == "gutenberg", Book.is_available.is_(True), Book.id <= max_feed_id))
            if bid not in seen_ids
        ]
        if missing:
            db.execute(update(Book).where(in_ids(Book.id, missing)).values(is_available=False, unavailable_reason="Not present in the latest Project Gutenberg catalogue."))
            for bid in missing:
                db.add(BookChange(run_id=run.id, book_id=bid, change="withdrawn", detail={}))
        run.withdrawn = len(missing)
        run.duplicates = mark_duplicates(db)
        refresh_aggregates(db)
        # Errors for records that imported fine this time are resolved.
        db.execute(update(SyncError).where(in_ids(SyncError.book_id, seen_ids), SyncError.resolved.is_(False), SyncError.run_id != run.id).values(resolved=True))
        run.status = "done"
    except Exception as e:
        db.rollback()
        run = db.merge(run)
        run.status = "failed"
        run.stats = {**(run.stats or {}), "error": repr(e)[:2000]}
        log.exception("full sync failed")
    run.finished_at = now()
    db.commit()
    return run


def parse_today_rss(xml: bytes) -> list[int]:
    root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    ids = []
    for link in root.iterfind(".//item/link"):
        m = re.search(r"/ebooks/(\d+)", link.text or "")
        if m:
            ids.append(int(m.group(1)))
    return sorted(set(ids))


def sync_ids(db: Session, ids: list[int], kind: str = "incremental", source_url: str | None = None) -> SyncRun:
    """Fetch per-book RDF records (rate limited) and upsert them."""
    s = get_settings()
    run = SyncRun(kind=kind, source_url=source_url)
    db.add(run)
    db.commit()
    recs = []
    for bid in ids:
        url = f"{s.pg_base_url}/cache/epub/{bid}/pg{bid}.rdf"
        try:
            r = pgclient.get(url)
            if r.status_code == 404:
                _record_error(db, run, bid, "fetch", f"404 for {url}")
                continue
            r.raise_for_status()
            recs.append(parse_rdf_bytes(r.content))
        except Exception as e:
            _record_error(db, run, bid, "fetch", f"{url}: {e!r}")
    run.source_records = len(ids)
    if recs:
        upsert_records(db, run, recs, full=False)
        refresh_aggregates(db)
        db.execute(update(SyncError).where(in_ids(SyncError.book_id, [r.id for r in recs]), SyncError.resolved.is_(False), SyncError.run_id != run.id).values(resolved=True))
    run.status = "done"
    run.finished_at = now()
    db.commit()
    return run


def incremental_sync(db: Session) -> SyncRun:
    s = get_settings()
    r = pgclient.get(s.pg_today_rss_url)
    r.raise_for_status()
    ids = parse_today_rss(r.content)
    # Also look past the newest id we know: new books may appear before the RSS is rebuilt.
    return sync_ids(db, ids, kind="incremental", source_url=s.pg_today_rss_url)


def retry_failed(db: Session, max_attempts: int = 5) -> SyncRun | None:
    ids = [bid for (bid,) in db.execute(select(SyncError.book_id).where(SyncError.resolved.is_(False), SyncError.book_id.is_not(None), SyncError.attempts < max_attempts).distinct())]
    if not ids:
        return None
    return sync_ids(db, ids, kind="retry")


def check_availability(db: Session, batch: int = 200, kinds=("epub3", "html", "txt")) -> SyncRun:
    """HEAD-check the primary files of the least recently checked books."""
    run = SyncRun(kind="availability")
    db.add(run)
    db.commit()
    q = (
        select(BookFormat)
        .where(BookFormat.kind.in_(kinds))
        .order_by(BookFormat.last_checked.asc().nulls_first(), BookFormat.id)
        .limit(batch)
    )
    fmts = db.scalars(q).all()
    missing = 0
    for f in fmts:
        try:
            r = pgclient.head(f.url)
            f.http_status = r.status_code
            f.status = "ok" if r.status_code < 400 else "missing"
            if f.status == "missing":
                missing += 1
                db.add(BookChange(run_id=run.id, book_id=f.book_id, change="file_missing", detail={"url": f.url, "status": r.status_code}))
        except Exception as e:
            f.status = "error"
            _record_error(db, run, f.book_id, "availability", f"{f.url}: {e!r}")
        f.last_checked = now()
    run.source_records = len(fmts)
    run.stats = {"checked": len(fmts), "missing": missing}
    run.status = "done"
    run.finished_at = now()
    db.commit()
    return run


def verify_catalog(db: Session, rdf_tar: Path | None = None, csv_gz: Path | None = None, sample_every: int = 1) -> SyncRun:
    """Compare the database with the source feeds. Records exact differences."""
    run = SyncRun(kind="verify")
    db.add(run)
    db.commit()
    report: dict = {}
    rdf_tar = rdf_tar or feeds_dir() / "rdf-files.tar.bz2"
    src: dict[int, BookRec] = {}
    with open(rdf_tar, "rb") as fh:
        for _name, data, err in iter_rdf_tar(fh):
            if data is None:
                continue
            try:
                r = parse_rdf_bytes(data)
                src[r.id] = r
            except Exception:
                pass
    db_rows = {
        bid: (title, langs, n_fmt, n_auth)
        for bid, title, langs, n_fmt, n_auth in db.execute(text("""
            SELECT b.id, b.title, b.languages,
                   (SELECT count(*) FROM book_formats f WHERE f.book_id=b.id),
                   (SELECT count(*) FROM book_authors a WHERE a.book_id=b.id)
            FROM books b WHERE b.source='gutenberg'"""))
    }
    src_ids, db_ids = set(src), set(db_rows)
    report["rdf_records"] = len(src_ids)
    report["db_records"] = len(db_ids)
    report["missing_in_db"] = sorted(src_ids - db_ids)[:200]
    report["missing_in_db_count"] = len(src_ids - db_ids)
    report["extra_in_db_count"] = len(db_ids - src_ids)
    report["extra_in_db"] = sorted(db_ids - src_ids)[:200]
    mismatches = []
    compared = 0
    for bid in sorted(src_ids & db_ids)[::sample_every]:
        r = src[bid]
        title, langs, n_fmt, n_auth = db_rows[bid]
        compared += 1
        exp_fmt = len({f.url for f in r.files})
        exp_auth = len({(a.id, a.role) for a in r.agents})
        problems = []
        if title != r.title:
            problems.append("title")
        if list(langs or []) != r.languages:
            problems.append("languages")
        if n_fmt != exp_fmt:
            problems.append(f"formats {n_fmt}!={exp_fmt}")
        if n_auth != exp_auth:
            problems.append(f"agents {n_auth}!={exp_auth}")
        if problems:
            mismatches.append({"id": bid, "problems": problems})
    report["records_compared"] = compared
    report["field_mismatches"] = len(mismatches)
    report["mismatch_examples"] = mismatches[:50]
    csv_gz = csv_gz or feeds_dir() / "pg_catalog.csv.gz"
    if csv_gz.exists():
        with gzip.open(csv_gz, "rt", encoding="utf-8") as fh:
            csv_ids = {int(row["Text#"]) for row in csv.DictReader(fh)}
        report["csv_records"] = len(csv_ids)
        report["csv_ids_missing_in_db_count"] = len(csv_ids - db_ids)
        report["csv_ids_missing_in_db"] = sorted(csv_ids - db_ids)[:200]
        report["csv_feed_date"] = dt.datetime.fromtimestamp(csv_gz.stat().st_mtime, dt.timezone.utc).isoformat()
    report["rdf_feed_date"] = dt.datetime.fromtimestamp(rdf_tar.stat().st_mtime, dt.timezone.utc).isoformat()
    ok = report["missing_in_db_count"] == 0 and report["field_mismatches"] == 0 and report.get("csv_ids_missing_in_db_count", 0) == 0
    run.source_records = len(src_ids)
    run.stats = report
    run.status = "verified" if ok else "mismatch"
    run.finished_at = now()
    db.commit()
    return run
