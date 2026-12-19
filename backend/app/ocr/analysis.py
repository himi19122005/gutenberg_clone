"""Selective proofreading: find the words and passages that need a human.

Independent signals are computed per word and per line, then combined into a review
priority. The output never changes the text: suggestions are attached to flags and a
volunteer decides.

Signals
  A. confidence  - OCR engine confidence for the word
  B. lexicon     - word not found in the lexicon (PG-corpus words + Hunspell), plus
                   character patterns typical of OCR mistakes (digits inside words,
                   'rn'/'m' style confusions, stray symbols, mixed case)
  C. context     - a word bigram model built from PG texts: a known word whose
                   OCR-confusable neighbour fits the context far better is suspicious
                   ("bread arid butter"); an optional local LLM (Ollama) reviews only
                   the passages the cheap signals already doubt
  D. structure   - broken sentences, unbalanced quotes, duplicated lines, garbage
                   lines, running headers/page numbers, footnote markers without notes,
                   hyphenation at line ends, suspicious line breaks
  E. image       - every word keeps its box on the original scan, so the UI can show
                   exactly where to look

Severity: red (strong indication), yellow (uncertain, please verify). Words with
neither are "green": no significant problem detected, which is not a guarantee.
"""
from __future__ import annotations

import functools
import gzip
import math
import pickle
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..config import get_settings
from .engines import OcrOutput, OcrWord

# ---------------------------------------------------------------- lexicon & language model

WORD_RX = re.compile(r"^[\W_]*(.*?)[\W_]*$", re.S)
ABBREV = re.compile(r"^(?:[A-Za-z]{1,3}\.){1,3}[A-Za-z]{0,3}$|^&c$")  # i.e. e.g. viz. &c
LETTERS = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿſæœÆŒ]")


class LanguageResources:
    def __init__(self, model: dict | None, hunspell_words: set[str]):
        self.model = model or {"unigrams": {}, "bigrams": {}, "case_forms": {}, "tokens": 0}
        self.uni: dict[str, int] = self.model["unigrams"]
        self.bi: dict[tuple[str, str], int] = self.model["bigrams"]
        self.total = max(1, self.model.get("tokens", 0) or sum(self.uni.values()) or 1)
        self.hun = hunspell_words
        self.vocab = len(self.uni) + 1

    def known(self, w: str) -> bool:
        lw = w.lower().replace("’", "'")
        if lw in self.uni and self.uni[lw] >= 2:
            return True
        if lw in self.hun or w in self.hun:
            return True
        # simple morphology the corpus may not hold: plural/possessive/past forms
        for suf in ("'s", "s", "es", "ed", "ing", "ly"):
            if lw.endswith(suf) and len(lw) > len(suf) + 2:
                stem = lw[: -len(suf)]
                if self.uni.get(stem, 0) >= 3 or stem in self.hun:
                    return True
        return False

    def freq(self, w: str) -> int:
        return self.uni.get(w.lower(), 0)

    def p_bigram(self, a: str, b: str) -> float:
        """Absolute-discounting bigram probability with unigram backoff."""
        a, b = a.lower(), b.lower()
        ca = self.uni.get(a, 0)
        pb = (self.uni.get(b, 0) + 0.5) / (self.total + 0.5 * self.vocab)
        if ca == 0:
            return pb
        cab = self.bi.get((a, b), 0)
        d = 0.75
        return max(cab - d, 0) / ca + (d * 50 / ca) * pb  # 50 ~ avg distinct continuations, a fixed approximation


@functools.lru_cache(maxsize=4)
def load_resources(lang: str = "en") -> LanguageResources:
    s = get_settings()
    model = None
    path = s.lexicon_path or (s.data_dir / "lexicon.pkl.gz")
    if Path(path).exists():
        with gzip.open(path, "rb") as fh:
            model = pickle.load(fh)
    return LanguageResources(model, _hunspell_words(lang))


