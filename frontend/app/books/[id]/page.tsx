import Link from "next/link";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import type { AuthorCard, BookCard as B } from "@/lib/types";
import Cover from "@/components/Cover";
import { Shelf } from "@/components/BookCard";
import BookActions from "./BookActions";
import { fmtNum, fmtSize, langName, lifespan } from "@/lib/format";

type Detail = B & {
  summary: string | null; summary_is_generated: boolean; notes: string[]; wikipedia: string | null; credits: string | null;
  publication_info: string | null; edition_info: string | null; reading_ease: string | null; rights: string | null; copyright_status: string;
  subjects: string[]; bookshelves: string[]; loc_classes: string[]; period: string | null; period_label: string | null;
  authors_detail: (AuthorCard & { role: string })[]; downloads_list: { kind: string; label: string; hint: string; size: number | null; url: string }[];
  audio: { url: string; kind: string; size: number | null }[]; readable: boolean; unavailable_reason: string | null;
  source: { name: string; ebook_number: number; url: string }; more_by_author: B[]; similar: B[]; other_editions: B[];
};
const ROLE: Record<string, string> = { aut: "", trl: "Translated by", ill: "Illustrated by", edt: "Edited by", ctb: "Contributor", aui: "Introduction by", com: "Compiled by", cmm: "Commentary by", ann: "Annotated by" };

async function load(id: string) {
  try {
    return await api<Detail>(`/api/books/${Number(id)}`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }
}

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }): Promise<Metadata> {
  const b = await load((await params).id);
  return { title: `${b.title}${b.authors ? ` by ${b.authors}` : ""}`, description: b.summary?.slice(0, 200) ?? undefined };
}

export default async function BookPage({ params }: { params: Promise<{ id: string }> }) {
  const b = await load((await params).id);
  const authors = b.authors_detail.filter((a) => a.role === "aut");
  const others = b.authors_detail.filter((a) => a.role !== "aut");
  const isCommunity = b.id >= 10_000_000;
  return (
    <div className="wrap">
      <div className="book-hero">
        <div className="cover-col"><Cover id={b.id} title={b.title} authors={b.authors} src={b.cover} large /></div>
        <div>
          <div className="kicker">{b.genres.slice(0, 2).join(" · ") || b.media_type}</div>
          <h1>{b.title}</h1>
          <div className="byline">
            {authors.length ? authors.map((a, i) => <span key={a.id}>{i > 0 && ", "}<Link href={`/authors/${a.id}`}>{a.name}</Link>{a.birth || a.death ? <span className="muted small"> ({lifespan(a.birth, a.death)})</span> : null}</span>) : "Anonymous"}
            {others.map((a) => <div key={`${a.id}${a.role}`} className="small muted">{ROLE[a.role] ?? a.role} <Link href={`/authors/${a.id}`}>{a.name}</Link></div>)}
          </div>
          {b.summary && (
            <div className="summary">
              <p>{b.summary.replace(/\s*\(This is an automatically generated summary\.\)\s*$/, "")}</p>
              {b.summary_is_generated && <p className="tiny muted">Summary generated automatically by Project Gutenberg.</p>}
            </div>
          )}
          {!b.available && <p className="error">{b.unavailable_reason ?? "This book is not available right now."}</p>}
          <div className="actions">
            {b.readable && b.available && <Link className="btn primary" href={`/read/${b.id}`}>Read now</Link>}
            {b.downloads_list[0] && <a className="btn" href={b.downloads_list[0].url}>Download {b.downloads_list[0].label}</a>}
            <BookActions bookId={b.id} authorIds={authors.map((a) => a.id)} />
          </div>
          <dl className="facts">
            <dt>Language</dt><dd>{b.languages.map(langName).join(", ") || "—"}</dd>
            {b.period_label && <><dt>Period</dt><dd><Link href={`/search?period=${b.period}`}>{b.period_label}</Link></dd></>}
            {b.publication_info && <><dt>Original edition</dt><dd>{b.publication_info}</dd></>}
            {b.edition_info && <><dt>Edition</dt><dd>{b.edition_info}</dd></>}
            {b.issued && <><dt>Released</dt><dd>{new Date(b.issued).toLocaleDateString("en", { year: "numeric", month: "long", day: "numeric" })}{isCommunity ? " on this site" : " on Project Gutenberg"}</dd></>}
            {b.reading_ease && <><dt>Reading level</dt><dd>{b.reading_ease}</dd></>}
            <dt>Downloads</dt><dd>{fmtNum(b.downloads)} in the last 30 days</dd>
            <dt>Copyright</dt><dd>{b.rights ?? "Unknown"}</dd>
            {b.credits && <><dt>Credits</dt><dd className="small">{b.credits}</dd></>}
            <dt>Source</dt><dd>{isCommunity ? "Digitised by volunteers on this site" : <><a href={b.source.url} rel="noopener">Project Gutenberg eBook #{b.source.ebook_number}</a></>}</dd>
            {b.wikipedia && <><dt>About</dt><dd><a href={b.wikipedia} rel="noopener">Wikipedia</a></dd></>}
          </dl>
        </div>
      </div>

      {b.downloads_list.length > 0 && (
        <section className="section">
          <div className="section-head"><h2>Download</h2><p>Free, no account needed</p></div>
          <div className="downloads">
            {b.downloads_list.map((d) => (
              <a key={d.kind} className="download" href={d.url} download>
                <span><span className="k">{d.label}</span><br /><span className="h">{d.hint}</span></span>
                <span className="small muted">{fmtSize(d.size)}</span>
              </a>
            ))}
          </div>
          {!isCommunity && <p className="tiny muted" style={{ marginTop: 10 }}>Files are Project Gutenberg&apos;s editions, served from our copy and including Project Gutenberg&apos;s licence. You can also get them from the <a href={b.source.url} rel="noopener">official book page</a>.</p>}
        </section>
      )}

      {b.audio.length > 0 && (
        <section className="section">
          <div className="section-head"><h2>Listen</h2><p>Human-read audiobook files</p></div>
          <p className="small"><a href={b.source.url} rel="noopener">Open the audiobook files on Project Gutenberg →</a> ({b.audio.length} files)</p>
        </section>
      )}

      {(b.subjects.length > 0 || b.bookshelves.length > 0) && (
        <section className="section">
          <div className="section-head"><h2>Subjects</h2></div>
          <div className="chips">
            {b.subjects.map((s) => <Link key={s} className="chip" href={`/search?subject=${encodeURIComponent(s)}`}>{s}</Link>)}
            {b.bookshelves.filter((s) => !s.startsWith("Category:")).map((s) => <Link key={s} className="chip" href={`/search?shelf=${encodeURIComponent(s)}`}>{s}</Link>)}
          </div>
        </section>
      )}
      {b.other_editions.length > 0 && <section className="section"><div className="section-head"><h2>Other editions</h2></div><Shelf books={b.other_editions} /></section>}
      {b.more_by_author.length > 0 && <section className="section"><div className="section-head"><h2>More by {authors[0]?.name}</h2><Link className="more" href={`/authors/${authors[0]?.id}`}>All →</Link></div><Shelf books={b.more_by_author} /></section>}
      {b.similar.length > 0 && <section className="section"><div className="section-head"><h2>Readers might also like</h2><p>Books on similar subjects</p></div><Shelf books={b.similar} /></section>}
    </div>
  );
}
