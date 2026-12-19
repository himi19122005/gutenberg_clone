"""Download a stratified sample of real page scans from Project Gutenberg for OCR evaluation.

Project Gutenberg hosts the original page images for about 3,500 books (files/N/N-page-images/).
For those books the proofread PG HTML is an independent, human-corrected transcription of the
same pages, which we use as ground truth after alignment (see align.py).

Requests are spaced 2 seconds apart, as in Project Gutenberg's robot-access guidance.

Usage: python fetch_pg_pages.py --recs /data/feeds/recs.pkl --out /data/eval/pg
"""
from __future__ import annotations

import argparse
import json
import pickle
import re
import sys
import time
from pathlib import Path

import httpx

# Books chosen to cover the page types the spec asks about. Category is our label.
SAMPLE = {
    17731: "clean-prose",          # Conrad, 1897 novel
    21243: "clean-prose",          # The Madigans, 1900s novel
    19771: "clean-prose",          # Disraeli, Henrietta Temple
    21410: "old-typography",       # The Isle of Pines (1668) facsimile pages
    21822: "old-typography",       # A Lecture on Heads (18th c.)
    22151: "old-typography",       # 1555 treatise, black letter and 16th-c. spelling
    21029: "poetry",               # The New Morning: Poems
    20909: "poetry",               # Under the Tree (children's verse)
    21220: "multi-column",         # Notes and Queries, 1853 (two columns, small type)
    25325: "multi-column",         # International Monthly, 1851
    21200: "footnotes",            # Letters of Cicero (heavy footnotes)
    23042: "footnotes",            # The Tempest, Cambridge edition (notes, line numbers)
    20903: "tables",               # Northern Nut Growers report (tables)
    21054: "tables",               # People's Handy Atlas 1910 (census tables, grey JPG scans)
    23031: "unusual-punctuation",  # Mrs Seacole (dialogue, dashes)
}
PAGES_PER_BOOK = 6


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--recs", required=True, help="pickled BookRec list from the catalogue parser")
    ap.add_argument("--out", required=True)
    ap.add_argument("--backend", default=str(Path(__file__).resolve().parents[1] / "backend"))
    args = ap.parse_args()
    sys.path.insert(0, args.backend)
    recs = {r.id: r for r in pickle.load(open(args.recs, "rb"))}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "GutenbergReimagined-OCR-eval/0.1"})
    last = 0.0

    def get(url: str) -> bytes:
        nonlocal last
        wait = 2.0 - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
        last = time.monotonic()
        r = client.get(url)
        r.raise_for_status()
        return r.content

    manifest = []
    for book_id, category in SAMPLE.items():
        rec = recs[book_id]
        imgs = sorted([f.url for f in rec.files if re.search(r"page-images/p\w*\.(png|jpg)$", f.url)])
        html = next((f.url for f in rec.files if f.kind == "html_file"), None)
        if not imgs or not html:
            print("skip", book_id, file=sys.stderr)
            continue
        bdir = out / str(book_id)
        bdir.mkdir(exist_ok=True)
        if not (bdir / "book.htm").exists():
            (bdir / "book.htm").write_bytes(get(html))
        n = len(imgs)
        picks = sorted({imgs[min(n - 1, int(n * q))] for q in (0.2, 0.35, 0.5, 0.62, 0.75, 0.88)})[:PAGES_PER_BOOK]
        for url in picks:
            name = url.rsplit("/", 1)[1]
            p = bdir / name
            if not p.exists():
                p.write_bytes(get(url))
            manifest.append({"book_id": book_id, "category": category, "title": rec.title, "image": str(p), "source_url": url, "gt_html": str(bdir / "book.htm"), "gt_source_url": html})
        print(book_id, category, len(picks), "pages", file=sys.stderr)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"{len(manifest)} pages", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
