"""End to end: an administrator creates a project and uploads scans; OCR and analysis run;
a newcomer proofreads the highlighted words; a correction is reverted and redone; the finished
book passes automatic checks, is formatted, reviewed by a second person, published and read.

The "scans" are rendered here with a real font so the test needs no network; the OCR is the
real Tesseract engine the application uses.
"""
from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select

from app import jobs
from app.db import SessionLocal
from app.main import app
from app.models import Correction, DigProject, Page, PageTextVersion, User

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"

PAGES = [
    ("A TALE OF TESTS", [
        "Chapter I",
        "",
        "The king returned to his chambers late in the",
        "evening, and found the old physitian waiting by the",
        "fire. He had brought a letter from the north, and",
        "the king read it twice before he spoke a word to",
        "any of the servants who stood about the hall, for",
        "the news was grave and the night was cold and the",
    ]),
    ("A TALE OF TESTS", [
        "roads were deep in snow. In the morning he called",
        "for his horse and rode out alone towards the hills,",
        "where the shepherds told him of a stranger who had",
        "passed that way three days before, asking for the",
        "road to the abbey and paying in foreign silver.",
        "",
        "Chapter II",
        "",
        "The abbey stood on a rock above the river.",
    ]),
]


def render(head: str, lines: list[str], number: int) -> bytes:
    font = ImageFont.truetype(FONT, 34)
    img = Image.new("L", (1500, 1100), 255)
    d = ImageDraw.Draw(img)
    d.text((560, 60), f"{head} {number}" if number % 2 else f"{number} {head}", font=font, fill=0)
    y = 170
    for ln in lines:
        d.text((110, y), ln, font=font, fill=0)
        y += 52
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def login_as(email, role=None, level=None) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/register", json={"email": email, "password": "password-123", "display_name": email.split("@")[0].title()})
    assert r.status_code == 200, r.text
    if role or level:
        db = SessionLocal()
        u = db.scalar(select(User).where(User.email == email))
        if role:
            u.role = role
        if level:
            u.volunteer_level = level
        db.commit()
        db.close()
    return c


