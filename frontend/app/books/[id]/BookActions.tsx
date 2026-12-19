"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { call } from "@/lib/client";

type State = { shelf: string | null; percent: number; collections: number[] };
type Coll = { id: number; name: string };

export default function BookActions({ bookId, authorIds }: { bookId: number; authorIds: number[] }) {
  const [signedIn, setSignedIn] = useState<boolean | null>(null);
  const [st, setSt] = useState<State | null>(null);
  const [lists, setLists] = useState<Coll[]>([]);
  const [open, setOpen] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    call<State>(`/api/me/book-state/${bookId}`).then((s) => { setSt(s); setSignedIn(true); }).catch(() => setSignedIn(false));
  }, [bookId]);

  const flash = (m: string) => { setMsg(m); setTimeout(() => setMsg(null), 2200); };
  if (signedIn === false) return <Link className="btn ghost" href={`/login?next=/books/${bookId}`}>Sign in to save</Link>;
  if (!st) return null;

  async function toggleSave() {
    if (st!.shelf) { await call(`/api/me/library/${bookId}`, { method: "DELETE" }); setSt({ ...st!, shelf: null }); flash("Removed from your library"); }
    else { await call(`/api/me/library/${bookId}`, { method: "PUT", body: { shelf: "saved" } }); setSt({ ...st!, shelf: "saved" }); flash("Saved to your library"); }
  }
  async function openLists() {
    setOpen(!open);
    if (!lists.length) setLists(await call<Coll[]>("/api/me/collections"));
  }
  async function addTo(id: number) {
    const on = st!.collections.includes(id);
    await call(`/api/me/collections/${id}/books/${bookId}`, { method: on ? "DELETE" : "PUT" });
    setSt({ ...st!, collections: on ? st!.collections.filter((c) => c !== id) : [...st!.collections, id] });
    flash(on ? "Removed from list" : "Added to list");
  }
  async function newList() {
    const name = prompt("Name your new reading list");
    if (!name) return;
    const c = await call<Coll>("/api/me/collections", { body: { name } });
    setLists([c, ...lists]);
    await addTo(c.id);
  }
  async function follow() {
    if (!authorIds[0]) return;
    await call(`/api/me/authors/${authorIds[0]}`, { method: "PUT" });
    flash("Author added to your favourites");
  }
  return (
    <>
      <button className="btn" onClick={toggleSave} aria-pressed={!!st.shelf}>{st.shelf ? (st.shelf === "reading" ? `Reading · ${Math.round(st.percent)}%` : st.shelf === "finished" ? "Finished ✓" : "Saved ✓") : "Save"}</button>
      <span style={{ position: "relative" }}>
        <button className="btn ghost" onClick={openLists} aria-expanded={open}>Add to list ▾</button>
        {open && (
          <div className="suggest" style={{ minWidth: 220 }}>
            {lists.map((l) => <button key={l.id} onClick={() => addTo(l.id)}>{st.collections.includes(l.id) ? "✓ " : ""}{l.name}</button>)}
            <button onClick={newList}>+ New list…</button>
          </div>
        )}
      </span>
      {authorIds[0] && <button className="btn ghost" onClick={follow}>♡ Author</button>}
      {msg && <div className="toast" role="status">{msg}</div>}
    </>
  );
}
