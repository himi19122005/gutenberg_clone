"""Public library and personal library API: anonymous browsing, accounts, shelves, progress,
bookmarks, history, collections and permission checks."""
from __future__ import annotations

import io
import tarfile

import pytest
from fastapi.testclient import TestClient

from app.catalog import sync
from app.main import app

from .conftest import FIXTURES


@pytest.fixture(scope="module", autouse=True)
def catalogue(tmp_path_factory):
    from app.db import SessionLocal

    out = tmp_path_factory.mktemp("feed") / "rdf-files.tar.bz2"
    with tarfile.open(out, "w:bz2") as t:
        for n in ("pg1.rdf", "pg84.rdf", "pg1342.rdf", "pg2600.rdf"):
            data = (FIXTURES / n).read_bytes()
            info = tarfile.TarInfo(f"cache/epub/{n[2:-4]}/{n}")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    db = SessionLocal()
    assert sync.full_sync(db, out, download=False).status == "done"
    db.close()


def new_client() -> TestClient:
    return TestClient(app)


def register(c: TestClient, email: str, password: str = "password-123", name: str = "Reader"):
    r = c.post("/api/auth/register", json={"email": email, "password": password, "display_name": name})
    assert r.status_code == 200, r.text
    return r.json()


def test_anonymous_browsing():
    c = new_client()
    assert c.get("/api/health").json()["db"] == "up"
    home = c.get("/api/home").json()
    assert home["stats"]["books"] >= 4
    r = c.get("/api/books", params={"q": "pride prejudice"}).json()
    assert r["results"][0]["id"] == 1342
    assert c.get("/api/books", params={"q": "frankenstien"}).json().get("did_you_mean")  # typo help
    assert any(s["title"].lower().startswith("frankenstein") for s in c.get("/api/suggest", params={"q": "franken"}).json()["books"])
    b = c.get("/api/books/1342").json()
    assert b["title"].startswith("Pride")
    assert {d["kind"] for d in b["downloads_list"]} >= {"epub3", "html", "txt"}
    assert c.get("/api/books/999999999").status_code == 404
    assert c.get("/api/me").status_code == 401


def test_register_login_validation():
    c = new_client()
    assert c.post("/api/auth/register", json={"email": "bad", "password": "password-123", "display_name": "x"}).status_code == 422
    assert c.post("/api/auth/register", json={"email": "short@example.org", "password": "123", "display_name": "x"}).status_code == 422
    register(c, "reader@example.org")
    assert c.post("/api/auth/register", json={"email": "Reader@example.org", "password": "password-123", "display_name": "x"}).status_code == 409
    c2 = new_client()
    assert c2.post("/api/auth/login", json={"email": "reader@example.org", "password": "wrong-password"}).status_code == 401
    assert c2.post("/api/auth/login", json={"email": "READER@example.org", "password": "password-123"}).status_code == 200
    assert c2.get("/api/me").json()["email"] == "reader@example.org"
    c2.post("/api/auth/logout")
    assert c2.get("/api/me").status_code == 401


def test_personal_library_flow():
    c = new_client()
    register(c, "lib@example.org")
    assert c.put("/api/me/library/1342", json={"shelf": "saved"}).status_code == 200
    assert c.put("/api/me/library/424242", json={"shelf": "saved"}).status_code == 404
    assert c.put("/api/me/progress/1342", json={"chapter": 3, "offset": 0.5, "percent": 12.5}).status_code == 200
    assert c.get("/api/me/progress/1342").json()["chapter"] == 3
    lib = c.get("/api/me/library").json()
    shelves = {i["id"]: i["shelf"] for i in lib}
    assert shelves.get(1342) in ("reading", "saved")
    bm = c.post("/api/me/bookmarks/1342", json={"chapter": 3, "offset": 0.25, "excerpt": "It is a truth universally acknowledged"}).json()
    marks = c.get("/api/me/bookmarks").json()
    assert any(m["book_id"] == 1342 for m in (marks["items"] if isinstance(marks, dict) else marks))
    assert c.delete(f"/api/me/bookmarks/{bm['id']}").status_code == 200
    c.post("/api/me/history/1342")
    assert c.get("/api/me/history").json()
    col = c.post("/api/me/collections", json={"name": "Gothic", "is_public": True}).json()
    assert c.put(f"/api/me/collections/{col['id']}/books/84").status_code == 200
    # a public list can be read without an account; a private one cannot
    anon = new_client()
    assert anon.get(f"/api/collections/user/{col['id']}").status_code == 200
    priv = c.post("/api/me/collections", json={"name": "Secret"}).json()
    assert anon.get(f"/api/collections/user/{priv['id']}").status_code == 404
    # someone else cannot change my list
    other = new_client()
    register(other, "other@example.org")
    assert other.put(f"/api/me/collections/{col['id']}/books/1342").status_code in (403, 404)
    st = c.get("/api/me/book-state/1342").json()
    assert st["percent"] == 12.5 and st["shelf"] in ("reading", "saved")


def test_progress_persists_across_new_sessions():
    c = new_client()
    register(c, "persist@example.org")
    c.put("/api/me/progress/84", json={"chapter": 7, "offset": 0.1, "percent": 40})
    c2 = new_client()  # a fresh client = a new browser after a restart; data lives in PostgreSQL
    c2.post("/api/auth/login", json={"email": "persist@example.org", "password": "password-123"})
    assert c2.get("/api/me/progress/84").json()["chapter"] == 7


def test_member_cannot_use_admin_api():
    c = new_client()
    register(c, "member@example.org")
    assert c.get("/api/admin/overview").status_code == 403
    assert c.post("/api/admin/catalog/sync", json={"kind": "incremental"}).status_code == 403
    assert new_client().get("/api/admin/overview").status_code == 401


def test_login_throttle():
    c = new_client()
    register(c, "throttle@example.org")
    c2 = new_client()
    codes = [c2.post("/api/auth/login", json={"email": "throttle@example.org", "password": "nope-nope"}).status_code for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429
    # even the right password waits once the limit is reached
    assert c2.post("/api/auth/login", json={"email": "throttle@example.org", "password": "password-123"}).status_code == 429


def test_every_download_kind_has_a_cache_name():
    from app.reader.content import CACHE_EXT
    from app.routers.catalog import DOWNLOAD_LABELS

    assert set(DOWNLOAD_LABELS) <= set(CACHE_EXT)