def _hunspell_words(lang: str) -> set[str]:
    """Expand Hunspell dictionaries (en_US + en_GB) with `unmunch` when available, else stems only."""
    words: set[str] = set()
    dics = {"en": ["en_US", "en_GB"], "fr": ["fr_FR", "fr"], "de": ["de_DE"]}.get(lang, [])
    for d in dics:
        dic = Path(f"/usr/share/hunspell/{d}.dic")
        aff = Path(f"/usr/share/hunspell/{d}.aff")
        if not dic.exists():
            continue
        try:
            out = subprocess.run(["unmunch", str(dic), str(aff)], capture_output=True, timeout=120).stdout.decode("utf-8", "ignore")
            lines = out.splitlines()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            lines = [l.split("/")[0] for l in dic.read_text(errors="ignore").splitlines()[1:]]
        for l in lines:
            l = l.strip()
            if l:
                words.add(l)
                words.add(l.lower())
    return words


# ---------------------------------------------------------------- signals

# Common OCR confusions (applied in both directions) used to generate candidates.
CONFUSIONS = [
    ("rn", "m"), ("m", "rn"), ("cl", "d"), ("d", "cl"), ("li", "h"), ("h", "li"), ("ii", "u"), ("u", "ii"),
    ("vv", "w"), ("w", "vv"), ("c", "e"), ("e", "c"), ("o", "a"), ("a", "o"), ("n", "u"), ("u", "n"),
    ("l", "I"), ("I", "l"), ("1", "l"), ("l", "1"), ("0", "o"), ("o", "0"), ("5", "s"), ("f", "t"), ("t", "f"),
    ("b", "h"), ("h", "b"), ("ri", "n"), ("n", "ri"), ("fi", "f"), ("tl", "d"), ("ſ", "s"), ("f", "s"),
    ("arid", "and"), ("tbe", "the"), ("tlie", "the"), ("aud", "and"), ("bad", "had"), ("bis", "his"), ("lie", "he"),
]
SUSPICIOUS_PATTERNS = [
    (re.compile(r"[A-Za-z][0-9]|[0-9][A-Za-z]"), "mixes letters and digits", 0.45),
    (re.compile(r"[^\w'’\-.,;:!?\"“”‘()\[\]&ſæœ—–]"), "unusual symbol", 0.35),
    (re.compile(r"(.)\1\1"), "the same letter three times", 0.3),
    (re.compile(r"^[^A-Za-z0-9]{2,}$"), "punctuation only", 0.25),
    (re.compile(r"[a-z]{2,}[.,;:][a-z]{2,}"), "punctuation inside a word", 0.4),
]


QUOTE_LOOKALIKE = re.compile(r"[¢©€®™]")
MIXED_CASE = re.compile(r"[a-z][A-Z]")
NAME_PREFIX = re.compile(r"^(Mac|Mc|O'|D'|De|Di|Du|La|Le|Van|Von|St)[A-Z]")


def run_together(c: str, res: "LanguageResources") -> str | None:
    """'asif' -> 'as if': a rare word that splits into two common ones."""
    if len(c) < 4 or not c.isalpha() or res.freq(c) >= 5:
        return None
    best = None
    for k in range(2, len(c) - 1):
        a, b = c[:k], c[k:]
        fa, fb = res.freq(a), res.freq(b)
        short_ok = {"a", "i", "as", "an", "at", "be", "by", "do", "he", "if", "in", "is", "it", "me", "my", "no", "of", "on", "or", "so", "to", "up", "we"}
        if (len(a) < 3 and a.lower() not in short_ok) or (len(b) < 3 and b.lower() not in short_ok):
            continue
        if c[:1].isupper() and len(a) < 4:
            continue  # names: "Dandie" is not "Dan die"
        if fa >= 300 and fb >= 300:
            score = min(fa, fb)
            if best is None or score > best[0]:
                best = (score, f"{a} {b}")
    return best[1] if best else None


@dataclass
class WordFlag:
    word_index: int
    reasons: list[dict] = field(default_factory=list)
    suggestion: str | None = None

    def add(self, signal: str, message: str, weight: float) -> None:
        self.reasons.append({"signal": signal, "message": message, "weight": round(weight, 3)})

    @property
    def score(self) -> float:
        # Noisy-OR: independent signals reinforce each other but never exceed 1.
        p = 1.0
        for r in self.reasons:
            p *= 1 - min(0.99, r["weight"])
        return 1 - p


