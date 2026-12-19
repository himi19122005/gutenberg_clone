"use client";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

type Suggest = { books: { id: number; title: string; authors: string }[]; authors: { id: number; name: string; books: number }[]; subjects: { name: string; books: number }[] };

export default function SearchBox({ big = false, initial = "", autoFocus = false, placeholder = "Search 79,000 free books by title, author or subject" }: { big?: boolean; initial?: string; autoFocus?: boolean; placeholder?: string }) {
  const router = useRouter();
  const [q, setQ] = useState(initial);
  const [s, setS] = useState<Suggest | null>(null);
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState(-1);
  const box = useRef<HTMLDivElement>(null);
  const listId = useId();

  useEffect(() => {
    if (q.trim().length < 2) { setS(null); return; }
    const ctl = new AbortController();
    const t = setTimeout(() => {
      fetch(`/api/suggest?q=${encodeURIComponent(q.trim())}`, { signal: ctl.signal })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => { if (d) { setS(d); setOpen(true); setSel(-1); } })
        .catch(() => {});
    }, 140);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [q]);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  const items: { href: string; label: React.ReactNode; key: string }[] = [];
  s?.books.forEach((b) => items.push({ key: `b${b.id}`, href: `/books/${b.id}`, label: <>{b.title} <span className="sub">— {b.authors || "Anonymous"}</span></> }));
  s?.authors.forEach((a) => items.push({ key: `a${a.id}`, href: `/authors/${a.id}`, label: <>{a.name} <span className="sub">{a.books} books</span></> }));
  s?.subjects.forEach((x) => items.push({ key: `s${x.name}`, href: `/search?subject=${encodeURIComponent(x.name)}`, label: <>{x.name} <span className="sub">{x.books}</span></> }));

  function submit(e: React.FormEvent) {
    e.preventDefault();
    setOpen(false);
    if (sel >= 0 && items[sel]) router.push(items[sel].href);
    else if (q.trim()) router.push(`/search?q=${encodeURIComponent(q.trim())}`);
  }
  function key(e: React.KeyboardEvent) {
    if (!open || !items.length) return;
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((i) => Math.min(items.length - 1, i + 1)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setSel((i) => Math.max(-1, i - 1)); }
    if (e.key === "Escape") setOpen(false);
  }
  const groupStart = { b: 0, a: s?.books.length ?? 0, s: (s?.books.length ?? 0) + (s?.authors.length ?? 0) };
  return (
    <div className={`searchbox${big ? " big" : ""}`} ref={box}>
      <form onSubmit={submit} role="search">
        <svg className="glass" width={big ? 22 : 18} height={big ? 22 : 18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={key} onFocus={() => s && setOpen(true)} placeholder={placeholder} aria-label="Search books" autoFocus={autoFocus}
          role="combobox" aria-expanded={open} aria-controls={listId} aria-autocomplete="list" autoComplete="off" />
      </form>
      {open && items.length > 0 && (
        <div className="suggest" id={listId} role="listbox">
          {items.map((it, i) => (
            <div key={it.key}>
              {i === groupStart.b && s!.books.length > 0 && <div className="group">Books</div>}
              {i === groupStart.a && s!.authors.length > 0 && <div className="group">Authors</div>}
              {i === groupStart.s && s!.subjects.length > 0 && <div className="group">Subjects</div>}
              <a href={it.href} role="option" aria-selected={i === sel} onClick={() => setOpen(false)}>{it.label}</a>
            </div>
          ))}
          <button onClick={() => { setOpen(false); router.push(`/search?q=${encodeURIComponent(q.trim())}`); }} className="sub">See all results for “{q}”</button>
        </div>
      )}
    </div>
  );
}
