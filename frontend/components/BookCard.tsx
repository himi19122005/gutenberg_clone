import Link from "next/link";
import Cover from "./Cover";
import type { BookCard as B } from "@/lib/types";

export default function BookCard({ b, sub }: { b: B; sub?: React.ReactNode }) {
  return (
    <Link href={`/books/${b.id}`} className="book-card" title={b.title}>
      <Cover id={b.id} title={b.title} authors={b.authors} src={b.cover} />
      <div className="meta">
        <div className="title">{b.title}</div>
        <div className="author">{b.authors || "Anonymous"}</div>
        {sub}
      </div>
    </Link>
  );
}

export function Shelf({ books }: { books: B[] }) {
  return (
    <div className="shelf" role="list">
      {books.map((b) => (
        <div role="listitem" key={b.id}>
          <BookCard b={b} />
        </div>
      ))}
    </div>
  );
}
