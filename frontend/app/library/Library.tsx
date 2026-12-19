"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { call } from "@/lib/client";
import type { AuthorCard, BookCard as B } from "@/lib/types";
import BookCard from "@/components/BookCard";
import { initials, palette } from "@/lib/format";

type Coll = { id: number; name: string; description: string | null; is_public: boolean; count: number; preview: B[] };
type Mark = { id: number; book_id: number; book_title: string; chapter: number; offset: number; excerpt: string | null; created_at: string };
const TABS = ["reading", "saved", "finished", "lists", "bookmarks", "history", "authors"] as const;

export default function Library() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("reading");
  const [books, setBooks] = useState<B[] | null>(null);
  const [lists, setLists] = useState<Coll[]>([]);
  const [marks, setMarks] = useState<Mark[]>([]);
  const [hist, setHist] = useState<(B & { opened_at: string })[]>([]);
  const [authors, setAuthors] = useState<AuthorCard[]>([]);
  useEffect(() => {
    call<B[]>("/api/me/library").then(setBooks);
    call<Coll[]>("/api/me/collections").then(setLists);
    call<Mark[]>("/api/me/bookmarks").then(setMarks);
    call<(B & { opened_at: string })[]>("/api/me/history").then(setHist);
    call<AuthorCard[]>("/api/me/authors").then(setAuthors);
  }, []);
  const shelf = (s: string) => (books ?? []).filter((b) => b.shelf === s);
  const counts: Record<string, number> = { reading: shelf("reading").length, saved: shelf("saved").length, finished: shelf("finished").length, lists: lists.length, bookmarks: marks.length, history: hist.length, authors: authors.length };
  async function newList() {
    const name = prompt("Name your new list");
    if (!name) return;
    const c = await call<Coll>("/api/me/collections", { body: { name } });
    setLists([c, ...lists]);
  }
  async function delList(id: number) {
    if (!confirm("Delete this list? The books stay in the library.")) return;
    await call(`/api/me/collections/${id}`, { method: "DELETE" });
    setLists(lists.filter((l) => l.id !== id));
  }
  return (
    <>
      <div className="tabs" role="tablist">
        {TABS.map((t) => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)} <span className="muted tiny">{counts[t] || ""}</span></button>)}
      </div>
      {books === null && <p className="muted">Loading…</p>}
      {["reading", "saved", "finished"].includes(tab) && books && (
        shelf(tab).length ? <div className="grid-books">{shelf(tab).map((b) => <BookCard key={b.id} b={b} sub={tab === "reading" ? <div className="progress" style={{ marginTop: 6 }}><i style={{ width: `${b.percent ?? 0}%` }} /></div> : undefined} />)}</div>
          : <div className="empty"><h3>Nothing here yet</h3><p>{tab === "reading" ? "Books you open in the reader appear here with your progress." : tab === "saved" ? "Tap Save on any book page to keep it here." : "Finished books land here automatically."}</p><Link className="btn" href="/search">Find a book</Link></div>
      )}
      {tab === "lists" && (
        <>
          <button className="btn" onClick={newList} style={{ marginBottom: 20 }}>+ New list</button>
          {lists.map((l) => (
            <div key={l.id} className="collection-row">
              <div><h3><Link href={`/lists/${l.id}`}>{l.name}</Link></h3><p className="small muted">{l.count} books{l.is_public ? " · public" : ""}</p><button className="btn small ghost danger" onClick={() => delList(l.id)}>Delete</button></div>
              <div className="shelf">{l.preview.map((b) => <BookCard key={b.id} b={b} />)}</div>
            </div>
          ))}
        </>
      )}
      {tab === "bookmarks" && (marks.length ? (
        <table className="data"><thead><tr><th>Book</th><th>Where</th><th>Saved</th></tr></thead><tbody>
          {marks.map((m) => <tr key={m.id}><td><Link href={`/books/${m.book_id}`}>{m.book_title}</Link></td><td><Link href={`/read/${m.book_id}`}>{m.excerpt ?? `Section ${m.chapter + 1}`}</Link></td><td className="nowrap muted">{new Date(m.created_at).toLocaleDateString()}</td></tr>)}
        </tbody></table>) : <div className="empty"><h3>No bookmarks yet</h3><p>Tap ＋ in the reader to mark your place.</p></div>)}
      {tab === "history" && (hist.length ? (
        <>
          <button className="btn small ghost" onClick={async () => { await call("/api/me/history", { method: "DELETE" }); setHist([]); }}>Clear history</button>
          <div className="result-list">{hist.map((b, i) => <Link key={i} className="result" href={`/read/${b.id}`} style={{ gridTemplateColumns: "1fr auto" }}><div><div className="title">{b.title}</div><div className="by">{b.authors}</div></div><div className="small muted">{Math.round(b.percent ?? 0)}% · {new Date(b.opened_at).toLocaleString()}</div></Link>)}</div>
        </>) : <div className="empty"><h3>No reading history</h3></div>)}
      {tab === "authors" && (authors.length ? (
        <div className="author-list">{authors.map((a) => <Link key={a.id} href={`/authors/${a.id}`}><span className="monogram" style={{ background: palette(a.id)[0] }}>{initials(a.name)}</span><span><strong>{a.name}</strong><br /><span className="small muted">{a.books} books</span></span></Link>)}</div>
      ) : <div className="empty"><h3>No favourite authors yet</h3><p>Tap ♡ on an author&apos;s page.</p></div>)}
    </>
  );
}
