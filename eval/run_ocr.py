"""Run every OCR engine on every evaluation page and save raw outputs.

Each (page, engine) job runs in a fresh process so peak memory can be measured.
Outputs: <out>/ocr/<engine>/<page_key>.json  with text, words, duration and resources.

Usage: python run_ocr.py --manifest /data/eval/pg/manifest.json --out /data/eval/work --workers 4
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import resource
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
os.environ["OMP_THREAD_LIMIT"] = "1"

ENGINES = ["tesseract-best", "tesseract-fast", "tesseract-legacy", "rapidocr", "tesseract-best-raw"]


def page_key(item: dict) -> str:
    return f"{item.get('book_id', item.get('set', 'x'))}-{Path(item['image']).stem}"


def prepare(item: dict, work: Path) -> dict:
    from app.ocr import preprocess

    key = page_key(item)
    proc = work / "processed" / f"{key}.png"
    qfile = work / "processed" / f"{key}.json"
    proc.parent.mkdir(parents=True, exist_ok=True)
    if not qfile.exists():
        q, inv = preprocess.prepare_for_ocr(item["image"], proc)
        qfile.write_text(json.dumps({"quality": q.as_dict(), "inverse": inv}))
    return json.loads(qfile.read_text())


def job(args):
    item, engine, work, lang = args
    from app.ocr import engines, preprocess

    key = page_key(item)
    out = work / "ocr" / engine / f"{key}.json"
    if out.exists():
        return str(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = json.loads((work / "processed" / f"{key}.json").read_text())
    if engine == "tesseract-best-raw":
        img, inv, eng = item["image"], None, "tesseract-best"
    else:
        img, inv, eng = work / "processed" / f"{key}.png", meta["inverse"], engine
    t = time.perf_counter()
    try:
        res = engines.run_engine(eng, img, lang=lang)
        err = None
    except Exception as e:  # record failures instead of hiding them
        res, err = None, repr(e)
    wall = time.perf_counter() - t
    rss_self = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_child = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    rec = {"key": key, "engine": engine, "item": item, "error": err, "wall_s": round(wall, 3), "peak_rss_mb": round(max(rss_self, rss_child) / 1024, 1), "quality": meta["quality"]}
    if res is not None:
        words = res.words
        if inv is not None:
            for w in words:
                w.box = preprocess.map_box(w.box, inv)
        rec.update(text=res.text, words=[w.__dict__ for w in words], duration_ms=res.duration_ms, engine_version=res.engine_version, mean_conf=res.mean_conf)
    out.write_text(json.dumps(rec))
    return str(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, action="append")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--engines", default=",".join(ENGINES))
    args = ap.parse_args()
    items = []
    for m in args.manifest:
        items += json.loads(Path(m).read_text())
    args.out.mkdir(parents=True, exist_ok=True)
    with mp.Pool(args.workers) as pool:
        list(pool.imap_unordered(_prep, [(it, args.out) for it in items]))
    jobs = [(it, e, args.out, it.get("lang", "eng")) for it in items for e in args.engines.split(",")]
    t = time.time()
    done = 0
    with mp.get_context("fork").Pool(args.workers, maxtasksperchild=1) as pool:
        for _ in pool.imap_unordered(job, jobs):
            done += 1
            if done % 20 == 0:
                print(f"{done}/{len(jobs)} jobs, {time.time() - t:.0f}s", file=sys.stderr, flush=True)
    print(f"finished {len(jobs)} jobs in {time.time() - t:.0f}s", file=sys.stderr)
    return 0


def _prep(a):
    return prepare(*a)


if __name__ == "__main__":
    sys.exit(main())
