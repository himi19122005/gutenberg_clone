import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { apiOrNull } from "@/lib/api";
import type { BookCard as B } from "@/lib/types";
import BookCard from "@/components/BookCard";

export const metadata: Metadata = { title: "Reading list" };
type L = { id: number; name: string; description: string | null; is_public: boolean; count: number; books: B[]; owner: string | null; is_owner: boolean };

export default async function ListPage({ params }: { params: Promise<{ id: string }> }) {
  const l = await apiOrNull<L>(`/api/collections/user/${Number((await params).id)}`);
  if (!l) notFound();
  return (
    <div className="wrap">
      <div className="kicker">{l.is_public ? "Public reading list" : "Private reading list"}</div>
      <h1 className="page-title" style={{ marginTop: 0 }}>{l.name}</h1>
      <p className="muted">{l.count} books{l.owner ? ` · by ${l.owner}` : ""}</p>
      {l.description && <p className="serif">{l.description}</p>}
      <div className="grid-books" style={{ marginTop: 28 }}>{l.books.map((b) => <BookCard key={b.id} b={b} />)}</div>
    </div>
  );
}
