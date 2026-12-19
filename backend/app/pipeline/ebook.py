"""Ebook generation from assembled blocks: EPUB 3, single-file HTML and plain text."""
from __future__ import annotations

import html
import re
import textwrap
import uuid
from pathlib import Path

from ebooklib import epub

from ..models import DigProject
from .formatting import Block

CSS = """
body { font-family: Georgia, 'Times New Roman', serif; line-height: 1.5; margin: 0 5%; }
h1, h2 { text-align: center; font-weight: normal; margin: 2em 0 1em; }
h1 { font-size: 1.8em; } h2 { font-size: 1.35em; }
hr.break { border: 0; text-align: center; margin: 1.5em 0; } hr.break:after { content: '*   *   *'; }
p { text-indent: 1.5em; margin: 0; text-align: justify; }
p.first, h2 + p { text-indent: 0; }
.verse { margin: 1em 2em; white-space: pre-line; text-indent: 0; }
.footnotes { border-top: 1px solid #999; margin-top: 2em; font-size: 0.9em; }
.footnotes p { text-indent: 0; margin: 0.4em 0; }
.sc { font-variant: small-caps; }
table { border-collapse: collapse; margin: 1em auto; font-size: 0.9em; }
td { padding: 0.1em 0.6em; vertical-align: top; }
.illustration { text-align: center; font-style: italic; margin: 1.5em 0; text-indent: 0; }
.titlepage { text-align: center; margin-top: 20%; }
.credits { font-size: 0.85em; margin-top: 3em; text-indent: 0; text-align: center; }
"""


def inline(s: str) -> str:
    """Escape, then turn the allowed light markup back into HTML."""
    e = html.escape(s, quote=False)
    e = re.sub(r"&lt;(/?)(i|b)&gt;", r"<\1\2>", e)
    e = e.replace("&lt;sc&gt;", '<span class="sc">').replace("&lt;/sc&gt;", "</span>")
    return e


def plain_inline(s: str) -> str:
    s = re.sub(r"</?i>", "_", s)
    s = re.sub(r"</?b>", "=", s)
    return re.sub(r"</?sc>", "", s)


def _table_html(text: str) -> str:
    rows = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        cells = [c.strip() for c in (line.split("|") if "|" in line else re.split(r"\s{2,}", line.strip()))]
        rows.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells) + "</tr>")
    return "<table>" + "".join(rows) + "</table>"


def _link_marker(t: str, label: str, ci: int, n_i: int) -> str:
    """Link the first footnote marker for `label` in paragraph HTML `t` to its note."""
    if not label:
        return t
    link = f"<a href='#fn{ci}-{n_i}' id='fr{ci}-{n_i}'><sup>{html.escape(label)}</sup></a>"
    lab = re.escape(label)
    if label in ("*", "†", "‡", "§"):
        pattern = rf"(?<=\w)\s?{lab}"
    elif label.isdigit():
        pattern = rf"\[{lab}\]|(?<=[a-z.,;])\s?{lab}(?=[\s.,;:]|$)"
    else:
        pattern = rf"\[{lab}\]"
    return re.sub(pattern, link, t, count=1)


def chapters_from_blocks(blocks: list[Block]) -> list[dict]:
    """Group blocks into chapters at headings; footnotes become chapter endnotes."""
    chapters: list[dict] = [{"title": None, "blocks": [], "notes": []}]
    for b in blocks:
        if b.kind == "heading":
            if chapters[-1]["blocks"] or chapters[-1]["title"]:
                chapters.append({"title": b.text, "blocks": [], "notes": []})
            else:
                chapters[-1]["title"] = b.text
        elif b.kind == "footnote":
            chapters[-1]["notes"].append(b)
        else:
            chapters[-1]["blocks"].append(b)
    if chapters[0]["title"] is None:
        chapters[0]["title"] = "Opening" if len(chapters) > 1 else "Text"
    return [c for c in chapters if c["blocks"] or c["notes"]]


