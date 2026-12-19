"""Drive a digitisation project to completion through the public volunteer API, with a
"perfect volunteer" that looks answers up in Project Gutenberg's proofread text.

Why: this measures the *ceiling* of selective proofreading on a real book. A volunteer who
only reviews highlighted passages can never fix an error the system did not highlight, so the
text left after this run shows exactly which errors the highlighting misses. Real volunteers
make mistakes as well, so real results will be at or below this ceiling.

It uses the same HTTP endpoints as the website (claim, resolve highlight, submit, full-page
edit), so it is also an end-to-end test of the volunteer workflow.

Usage:
  python oracle_volunteer.py --api http://localhost:8000 --project 1 \
      --gt /data/e2e/21250/21250-h.htm --token /tmp/vol.token --expert-token /tmp/expert.token \
      --out /data/e2e/oracle-report.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx
from rapidfuzz.distance import Levenshtein

sys.path.insert(0, str(Path(__file__).parent))
from align import build_index, alpha_words, cer, gt_text_from_html, locate, normalise, ocr_text_for_eval, squash, tokens_with_spans, wer  # noqa: E402


def gt_window(page_text: str, gt_text: str, gt_toks, gt_index) -> str | None:
    al = locate(ocr_text_for_eval(page_text), gt_text, gt_toks, gt_index)
    return al.gt_page if al.ok else None


def _map_pos(ops, p: int, side: str) -> int:
    """Map a character position in the OCR string to the ground-truth string."""
    for op in ops:
        if op.tag == "insert":
            if op.src_start == p:
                return op.dest_start if side == "start" else op.dest_end
            continue
        if op.src_start <= p < op.src_end or (p == op.src_end and side == "end"):
            if op.tag == "equal":
                return op.dest_start + (p - op.src_start)
            n_s, n_d = op.src_end - op.src_start, op.dest_end - op.dest_start
            return op.dest_start + round((p - op.src_start) * n_d / max(1, n_s))
    return ops[-1].dest_end if ops else 0


def flag_answer(tokens: list[str], gt_page: str, ws: int, we: int) -> tuple[str, str | None]:
    """Decide like a careful volunteer with the printed page in front of them.

    Returns ("confirm", None) or ("correct", replacement). Works on characters, so a stray
    quote mark OCR split from its word maps onto the real mark; when the truth glues that mark to
    the neighbouring word, the replacement includes the whole word (the server then merges it)."""
    pos, parts = 0, []
    for i, t in enumerate(tokens):
        if t == "":
            parts.append((pos, pos))
            continue
        parts.append((pos, pos + len(normalise(t))))
        pos += len(normalise(t)) + 1
    S = " ".join(normalise(t) for t in tokens if t)
    G = squash(normalise(gt_page))
    ops = Levenshtein.opcodes(S, G)
    a, b = parts[ws][0], parts[we][1]
    da, db = _map_pos(ops, a, "start"), _map_pos(ops, b, "end")
    orig = S[a:b]
    stray = not any(ch.isalnum() for ch in orig)
    if stray:  # extend to the glued neighbour word, as a person would type it
        while da > 0 and not G[da - 1].isspace() and db - da < 60:
            da -= 1
        while db < len(G) and not G[db].isspace() and db - da < 60:
            db += 1
    rep = G[da:db].strip()
    if rep == orig.strip():
        return "confirm", None
    return "correct", rep


def fix_page_text(text: str, gt_page: str) -> str:
    """What an experienced volunteer doing a full check would type: correct every word, keep the
    line layout and running headers (the formatter removes those later)."""
    parts = [(m_start, m_end) for m_start, m_end in _spans(text)]
    src = [text[a:b] for a, b in parts]
    dst_raw = squash(gt_page).split(" ")
    ops = Levenshtein.opcodes([normalise(t) for t in src], [normalise(t) for t in dst_raw])
    pieces = []
    last = 0
    for op in ops:
        if op.tag == "equal":
            continue
        if op.tag == "insert":
            # insert missing words before src token op.src_start
            pos = parts[op.src_start][0] if op.src_start < len(parts) else len(text)
            pieces.append((pos, pos, " ".join(dst_raw[op.dest_start:op.dest_end]) + " "))
            continue
        a = parts[op.src_start][0]
        b = parts[op.src_end - 1][1]
        if op.tag == "delete":
            # keep running headers/page numbers (not in GT); drop other noise only when short
            seg = text[a:b]
            if "\n" in seg or len(seg) > 40:
                continue
            pieces.append((a, b, ""))
        else:
            pieces.append((a, b, " ".join(dst_raw[op.dest_start:op.dest_end])))
    out = []
    for a, b, rep in sorted(pieces):
        if a < last:
            continue
        out.append(text[last:a])
        out.append(rep)
        last = b
    out.append(text[last:])
    return "".join(out)


def _spans(text: str):
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        j = i
        while j < n and not text[j].isspace():
            j += 1
        if j > i:
            yield i, j
        i = j


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--project", type=int, required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--expert-token")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-tasks", type=int, default=500)
    args = ap.parse_args()

    gt_text = gt_text_from_html(Path(args.gt).read_bytes())
    gt_toks = tokens_with_spans(gt_text)
    gt_index = build_index(alpha_words(gt_toks))

    def client(tok_path):
        return httpx.Client(base_url=args.api, cookies={"pgr_session": Path(tok_path).read_text().strip()}, timeout=60)

    vol = client(args.token)
    expert = client(args.expert_token) if args.expert_token else None
    stats = {"tasks": 0, "by_kind": {}, "flags_confirmed": 0, "flags_corrected": 0, "flags_escalated": 0,
             "spot_checks_passed": 0, "spot_checks_failed": 0, "full_checks": 0, "unaligned_pages": [], "errors": []}

    def work(c: httpx.Client, who: str) -> int:
        done = 0
        while stats["tasks"] < args.max_tasks:
            r = c.post("/api/volunteer/next", json={"project_id": args.project, "minutes": 240})
            r.raise_for_status()
            task = r.json()["task"]
            if task is None:
                return done
            done += 1
            stats["tasks"] += 1
            stats["by_kind"][task["kind"]] = stats["by_kind"].get(task["kind"], 0) + 1
            page = task["page"]
            gt_page = gt_window(page["text"], gt_text, gt_toks, gt_index)
            if gt_page is None:
                stats["unaligned_pages"].append(page["seq"])
            tokens = [w["text"] for w in page["words"]]
            header = (((page.get("quality") or {}).get("analysis") or {}).get("structure") or {}).get("header_words") or []
            for f in page["flags"]:
                if f["status"] != "open":
                    continue
                t0 = time.time()
                in_header = any(lo <= f["word_start"] <= hi for lo, hi in header)
                edge = f["word_start"] < 3 or f["word_end"] >= len(tokens) - 3
                joined = "".join(tokens[f["word_start"]: f["word_end"] + 1])
                if gt_page is None or f["kind"] != "word" or in_header:
                    # nothing to compare with (title pages, illustrations), a layout note, or the
                    # running header (PG's text drops headers, so it says nothing about them)
                    action, text = "confirm", None
                elif joined.endswith("-") and f["word_end"] + 1 < len(tokens):
                    action, text = "confirm", None  # a hyphen at a line end is correct as printed
                else:
                    action, text = flag_answer(tokens, gt_page, f["word_start"], f["word_end"])
                    if action == "correct" and edge and not text:
                        action, text = "confirm", None  # word continues on the next/previous page
                body = {"action": action, "task_id": task["id"], "seconds": round(time.time() - t0, 3)}
                if action == "correct":
                    body["text"] = text if text else " "
                rr = c.post(f"/api/volunteer/flags/{f['id']}", json=body)
                if rr.status_code >= 400:
                    stats["errors"].append({"flag": f["id"], "status": rr.status_code, "body": rr.text[:200]})
                    c.post(f"/api/volunteer/flags/{f['id']}", json={"action": "escalate", "task_id": task["id"]})
                    stats["flags_escalated"] += 1
                    continue
                stats["flags_confirmed" if action == "confirm" else "flags_corrected"] += 1
            if task["kind"] in ("spot_check",):
                cur = c.get(f"/api/volunteer/pages/{page['id']}").json()["text"]
                ok = gt_page is None or wer(ocr_text_for_eval(cur), gt_page) < 0.02
                stats["spot_checks_passed" if ok else "spot_checks_failed"] += 1
                rr = c.post(f"/api/volunteer/tasks/{task['id']}/submit", json={"page_ok": ok})
            elif task["kind"] in ("full_check", "formatting"):
                stats["full_checks"] += 1
                cur = c.get(f"/api/volunteer/pages/{page['id']}").json()["text"]
                if gt_page:
                    new = fix_page_text(cur, gt_page)
                    if new != cur:
                        c.put(f"/api/volunteer/pages/{page['id']}/text", json={"text": new, "seconds": 0})
                rr = c.post(f"/api/volunteer/tasks/{task['id']}/submit", json={"page_ok": True})
            else:
                rr = c.post(f"/api/volunteer/tasks/{task['id']}/submit", json={"page_ok": True})
            if rr.status_code >= 400:
                stats["errors"].append({"task": task["id"], "status": rr.status_code, "body": rr.text[:200]})
                c.post(f"/api/volunteer/tasks/{task['id']}/release")
        return done

    for _round in range(5):
        n = work(vol, "volunteer")
        m = work(expert, "expert") if expert else 0
        if n == 0 and m == 0:
            break
    Path(args.out).write_text(json.dumps(stats, indent=2))
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