def test_full_digitisation_pipeline():
    admin = login_as("admin-wf@example.org", role="admin")
    reviewer = login_as("reviewer-wf@example.org", role="reviewer")
    vol = login_as("newcomer@example.org")

    # 1. project + upload
    p = admin.post("/api/admin/projects", json={"title": "A Tale of Tests", "author_name": "Test Author", "language": "en", "difficulty": "normal"}).json()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, (head, lines) in enumerate(PAGES, start=1):
            z.writestr(f"p{i:03d}.png", render(head, lines, i))
    r = admin.post(f"/api/admin/projects/{p['id']}/files", files=[("files", ("scans.zip", buf.getvalue(), "application/zip"))])
    assert r.status_code == 200, r.text
    # a file that is not a scan is refused, not silently accepted
    bad = admin.post(f"/api/admin/projects/{p['id']}/files", files=[("files", ("notes.exe", b"MZ\x90\x00", "application/octet-stream"))])
    assert bad.status_code in (400, 415, 422)

    # 2. extract + OCR + analysis run in the background
    assert jobs.drain() >= 3
    db = SessionLocal()
    pages = db.scalars(select(Page).where(Page.project_id == p["id"]).order_by(Page.seq)).all()
    assert len(pages) == 2
    assert all(pg.status in ("analysed", "reviewed") for pg in pages)
    v1 = {pg.id: db.get(PageTextVersion, pg.current_version_id).text for pg in pages}
    assert "chambers" in v1[pages[0].id] and "abbey" in v1[pages[1].id]
    db.close()

    # 3. a newcomer takes the next task and sees highlights with reasons
    detail = vol.get(f"/api/volunteer/projects/{p['id']}").json()
    assert detail["pages"] == 2
    t = vol.post("/api/volunteer/next", json={"project_id": p["id"], "minutes": 10}).json()["task"]
    assert t is not None
    flags = [f for f in t["page"]["flags"] if f["status"] == "open"]
    assert flags, "the archaic word 'physitian' should at least be highlighted for checking"
    texts = [f["text"] for f in flags]
    assert any("physitian" in x for x in texts)
    assert all(f["reasons"] for f in flags)
    img = vol.get(t["page"]["image"], params={"x": 100, "y": 100, "w": 200, "h": 50})
    assert img.status_code == 200 and img.headers["content-type"].startswith("image/")

    # someone else cannot act on this task
    intruder = login_as("intruder@example.org")
    r = intruder.post(f"/api/volunteer/flags/{flags[0]['id']}", json={"action": "confirm", "task_id": t["id"]})
    assert r.status_code == 403

    # the volunteer corrects one word wrongly, an admin reverts it, the volunteer confirms instead
    ch = next(f for f in flags if "physitian" in f["text"])
    r = vol.post(f"/api/volunteer/flags/{ch['id']}", json={"action": "correct", "text": "physician", "task_id": t["id"], "seconds": 4})
    assert r.status_code == 200 and "physician" in r.json()["text"]
    # can't submit while other highlights are open
    others = [f for f in flags if f["id"] != ch["id"]]
    if others:
        assert vol.post(f"/api/volunteer/tasks/{t['id']}/submit", json={"page_ok": True}).status_code == 409
    db = SessionLocal()
    corr = db.scalar(select(Correction).where(Correction.flag_id == ch["id"]))
    db.close()
    assert admin.post(f"/api/admin/corrections/{corr.id}/revert").status_code == 200
    page_now = vol.get(f"/api/volunteer/pages/{t['page']['id']}").json()
    assert "physitian" in page_now["text"] and "physician" not in page_now["text"]
    reopened = next(f for f in page_now["flags"] if f["id"] == ch["id"])
    assert reopened["status"] == "open"
    assert vol.post(f"/api/volunteer/flags/{ch['id']}", json={"action": "confirm", "task_id": t["id"]}).status_code == 200
    for f in others:
        assert vol.post(f"/api/volunteer/flags/{f['id']}", json={"action": "confirm", "task_id": t["id"]}).status_code == 200
    assert vol.post(f"/api/volunteer/tasks/{t['id']}/submit", json={"page_ok": True}).status_code == 200
    hist = vol.get(f"/api/volunteer/pages/{t['page']['id']}/history").json()
    sources = [h["source"] for h in (hist["versions"] if isinstance(hist, dict) else hist)]
    assert {"ocr", "volunteer", "revert"} <= set(sources)  # every state is kept, nothing overwritten

    # remaining tasks (if any) until the book is done
    while True:
        nxt = vol.post("/api/volunteer/next", json={"project_id": p["id"], "minutes": 60}).json()["task"]
        if nxt is None:
            break
        for f in nxt["page"]["flags"]:
            if f["status"] == "open":
                vol.post(f"/api/volunteer/flags/{f['id']}", json={"action": "confirm", "task_id": nxt["id"]})
        assert vol.post(f"/api/volunteer/tasks/{nxt['id']}/submit", json={"page_ok": True}).status_code == 200

    me = vol.get("/api/volunteer/me").json()
    assert me["totals"]["pages_completed"] >= 1 and me["totals"]["confirmed"] >= 1 and me["achievements"]

    # 4. last page reviewed -> automatic QA -> formatting -> ebook build (background jobs)
    jobs.drain()
    db = SessionLocal()
    proj = db.get(DigProject, p["id"])
    assert proj.status == "qc", proj.status
    db.close()
    detail = admin.get(f"/api/admin/projects/{p['id']}").json()
    pub = detail["publications"][0]
    assert pub["checks"]["ok"], pub["checks"]
    assert pub["checks"]["epubcheck"] in ("not installed",) or pub["checks"]["epubcheck"]["returncode"] == 0
    titles = [x["title"] for x in pub["toc"]]
    assert "Chapter I" in titles and "Chapter II" in titles

    # 5. human quality control by someone other than the builder, then publication
    assert vol.post(f"/api/admin/publications/{pub['id']}/review", json={"approve": True}).status_code == 403
    r = reviewer.post(f"/api/admin/publications/{pub['id']}/review", json={"approve": True, "note": "Looks right."})
    assert r.status_code == 200, r.text
    book_id = r.json()["library_book_id"]

    # 6. the book is in the library: page, search, download, reader
    anon = TestClient(app)
    b = anon.get(f"/api/books/{book_id}").json()
    assert b["title"] == "A Tale of Tests"
    epub = anon.get(f"/api/books/{book_id}/download/epub3")
    assert epub.status_code == 200 and epub.content[:2] == b"PK"
    ed = anon.get(f"/api/books/{book_id}/edition").json()
    assert [x["title"] for x in ed["toc"]][-2:] == ["Chapter I", "Chapter II"]
    ch2 = anon.get(f"/api/books/{book_id}/edition/chapters/{ed['toc'][-2]['chapter']}").json()
    text = ch2["html"]
    assert "physitian" in text  # the historical spelling the volunteer confirmed is kept
    assert "cold and the roads were deep" in text  # paragraph joined across the page break
    assert "A TALE OF TESTS" not in text  # running heads removed
