import Link from "next/link";
import { api } from "@/lib/api";
import type { AuthorCard, BookCard as B } from "@/lib/types";
import { Shelf } from "@/components/BookCard";
import Cover from "@/components/Cover";
import SearchBox from "@/components/SearchBox";
import { fmtNum, initials, lifespan, palette } from "@/lib/format";

type Home = {
  featured: B[];
  popular: B[];
  recent: B[];
  collections: { slug: string; title: string; shelf: string; blurb: string; count: number; books: B[] }[];
  genres: { name: string; count: number }[];
  periods: { key: string; label: string; count: number }[];
  languages: { code: string; name: string; count: number }[];
  authors: AuthorCard[];
  movements: string[];
  stats: { books: number; texts: number; audiobooks: number; languages: number; authors: number; last_sync: string | null };
};

export const revalidate = 300;

export default async function HomePage() {
  const h = await api<Home>("/api/home", { revalidate: 300 });
  const maxPeriod = Math.max(...h.periods.map((p) => p.count), 1);
  const [hero1, hero2, hero3, ...featuredRest] = h.featured;
  return (
    <>
      <section className="hero wrap">
        <div className="kicker">A free library of {fmtNum(h.stats.books)} titles</div>
        <h1>Every book in Project Gutenberg, <em>beautifully</em> readable.</h1>
        <p className="lede">Classics, curiosities and forgotten treasures in the public domain. Read them here, download them for your e-reader, or help bring the next one to life.</p>
        <SearchBox big autoFocus={false} />
        <div className="hints">
          Try <Link href="/search?q=Jane%20Austen">Jane Austen</Link> · <Link href="/search?genre=Science%20Fiction%20%26%20Fantasy">early science fiction</Link> ·{" "}
          <Link href="/search?subject=Ghost%20stories">ghost stories</Link> · <Link href="/random">surprise me</Link>
        </div>
        <div className="stats-strip">
          <div><strong>{fmtNum(h.stats.texts)}</strong>books</div>
          <div><strong>{fmtNum(h.stats.authors)}</strong>authors</div>
          <div><strong>{h.stats.languages}</strong>languages</div>
          <div><strong>{fmtNum(h.stats.audiobooks)}</strong>audiobooks</div>
        </div>
      </section>

      <div className="wrap">
        {hero1 && (
          <section className="section feature">
            <div>
              <div className="kicker">Featured</div>
              <h2 style={{ marginBottom: 12 }}>Start with a classic</h2>
              <p className="serif" style={{ fontSize: "1.05rem", color: "var(--ink-2)", maxWidth: "48ch" }}>
                Hand-picked books that readers return to again and again, from Austen&apos;s drawing rooms to Melville&apos;s whaling ship. Each one opens in a calm, adjustable reader, or downloads in seconds.
              </p>
              <div className="chips" style={{ marginTop: 18 }}>
                {[hero1, hero2, hero3, ...featuredRest.slice(0, 5)].filter(Boolean).map((b) => (
                  <Link key={b.id} href={`/books/${b.id}`} className="chip">{b.title.split(/[:;]/)[0]}</Link>
                ))}
              </div>
            </div>
            <div className="covers">
              {[hero1, hero2, hero3].filter(Boolean).map((b) => (
                <Link key={b.id} href={`/books/${b.id}`} aria-label={b.title}><Cover id={b.id} title={b.title} authors={b.authors} src={b.cover} /></Link>
              ))}
            </div>
          </section>
        )}

        <section className="section">
          <div className="section-head"><h2>Most read this month</h2><Link className="more" href="/search?sort=popular">See all →</Link></div>
          <Shelf books={h.popular} />
        </section>

        <section className="section">
          <div className="section-head"><h2>Recently added</h2><p>New to Project Gutenberg</p><Link className="more" href="/search?sort=newest">See all →</Link></div>
          <Shelf books={h.recent} />
        </section>

        <section className="section">
          <div className="section-head"><h2>Browse by genre</h2></div>
          <div className="tiles">
            {h.genres.slice(0, 16).map((g) => (
              <Link key={g.name} className="tile" href={`/search?genre=${encodeURIComponent(g.name)}&sort=popular`}>
                <div className="t">{g.name}</div>
                <div className="n">{fmtNum(g.count)} books</div>
              </Link>
            ))}
          </div>
        </section>

        <section className="section">
          <div className="section-head"><h2>Travel through time</h2><p>Books by historical period</p></div>
          <div className="timeline">
            {h.periods.map((p) => (
              <Link key={p.key} href={`/search?period=${p.key}&sort=popular`}>
                <div className="label">{p.label}</div>
                <div className="n">{fmtNum(p.count)}</div>
                <div className="bar" style={{ width: `${Math.max(6, (p.count / maxPeriod) * 100)}%` }} />
              </Link>
            ))}
          </div>
          <p className="tiny muted" style={{ marginTop: 10 }}>Periods are estimated from the original publication year where the catalogue records it, otherwise from the author&apos;s lifetime.</p>
        </section>

        <section className="section">
          <div className="section-head"><h2>Collections</h2><Link className="more" href="/collections">All collections →</Link></div>
          {h.collections.map((c) => (
            <div key={c.slug} className="collection-row">
              <div>
                <h3>{c.title}</h3>
                <p className="muted serif">{c.blurb}</p>
                <Link href={`/search?shelf=${encodeURIComponent(c.shelf)}&sort=popular`} className="small">{fmtNum(c.count)} books →</Link>
              </div>
              <Shelf books={c.books} />
            </div>
          ))}
        </section>

        <section className="section">
          <div className="section-head"><h2>Notable authors</h2><Link className="more" href="/authors">All authors →</Link></div>
          <div className="author-list">
            {h.authors.map((a) => {
              const [bg] = palette(a.id);
              return (
                <Link key={a.id} href={`/authors/${a.id}`}>
                  <span className="monogram" style={{ background: bg }}>{initials(a.name)}</span>
                  <span><span style={{ fontWeight: 600 }}>{a.name}</span><br /><span className="small muted">{lifespan(a.birth, a.death)} · {a.books} books</span></span>
                </Link>
              );
            })}
          </div>
        </section>

        <section className="section">
          <div className="section-head"><h2>Literary movements</h2><p>A curated starting point</p></div>
          <div className="chips">
            {h.movements.map((m) => <Link key={m} className="chip" href={`/search?movement=${encodeURIComponent(m)}&sort=popular`}>{m}</Link>)}
          </div>
        </section>

        <section className="section">
          <div className="section-head"><h2>Read in your language</h2></div>
          <div className="chips">
            {h.languages.map((l) => <Link key={l.code} className="chip" href={`/search?language=${l.code}&sort=popular`}>{l.name} <span className="c">{fmtNum(l.count)}</span></Link>)}
          </div>
        </section>

        <section className="section feature" style={{ gridTemplateColumns: "1fr auto" }}>
          <div>
            <div className="kicker">Volunteer</div>
            <h2 style={{ marginBottom: 10 }}>Have five minutes? Rescue a page.</h2>
            <p className="serif muted" style={{ maxWidth: "56ch" }}>Our OCR reads scanned books for you and highlights only the words it is unsure about. Compare a few highlighted words with the original scan, fix what&apos;s wrong, and you&apos;ve helped preserve a book.</p>
          </div>
          <Link href="/volunteer" className="btn primary">Start proofreading</Link>
        </section>
        {h.stats.last_sync && <p className="tiny muted">Catalogue last synchronised with Project Gutenberg on {new Date(h.stats.last_sync).toUTCString()}.</p>}
      </div>
    </>
  );
}