@dataclass
class Thresholds:
    conf_red: float = 50.0
    conf_yellow: float = 90.0
    red: float = 0.70
    yellow: float = 0.30
    # Weights for the confidence signal (calibrated in eval/; see docs/OCR_EVALUATION.md)
    w_conf_red: float = 0.65
    w_conf_yellow: float = 0.30
    w_unknown: float = 0.55
    w_unknown_name: float = 0.25
    w_context: float = 0.45


def core(token: str) -> str:
    m = WORD_RX.match(token)
    return m.group(1) if m else token


def _candidates(w: str, res: LanguageResources) -> list[str]:
    out = set()
    for a, b in CONFUSIONS:
        start = 0
        while True:
            i = w.find(a, start)
            if i < 0:
                break
            c = w[:i] + b + w[i + len(a) :]
            if c != w and res.known(c):
                out.add(c)
            start = i + 1
    if not out and 3 <= len(w) <= 20 and w.isalpha():
        # fall back to every word one edit away (SymSpell-style), keeping only well-attested words
        lw = w.lower()
        letters = "abcdefghijklmnopqrstuvwxyz"
        splits = [(lw[:i], lw[i:]) for i in range(len(lw) + 1)]
        edits = {a + b[1:] for a, b in splits if b}
        edits |= {a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1}
        edits |= {a + c + b[1:] for a, b in splits if b for c in letters}
        edits |= {a + c + b for a, b in splits for c in letters}
        out = {_match_case(e, w) for e in edits if e != lw and res.freq(e) >= 50}
    return sorted(out, key=lambda c: -res.freq(c))[:5]


def analyse_words(ocr: OcrOutput, res: LanguageResources, th: Thresholds | None = None, historical: bool = True) -> dict[int, WordFlag]:
    th = th or Thresholds()
    flags: dict[int, WordFlag] = {}
    words = ocr.words
    cores = [core(w.text) for w in words]

    def flag(i: int) -> WordFlag:
        if i not in flags:
            flags[i] = WordFlag(word_index=i)
        return flags[i]

    line_start = set()
    prev_line = None
    for w in words:
        key = (w.block, w.par, w.line)
        if key != prev_line:
            line_start.add(w.i)
        prev_line = key

    for idx, w in enumerate(words):
        c = cores[idx]
        # A. confidence
        if w.conf < th.conf_red:
            flag(idx).add("confidence", f"The OCR engine was not confident about this word ({w.conf:.0f}%).", th.w_conf_red)
        elif w.conf < th.conf_yellow:
            flag(idx).add("confidence", f"The OCR engine was only partly confident ({w.conf:.0f}%).", th.w_conf_yellow)
        if QUOTE_LOOKALIKE.search(w.text) and LETTERS.search(w.text):
            flag(idx).add("pattern", "A symbol touches this word. OCR often reads an opening quote mark (‘) as ¢ or ©.", 0.6)
        if c.isdigit() and len(c) == 1 and 0 < idx < len(words) - 1:
            pw, nw = cores[idx - 1], cores[idx + 1]
            if pw and nw and pw.isalpha() and nw.isalpha() and nw[:1].islower():
                flag(idx).add("pattern", "A single digit among words. OCR often reads ‘I’ or ‘a’ as a digit.", 0.5)
        if not c or not LETTERS.search(c):
            if re.search(r"[^\w\s'’\-.,;:!?\"“”‘()\[\]&*†‡§¶—–]", w.text):
                flag(idx).add("pattern", "Unusual characters that are often OCR noise.", 0.35)
            continue
        # B. lexicon and character patterns
        for rx, msg, weight in SUSPICIOUS_PATTERNS:
            if rx.search(c):
                flag(idx).add("pattern", f"Looks unusual: {msg}.", weight)
        if MIXED_CASE.search(c) and not NAME_PREFIX.match(c) and not c.isupper():
            flag(idx).add("pattern", "Looks unusual: capital letters mixed into a word.", 0.3)
        split = run_together(c, res)
        if split:
            f = flag(idx)
            f.add("lexicon", f"Looks like two words run together (“{split}”).", 0.45)
            f.suggestion = split
        hyphen_joined = None
        if w.text.endswith("-") and idx + 1 < len(words) and (idx + 1) in line_start:
            hyphen_joined = c + cores[idx + 1]
        parts = [p for p in re.split(r"[-—–]", c) if p]
        unknown_parts = [p for p in parts if LETTERS.search(p) and not res.known(p) and not p.isupper() and not ABBREV.match(p)]
        if w.text.endswith("-") and idx == len(words) - 1:
            unknown_parts = []  # word continues on the next page
        if hyphen_joined and res.known(hyphen_joined.replace("-", "")):
            unknown_parts = []
        if idx in line_start and idx > 0 and words[idx - 1].text.endswith("-"):
            joined = cores[idx - 1] + c
            if res.known(joined.replace("-", "")):
                unknown_parts = []
        if unknown_parts and len(c) > 1:
            is_capitalised = c[:1].isupper() and c[1:].islower()
            sentence_start = idx == 0 or words[idx - 1].text.endswith((".", "!", "?", "”", '"'))
            if is_capitalised and not sentence_start:
                flag(idx).add("lexicon", "Not in the dictionary; possibly a name, please check spelling against the scan.", th.w_unknown_name)
            else:
                sugg = _candidates(c, res)
                msg = "Not in the dictionary."
                if historical:
                    msg += " Old spellings are often correct, so compare with the scan."
                f = flag(idx)
                f.add("lexicon", msg, th.w_unknown)
                if sugg:
                    f.suggestion = _match_case(sugg[0], c)
        # C. context: known word, but a confusable alternative fits much better
        elif len(c) >= 2 and c.lower() not in ("i", "a") and not w.text.endswith("-") and not (idx in line_start and idx > 0 and words[idx - 1].text.endswith("-")):
            prev_w = cores[idx - 1] if idx > 0 else None
            next_w = cores[idx + 1] if idx + 1 < len(words) else None
            if prev_w and next_w:
                cands = _candidates(c, res)
                if cands:
                    base = res.p_bigram(prev_w, c) * res.p_bigram(c, next_w)
                    best = max(cands, key=lambda x: res.p_bigram(prev_w, x) * res.p_bigram(x, next_w))
                    alt = res.p_bigram(prev_w, best) * res.p_bigram(best, next_w)
                    if base > 0 and alt / base > 80 and res.freq(best) > res.freq(c):
                        f = flag(idx)
                        f.add("context", f"“{best}” would fit this sentence much better than “{c}”.", th.w_context)
                        f.suggestion = _match_case(best, c)
    return flags


