import Link from "next/link";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import type { AuthorCard, BookCard as B } from "@/lib/types";
import BookCard from "@/components/BookCard";
import FollowAuthor from "./FollowAuthor";
import { fmtNum, initials, lifespan, palette } from "@/lib/format";

type A = AuthorCard & { aliases: string[]; webpage: string | null; roles: Record<string, number>; books_list: B[]; downloads: number };

async function load(id: string) {
  try { return await api<A>(`/api/authors/${Number(id)}`); } catch (e) { if (e instanceof ApiError && e.status === 404) notFound(); throw e; }
}
export async function generateMetadata({ params }: { params: Promise<{ id: string }> }): Promise<Metadata> {
  const a = await load((await params).id);
  return { title: a.name };
}

export default async function AuthorPage({ params }: { params: Promise<{ id: string }> }) {
  const a = await load((await params).id);
  return (
    <div className="wrap">
      <div className="row" style={{ gap: 22, margin: "44px 0 12px", alignItems: "center" }}>
        <span className="monogram" style={{ background: palette(a.id)[0], width: 76, height: 76, fontSize: "1.8rem" }}>{initials(a.name)}</span>
        <div>
          <h1 style={{ fontSize: "2.4rem" }}>{a.name}</h1>
          <div className="muted">{lifespan(a.birth, a.death)} {a.movement && <>· <Link href={`/search?movement=${encodeURIComponent(a.movement)}`}>{a.movement}</Link></>}</div>
        </div>
        <span className="spacer" />
        <FollowAuthor id={a.id} />
      </div>
      <p className="small muted">
        {a.books} {a.books === 1 ? "book" : "books"} · {fmtNum(a.downloads)} downloads last month
        {a.aliases.length > 0 && <> · Also known as {a.aliases.slice(0, 4).join("; ")}</>}
        {a.webpage && <> · <a href={a.webpage} rel="noopener">Biography</a></>}
      </p>
      <div className="grid-books" style={{ marginTop: 30 }}>{a.books_list.map((b) => <BookCard key={b.id} b={b} />)}</div>
      {a.books > a.books_list.length && <p style={{ marginTop: 24 }}><Link href={`/search?author_id=${a.id}&sort=popular`}>All {a.books} books →</Link></p>}
    </div>
  );
}
