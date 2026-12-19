"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call } from "@/lib/client";

type TocItem = { title: string; chapter: number; anchor: string | null; level: number };
type Edition = { book_id: number; title: string; authors: string; source: { kind: string; url: string; official_page: string }; toc: TocItem[]; chapters: { index: number; title: string; words: number }[]; total_words: number };
type Chapter = { index: number; title: string; html: string; words: number };
type Bookmark = { id: number; chapter: number; offset: number; excerpt: string | null; note: string | null; created_at: string };
type Hit = { chapter: number; chapter_title: string; offset: number; snippet: string; match_start: number; match_length: number };
type Prefs = { theme: string; font: string; size: number; line_height: number; width: string; align: string };

const DEFAULT: Prefs = { theme: "paper", font: "serif", size: 20, line_height: 1.65, width: "medium", align: "left" };
const THEMES: Record<string, { bg: string; fg: string; muted: string; label: string }> = {
  paper: { bg: "#f6f1e7", fg: "#26221b", muted: "#857c6d", label: "Paper" },
  white: { bg: "#ffffff", fg: "#1b1b1b", muted: "#777", label: "White" },
  sepia: { bg: "#efe2c6", fg: "#4b3a22", muted: "#8a7655", label: "Sepia" },
  dusk: { bg: "#22252b", fg: "#d9d3c5", muted: "#8b8578", label: "Dusk" },
  night: { bg: "#000000", fg: "#b9b3a6", muted: "#6c675f", label: "Night" },
};
const FONTS: Record<string, string> = {
  serif: "var(--serif)", classic: "Georgia, 'Times New Roman', serif", sans: "var(--sans)", mono: "ui-monospace, Menlo, monospace",
};
const WIDTHS: Record<string, string> = { narrow: "32em", medium: "38em", wide: "48em" };