def chapter_html(ch: dict, ci: int) -> str:
    parts = [f"<h2 id='ch{ci}'>{inline(ch['title'])}</h2>"]
    first = True
    for b in ch["blocks"]:
        if b.kind == "para":
            t = inline(b.text)
            for n_i, n in enumerate(ch["notes"]):
                t = _link_marker(t, n.meta.get("label", ""), ci, n_i)
            parts.append(f"<p{' class=\"first\"' if first else ''}>{t}</p>")
            first = False
        elif b.kind == "verse":
            parts.append(f"<p class='verse'>{inline(b.text)}</p>")
        elif b.kind == "table":
            parts.append(_table_html(b.text))
        elif b.kind == "illustration":
            parts.append(f"<p class='illustration'>[Illustration{': ' + inline(b.text) if b.text else ''}]</p>")
        elif b.kind == "break":
            parts.append("<hr class='break'/>")
            first = True
    if ch["notes"]:
        parts.append("<div class='footnotes'>")
        for n_i, n in enumerate(ch["notes"]):
            lab = html.escape(n.meta.get("label", str(n_i + 1)))
            parts.append(f"<p id='fn{ci}-{n_i}'><a href='#fr{ci}-{n_i}'>{lab}</a> {inline(n.text)}</p>")
        parts.append("</div>")
    return "\n".join(parts)


def build_outputs(project: DigProject, blocks: list[Block], out_dir: Path, version: int, credits: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    chapters = chapters_from_blocks(blocks)
    title = project.title
    author = project.author_name or "Anonymous"
    base = f"{re.sub(r'[^A-Za-z0-9]+', '_', title)[:50].strip('_') or 'book'}-v{version}"

    # ---- EPUB 3
    book = epub.EpubBook()
    book.set_identifier(f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'pgr-project-{project.id}-v{version}')}")
    book.set_title(title)
    book.set_language(project.language or "en")
    book.add_author(author)
    css = epub.EpubItem(uid="style", file_name="style/book.css", media_type="text/css", content=CSS)
    book.add_item(css)
    titlepage = epub.EpubHtml(title="Title page", file_name="title.xhtml", lang=project.language or "en")
    titlepage.content = f"<div class='titlepage'><h1>{html.escape(title)}</h1><p class='first'>{html.escape(author)}</p><p class='credits'>{html.escape(credits)}</p></div>"
    titlepage.add_item(css)
    book.add_item(titlepage)
    items = [titlepage]
    for ci, ch in enumerate(chapters):
        it = epub.EpubHtml(title=ch["title"], file_name=f"chapter-{ci + 1:03d}.xhtml", lang=project.language or "en")
        it.content = chapter_html(ch, ci)
        it.add_item(css)
        book.add_item(it)
        items.append(it)
    book.toc = [epub.Link(it.file_name, it.title, f"toc{i}") for i, it in enumerate(items)]
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", *items]
    epub_path = out_dir / f"{base}.epub"
    epub.write_epub(str(epub_path), book)

    # ---- HTML
    body = "\n".join(f"<section>{chapter_html(ch, ci)}</section>" for ci, ch in enumerate(chapters))
    toc = "".join(f"<li><a href='#ch{ci}'>{inline(ch['title'])}</a></li>" for ci, ch in enumerate(chapters))
    html_doc = f"""<!DOCTYPE html><html lang="{project.language or 'en'}"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><style>{CSS} body{{max-width:38em;margin:auto;padding:1em}}</style></head>
<body><div class="titlepage"><h1>{html.escape(title)}</h1><p class="first">{html.escape(author)}</p></div>
<nav><h2>Contents</h2><ol>{toc}</ol></nav>{body}<p class="credits">{html.escape(credits)}</p></body></html>"""
    html_path = out_dir / f"{base}.html"
    html_path.write_text(html_doc, encoding="utf-8")

    # ---- Plain text
    lines = [title.upper(), "", f"by {author}", "", ""]
    for ch in chapters:
        lines += ["", "", ch["title"].upper(), ""]
        for b in ch["blocks"]:
            if b.kind == "para":
                lines += textwrap.wrap(plain_inline(b.text), 72) + [""]
            elif b.kind == "verse":
                lines += ["    " + l.strip() for l in plain_inline(b.text).split("\n")] + [""]
            elif b.kind == "table":
                lines += [plain_inline(b.text), ""]
            elif b.kind == "illustration":
                lines += [f"[Illustration{': ' + b.text if b.text else ''}]", ""]
            elif b.kind == "break":
                lines += ["                *       *       *", ""]
        for n in ch["notes"]:
            lines += textwrap.wrap(f"[Footnote {n.meta.get('label', '')}: {plain_inline(n.text)}]", 72) + [""]
    lines += ["", credits]
    txt_path = out_dir / f"{base}.txt"
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "epub": str(epub_path),
        "html": str(html_path),
        "txt": str(txt_path),
        "toc": [{"title": c["title"], "chapter": i} for i, c in enumerate(chapters)],
    }
