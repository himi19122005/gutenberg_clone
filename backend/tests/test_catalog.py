"""Catalogue parsing, import and verification against real Project Gutenberg RDF records."""
from __future__ import annotations

import csv
import gzip
import io
import tarfile
from pathlib import Path

from sqlalchemy import func, select

from app.catalog import rdf, sync, taxonomy
from app.models import Book, BookFormat, SyncRun

from .conftest import FIXTURES


def _tar(tmp: Path, names: list[str], extra: dict[str, bytes] | None = None) -> Path:
    out = tmp / "rdf-files.tar.bz2"
    with tarfile.open(out, "w:bz2") as t:
        for n in names:
            data = (FIXTURES / n).read_bytes()
            bid = n[2:-4]
            info = tarfile.TarInfo(f"cache/epub/{bid}/{n}")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        for name, data in (extra or {}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out


def test_parse_pride_and_prejudice():
    rec = rdf.parse_rdf_bytes((FIXTURES / "pg1342.rdf").read_bytes())
    assert rec.id == 1342
    assert rec.title.startswith("Pride and Prejudice")
    assert any(a.name.startswith("Austen") for a in rec.agents)
    assert "en" in rec.languages
    kinds = {rdf.classify_file(f.url, f.mime) for f in rec.files}
    assert {"epub3", "html", "txt"} <= kinds
    assert rec.subjects and rec.downloads > 0


def test_taxonomy_period_and_genre():
    rec = rdf.parse_rdf_bytes((FIXTURES / "pg84.rdf").read_bytes())
    row = sync._book_row(rec)
    assert row["is_available"]
    assert row["period"] in {k for k, *_ in taxonomy.PERIODS}
    assert row["genres"], "Frankenstein should get at least one genre"
    assert taxonomy.sort_title("The Time Machine") == "time machine"


def test_full_import_update_and_verify(db, tmp_path):
    tar = _tar(tmp_path, ["pg1.rdf", "pg84.rdf", "pg1342.rdf"], extra={"cache/epub/99999/pg99999.rdf": b"<not xml"})
    run = sync.full_sync(db, tar, download=False)
    assert run.status == "done", run.stats
    assert run.inserted == 3 and run.failed == 1  # the broken record is recorded, not hidden
    assert db.scalar(select(func.count()).select_from(Book).where(Book.id.in_([1, 84, 1342]))) == 3
    assert db.scalar(select(func.count()).select_from(BookFormat).where(BookFormat.book_id == 1342)) > 5

    # second run: nothing changed
    run2 = sync.full_sync(db, _tar(tmp_path, ["pg1.rdf", "pg84.rdf", "pg1342.rdf"]), download=False)
    assert run2.status == "done", run2.stats
    assert run2.inserted == 0 and run2.updated == 0 and run2.unchanged == 3, (run2.inserted, run2.updated, run2.unchanged)

    # a new book appears and a title changes
    p = tmp_path / "pg1342.rdf"
    p.write_bytes((FIXTURES / "pg1342.rdf").read_bytes().replace(b"Pride and Prejudice", b"Pride &amp; Prejudice", 1))
    (tmp_path / "x").mkdir()
    out = tmp_path / "x" / "rdf-files.tar.bz2"
    with tarfile.open(out, "w:bz2") as t:
        for n, path in [("pg1.rdf", FIXTURES / "pg1.rdf"), ("pg84.rdf", FIXTURES / "pg84.rdf"), ("pg1342.rdf", p), ("pg2600.rdf", FIXTURES / "pg2600.rdf")]:
            data = path.read_bytes()
            info = tarfile.TarInfo(f"cache/epub/{n[2:-4]}/{n}")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    run3 = sync.full_sync(db, out, download=False)
    assert run3.inserted == 1 and run3.updated == 1
    db.expire_all()
    assert db.get(Book, 1342).title.startswith("Pride & Prejudice")

    # verification against the same feed and a CSV catalogue
    csv_path = tmp_path / "pg_catalog.csv.gz"
    with gzip.open(csv_path, "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Text#", "Type", "Issued", "Title", "Language", "Authors", "Subjects", "LoCC", "Bookshelves"])
        for i in (1, 84, 1342, 2600):
            w.writerow([i, "Text", "", "", "en", "", "", "", ""])
    v = sync.verify_catalog(db, out, csv_path)
    assert v.status == "verified", v.stats
    assert v.stats["missing_in_db_count"] == 0 and v.stats["field_mismatches"] == 0


def test_verify_detects_missing_record(db, tmp_path):
    # the DB holds 1, 84, 1342, 2600 from the previous test; a feed with an unknown id must fail
    data = (FIXTURES / "pg84.rdf").read_bytes().replace(b"ebooks/84", b"ebooks/987654")
    out = tmp_path / "rdf-files.tar.bz2"
    with tarfile.open(out, "w:bz2") as t:
        info = tarfile.TarInfo("cache/epub/987654/pg987654.rdf")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    v = sync.verify_catalog(db, out, None)
    assert v.status != "verified"
    assert v.stats["missing_in_db_count"] >= 1


def test_today_rss_parsing():
    xml = b"""<?xml version="1.0"?><rss><channel>
      <item><title>A</title><link>https://www.gutenberg.org/ebooks/77001</link></item>
      <item><title>B</title><link>https://www.gutenberg.org/ebooks/77002</link></item>
    </channel></rss>"""
    assert sync.parse_today_rss(xml) == [77001, 77002]


def test_scheduler_is_idempotent(db):
    from app.jobs import schedule_periodic

    first = schedule_periodic(db)
    assert len(first) >= 4
    assert schedule_periodic(db) == []  # calling again within the hour enqueues nothing
    # don't let later tests' drain() run these network jobs
    from app.models import Job

    db.query(Job).filter(Job.id.in_(first)).delete(synchronize_session=False)
    db.commit()


def test_admin_hide_survives_sync(db, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.models import User

    c = TestClient(app)
    c.post("/api/auth/register", json={"email": "cat-admin@example.org", "password": "password-123", "display_name": "Admin"})
    u = db.scalar(select(User).where(User.email == "cat-admin@example.org"))
    u.role = "admin"
    db.commit()
    assert c.patch("/api/admin/books/84", json={"is_available": False}).status_code == 422  # a reason is required
    assert c.patch("/api/admin/books/84", json={"is_available": False, "reason": "test takedown"}).status_code == 200
    assert c.get("/api/books", params={"q": "frankenstein"}).json()["total"] == 0
    sync.full_sync(db, _tar(tmp_path, ["pg84.rdf"]), download=False)
    db.expire_all()
    assert db.get(Book, 84).is_available is False
    assert c.patch("/api/admin/books/84", json={"is_available": True}).status_code == 200
    assert c.get("/api/books", params={"q": "frankenstein"}).json()["total"] >= 1