export default function Reader({ bookId }: { bookId: number }) {
  const [ed, setEd] = useState<Edition | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [chap, setChap] = useState<Chapter | null>(null);
  const [idx, setIdx] = useState(0);
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT);
  const [panel, setPanel] = useState<null | "toc" | "settings" | "search" | "marks">(null);
  const [signedIn, setSignedIn] = useState(false);
  const [marks, setMarks] = useState<Bookmark[]>([]);
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [q, setQ] = useState("");
  const [barHidden, setBarHidden] = useState(false);
  const [offset, setOffset] = useState(0);
  const [toast, setToast] = useState<string | null>(null);
  const pendingScroll = useRef<{ offset?: number; find?: string } | null>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const lastY = useRef(0);
  const local = `pgr-progress-${bookId}`;

  // ---- load edition, prefs, progress
  useEffect(() => {
    const saved = localStorage.getItem("pgr-reader-prefs");
    if (saved) try { setPrefs({ ...DEFAULT, ...JSON.parse(saved) }); } catch {}
    call<Edition>(`/api/books/${bookId}/edition`).then(setEd).catch((e) => setErr(e.message));
    call<{ reader_prefs: Partial<Prefs> }>("/api/me").then((me) => {
      setSignedIn(true);
      if (me.reader_prefs && Object.keys(me.reader_prefs).length && !saved) setPrefs((p) => ({ ...p, ...me.reader_prefs }));
      call(`/api/me/history/${bookId}`, { method: "POST" }).catch(() => {});
      call<Bookmark[]>(`/api/me/bookmarks?book_id=${bookId}`).then(setMarks).catch(() => {});
      return call<{ chapter: number; offset: number; updated_at: string | null }>(`/api/me/progress/${bookId}`);
    }).then((p) => {
      if (p && p.updated_at) { pendingScroll.current = { offset: p.offset }; setIdx(p.chapter); }
      else restoreLocal();
    }).catch(() => restoreLocal());
    function restoreLocal() {
      const l = localStorage.getItem(local);
      if (l) try { const p = JSON.parse(l); pendingScroll.current = { offset: p.offset }; setIdx(p.chapter); } catch {}
    }
  }, [bookId, local]);

  // ---- load chapter
  useEffect(() => {
    if (!ed) return;
    const i = Math.min(Math.max(0, idx), ed.chapters.length - 1);
    setChap(null);
    call<Chapter>(`/api/books/${bookId}/edition/chapters/${i}`).then((c) => setChap(c)).catch((e) => setErr(e.message));
  }, [ed, idx, bookId]);

  // ---- after chapter renders: restore scroll or highlight a search hit
  useEffect(() => {
    if (!chap || !contentRef.current) return;
    const ps = pendingScroll.current;
    pendingScroll.current = null;
    requestAnimationFrame(() => {
      const el = contentRef.current!;
      if (ps?.find) {
        const m = highlight(el, ps.find);
        if (m) { m.scrollIntoView({ block: "center" }); return; }
      }
      const top = el.offsetTop;
      const h = el.scrollHeight;
      window.scrollTo({ top: ps?.offset ? top + ps.offset * h - 80 : 0 });
    });
  }, [chap]);

  // ---- scroll tracking: progress + auto-hiding bar
  const save = useMemo(() => debounce((chapter: number, off: number, pct: number) => {
    localStorage.setItem(local, JSON.stringify({ chapter, offset: off, percent: pct }));
    if (signedIn) call(`/api/me/progress/${bookId}`, { method: "PUT", body: { chapter, offset: off, percent: pct } }).catch(() => {});
  }, 1200), [bookId, local, signedIn]);

  useEffect(() => {
    const onScroll = () => {
      const y = window.scrollY;
      setBarHidden(y > lastY.current && y > 120);
      lastY.current = y;
      const el = contentRef.current;
      if (!el || !ed || !chap) return;
      const off = Math.min(1, Math.max(0, (y + 80 - el.offsetTop) / Math.max(1, el.scrollHeight)));
      setOffset(off);
      const before = ed.chapters.slice(0, chap.index).reduce((a, c) => a + c.words, 0);
      const pct = ed.total_words ? ((before + off * chap.words) / ed.total_words) * 100 : 0;
      save(chap.index, off, Math.min(100, pct));
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [ed, chap, save]);

  // ---- keyboard
  const go = useCallback((i: number, opts?: { offset?: number; find?: string }) => {
    if (!ed) return;
    pendingScroll.current = opts ?? null;
    setIdx(Math.min(Math.max(0, i), ed.chapters.length - 1));
    setPanel(null);
  }, [ed]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.key === "ArrowRight" && chap) go(chap.index + 1);
      if (e.key === "ArrowLeft" && chap) go(chap.index - 1);
      if (e.key === "Escape") setPanel(null);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [chap, go]);

  function updatePrefs(p: Partial<Prefs>) {
    const next = { ...prefs, ...p };
    setPrefs(next);
    localStorage.setItem("pgr-reader-prefs", JSON.stringify(next));
    if (signedIn) call("/api/me", { method: "PATCH", body: { reader_prefs: next } }).catch(() => {});
  }
  async function addMark() {
    if (!chap) return;
    if (!signedIn) { setToast("Sign in to keep bookmarks across devices"); setTimeout(() => setToast(null), 2500); return; }
    const excerpt = visibleExcerpt(contentRef.current);
    const r = await call<{ id: number }>(`/api/me/bookmarks/${bookId}`, { body: { chapter: chap.index, offset, excerpt } });
    setMarks([...marks, { id: r.id, chapter: chap.index, offset, excerpt, note: null, created_at: new Date().toISOString() }]);
    setToast("Bookmarked"); setTimeout(() => setToast(null), 1800);
  }
  async function delMark(id: number) {
    await call(`/api/me/bookmarks/${id}`, { method: "DELETE" });
    setMarks(marks.filter((m) => m.id !== id));
  }
  async function runSearch(e: React.FormEvent) {
    e.preventDefault();
    if (q.trim().length < 2) return;
    setHits(null);
    const r = await call<{ results: Hit[] }>(`/api/books/${bookId}/edition/search?q=${encodeURIComponent(q.trim())}`);
    setHits(r.results);
  }

  const t = THEMES[prefs.theme] ?? THEMES.paper;
  const style = {
    ["--r-bg" as string]: t.bg, ["--r-fg" as string]: t.fg, ["--r-muted" as string]: t.muted,
    ["--r-font" as string]: FONTS[prefs.font] ?? FONTS.serif, ["--r-size" as string]: `${prefs.size}px`,
    ["--r-lh" as string]: String(prefs.line_height), ["--r-width" as string]: WIDTHS[prefs.width] ?? WIDTHS.medium,
    ["--r-align" as string]: prefs.align,
  };
  const pctTotal = ed && chap ? ((ed.chapters.slice(0, chap.index).reduce((a, c) => a + c.words, 0) + offset * chap.words) / Math.max(1, ed.total_words)) * 100 : 0;

  if (err) return <div className="wrap empty" style={{ paddingTop: 80 }}><h3>We couldn&apos;t open this book</h3><p>{err}</p><p><Link className="btn" href={`/books/${bookId}`}>Back to the book page</Link></p></div>;
  return (
    <div className="reader" style={style} data-theme-name={prefs.theme}>
      <div className={`reader-bar${barHidden && !panel ? " hidden" : ""}`}>
        <Link href={`/books/${bookId}`} className="rb-btn" aria-label="Back to book page">←</Link>
        <div className="rb-title">{ed ? <><strong>{ed.title}</strong><span> · {chap?.title ?? ""}</span></> : "Opening…"}</div>
        <button className="rb-btn" onClick={() => setPanel(panel === "toc" ? null : "toc")} aria-label="Contents">☰</button>
        <button className="rb-btn" onClick={() => setPanel(panel === "search" ? null : "search")} aria-label="Search in book">⌕</button>
        <button className="rb-btn" onClick={() => setPanel(panel === "marks" ? null : "marks")} aria-label="Bookmarks">❏</button>
        <button className="rb-btn" onClick={addMark} aria-label="Add bookmark">＋</button>
        <button className="rb-btn" onClick={() => setPanel(panel === "settings" ? null : "settings")} aria-label="Reading settings">Aa</button>
      </div>
      <div className="reader-progress"><i style={{ width: `${pctTotal}%` }} /></div>

      {panel && (
        <aside className="reader-panel" role="dialog" aria-label={panel}>
          <button className="rb-btn close" onClick={() => setPanel(null)} aria-label="Close">✕</button>
          {panel === "toc" && ed && (
            <>
              <h3>Contents</h3>
              <ol className="toc">
                {(ed.toc.length ? ed.toc : ed.chapters.map((c) => ({ title: c.title, chapter: c.index, anchor: null, level: 1 }))).map((it, i) => (
                  <li key={i} style={{ paddingLeft: (it.level - 1) * 14 }}><button className={chap?.index === it.chapter ? "on" : ""} onClick={() => go(it.chapter)}>{it.title}</button></li>
                ))}
              </ol>
            </>
          )}
          {panel === "settings" && (
            <div className="settings">
              <h3>Reading settings</h3>
              <div className="set-row"><span>Theme</span><div className="swatches">{Object.entries(THEMES).map(([k, v]) => <button key={k} className={prefs.theme === k ? "on" : ""} style={{ background: v.bg, color: v.fg }} onClick={() => updatePrefs({ theme: k })} aria-label={v.label}>Aa</button>)}</div></div>
              <div className="set-row"><span>Font</span><div className="seg">{Object.keys(FONTS).map((k) => <button key={k} className={prefs.font === k ? "on" : ""} style={{ fontFamily: FONTS[k] }} onClick={() => updatePrefs({ font: k })}>{k[0].toUpperCase() + k.slice(1)}</button>)}</div></div>
              <div className="set-row"><span>Size</span><div className="seg"><button onClick={() => updatePrefs({ size: Math.max(14, prefs.size - 1) })} aria-label="Smaller text">A−</button><span className="val">{prefs.size}</span><button onClick={() => updatePrefs({ size: Math.min(32, prefs.size + 1) })} aria-label="Larger text">A+</button></div></div>
              <div className="set-row"><span>Line spacing</span><input type="range" min={1.2} max={2.2} step={0.05} value={prefs.line_height} onChange={(e) => updatePrefs({ line_height: Number(e.target.value) })} /></div>
              <div className="set-row"><span>Width</span><div className="seg">{Object.keys(WIDTHS).map((k) => <button key={k} className={prefs.width === k ? "on" : ""} onClick={() => updatePrefs({ width: k })}>{k}</button>)}</div></div>
              <div className="set-row"><span>Alignment</span><div className="seg">{["left", "justify"].map((k) => <button key={k} className={prefs.align === k ? "on" : ""} onClick={() => updatePrefs({ align: k })}>{k}</button>)}</div></div>
              <p className="tiny" style={{ color: "var(--r-muted)" }}>Source: Project Gutenberg {ed?.source.kind.toUpperCase()} file. <a href={ed?.source.official_page} rel="noopener">Official page</a></p>
            </div>
          )}
          {panel === "search" && (
            <>
              <h3>Search this book</h3>
              <form onSubmit={runSearch}><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a word or phrase" autoFocus /></form>
              {hits && <p className="tiny" style={{ color: "var(--r-muted)" }}>{hits.length === 100 ? "First 100 matches" : `${hits.length} matches`}</p>}
              <ul className="hits">
                {hits?.map((h, i) => (
                  <li key={i}><button onClick={() => go(h.chapter, { find: q.trim() })}>
                    <span className="tiny" style={{ color: "var(--r-muted)" }}>{h.chapter_title}</span><br />
                    {h.snippet.slice(0, h.match_start)}<mark>{h.snippet.slice(h.match_start, h.match_start + h.match_length)}</mark>{h.snippet.slice(h.match_start + h.match_length)}
                  </button></li>
                ))}
              </ul>
            </>
          )}
          {panel === "marks" && (
            <>
              <h3>Bookmarks</h3>
              {!signedIn && <p className="small"><Link href={`/login?next=/read/${bookId}`}>Sign in</Link> to keep bookmarks and sync your place across devices.</p>}
              {signedIn && marks.length === 0 && <p className="small" style={{ color: "var(--r-muted)" }}>No bookmarks yet. Tap ＋ to mark your place.</p>}
              <ul className="hits">
                {marks.map((m) => (
                  <li key={m.id}><button onClick={() => go(m.chapter, { offset: m.offset })}><span className="tiny" style={{ color: "var(--r-muted)" }}>{ed?.chapters[m.chapter]?.title}</span><br />{m.excerpt ?? "Bookmark"}</button>
                    <button className="tiny" onClick={() => delMark(m.id)} aria-label="Delete bookmark">Remove</button></li>
                ))}
              </ul>
            </>
          )}
        </aside>
      )}

      <article className="reader-page">
        {!chap ? (
          <div className="reader-loading"><div className="skeleton" style={{ height: 28, width: "60%", marginBottom: 24 }} />{Array.from({ length: 8 }).map((_, i) => <div key={i} className="skeleton" style={{ height: 14, margin: "10px 0" }} />)}<p className="tiny" style={{ color: "var(--r-muted)" }}>Preparing the book. The first opening can take a few seconds.</p></div>
        ) : (
          <>
            <div ref={contentRef} className="reader-content" dangerouslySetInnerHTML={{ __html: chap.html }} />
            <nav className="reader-nav">
              {chap.index > 0 ? <button onClick={() => go(chap.index - 1)}>← {ed?.chapters[chap.index - 1]?.title}</button> : <span />}
              {ed && chap.index < ed.chapters.length - 1 ? <button onClick={() => go(chap.index + 1)}>{ed.chapters[chap.index + 1]?.title} →</button> : <Link href={`/books/${bookId}`}>The end · back to the book</Link>}
            </nav>
            <p className="reader-foot">{Math.round(pctTotal)}% · section {chap.index + 1} of {ed?.chapters.length}</p>
          </>
        )}
      </article>
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  );
}

function debounce<A extends unknown[]>(fn: (...a: A) => void, ms: number) {
  let t: ReturnType<typeof setTimeout> | undefined;
  return (...a: A) => { if (t) clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function visibleExcerpt(el: HTMLElement | null): string | null {
  if (!el) return null;
  for (const p of Array.from(el.querySelectorAll("p"))) {
    const r = p.getBoundingClientRect();
    if (r.bottom > 90 && (p.textContent ?? "").trim().length > 20) return (p.textContent ?? "").trim().slice(0, 160);
  }
  return null;
}

function highlight(root: HTMLElement, needle: string): HTMLElement | null {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const lower = needle.toLowerCase();
  let node: Node | null;
  while ((node = walker.nextNode())) {
    const i = (node.textContent ?? "").toLowerCase().indexOf(lower);
    if (i >= 0) {
      const range = document.createRange();
      range.setStart(node, i);
      range.setEnd(node, i + needle.length);
      const mark = document.createElement("mark");
      range.surroundContents(mark);
      return mark;
    }
  }
  return null;
}
