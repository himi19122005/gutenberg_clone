"""Score OCR outputs against ground truth and evaluate selective proofreading.

Reads <work>/ocr/<engine>/*.json (from run_ocr.py) and writes <work>/results.json plus a
Markdown summary. Every number in the summary is computed here from real outputs.

  * Engine accuracy: CER / WER per page, by category and engine, plus speed and memory.
  * Confidence vs errors: ROC AUC of (100 - confidence) as a predictor of a word being wrong.
  * Selective proofreading: for the pipeline engine, which wrong words the detector
    highlights (recall), how many words a volunteer must look at (flag rate), and the
    word error rate left if volunteers fix exactly the highlighted words.
  * Learned weighting: a logistic regression on the same signals, evaluated
    leave-one-book-out, to show how far calibration can push the trade-off.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "backend"))

import align  # noqa: E402


def load_outputs(work: Path) -> dict[str, list[dict]]:
    out = defaultdict(list)
    for p in sorted((work / "ocr").glob("*/*.json")):
        out[p.parent.name].append(json.loads(p.read_text()))
    return out


def header_word_ids(rec: dict) -> set[int]:
    from app.ocr.analysis import analyse_structure
    from app.ocr.engines import OcrOutput, OcrWord

    o = OcrOutput(engine=rec["engine"], engine_version="", text=rec["text"], words=[OcrWord(**w) for w in rec["words"]])
    issues, _ = analyse_structure(o)
    ids = set()
    for st in issues:
        if st.kind == "header":
            ids.update(range(st.word_start, st.word_end + 1))
    return ids


def body_text(rec: dict, drop: set[int]) -> str:
    from app.ocr.engines import OcrWord, words_to_text

    return words_to_text([OcrWord(**w) for w in rec["words"] if w["i"] not in drop])


def auc(scores: list[float], labels: list[bool]) -> float | None:
    pos = [s for s, l in zip(scores, labels) if l]
    neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    # Mann-Whitney U, O(n log n)
    allv = sorted([(s, 1) for s in pos] + [(s, 0) for s in neg])
    rank_sum = 0.0
    i = 0
    r = 1
    while i < len(allv):
        j = i
        while j < len(allv) and allv[j][0] == allv[i][0]:
            j += 1
        avg = (r + r + (j - i) - 1) / 2
        rank_sum += avg * sum(1 for k in range(i, j) if allv[k][1] == 1)
        r += j - i
        i = j
    u = rank_sum - len(pos) * (len(pos) + 1) / 2
    return u / (len(pos) * len(neg))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--pipeline-engine", default="tesseract-best")
    args = ap.parse_args()
    outs = load_outputs(args.work)
    gt_cache: dict[str, tuple] = {}

    def gt_for(item: dict):
        key = item["gt_html"]
        if key not in gt_cache:
            t = align.gt_text_from_html(Path(key).read_bytes())
            toks = align.tokens_with_spans(t)
            gt_cache[key] = (t, toks, align.build_index(align.alpha_words(toks)))
        return gt_cache[key]

    pages: list[dict] = []
    aligned_gt: dict[str, str] = {}
    for engine, recs in outs.items():
        for rec in recs:
            item = rec["item"]
            row = {"engine": engine, "key": rec["key"], "category": item["category"], "book": item.get("book_id", item.get("set")),
                   "wall_s": rec["wall_s"], "peak_rss_mb": rec["peak_rss_mb"], "error": rec.get("error"), "quality": rec.get("quality", {})}
            if rec.get("error"):
                pages.append(row)
                continue
            drop = header_word_ids(rec)
            ocr_full = align.ocr_text_for_eval(rec["text"])
            ocr_body = align.ocr_text_for_eval(body_text(rec, drop))
            if "gt_text" in item:  # dataset ships page ground truth
                gt_page = align.normalise(item["gt_text"])
                ok = True
            else:
                t, toks, idx = gt_for(item)
                a = align.locate(ocr_body, t, toks, idx)
                ok = a.ok
                gt_page = a.gt_page
                row["align_note"] = a.reason
                if not ok and rec["key"] in aligned_gt:
                    gt_page, ok = aligned_gt[rec["key"]], True  # reuse the window found with a better engine
            if ok and engine == args.pipeline_engine:
                aligned_gt[rec["key"]] = gt_page
            row["aligned"] = ok
            if ok and "gt_text" in item:
                # This dataset's ground truth covers only some regions of the page, so compare it
                # with the best-matching stretch of the OCR text rather than the whole page.
                from rapidfuzz import fuzz
                from rapidfuzz.distance import Levenshtein as _L

                g, o = align.squash(gt_page), align.squash(ocr_full)
                al = fuzz.partial_ratio_alignment(g, o) if len(o) > len(g) else None
                span = o[max(0, al.dest_start - 20): al.dest_end + 20] if al else o
                row["cer"] = _L.distance(g, span) / max(1, len(g))
                gw, sw = g.split(), span.split()
                row["wer"] = _L.distance(gw, sw) / max(1, len(gw))
                row["cer_with_headers"] = row["cer"]
                row["gt_chars"], row["gt_words"] = len(g), len(gw)
                row["mean_conf"] = rec.get("mean_conf")
                row["partial_gt"] = True
                # Reading order on multi-column newspaper pages differs between OCR and the ground
                # truth, so also report an order-free measure: share of ground-truth words missing.
                from collections import Counter as _C

                gc, oc = _C(w.lower() for w in gw), _C(w.lower() for w in o.split())
                row["bow_err"] = 1 - sum((gc & oc).values()) / max(1, sum(gc.values()))
            elif ok:
                row["cer"] = align.cer(ocr_body, gt_page)
                row["wer"] = align.wer(ocr_body, gt_page)
                row["cer_with_headers"] = align.cer(ocr_full, gt_page)
                row["gt_chars"] = len(align.squash(gt_page))
                row["gt_words"] = len(align.squash(gt_page).split())
                row["mean_conf"] = rec.get("mean_conf")
            pages.append(row)

    # second pass: pages whose alignment only succeeded via the pipeline engine
    for row in pages:
        if not row.get("aligned") and row["key"] in aligned_gt and not row.get("error"):
            rec = next(r for r in outs[row["engine"]] if r["key"] == row["key"])
            drop = header_word_ids(rec)
            ocr_body = align.ocr_text_for_eval(body_text(rec, drop))
            gt_page = aligned_gt[row["key"]]
            row.update(aligned=True, cer=align.cer(ocr_body, gt_page), wer=align.wer(ocr_body, gt_page), gt_chars=len(gt_page), gt_words=len(gt_page.split()), mean_conf=rec.get("mean_conf"))

    # ---------------- engine summary
    summary: dict = {"engines": {}, "by_category": {}}
    keys_all = {r["key"] for r in pages if r.get("aligned")}
    # only pages every engine produced and aligned, so engines are compared on the same pages
    common = set.intersection(*[{r["key"] for r in pages if r["engine"] == e and r.get("aligned") and not r.get("partial_gt")} for e in outs]) if outs else set()
    summary["partial_gt_bag_of_words"] = {
        e: {"pages": len(rs), "missing_gt_words": round(statistics.mean(r["bow_err"] for r in rs), 4)}
        for e in outs if (rs := [r for r in pages if r["engine"] == e and r.get("partial_gt") and "bow_err" in r])
    }
    for engine in outs:
        rows = [r for r in pages if r["engine"] == engine and r["key"] in common]
        if not rows:
            continue
        tot_chars = sum(r["gt_chars"] for r in rows)
        summary["engines"][engine] = {
            "pages": len(rows),
            "cer_micro": sum(r["cer"] * r["gt_chars"] for r in rows) / tot_chars,
            "wer_micro": sum(r["wer"] * r["gt_words"] for r in rows) / sum(r["gt_words"] for r in rows),
            "cer_median": statistics.median(r["cer"] for r in rows),
            "sec_per_page_median": statistics.median(r["wall_s"] for r in [x for x in pages if x["engine"] == engine]),
            "peak_rss_mb_max": max(r["peak_rss_mb"] for r in [x for x in pages if x["engine"] == engine]),
        }
        cats = defaultdict(list)
        for r in rows:
            cats[r["category"]].append(r)
        for c, rs in cats.items():
            ch = sum(r["gt_chars"] for r in rs)
            summary["by_category"].setdefault(c, {})[engine] = {
                "pages": len(rs), "cer": sum(r["cer"] * r["gt_chars"] for r in rs) / ch, "wer": sum(r["wer"] * r["gt_words"] for r in rs) / sum(r["gt_words"] for r in rs)}
    summary["pages_total"] = len({r["key"] for r in pages})
    summary["pages_aligned_all_engines"] = len(common)
    summary["pages_unaligned"] = sorted({r["key"] for r in pages if not r.get("aligned")} - keys_all)

    # ---------------- confidence vs errors, and selective proofreading
    from app.ocr import analysis
    from app.ocr.engines import OcrOutput, OcrWord

    conf_auc = {}
    for engine, recs in outs.items():
        scores, labels = [], []
        for rec in recs:
            if rec.get("error") or rec["key"] not in aligned_gt or "gt_text" in rec["item"]:
                continue
            drop = header_word_ids(rec)
            words = [w for w in rec["words"] if w["i"] not in drop]
            lab, _ = align.word_error_labels([w["text"] for w in words], aligned_gt[rec["key"]])
            scores += [100 - w["conf"] for w in words]
            labels += lab
        conf_auc[engine] = {"auc": auc(scores, labels), "words": len(labels), "error_words": sum(labels)}
    summary["confidence_auc"] = conf_auc

    res = analysis.load_resources("en")
    eng = args.pipeline_engine
    per_word: list[dict] = []
    for rec in outs.get(eng, []):
        if rec.get("error") or rec["key"] not in aligned_gt or "gt_text" in rec["item"]:
            continue
        drop = header_word_ids(rec)
        o = OcrOutput(engine=eng, engine_version="", text=rec["text"], words=[OcrWord(**w) for w in rec["words"]])
        wf = analysis.analyse_words(o, res)
        st, _ = analysis.analyse_structure(o)
        in_struct = set()
        for s in st:
            if s.kind != "header":
                in_struct.update(range(s.word_start, s.word_end + 1))
        body = [w for w in rec["words"] if w["i"] not in drop]
        lab, missed = align.word_error_labels([w["text"] for w in body], aligned_gt[rec["key"]])
        for w, l in zip(body, lab):
            f = wf.get(w["i"])
            sigs = {r["signal"] for r in f.reasons} if f else set()
            per_word.append({
                "page": rec["key"], "book": rec["item"]["book_id"], "category": rec["item"]["category"], "error": l, "conf": w["conf"],
                "score": f.score if f else 0.0, "c_conf": "confidence" in sigs, "c_lex": "lexicon" in sigs, "c_pat": "pattern" in sigs,
                "c_ctx": "context" in sigs, "c_struct": w["i"] in in_struct, "len": len(w["text"]), "cap": w["text"][:1].isupper(),
                "digit": any(ch.isdigit() for ch in w["text"]), "known": res.known(analysis.core(w["text"])) if analysis.core(w["text"]) else True,
            })
        per_word.append({"page": rec["key"], "missed_words": missed, "gt_words": len(aligned_gt[rec["key"]].split())})

    words = [w for w in per_word if "error" in w]
    gt_words = sum(w["gt_words"] for w in per_word if "gt_words" in w)
    missed_total = sum(w["missed_words"] for w in per_word if "missed_words" in w)
    n_err = sum(w["error"] for w in words)

    def evaluate(flagged: list[bool]) -> dict:
        tp = sum(1 for w, f in zip(words, flagged) if f and w["error"])
        fl = sum(flagged)
        resid = n_err - tp + missed_total
        return {"flag_rate": fl / len(words), "recall": tp / max(1, n_err), "precision": tp / max(1, fl), "residual_wer": resid / max(1, gt_words), "words_to_check": fl}

    sel = {"pipeline_engine": eng, "words": len(words), "error_words": n_err, "missed_gt_words": missed_total, "gt_words": gt_words,
           "raw_wer_body": (n_err + missed_total) / max(1, gt_words)}
    sel["detector_default"] = evaluate([w["score"] >= analysis.Thresholds().yellow or w["c_struct"] for w in words])
    sel["detector_words_only"] = evaluate([w["score"] >= analysis.Thresholds().yellow for w in words])
    sel["structure_only"] = evaluate([w["c_struct"] for w in words])
    sel["detector_red_only"] = evaluate([w["score"] >= analysis.Thresholds().red for w in words])
    sel["confidence_only_below_80"] = evaluate([w["conf"] < 80 for w in words])
    sel["confidence_only_below_90"] = evaluate([w["conf"] < 90 for w in words])
    sel["lexicon_only"] = evaluate([w["c_lex"] for w in words])
    sel["detector_without_context"] = evaluate([(w["score"] >= analysis.Thresholds().yellow and not (w["c_ctx"] and not (w["c_conf"] or w["c_lex"] or w["c_pat"]))) or w["c_struct"] for w in words])
    sweep = []
    for t in (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.45, 0.55, 0.7):
        sweep.append({"threshold": t, **evaluate([w["score"] >= t or w["c_struct"] for w in words])})
    sel["threshold_sweep"] = sweep
    cats = defaultdict(list)
    for i, w in enumerate(words):
        cats[w["category"]].append(i)
    sel["by_category_default"] = {}
    for c, idxs in cats.items():
        e = sum(words[i]["error"] for i in idxs)
        fl = [words[i]["score"] >= analysis.Thresholds().yellow or words[i]["c_struct"] for i in idxs]
        tp = sum(1 for i, f in zip(idxs, fl) if f and words[i]["error"])
        sel["by_category_default"][c] = {"words": len(idxs), "errors": e, "flag_rate": sum(fl) / len(idxs), "recall": tp / max(1, e)}

    # learned weighting, leave-one-book-out
    try:
        from sklearn.linear_model import LogisticRegression

        def feats(w):
            return [w["conf"] / 100, float(w["c_lex"]), float(w["c_pat"]), float(w["c_ctx"]), float(w["c_struct"]), min(w["len"], 15) / 15, float(w["cap"]), float(w["digit"]), float(not w["known"])]

        books = sorted({w["book"] for w in words})
        probs = [0.0] * len(words)
        for b in books:
            tr = [i for i, w in enumerate(words) if w["book"] != b]
            te = [i for i, w in enumerate(words) if w["book"] == b]
            if not te or len({words[i]["error"] for i in tr}) < 2:
                continue
            m = LogisticRegression(max_iter=2000, class_weight="balanced").fit([feats(words[i]) for i in tr], [words[i]["error"] for i in tr])
            for i, p in zip(te, m.predict_proba([feats(words[i]) for i in te])[:, 1]):
                probs[i] = float(p)
        lsweep = []
        for t in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8):
            lsweep.append({"threshold": t, **evaluate([p >= t for p in probs])})
        sel["learned_leave_one_book_out"] = lsweep
        sel["learned_auc"] = auc(probs, [w["error"] for w in words])
        sel["detector_auc"] = auc([w["score"] + (0.5 if w["c_struct"] else 0) for w in words], [w["error"] for w in words])
        full = LogisticRegression(max_iter=2000, class_weight="balanced").fit([feats(w) for w in words], [w["error"] for w in words])
        sel["learned_coefficients"] = dict(zip(["conf", "lexicon", "pattern", "context", "structure", "length", "capitalised", "digit", "unknown"], [round(float(c), 3) for c in full.coef_[0]]))
    except ImportError:
        sel["learned_leave_one_book_out"] = "scikit-learn not installed"
    summary["selective_proofreading"] = sel

    (args.work / "results.json").write_text(json.dumps({"summary": summary, "pages": pages}, indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
