import Link from "next/link";
import type { Metadata } from "next";
import { api } from "@/lib/api";
import type { AuthorCard } from "@/lib/types";
import { fmtNum, initials, lifespan, palette } from "@/lib/format";

export const metadata: Metadata = { title: "Authors" };
const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");

export default async function Authors({ searchParams }: { searchParams: Promise<{ q?: string; letter?: string; movement?: string; page?: string }> }) {
  const sp = await searchParams;
  const p = new URLSearchParams({ per_page: "90", page: sp.page ?? "1" });
  if (sp.q) p.set("q", sp.q);
  if (sp.letter) p.set("letter", sp.letter);
  if (sp.movement) p.set("movement", sp.movement);
  const r = await api<{ total: number; results: AuthorCard[] }>(`/api/authors?${p}`);
  const page = Number(sp.page ?? 1);
  return (
    <div className="wrap">
      <h1 className="page-title">Authors</h1>
      <p className="muted">{fmtNum(r.total)} {sp.letter ? `authors starting with ${sp.letter}` : sp.q ? `authors matching “${sp.q}”` : "authors, most read first"}</p>
      <form className="row" style={{ margin: "20px 0" }} action="/authors"><input type="search" name="q" defaultValue={sp.q} placeholder="Find an author" style={{ maxWidth: 320 }} /><button className="btn small">Search</button></form>
      <div className="chips" style={{ marginBottom: 28 }}>
        {LETTERS.map((l) => <Link key={l} href={`/authors?letter=${l}`} className={`chip${sp.letter === l ? " on" : ""}`}>{l}</Link>)}
      </div>
      <div className="author-list">
        {r.results.map((a) => (
          <Link key={a.id} href={`/authors/${a.id}`}>
            <span className="monogram" style={{ background: palette(a.id)[0] }}>{initials(a.name)}</span>
            <span><span style={{ fontWeight: 600 }}>{a.name}</span><br /><span className="small muted">{lifespan(a.birth, a.death)}{lifespan(a.birth, a.death) && " · "}{a.books} {a.books === 1 ? "book" : "books"}</span></span>
          </Link>
        ))}
      </div>
      <nav className="pager">
        {page > 1 && <Link href={`/authors?${new URLSearchParams({ ...sp, page: String(page - 1) } as Record<string, string>)}`}>← Prev</Link>}
        {r.total > page * 90 && <Link href={`/authors?${new URLSearchParams({ ...sp, page: String(page + 1) } as Record<string, string>)}`}>Next →</Link>}
      </nav>
    </div>
  );
}
