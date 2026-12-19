"""Build the lexicon and word n-gram model used by the error detector.

Inputs are public-domain texts from Project Gutenberg (plain text, licence header and
footer removed). Historical books contain archaic words, old spellings and names that
modern dictionaries lack, so a lexicon learned from PG's own corpus produces far fewer
false alarms on old books than a modern spell-checker alone.

Usage:
    python -m app.ocr.lexicon_build fetch --out /data/corpus --n 400 --exclude 17731,21243
    python -m app.ocr.lexicon_build build --corpus /data/corpus --out /data/pgr/lexicon.pkl.gz
"""
from __future__ import annotations

import argparse
import collections
import gzip
import pickle
import re
import sys
from pathlib import Path

TOKEN_RX = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿſæœÆŒ]+(?:['’][A-Za-zſ]+)*")


def strip_pg_boilerplate(text: str) -> str:
    start = re.search(r"\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\n", text, re.I)
    end = re.search(r"\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG EBOOK", text, re.I)
    a = start.end() if start else 0
    b = end.start() if end else len(text)
    return text[a:b]


def tokens(text: str) -> list[str]:
    return [t.replace("’", "'") for t in TOKEN_RX.findall(text)]


def fetch(out: Path, n: int, exclude: set[int]) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Book, BookFormat
    from app.services import pgclient

    out.mkdir(parents=True, exist_ok=True)
    db = SessionLocal()
    rows = db.execute(
        select(Book.id, BookFormat.url)
        .join(BookFormat, BookFormat.book_id == Book.id)
        .where(BookFormat.kind == "txt", Book.languages == ["en"], Book.media_type == "Text")
        .order_by(Book.downloads.desc())
        .limit(n + len(exclude) + 50)
    ).all()
    got = 0
    for bid, url in rows:
        if bid in exclude:
            continue
        p = out / f"{bid}.txt"
        if not p.exists():
            r = pgclient.get(url)
            if r.status_code != 200:
                continue
            p.write_text(strip_pg_boilerplate(r.content.decode("utf-8", "replace")))
        got += 1
        if got >= n:
            break
    print(f"{got} texts in {out}")


def build(corpus: Path, out: Path, min_bigram: int = 3) -> None:
    uni: collections.Counter[str] = collections.Counter()
    bi: collections.Counter[tuple[str, str]] = collections.Counter()
    files = sorted(corpus.glob("*.txt"))
    for k, p in enumerate(files):
        toks = tokens(p.read_text(errors="replace"))
        low = [t.lower() for t in toks]
        uni.update(toks)  # keep case: distinguishes names from words
        bi.update(zip(low, low[1:]))
        if k % 50 == 0:
            print(f"{k}/{len(files)} files, {len(uni)} types", file=sys.stderr)
    lower_uni: collections.Counter[str] = collections.Counter()
    for w, c in uni.items():
        lower_uni[w.lower()] += c
    bigrams = {k: v for k, v in bi.items() if v >= min_bigram}
    model = {
        "version": 1,
        "files": len(files),
        "tokens": sum(lower_uni.values()),
        "unigrams": dict(lower_uni),
        "case_forms": {w: c for w, c in uni.items() if c >= 2},
        "bigrams": bigrams,
    }
    with gzip.open(out, "wb") as fh:
        pickle.dump(model, fh, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"wrote {out}: {model['tokens']} tokens, {len(lower_uni)} types, {len(bigrams)} bigrams")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--n", type=int, default=400)
    f.add_argument("--exclude", default="")
    b = sub.add_parser("build")
    b.add_argument("--corpus", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch(a.out, a.n, {int(x) for x in a.exclude.split(",") if x})
    else:
        build(a.corpus, a.out)
