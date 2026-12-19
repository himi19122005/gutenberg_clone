"""Align OCR output of one scanned page with the proofread Project Gutenberg text of the book.

The PG HTML is a human-corrected transcription of the same edition. It differs from the
page in known ways: running headers and page numbers are removed, end-of-line hyphens
are rejoined, footnotes may be moved, and transcribers occasionally fix printer's errors.
We therefore (1) locate the page inside the book text with word 4-gram anchors,
(2) trim the window with a word-level alignment, and (3) report what could not be
aligned separately instead of hiding it.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from lxml import html as lhtml
from rapidfuzz.distance import Levenshtein

QUOTE_MAP = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "—": "--", "–": "-", "ſ": "s", "\u00ad": "", "\u00a0": " "})


def normalise(s: str) -> str:
    s = unicodedata.normalize("NFC", s).translate(QUOTE_MAP)
    s = s.replace("æ", "ae").replace("œ", "oe").replace("Æ", "Ae").replace("Œ", "Oe")
    return s


def gt_text_from_html(raw: bytes) -> str:
    doc = lhtml.fromstring(raw)
    for bad in doc.xpath("//script|//style|//*[contains(@class,'pagenum')]|//*[@id='pg-header']|//*[@id='pg-footer']|//*[contains(@class,'pg-boilerplate')]"):
        bad.drop_tree()
    for br in doc.iter("br"):
        br.tail = "\n" + (br.tail or "")
    body = doc.find(".//body")
    text = (body if body is not None else doc).text_content()
    a = re.search(r"\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*", text, re.I)
    if a:
        text = text[a.end():]
    b = re.search(r"\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG EBOOK", text, re.I)
    if b:
        text = text[: b.start()]
    return normalise(text)


def ocr_text_for_eval(page_text: str) -> str:
    t = normalise(page_text)
    t = re.sub(r"(\w)-\n(\w)", r"\1\2", t)  # rejoin end-of-line hyphenation, as PG does
    return t


WORD = re.compile(r"[\w']+|[^\w\s]")


def tokens_with_spans(s: str) -> list[tuple[str, int, int]]:
    return [(m.group(0), m.start(), m.end()) for m in WORD.finditer(s)]


def alpha_words(toks: list[tuple[str, int, int]]) -> list[tuple[int, str]]:
    return [(i, t.lower()) for i, (t, _a, _b) in enumerate(toks) if t[0].isalnum()]


@dataclass
class Alignment:
    ok: bool
    gt_page: str
    ocr: str
    anchors: int
    reason: str | None = None


def locate(ocr_text: str, gt_text: str, gt_toks=None, gt_index=None) -> Alignment:
    o_toks = tokens_with_spans(ocr_text)
    o_words = alpha_words(o_toks)
    if gt_toks is None:
        gt_toks = tokens_with_spans(gt_text)
    g_words = alpha_words(gt_toks)
    if gt_index is None:
        gt_index = build_index(g_words)
    offsets = Counter()
    anchors = 0
    for k in range(len(o_words) - 3):
        key = tuple(w for _, w in o_words[k : k + 4])
        for pos in gt_index.get(key, [])[:20]:
            offsets[(pos - k) // 25] += 1
            anchors += 1
    if not offsets or anchors < 3:
        return Alignment(False, "", ocr_text, anchors, "no anchors: page text not found in the book (illustration, table or very poor OCR)")
    bucket, votes = offsets.most_common(1)[0]
    if votes < 3:
        return Alignment(False, "", ocr_text, anchors, "too few consistent anchors")
    start_word = max(0, bucket * 25 - 40)
    end_word = min(len(g_words) - 1, bucket * 25 + len(o_words) + 80)
    win = g_words[start_word : end_word + 1]
    # word-level alignment to trim the window to the page
    ow = [w for _, w in o_words]
    gw = [w for _, w in win]
    ops = Levenshtein.opcodes(ow, gw)
    # Trim to the first and last *runs* of matching words. A lone common word ("the") matching
    # far outside the page would otherwise drag extra ground-truth text into the window.
    first = last = None
    eq = [op for op in ops if op.tag == "equal"]
    solid = [op for op in eq if op.dest_end - op.dest_start >= 3] or eq
    if solid:
        first = solid[0].dest_start
        last = solid[-1].dest_end - 1
        # extend back over shorter matches that sit right next to the solid run in the OCR order
        for op in eq:
            if op.dest_end <= first and solid[0].src_start - op.src_end <= 2 and first - op.dest_end <= 2:
                first = op.dest_start
        for op in reversed(eq):
            if op.dest_start > last and op.src_start - solid[-1].src_end <= 2 and op.dest_start - last <= 3:
                last = op.dest_end - 1
    if first is None:
        return Alignment(False, "", ocr_text, anchors, "alignment found no common words")
    g_first_tok = win[first][0]
    g_last_tok = win[last][0]
    # include punctuation tokens directly after the last word
    j = g_last_tok
    while j + 1 < len(gt_toks) and not gt_toks[j + 1][0][0].isalnum() and j + 1 - g_last_tok <= 3:
        j += 1
    gt_page = gt_text[gt_toks[g_first_tok][1] : gt_toks[j][2]]
    return Alignment(True, gt_page, ocr_text, anchors)


def build_index(g_words):
    idx: dict[tuple, list[int]] = {}
    for k in range(len(g_words) - 3):
        idx.setdefault(tuple(w for _, w in g_words[k : k + 4]), []).append(k)
    return idx


def squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def cer(hyp: str, ref: str) -> float:
    h, r = squash(hyp), squash(ref)
    return Levenshtein.distance(h, r) / max(1, len(r))


def wer(hyp: str, ref: str) -> float:
    h = [t for t, *_ in tokens_with_spans(squash(hyp))]
    r = [t for t, *_ in tokens_with_spans(squash(ref))]
    return Levenshtein.distance(h, r) / max(1, len(r))


def word_error_labels(ocr_words: list[str], gt_page: str) -> tuple[list[bool], int]:
    """For each OCR word (as segmented by the engine) say whether it differs from the truth.

    Returns (labels, missed) where missed counts ground-truth words with no OCR counterpart.
    Words are compared after quote/dash normalisation; a hyphenated word split over two
    lines counts as correct when the joined form matches.
    """
    gt = [normalise(t) for t in squash(gt_page).split(" ") if t]
    ow = [normalise(w) for w in ocr_words]
    ops = Levenshtein.opcodes(ow, gt)
    labels = [True] * len(ow)  # True = error
    missed = 0
    for op in ops:
        if op.tag == "equal":
            for i in range(op.src_start, op.src_end):
                labels[i] = False
        elif op.tag == "delete":
            pass  # extra OCR words stay errors (headers, noise)
        elif op.tag == "insert":
            missed += op.dest_end - op.dest_start
    # hyphen rejoin: "pro-" + "duce" == "produce"
    gt_set = set(gt)
    for i in range(len(ow) - 1):
        if labels[i] and ow[i].endswith("-"):
            joined = ow[i][:-1] + ow[i + 1]
            if joined in gt_set:
                labels[i] = labels[i + 1] = False
    return labels, missed
