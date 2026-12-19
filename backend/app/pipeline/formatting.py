"""Assemble proofread pages into a structured book and detect formatting.

The assembler never rewrites words. It only:
  * drops running headers and page numbers (lines the analyser marked as such),
  * rejoins words hyphenated across lines and pages when the joined word is known,
  * joins paragraphs that continue across a page break,
  * recognises headings, footnotes, poetry/verse blocks and table-like blocks.
Inline formatting uses the light markup that formatters can add during review
(Distributed Proofreaders conventions):
    <i>italic</i>  <b>bold</b>  <sc>small caps</sc>
    [Footnote 1: text]   [Illustration: caption]   /* verse */   /T table T/
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DigProject, Page, PageTextVersion
from ..ocr.analysis import load_resources

HEADING_RX = re.compile(
    r"^(CHAPTER|Chapter|BOOK|Book|PART|Part|ACT|Act|SCENE|Scene|CANTO|Canto|LETTER|Letter|PREFACE|Preface|INTRODUCTION|Introduction|CONTENTS|EPILOGUE|PROLOGUE|APPENDIX)\b.*$"
    r"|^[IVXLC]+\.?$"
)
FOOTNOTE_LINE_RX = re.compile(r"^\s*(\*|†|‡|§|\[\d+\]|\d{1,2}[.)]?)\s+\S")


@dataclass
class Block:
    kind: str  # heading | para | verse | footnote | table | illustration | break
    text: str
    level: int = 2
    page_seq: int | None = None
    meta: dict = field(default_factory=dict)


def _page_text(db: Session, page: Page) -> str:
    v = db.get(PageTextVersion, page.current_version_id) if page.current_version_id else None
    return v.text if v else ""


def _header_lines(db: Session, page: Page) -> set[str]:
    """Running header / page-number lines recorded by the analyser for this page."""
    info = ((page.quality or {}).get("analysis") or {}).get("structure") or {}
    return {t.strip() for t in (info.get("header"), info.get("footer")) if t}


def _sig(line: str) -> str:
    return re.sub(r"[\W\d_]+", "", line).upper()


def running_signatures(texts: list[str]) -> set[str]:
    """Lines that open (or close) at least three pages, ignoring page numbers: running heads/feet."""
    from collections import Counter

    cnt: Counter = Counter()
    for t in texts:
        lines = [l for l in t.split("\n") if l.strip()]
        for l in {*lines[:1], *lines[-1:]}:
            sg = _sig(l)
            if 3 <= len(sg) <= 80:
                cnt[sg] += 1
    return {sg for sg, n in cnt.items() if n >= 3}


def _is_running(line: str, sigs: set[str]) -> bool:
    from rapidfuzz import fuzz

    sg = _sig(line)
    if not sg:
        return bool(re.fullmatch(r"\s*[\divxlcIVXLC.\-—–\s]{1,8}\s*", line))  # bare page number
    return any(sg == x or (len(sg) >= 6 and fuzz.ratio(sg, x) >= 85) for x in sigs)


def split_page(text: str, headers: set[str], sigs: set[str] | None = None, first_page: bool = False) -> list[str]:
    """Paragraph strings for one page, with header/page-number lines removed."""
    lines = text.split("\n")
    nonblank = [i for i, l in enumerate(lines) if l.strip()]
    edge = set(nonblank[:2] + nonblank[-2:])
    kept = []
    for i, line in enumerate(lines):
        s = line.strip()
        if s and s in headers and (i <= 1 or i >= len(lines) - 2):
            continue
        if s and sigs is not None and i in edge and _is_running(s, sigs):
            if not (first_page and not re.search(r"\d", s) and _sig(s)):
                continue  # the opening page's title often repeats the running head: keep it there
        kept.append(line)
    paras = re.split(r"\n\s*\n", "\n".join(kept).strip())
    return [p for p in paras if p.strip()]


def _is_verse(p: str) -> bool:
    lines = [l for l in p.split("\n") if l.strip()]
    if p.strip().startswith("/*"):
        return True
    if len(lines) < 2:
        return False
    short = sum(1 for l in lines if len(l.strip()) < 55)
    caps = sum(1 for l in lines if l.strip()[:1].isupper())
    return short / len(lines) > 0.8 and caps / len(lines) > 0.7


def _is_table(p: str) -> bool:
    if p.strip().startswith("/T"):
        return True
    lines = [l for l in p.split("\n") if l.strip()]
    if len(lines) < 3:
        return False
    numeric = sum(1 for l in lines if len(re.findall(r"\d[\d,.]*", l)) >= 2)
    return numeric / len(lines) > 0.6


def assemble(db: Session, project: DigProject) -> list[Block]:
    res = load_resources((project.language or "en")[:2])
    pages = db.scalars(select(Page).where(Page.project_id == project.id).order_by(Page.seq)).all()
    blocks: list[Block] = []
    fn_counter = 0
    texts = {p.id: _page_text(db, p) for p in pages}
    sigs = running_signatures(list(texts.values()))
    first_text_page = next((p.id for p in pages if texts[p.id].strip()), None)
    for page in pages:
        text = texts[page.id]
        if not text.strip():
            continue
        paras = split_page(text, _header_lines(db, page), sigs, first_page=page.id == first_text_page)
        for k, p in enumerate(paras):
            raw = p.strip()
            # explicit markup from formatters
            m = re.match(r"^\[Footnote\s*([^:\]]*):\s*(.*)\]$", raw, re.S)
            if m:
                fn_counter += 1
                blocks.append(Block("footnote", m.group(2).strip(), page_seq=page.seq, meta={"label": m.group(1).strip() or str(fn_counter)}))
                continue
            m = re.match(r"^\[Illustration:?\s*(.*)\]$", raw, re.S)
            if m:
                blocks.append(Block("illustration", m.group(1).strip(), page_seq=page.seq))
                continue
            first_line = raw.split("\n")[0].strip()
            if re.fullmatch(r"[*·.\s]+", raw):
                # an ornament or a row of asterisks: a section break, not text
                if blocks and blocks[-1].kind != "break" and len(raw.replace(" ", "")) >= 3:
                    blocks.append(Block("break", "", page_seq=page.seq))
                continue
            if raw.startswith("# ") or (HEADING_RX.match(first_line) and len(raw) < 120 and raw.count("\n") <= 2) or _looks_like_title(raw, k, paras):
                blocks.append(Block("heading", re.sub(r"^#+\s*", "", raw).replace("\n", " — " if raw.count("\n") == 1 else " "), level=2, page_seq=page.seq))
                continue
            if k == len(paras) - 1 and FOOTNOTE_LINE_RX.match(raw) and len(paras) > 1:
                fn_counter += 1
                label = FOOTNOTE_LINE_RX.match(raw).group(1).strip(".)[]")
                body = re.sub(r"^\s*(\*|†|‡|§|\[\d+\]|\d{1,2}[.)]?)\s+", "", raw)
                blocks.append(Block("footnote", " ".join(body.split()), page_seq=page.seq, meta={"label": label}))
                continue
            if _is_table(raw):
                blocks.append(Block("table", raw.removeprefix("/T").removesuffix("T/").strip(), page_seq=page.seq))
                continue
            if _is_verse(raw):
                blocks.append(Block("verse", raw.removeprefix("/*").removesuffix("*/").strip("\n"), page_seq=page.seq))
                continue
            joined = _join_lines(raw, res)
            # A paragraph that continues after a page break, or after a gap OCR inserted inside the
            # page: the text before has no closing punctuation and this part starts in lower case.
            if blocks and blocks[-1].kind == "para" and not re.search(r"[.!?:;”\"')\]]$", blocks[-1].text) and joined[:1].islower():
                blocks[-1].text = _join_across(blocks[-1].text, joined, res)
                continue
            blocks.append(Block("para", joined, page_seq=page.seq))
    return blocks


def _looks_like_title(raw: str, k: int, paras: list[str]) -> bool:
    """A short stand-alone line in title case near the top of a page, followed by text."""
    if "\n" in raw.strip() or len(raw) > 60 or k > 2 or k == len(paras) - 1:
        return False
    if re.search(r"[.,;:!?]$", raw.strip()):
        return False
    words = re.findall(r"[A-Za-zÀ-ÿ']+", raw)
    if not words or len(words) > 8:
        return False
    small = {"a", "an", "the", "of", "and", "in", "on", "to", "at", "for", "with", "by", "or"}
    titled = sum(1 for w in words if w[:1].isupper() or w.lower() in small)
    return titled == len(words) and sum(1 for w in words if w[:1].isupper()) >= 1


def _join_lines(p: str, res) -> str:
    lines = [l.strip() for l in p.split("\n")]
    out = ""
    for line in lines:
        if not line:
            continue
        if out.endswith("-") and line[:1].isalpha():
            left = re.search(r"([A-Za-zÀ-ÿ]+)-$", out)
            right = re.match(r"([A-Za-zÀ-ÿ]+)", line)
            if left and right and res.known(left.group(1) + right.group(1)) and not res.known(left.group(1) + "-" + right.group(1)):
                out = out[:-1] + line
                continue
            out = out + line  # keep genuine hyphenated compounds
            continue
        out = f"{out} {line}" if out else line
    return out


def _join_across(prev: str, nxt: str, res) -> str:
    if prev.endswith("-"):
        return _join_lines(prev + "\n" + nxt, res)
    return prev + " " + nxt


def toc_from_blocks(blocks: list[Block]) -> list[dict]:
    return [{"title": b.text, "index": i} for i, b in enumerate(blocks) if b.kind == "heading"]


def detect_markup_stats(blocks: list[Block]) -> dict:
    allt = "\n".join(b.text for b in blocks)
    return {
        "headings": sum(1 for b in blocks if b.kind == "heading"),
        "paragraphs": sum(1 for b in blocks if b.kind == "para"),
        "verse_blocks": sum(1 for b in blocks if b.kind == "verse"),
        "footnotes": sum(1 for b in blocks if b.kind == "footnote"),
        "tables": sum(1 for b in blocks if b.kind == "table"),
        "illustrations": sum(1 for b in blocks if b.kind == "illustration"),
        "italic_spans": len(re.findall(r"<i>", allt)),
        "bold_spans": len(re.findall(r"<b>", allt)),
        "words": len(re.findall(r"\w+", allt)),
    }
