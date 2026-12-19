import Link from "next/link";
import type { Metadata } from "next";
import { api } from "@/lib/api";
import StartButtons from "./StartButtons";
import { fmtNum } from "@/lib/format";

export const metadata: Metadata = { title: "Volunteer" };
export const dynamic = "force-dynamic";
type P = { id: number; title: string; author: string | null; language: string; year: number | null; description: string | null; status: string; difficulty: string; pages: number; pages_done: number; open_tasks: number; open_flags: number; volunteers: number; cover_page_id: number | null };
type Community = { totals: { actions: number; volunteers: number; pages_reviewed: number; books_published: number }; leaderboard: { name: string; actions: number; pages: number }[]; leaderboard_note: string };

export default async function Volunteer() {
  const [projects, c] = await Promise.all([api<P[]>("/api/volunteer/projects"), api<Community>("/api/volunteer/community")]);
  const active = projects.filter((p) => p.status === "proofreading");
  const other = projects.filter((p) => p.status !== "proofreading");
  return (
    <div className="wrap">
      <section className="hero" style={{ paddingBottom: 10 }}>
        <div className="kicker">Volunteer</div>
        <h1>Rescue a page in <em>five minutes</em>.</h1>
        <p className="lede">Free OCR reads each scanned page and highlights only the words it isn&apos;t sure about. You compare them with the scan and fix what&apos;s wrong. No experience needed.</p>
        <StartButtons />
        <p className="small muted"><Link href="/volunteer/how">How it works</Link> · <Link href="/volunteer/me">My contributions</Link></p>
      </section>
      <div className="stats-strip" style={{ marginBottom: 40 }}>
        <div><strong>{fmtNum(c.totals.pages_reviewed)}</strong>pages reviewed</div>
        <div><strong>{fmtNum(c.totals.actions)}</strong>passages checked</div>
        <div><strong>{fmtNum(c.totals.volunteers)}</strong>volunteers</div>
        <div><strong>{fmtNum(c.totals.books_published)}</strong>books published</div>
      </div>
      <section className="section">
        <div className="section-head"><h2>Books being digitised</h2><p>Pick one you like, or let us choose a page for you</p></div>
        {active.length === 0 && <div className="empty"><h3>No books need proofreading right now</h3><p>Check back soon: new scans are added by our administrators.</p></div>}
        <div className="tiles" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))" }}>
          {active.map((p) => (
            <Link key={p.id} href={`/volunteer/projects/${p.id}`} className="tile" style={{ padding: 20 }}>
              <div className="t">{p.title}</div>
              <div className="small muted">{[p.author, p.year, p.language.toUpperCase()].filter(Boolean).join(" · ")}</div>
              <div className="progress" style={{ margin: "14px 0 6px" }}><i style={{ width: `${p.pages ? (p.pages_done / p.pages) * 100 : 0}%` }} /></div>
              <div className="small muted">{p.pages_done} of {p.pages} pages done · {p.open_flags} passages to check{p.difficulty === "historical" ? " · historical typography" : ""}</div>
            </Link>
          ))}
        </div>
      </section>
      {other.length > 0 && (
        <section className="section">
          <div className="section-head"><h2>Finishing touches and finished books</h2></div>
          <div className="chips">{other.map((p) => <Link key={p.id} className="chip" href={`/volunteer/projects/${p.id}`}>{p.title} <span className="c">{p.status}</span></Link>)}</div>
        </section>
      )}
      {c.leaderboard.length > 0 && (
        <section className="section">
          <div className="section-head"><h2>Thank you</h2><p>Most active this month</p></div>
          <table className="data" style={{ maxWidth: 520 }}><tbody>{c.leaderboard.map((l, i) => <tr key={i}><td>{l.name}</td><td className="muted">{l.actions} passages · {l.pages} pages</td></tr>)}</tbody></table>
          <p className="tiny muted" style={{ marginTop: 8 }}>{c.leaderboard_note}</p>
        </section>
      )}
    </div>
  );
}
