import Link from "next/link";
import type { Metadata } from "next";
import { api } from "@/lib/api";
import type { SearchResult } from "@/lib/types";
import BookCard from "@/components/BookCard";
import Cover from "@/components/Cover";
import SortSelect from "./SortSelect";
import { fmtNum, langName } from "@/lib/format";

type SP = Record<string, string | undefined>;
const KEYS = ["q", "title", "author", "author_id", "subject", "shelf", "genre", "language", "period", "movement", "format", "media_type", "sort", "view", "page"] as const;

export async function generateMetadata({ searchParams }: { searchParams: Promise<SP> }): Promise<Metadata> {
  const sp = await searchParams;
  return { title: sp.q ? `“${sp.q}”` : "Browse the library" };
}

function href(sp: SP, change: SP) {
  const next: SP = { ...sp, ...change };
  if (!("page" in change)) delete next.page;
  const qs = KEYS.filter((k) => next[k]).map((k) => `${k}=${encodeURIComponent(next[k]!)}`).join("&");
  return `/search${qs ? `?${qs}` : ""}`;
}

export default async function SearchPage({ searchParams }: { searchParams: Promise<SP> }) {
  const sp = await searchParams;
  const params = new URLSearchParams();
  KEYS.forEach((k) => { if (sp[k] && k !== "view") params.set(k, sp[k]!); });
  params.set("per_page", "30");
  const r = await api<SearchResult>(`/api/books?${params.toString()}`);
  const page = Number(sp.page ?? 1);
  const view = sp.view === "list" ? "list" : "grid";
  const active: [string, string][] = (["author", "subject", "shelf", "genre", "language", "period", "movement", "format", "title"] as const)
    .filter((k) => sp[k]).map((k) => [k, k === "language" ? langName(sp[k]!) : k === "period" ? (r.facets.periods.find((p) => p.value === sp.period)?.label ?? sp[k]!) : sp[k]!.replace(/^Category: /, "")]);
  const heading = sp.q ? `Results for “${sp.q}”` : sp.shelf ? sp.shelf.replace(/^Category: /, "") : sp.genre ?? sp.movement ?? sp.subject ?? "All books";

  return (
    <div className="wrap">
      <h1 className="page-title" style={{ fontSize: "2.2rem" }}>{heading}</h1>
      <div className="search-layout">
        <aside className="facets" aria-label="Filters">
          <form action="/search" className="stack" style={{ marginTop: 6 }}>
            {sp.q && <input type="hidden" name="q" value={sp.q} />}
            <label className="field"><span>Author</span><input type="text" name="author" defaultValue={sp.author} placeholder="e.g. Dickens" /></label>
            <label className="field"><span>Title contains</span><input type="text" name="title" defaultValue={sp.title} /></label>
            <label className="field"><span>Subject</span><input type="text" name="subject" defaultValue={sp.subject} placeholder="e.g. Whaling" /></label>
            <label className="field"><span>Format</span>
              <select name="format" defaultValue={sp.format ?? ""}>
                <option value="">Any format</option><option value="epub3">EPUB 3</option><option value="kf8">Kindle</option><option value="html">HTML</option><option value="txt">Plain text</option>
              </select>
            </label>
            <label className="field"><span>Type</span>
              <select name="media_type" defaultValue={sp.media_type ?? "Text"}>
                <option value="Text">Books</option><option value="Sound">Audiobooks</option><option value="any">Everything</option>
              </select>
            </label>
            {(["genre", "language", "period", "movement", "sort", "shelf"] as const).map((k) => sp[k] ? <input key={k} type="hidden" name={k} value={sp[k]} /> : null)}
            <button className="btn small" type="submit">Apply</button>
          </form>
          {r.facets.languages.length > 0 && <>
            <h4>Language</h4>
            {r.facets.languages.slice(0, 10).map((f) => (
              <Link key={f.value} className={sp.language === f.value ? "on" : ""} href={href(sp, { language: sp.language === f.value ? undefined : f.value })}><span>{f.label}</span><span className="c">{fmtNum(f.count)}</span></Link>
            ))}
          </>}
          {r.facets.genres.length > 0 && <>
            <h4>Genre</h4>
            {r.facets.genres.slice(0, 14).map((f) => (
              <Link key={f.value} className={sp.genre === f.value ? "on" : ""} href={href(sp, { genre: sp.genre === f.value ? undefined : f.value })}><span>{f.label}</span><span className="c">{fmtNum(f.count)}</span></Link>
            ))}
          </>}
          {r.facets.periods.length > 0 && <>
            <h4>Period</h4>
            {r.facets.periods.map((f) => (
              <Link key={f.value} className={sp.period === f.value ? "on" : ""} href={href(sp, { period: sp.period === f.value ? undefined : f.value })}><span>{f.label}</span><span className="c">{fmtNum(f.count)}</span></Link>
            ))}
          </>}
        </aside>

        <section aria-live="polite">
          <div className="results-head">
            <strong>{fmtNum(r.total)} {r.total === 1 ? "book" : "books"}</strong>
            {active.map(([k, label]) => (
              <Link key={k} className="chip on" href={href(sp, { [k]: undefined })} aria-label={`Remove filter ${label}`}>{label} ✕</Link>
            ))}
            <span className="spacer" />
            <SortSelect value={sp.sort ?? (sp.q ? "relevance" : "popular")} />
            <Link className="icon-btn" href={href(sp, { view: view === "grid" ? "list" : "grid" })} aria-label="Change view">{view === "grid" ? "☰ List" : "▦ Grid"}</Link>
          </div>
          {r.did_you_mean && <p className="notice">No exact matches. Did you mean <Link href={href(sp, { q: r.did_you_mean })}><strong>{r.did_you_mean}</strong></Link>?</p>}
          {r.total === 0 && !r.did_you_mean && (
            <div className="empty"><h3>Nothing found</h3><p>Try fewer words, check the spelling, or remove a filter.</p></div>
          )}
          {view === "grid" ? (
            <div className="grid-books">{r.results.map((b) => <BookCard key={b.id} b={b} />)}</div>
          ) : (
            <div className="result-list">
              {r.results.map((b) => (
                <Link key={b.id} className="result" href={`/books/${b.id}`}>
                  <Cover id={b.id} title={b.title} authors={b.authors} src={b.cover} />
                  <div>
                    <div className="title">{b.title}</div>
                    <div className="by">{b.authors || "Anonymous"}</div>
                    <div className="tags">{[b.languages.map(langName).join(", "), ...b.genres, `${fmtNum(b.downloads)} downloads last month`].filter(Boolean).join(" · ")}</div>
                  </div>
                </Link>
              ))}
            </div>
          )}
          {r.pages > 1 && (
            <nav className="pager" aria-label="Pages">
              {page > 1 && <Link href={href(sp, { page: String(page - 1) })}>← Prev</Link>}
              {pageNumbers(page, r.pages).map((n, i) => n === 0 ? <span key={`e${i}`}>…</span> : n === page ? <span key={n} className="cur">{n}</span> : <Link key={n} href={href(sp, { page: String(n) })}>{n}</Link>)}
              {page < r.pages && <Link href={href(sp, { page: String(page + 1) })}>Next →</Link>}
            </nav>
          )}
        </section>
      </div>
    </div>
  );
}

function pageNumbers(cur: number, total: number): number[] {
  const s = new Set([1, 2, total - 1, total, cur - 1, cur, cur + 1].filter((n) => n >= 1 && n <= total));
  const arr = [...s].sort((a, b) => a - b);
  const out: number[] = [];
  arr.forEach((n, i) => { if (i && n - arr[i - 1] > 1) out.push(0); out.push(n); });
  return out;
}
