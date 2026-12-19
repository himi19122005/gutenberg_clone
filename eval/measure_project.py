"""Measure how close a digitisation project's page text is to Project Gutenberg's proofread text.

For each page it compares the first version (raw OCR) and the current version with the
matching passage of the PG text, after removing the running header / page number line that
the pipeline detected (PG drops those too). Pages that cannot be located in the PG text
(title pages, blank pages, illustrations) are listed separately, never silently scored.

Usage: python measure_project.py --project 1 --gt /data/e2e/21250/21250-h.htm --out report.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).parent))
from align import alpha_words, build_index, cer, gt_text_from_html, locate, ocr_text_for_eval, tokens_with_spans, wer  # noqa: E402


import re

PUNCT_SPACE = re.compile(r"\s+([;:!?])")


def conventions(t: str) -> str:
    """PG transcribers close up the space this printer put before ; : ! ? (French-style
    spacing). That is a transcription convention, not an OCR error, so the second set of
    figures removes it from both sides."""
    return PUNCT_SPACE.sub(r"\1", t)


def strip_header(text: str, header: str | None) -> str:
    if not header:
        return text
    lines = text.split("\n")
    for k, ln in enumerate(lines[:3]):
        if ln.strip() and (ln.strip() == header.strip() or ln.strip().replace(" ", "") == header.replace(" ", "")):
            return "\n".join(lines[:k] + lines[k + 1:])
    return text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", type=int, required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--out")
    ap.add_argument("--dsn", default=os.environ.get("PGR_DSN", "postgresql://pgr:pgr@localhost:5432/pgr"))
    args = ap.parse_args()
    gt = gt_text_from_html(Path(args.gt).read_bytes())
    toks = tokens_with_spans(gt)
    idx = build_index(alpha_words(toks))
    rows = []
    with psycopg.connect(args.dsn) as conn:
        pages = conn.execute(
            "select p.id, p.seq, p.quality->'analysis'->'structure'->>'header', "
            " (select text from page_text_versions v where v.page_id=p.id order by version asc limit 1), "
            " (select text from page_text_versions v where v.id=p.current_version_id), "
            " (select count(*) from page_text_versions v where v.page_id=p.id) "
            "from pages p where p.project_id=%s order by p.seq", (args.project,)).fetchall()
    tot = {"chars": 0, "first_edits": 0, "cur_edits": 0, "words": 0, "first_werr": 0.0, "cur_werr": 0.0, "first_werr_c": 0.0, "cur_werr_c": 0.0, "first_edits_c": 0.0, "cur_edits_c": 0.0}
    unaligned = []
    for pid, seq, header, first, cur, nver in pages:
        first_t = ocr_text_for_eval(strip_header(first or "", header))
        cur_t = ocr_text_for_eval(strip_header(cur or "", header))
        al = locate(first_t, gt, toks, idx)
        if not al.ok:
            al = locate(cur_t, gt, toks, idx)
        if not al.ok:
            unaligned.append({"seq": seq, "reason": al.reason})
            continue
        n = len(" ".join(al.gt_page.split()))
        nw = len(al.gt_page.split())
        c1, c2 = cer(first_t, al.gt_page), cer(cur_t, al.gt_page)
        w1, w2 = wer(first_t, al.gt_page), wer(cur_t, al.gt_page)
        g = conventions(al.gt_page)
        w1c, w2c = wer(conventions(first_t), g), wer(conventions(cur_t), g)
        c1c, c2c = cer(conventions(first_t), g), cer(conventions(cur_t), g)
        tot["first_werr_c"] += w1c * nw
        tot["cur_werr_c"] += w2c * nw
        tot["first_edits_c"] += c1c * n
        tot["cur_edits_c"] += c2c * n
        rows.append({"seq": seq, "versions": nver, "cer_ocr": round(c1, 5), "cer_now": round(c2, 5), "wer_ocr": round(w1, 5), "wer_now": round(w2, 5), "gt_chars": n})
        tot["chars"] += n
        tot["first_edits"] += c1 * n
        tot["cur_edits"] += c2 * n
        tot["words"] += nw
        tot["first_werr"] += w1 * nw
        tot["cur_werr"] += w2 * nw
    summary = {
        "pages": len(pages), "scored_pages": len(rows), "unaligned": unaligned,
        "cer_ocr": round(tot["first_edits"] / max(1, tot["chars"]), 5), "cer_now": round(tot["cur_edits"] / max(1, tot["chars"]), 5),
        "wer_ocr": round(tot["first_werr"] / max(1, tot["words"]), 5), "wer_now": round(tot["cur_werr"] / max(1, tot["words"]), 5),
        "conventions_removed": {
            "cer_ocr": round(tot["first_edits_c"] / max(1, tot["chars"]), 5), "cer_now": round(tot["cur_edits_c"] / max(1, tot["chars"]), 5),
            "wer_ocr": round(tot["first_werr_c"] / max(1, tot["words"]), 5), "wer_now": round(tot["cur_werr_c"] / max(1, tot["words"]), 5),
        },
        "char_edits_ocr": round(tot["first_edits"]), "char_edits_now": round(tot["cur_edits"]), "gt_chars": tot["chars"],
    }
    out = {"summary": summary, "pages": rows}
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=2))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
