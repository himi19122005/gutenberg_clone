import Link from "next/link";
import type { Metadata } from "next";
import { api } from "@/lib/api";
import { fmtNum } from "@/lib/format";

export const metadata: Metadata = { title: "Collections" };
type C = { curated: { slug: string; title: string; shelf: string; blurb: string; count: number }[]; bookshelves: { name: string; books: number }[] };

export default async function Collections() {
  const c = await api<C>("/api/collections", { revalidate: 3600 });
  return (
    <div className="wrap">
      <h1 className="page-title">Collections</h1>
      <p className="muted serif" style={{ maxWidth: "60ch" }}>Curated starting points, plus the reading lists (“bookshelves”) Project Gutenberg&apos;s volunteers have built over the years.</p>
      <div className="tiles" style={{ marginTop: 28 }}>
        {c.curated.map((x) => (
          <Link key={x.slug} className="tile" href={`/search?shelf=${encodeURIComponent(x.shelf)}&sort=popular`}>
            <div className="t">{x.title}</div><p className="small muted" style={{ margin: "6px 0" }}>{x.blurb}</p><div className="n">{fmtNum(x.count)} books</div>
          </Link>
        ))}
      </div>
      <h2 style={{ margin: "48px 0 16px" }}>Bookshelves</h2>
      <div className="chips">
        {c.bookshelves.map((s) => <Link key={s.name} className="chip" href={`/search?shelf=${encodeURIComponent(s.name)}&sort=popular`}>{s.name} <span className="c">{fmtNum(s.books)}</span></Link>)}
      </div>
    </div>
  );
}