def _match_case(s: str, like: str) -> str:
    if like.isupper():
        return s.upper()
    if like[:1].isupper():
        return s[:1].upper() + s[1:]
    return s


# ---------------------------------------------------------------- structure


@dataclass
class StructureIssue:
    word_start: int
    word_end: int
    message: str
    severity: str  # red | yellow
    kind: str


def _lines(words: list[OcrWord]) -> list[list[OcrWord]]:
    lines: list[list[OcrWord]] = []
    prev = None
    for w in words:
        key = (w.block, w.par, w.line)
        if key != prev:
            lines.append([])
            prev = key
        lines[-1].append(w)
    return lines


PAGE_NUM_RX = re.compile(
    r"^[\[(]?(\d{1,4}|(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})|(?=[IVXLCDM]+$)M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3}))[\])]?$"
)
FOOTNOTE_MARK_RX = re.compile(r"[*†‡§¶]|\[\d+\]|(?<=[a-z])\d{1,2}(?=[\s.,;:]|$)")


def analyse_structure(ocr: OcrOutput) -> tuple[list[StructureIssue], dict]:
    words = ocr.words
    issues: list[StructureIssue] = []
    lines = _lines(words)
    info: dict = {"lines": len(lines), "header": None, "page_number": None}
    if not lines:
        return [StructureIssue(0, 0, "No text was recognised on this page. Is it blank, an illustration, or upside down?", "yellow", "empty")], info

    # Running header / page number: short first or last line, possibly with a number.
    for li in (0, len(lines) - 1):
        line = lines[li]
        txt = " ".join(w.text for w in line)
        nums = [w.text for w in line if PAGE_NUM_RX.match(w.text.strip(".,"))]
        if len(line) <= 8 and (nums or txt.isupper()):
            info["header" if li == 0 else "footer"] = txt
            if nums:
                info["page_number"] = nums[0].strip(".,[]()")
            issues.append(StructureIssue(line[0].i, line[-1].i, "Looks like a running header or page number; it is usually removed from the final book.", "yellow", "header"))

    texts = [" ".join(w.text for w in l) for l in lines]
    widths = [sum(w.box[2] for w in l) for l in lines]
    typical = sorted(widths)[len(widths) // 2] if widths else 0

    for li, line in enumerate(lines):
        t = texts[li]
        letters = sum(ch.isalpha() for ch in t)
        if len(t) >= 6 and letters / max(1, len(t)) < 0.45:
            issues.append(StructureIssue(line[0].i, line[-1].i, "This line is mostly symbols or digits; it may be OCR noise, a table, or a damaged part of the page.", "red" if letters / max(1, len(t)) < 0.2 else "yellow", "garbage"))
        if li > 0 and t == texts[li - 1] and len(t) > 10:
            issues.append(StructureIssue(line[0].i, line[-1].i, "This line repeats the previous line exactly. Is it duplicated?", "red", "duplicate"))
        # A full-width line followed by a line starting in lower case after terminal punctuation
        if 0 < li < len(lines) - 1 and line[0].block == lines[li + 1][0].block:
            nxt = texts[li + 1]
            if t.endswith((".", "?", "!")) and nxt[:1].islower() and widths[li] > 0.9 * typical and not t.endswith(("Mr.", "Mrs.", "Dr.", "St.", "etc.")):
                issues.append(StructureIssue(line[-1].i, lines[li + 1][0].i, "A sentence seems to end here but the next line continues in lower case. Check the punctuation.", "yellow", "punctuation"))

    # Paragraph-level checks
    paras: dict[tuple[int, int], list[OcrWord]] = {}
    for w in words:
        paras.setdefault((w.block, w.par), []).append(w)
    keys = list(paras)
    for k_i, key in enumerate(keys):
        pw = paras[key]
        ptext = " ".join(w.text for w in pw)
        dq = ptext.count('"')
        opens, closes = ptext.count("“"), ptext.count("”")
        # A quotation may run on into the next paragraph, so more opening than closing marks is
        # normal. A closing mark with no opening one, or an odd number of straight quotes, is not.
        if dq % 2 == 1 or closes > opens:
            marked = [w for w in pw if any(q in w.text for q in '"”')][:6]
            for w in marked:
                issues.append(StructureIssue(w.i, w.i, "Quotation marks in this paragraph don't balance. Check this quote mark against the scan (a quote can also continue from the previous paragraph).", "yellow", "quotes"))
        if ptext.count("(") != ptext.count(")"):
            for w in [w for w in pw if "(" in w.text or ")" in w.text][:6]:
                issues.append(StructureIssue(w.i, w.i, "Brackets in this paragraph don't balance. Check this bracket against the scan.", "yellow", "brackets"))
        # Broken sentence: paragraph ends without punctuation, next paragraph starts lower case
        if k_i + 1 < len(keys):
            nxt = paras[keys[k_i + 1]]
            if pw[-1].text[-1:].isalpha() and nxt[0].text[:1].islower() and len(pw) > 6:
                issues.append(StructureIssue(pw[-1].i, nxt[0].i, "A sentence seems to break across paragraphs. Is there a missing line or a wrong paragraph break?", "yellow", "broken_sentence"))
        # Duplicated sentence inside a paragraph
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", ptext) if len(s.strip()) > 25]
        seen = set()
        for s in sents:
            if s in seen:
                issues.append(StructureIssue(pw[0].i, pw[-1].i, "A sentence appears twice in this paragraph.", "red", "duplicate"))
                break
            seen.add(s)

    # Footnote markers without a footnote area
    marker_words = [w for w in words if re.search(r"[*†‡]", w.text) and len(w.text) > 1]
    if marker_words:
        bottom = max(w.box[1] for w in words)
        has_notes = any(w.box[1] > 0.8 * bottom and re.match(r"^[*†‡\d]", w.text) for w in words)
        if not has_notes:
            for w in marker_words[:5]:
                issues.append(StructureIssue(w.i, w.i, "Footnote marker, but no footnote was found on this page. Check the scan for a missing note.", "yellow", "footnote"))
    return issues, info


# ---------------------------------------------------------------- page-level combination


@dataclass
class PageAnalysis:
    flags: list[dict]
    word_scores: list[float]
    risk_score: float
    summary: dict


def analyse_page(ocr: OcrOutput, lang: str = "en", th: Thresholds | None = None, quality: dict | None = None, use_llm: bool = True) -> PageAnalysis:
    th = th or Thresholds()
    res = load_resources(lang if lang in ("en", "fr", "de") else "en")
    wflags = analyse_words(ocr, res, th)
    structure, info = analyse_structure(ocr)

    llm_notes = []
    if use_llm and get_settings().ollama_url:
        from .llm import review_passages

        llm_notes = review_passages(ocr, wflags)
        for note in llm_notes:
            f = wflags.setdefault(note["word_index"], WordFlag(word_index=note["word_index"]))
            f.add("llm", note["message"], 0.35)
            if note.get("suggestion") and not f.suggestion:
                f.suggestion = note["suggestion"]

    flags = []
    scores = [0.0] * len(ocr.words)
    # Merge adjacent flagged words into short spans so volunteers fix a phrase at once.
    for i, f in sorted(wflags.items()):
        s = f.score
        scores[i] = s
        if s < th.yellow:
            continue
        sev = "red" if s >= th.red else "yellow"
        w = ocr.words[i]
        flags.append({
            "kind": "word",
            "word_start": i,
            "word_end": i,
            "text": w.text,
            "box": w.box,
            "severity": sev,
            "score": round(s, 3),
            "reasons": f.reasons,
            "suggestion": f.suggestion,
        })
    header_words: list[list[int]] = []
    for st in structure:
        if st.kind == "header":
            # Running headers and page numbers are not errors: they are recorded for the
            # formatter, which removes them, and are not shown to volunteers.
            header_words.append([st.word_start, st.word_end])
            continue
        ws = ocr.words[st.word_start : st.word_end + 1] or ocr.words[:1]
        box = _union([w.box for w in ws]) if ws else None
        flags.append({
            "kind": "structure",
            "word_start": st.word_start,
            "word_end": st.word_end,
            "text": " ".join(w.text for w in ws)[:300],
            "box": box,
            "severity": st.severity,
            "score": 0.8 if st.severity == "red" else 0.45,
            "reasons": [{"signal": "structure", "message": st.message, "weight": 0.8 if st.severity == "red" else 0.45, "check": st.kind}],
            "suggestion": None,
        })
    n = max(1, len(ocr.words))
    red = sum(1 for f in flags if f["severity"] == "red")
    yellow = sum(1 for f in flags if f["severity"] == "yellow")
    damage = (quality or {}).get("damage_score", 0.0)
    mean_conf = ocr.mean_conf or 0
    risk = min(1.0, (red * 2 + yellow) / n * 4 + damage * 0.5 + max(0.0, (85 - mean_conf) / 100))
    info = {**info, "header_words": header_words}
    return PageAnalysis(
        flags=flags,
        word_scores=scores,
        risk_score=round(risk, 3),
        summary={"words": len(ocr.words), "red": red, "yellow": yellow, "green_words": len(ocr.words) - len({f['word_start'] for f in flags if f['kind'] == 'word'}), "mean_conf": round(mean_conf, 1), "structure": info, "llm_notes": len(llm_notes)},
    )


def _union(boxes: list[list[int]]) -> list[int]:
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return [x0, y0, x1 - x0, y1 - y0]


def char_offsets(ocr: OcrOutput) -> list[tuple[int, int]]:
    """Character span of each word inside ocr.text (as produced by words_to_text)."""
    spans = []
    pos = 0
    for w in ocr.words:
        i = ocr.text.find(w.text, pos)
        if i < 0:
            i = pos
        spans.append((i, i + len(w.text)))
        pos = i + len(w.text)
    return spans


def log_odds(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))
