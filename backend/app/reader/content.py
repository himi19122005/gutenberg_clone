"""Turn a Project Gutenberg book file (EPUB, HTML or plain text) into a reading edition.

A reading edition is a normalised JSON document:
    {book_id, source: {kind, url}, toc: [{title, chapter, level}],
     chapters: [{index, title, html, words}], total_words}
built once per book and cached on disk. The reader front end renders it with its own
typography, so every format gets the same reading experience, bookmarks and search.

Files are fetched from a configured private mirror when one is set, otherwise from
gutenberg.org through the rate-limited client, and cached locally. The files are
public-domain texts redistributed unmodified, with their Project Gutenberg licence
section intact.
"""
from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urljoin

import nh3
from lxml import etree
from lxml import html as lhtml
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Book, BookFormat
from ..services import pgclient

EDITION_VERSION = 3
PREFERRED_KINDS = ("epub3", "epub", "epub_noimages", "html", "txt")
ALLOWED_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "cite", "code", "col", "colgroup", "dd", "del", "div",
    "dl", "dt", "em", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "ins",
    "li", "ol", "p", "pre", "q", "s", "small", "span", "strong", "sub", "sup", "table", "tbody", "td",
    "tfoot", "th", "thead", "tr", "u", "ul", "section", "aside", "header", "footer", "nav", "big",
}
ALLOWED_ATTRS = {
    "*": {"id", "class", "lang", "title", "dir"},
    "a": {"href"},
    "img": {"src", "alt", "width", "height"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
    "ol": {"start", "type"},
}


class ContentUnavailable(Exception):
    pass


def book_dir(book_id: int) -> Path:
    d = get_settings().data_dir / "books" / str(book_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _source_url(url: str) -> str:
    mirror = get_settings().pg_files_mirror_url
    if mirror:
        return re.sub(r"^https?://www\.gutenberg\.org", mirror.rstrip("/"), url)
    return url


CACHE_EXT = {"epub3": "epub", "epub": "epub", "epub_noimages": "epub", "html": "html", "txt": "txt", "kf8": "azw3", "kindle": "mobi", "html_zip": "zip", "rdf": "rdf"}


def fetch_format(db: Session, book_id: int, kinds=PREFERRED_KINDS) -> tuple[BookFormat, Path]:
    """Return the best available format and a local cached copy of it."""
    fmts = {f.kind: f for f in db.scalars(select(BookFormat).where(BookFormat.book_id == book_id))}
    max_age = get_settings().book_cache_days * 86400
    last_error = None
    for kind in kinds:
        f = fmts.get(kind)
        if f is None or f.status == "missing":
            continue
        if f.url.startswith("local://"):  # books published by this site's volunteers
            local = Path(f.url[len("local://"):])
            if local.exists():
                return f, local
            continue
        ext = CACHE_EXT.get(kind, "bin")
        path = book_dir(book_id) / f"{kind}.{ext}"
        if path.exists() and time.time() - path.stat().st_mtime < max_age:
            return f, path
        try:
            r = pgclient.get(_source_url(f.url))
            f.http_status = r.status_code
            if r.status_code >= 400:
                f.status = "missing"
                last_error = f"{f.url} returned {r.status_code}"
                continue
            path.write_bytes(r.content)
            f.status = "ok"
            return f, path
        except Exception as e:  # network trouble: try the next format
            last_error = repr(e)
        finally:
            db.commit()
    raise ContentUnavailable(last_error or "No readable format is listed for this book.")


# ---------------------------------------------------------------- sanitising


def _clean_html(fragment: str, rewrite_src) -> str:
    def attr_filter(tag, attr, value):
        if tag == "img" and attr == "src":
            return rewrite_src(value)
        if tag == "a" and attr == "href":
            if value.startswith(("http://", "https://")):
                return value
            if "#" in value:
                return "#" + value.split("#", 1)[1]
            return None
        return value

    return nh3.clean(
        fragment,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRS,
        attribute_filter=attr_filter,
        link_rel="noopener noreferrer",
        url_schemes={"http", "https"},
        strip_comments=True,
    )


def _text_of(html_fragment: str) -> str:
    try:
        return lhtml.fromstring(f"<div>{html_fragment}</div>").text_content()
    except (etree.ParserError, ValueError):
        return re.sub(r"<[^>]+>", " ", html_fragment)


def _word_count(s: str) -> int:
    return len(re.findall(r"\w+", s))


@dataclass
class Chapter:
    title: str
    html: str


# ---------------------------------------------------------------- EPUB


def _epub_chapters(book_id: int, path: Path) -> tuple[list[Chapter], list[dict]]:
    z = zipfile.ZipFile(path)
    container = etree.fromstring(z.read("META-INF/container.xml"))
    opf_path = container.find(".//{*}rootfile").get("full-path")
    opf_dir = posixpath.dirname(opf_path)
    opf = etree.fromstring(z.read(opf_path))
    manifest = {
        it.get("id"): (posixpath.normpath(posixpath.join(opf_dir, unquote(it.get("href")))), it.get("media-type"), it.get("properties") or "")
        for it in opf.iterfind(".//{*}manifest/{*}item")
    }
    spine = [manifest[i.get("idref")][0] for i in opf.iterfind(".//{*}spine/{*}itemref") if i.get("idref") in manifest]

    # Table of contents: EPUB3 nav first, then NCX.
    toc_entries: list[tuple[str, str, int]] = []  # (title, href, level)
    nav = next((v for v in manifest.values() if "nav" in v[2].split()), None)
    if nav:
        doc = lhtml.fromstring(z.read(nav[0]))
        navs = [n for n in doc.iter("nav") if "toc" in (n.get("{http://www.idpf.org/2007/ops}type") or n.get("epub:type") or n.get("role") or "toc")]
        root = navs[0] if navs else doc

        def walk(ol, level):
            for li in ol.findall("li"):
                a = li.find(".//a")
                if a is not None and a.get("href"):
                    href = posixpath.normpath(posixpath.join(posixpath.dirname(nav[0]), unquote(a.get("href"))))
                    toc_entries.append((" ".join(a.text_content().split()), href, level))
                for sub in li.findall("ol"):
                    walk(sub, level + 1)

        for ol in root.iter("ol"):
            walk(ol, 1)
            break
    if not toc_entries:
        ncx = next((v for v in manifest.values() if v[1] == "application/x-dtbncx+xml"), None)
        if ncx:
            doc = etree.fromstring(z.read(ncx[0]))

            def walk_ncx(node, level):
                for np in node.findall("{*}navPoint"):
                    label = np.find("{*}navLabel/{*}text")
                    content = np.find("{*}content")
                    if content is not None:
                        href = posixpath.normpath(posixpath.join(posixpath.dirname(ncx[0]), unquote(content.get("src"))))
                        toc_entries.append((" ".join((label.text or "").split()), href, level))
                    walk_ncx(np, level + 1)

            nm = doc.find("{*}navMap")
            if nm is not None:
                walk_ncx(nm, 1)

    chapters: list[Chapter] = []
    file_to_chapter: dict[str, int] = {}
    for item in spine:
        raw = z.read(item)
        try:
            doc = lhtml.fromstring(raw)
        except (etree.ParserError, ValueError):
            continue
        body = doc.find(".//body")
        if body is None:
            continue
        item_dir = posixpath.dirname(item)

        def rewrite(src, item_dir=item_dir):
            if src.startswith(("http://", "https://", "data:")):
                return None
            asset = posixpath.normpath(posixpath.join(item_dir, unquote(src)))
            return f"/api/books/{book_id}/asset?path={asset}"

        inner = "".join(lhtml.tostring(c, encoding="unicode") for c in body)
        if body.text and body.text.strip():
            inner = body.text + inner
        html = _clean_html(inner, rewrite)
        heading = doc.find(".//h1") if doc.find(".//h1") is not None else doc.find(".//h2")
        title = " ".join(heading.text_content().split()) if heading is not None else ""
        file_to_chapter[item] = len(chapters)
        chapters.append(Chapter(title=title[:200], html=html))

    toc = []
    for title, href, level in toc_entries:
        file, _, frag = href.partition("#")
        if file in file_to_chapter:
            toc.append({"title": title or "Untitled", "chapter": file_to_chapter[file], "anchor": frag or None, "level": level})
    if not toc:
        toc = [{"title": c.title or f"Section {i + 1}", "chapter": i, "anchor": None, "level": 1} for i, c in enumerate(chapters) if c.title]
    # Name untitled chapters from the TOC.
    for t in toc:
        ch = chapters[t["chapter"]]
        if not ch.title:
            ch.title = t["title"]
    return chapters, toc


def epub_asset(book_id: int, path_in_zip: str) -> tuple[bytes, str]:
    d = book_dir(book_id)
    for name in ("epub3.epub", "epub.epub", "epub_noimages.epub"):
        p = d / name
        if p.exists():
            z = zipfile.ZipFile(p)
            norm = posixpath.normpath(path_in_zip)
            if norm.startswith("..") or norm.startswith("/"):
                raise KeyError(path_in_zip)
            data = z.read(norm)
            ext = norm.rsplit(".", 1)[-1].lower()
            mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif", "svg": "image/svg+xml", "webp": "image/webp"}.get(ext)
            if mime is None:
                raise KeyError(path_in_zip)
            return data, mime
    raise KeyError(path_in_zip)


# ---------------------------------------------------------------- HTML


def _html_chapters(book_id: int, path: Path) -> tuple[list[Chapter], list[dict]]:
    doc = lhtml.fromstring(path.read_bytes())
    body = doc.find(".//body")
    if body is None:
        raise ContentUnavailable("HTML file has no body")
    level = "h2" if len(body.findall(".//h2")) >= 2 else "h3" if len(body.findall(".//h3")) >= 2 else None
    chapters: list[Chapter] = []
    buf: list[str] = []
    title = ""

    def rewrite(_src):
        return None  # images of standalone HTML are not mirrored; the EPUB path carries them

    def flush():
        if buf:
            chapters.append(Chapter(title=title, html=_clean_html("".join(buf), rewrite)))

    for el in body:
        if level and isinstance(el.tag, str) and (el.tag == level or el.find(f".//{level}") is not None and el.tag == "div" and len(el) < 4):
            flush()
            buf = []
            h = el if el.tag == level else el.find(f".//{level}")
            title = " ".join(h.text_content().split())[:200]
        buf.append(lhtml.tostring(el, encoding="unicode"))
    flush()
    toc = [{"title": c.title or f"Section {i + 1}", "chapter": i, "anchor": None, "level": 1} for i, c in enumerate(chapters) if c.title]
    return chapters, toc


# ---------------------------------------------------------------- plain text

_CHAPTER_RX = re.compile(
    r"^\s*((CHAPTER|Chapter|BOOK|Book|PART|Part|LETTER|Letter|STAVE|Stave|CANTO|Canto|ACT|Act|SCENE)\s+([IVXLCDM]+|\d+|[A-Z][a-z]+)\b.*|[IVXLC]+\.?\s*)$"
)


def split_text_chapters(text: str) -> list[tuple[str, str]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    marks: list[int] = []
    for i, line in enumerate(lines):
        if _CHAPTER_RX.match(line) and len(line.strip()) < 80:
            before = i == 0 or not lines[i - 1].strip()
            if before:
                marks.append(i)
    if len(marks) < 2:
        # No reliable headings: cut into ~4000-word sections at paragraph breaks.
        paras = re.split(r"\n\s*\n", text)
        out, cur, words = [], [], 0
        for p in paras:
            cur.append(p)
            words += _word_count(p)
            if words > 4000:
                out.append((f"Part {len(out) + 1}", "\n\n".join(cur)))
                cur, words = [], 0
        if cur:
            out.append((f"Part {len(out) + 1}" if out else "Text", "\n\n".join(cur)))
        return out
    out = []
    if marks[0] > 0:
        out.append(("Opening", "\n".join(lines[: marks[0]])))
    for j, start in enumerate(marks):
        end = marks[j + 1] if j + 1 < len(marks) else len(lines)
        out.append((lines[start].strip(), "\n".join(lines[start + 1 : end])))
    return out


def _txt_to_html(body: str) -> str:
    paras = [p.strip("\n") for p in re.split(r"\n\s*\n", body) if p.strip()]
    out = []
    for p in paras:
        esc = p.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if all(len(l) < 60 for l in p.split("\n")) and p.count("\n") >= 2:  # verse / lists keep line breaks
            out.append("<p class='verse'>" + esc.replace("\n", "<br>") + "</p>")
        else:
            out.append("<p>" + re.sub(r"\s*\n\s*", " ", esc) + "</p>")
    return "\n".join(out)


def _txt_chapters(path: Path) -> tuple[list[Chapter], list[dict]]:
    raw = path.read_bytes()
    for enc in ("utf-8", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sections = split_text_chapters(text)
    chapters = [Chapter(title=t[:200], html=_txt_to_html(b)) for t, b in sections]
    toc = [{"title": c.title, "chapter": i, "anchor": None, "level": 1} for i, c in enumerate(chapters)]
    return chapters, toc


# ---------------------------------------------------------------- public API


def build_edition(db: Session, book_id: int, force: bool = False) -> dict:
    cache = book_dir(book_id) / f"edition.v{EDITION_VERSION}.json"
    if cache.exists() and not force:
        return json.loads(cache.read_text())
    book = db.get(Book, book_id)
    if book is None:
        raise ContentUnavailable("Unknown book")
    fmt, path = fetch_format(db, book_id)
    if fmt.kind.startswith("epub"):
        chapters, toc = _epub_chapters(book_id, path)
    elif fmt.kind == "html":
        chapters, toc = _html_chapters(book_id, path)
    else:
        chapters, toc = _txt_chapters(path)
    chapters = [c for c in chapters if _text_of(c.html).strip() or "<img" in c.html]
    if not chapters:
        raise ContentUnavailable("The book file contained no readable text.")
    out_chapters = []
    total = 0
    for i, c in enumerate(chapters):
        w = _word_count(_text_of(c.html))
        total += w
        out_chapters.append({"index": i, "title": c.title or f"Section {i + 1}", "html": c.html, "words": w})
    edition = {
        "book_id": book_id,
        "title": book.title,
        "authors": book.author_names,
        "languages": book.languages,
        "source": {"kind": fmt.kind, "url": fmt.url, "official_page": f"https://www.gutenberg.org/ebooks/{book_id}"},
        "toc": toc,
        "chapters": out_chapters,
        "total_words": total,
        "version": EDITION_VERSION,
    }
    cache.write_text(json.dumps(edition, ensure_ascii=False))
    return edition


def search_edition(edition: dict, query: str, limit: int = 100) -> list[dict]:
    q = query.strip()
    if len(q) < 2:
        return []
    rx = re.compile(re.escape(q), re.IGNORECASE)
    hits = []
    for ch in edition["chapters"]:
        text = " ".join(_text_of(ch["html"]).split())
        for m in rx.finditer(text):
            a, b = max(0, m.start() - 60), min(len(text), m.end() + 60)
            hits.append({
                "chapter": ch["index"],
                "chapter_title": ch["title"],
                "offset": m.start() / max(1, len(text)),
                "snippet": ("…" if a else "") + text[a:b] + ("…" if b < len(text) else ""),
                "match_start": m.start() - a + (1 if a else 0),
                "match_length": m.end() - m.start(),
            })
            if len(hits) >= limit:
                return hits
    return hits
