import type { Metadata } from "next";
import { redirect } from "next/navigation";
import Link from "next/link";
import { apiOrNull } from "@/lib/api";

export const metadata: Metadata = { title: "My contributions" };
export const dynamic = "force-dynamic";
type D = {
  user: { id: number; name: string; level: number; on_leaderboard: boolean };
  totals: { corrected: number; confirmed: number; escalated: number; page_edits: number; pages_touched: number; pages_completed: number; minutes: number; books: number };
  books: { id: number; title: string; status: string; actions: number }[];
  recent: { id: number; action: string; before: string | null; after: string | null; at: string; page: number; book: string; reverted: boolean }[];
  achievements: { code: string; title: string; description: string; earned_at: string }[];
  all_achievements: { code: string; title: string; description: string }[];
  activity: { day: string; count: number }[];
};
const LEVEL = ["", "Newcomer", "Experienced proofreader", "Formatter & reviewer"];

export default async function Me() {
  const d = await apiOrNull<D>("/api/volunteer/me");
  if (!d) redirect("/login?next=/volunteer/me");
  const have = new Set(d.achievements.map((a) => a.code));
  const days = new Map(d.activity.map((a) => [a.day, a.count]));
  const cells = Array.from({ length: 84 }, (_, i) => { const dt = new Date(Date.now() - (83 - i) * 86400000).toISOString().slice(0, 10); return days.get(dt) ?? 0; });
  return (
    <div className="wrap">
      <div className="kicker" style={{ marginTop: 40 }}>Your contributions</div>
      <h1>Thank you, {d.user.name}.</h1>
      <p className="muted">{LEVEL[d.user.level]}{d.user.level < 2 ? " · after 25 pages with few reverted fixes you can help with older typography" : ""}</p>
      <div className="cards" style={{ margin: "26px 0" }}>
        <div className="stat"><div className="v">{d.totals.pages_completed}</div><div className="l">pages completed</div></div>
        <div className="stat"><div className="v">{d.totals.corrected}</div><div className="l">passages corrected</div></div>
        <div className="stat"><div className="v">{d.totals.confirmed}</div><div className="l">passages confirmed</div></div>
        <div className="stat"><div className="v">{d.totals.books}</div><div className="l">books helped</div></div>
        <div className="stat"><div className="v">{Math.round(d.totals.minutes)}</div><div className="l">minutes spent</div></div>
      </div>
      <h2 style={{ fontSize: "1.3rem" }}>Last 12 weeks</h2>
      <div className="heat" style={{ maxWidth: 400, margin: "10px 0 30px" }}>{cells.map((c, i) => <i key={i} title={`${c}`} style={{ background: c ? `color-mix(in srgb, var(--accent) ${Math.min(100, 25 + c * 8)}%, transparent)` : undefined }} />)}</div>
      <h2 style={{ fontSize: "1.3rem" }}>Achievements</h2>
      <div className="tiles" style={{ margin: "12px 0 30px" }}>
        {d.all_achievements.map((a) => <div key={a.code} className="tile" style={{ opacity: have.has(a.code) ? 1 : 0.45 }}><div className="t">{have.has(a.code) ? "★ " : "☆ "}{a.title}</div><div className="n">{a.description}</div></div>)}
      </div>
      {d.books.length > 0 && <><h2 style={{ fontSize: "1.3rem" }}>Books you&apos;ve helped</h2><ul>{d.books.map((b) => <li key={b.id}><Link href={`/volunteer/projects/${b.id}`}>{b.title}</Link> <span className="muted small">· {b.actions} actions · {b.status}</span></li>)}</ul></>}
      <h2 style={{ fontSize: "1.3rem", marginTop: 30 }}>Recent work</h2>
      {d.recent.length === 0 ? <p className="muted">Nothing yet. <Link href="/volunteer">Start with five minutes →</Link></p> : (
        <div className="table-wrap"><table className="data"><thead><tr><th>When</th><th>Book</th><th>Action</th><th>Change</th></tr></thead><tbody>
          {d.recent.map((r) => <tr key={r.id}><td className="nowrap muted">{new Date(r.at).toLocaleString()}</td><td>{r.book} · p.{r.page}</td><td>{r.action}{r.reverted ? " (undone by a reviewer)" : ""}</td><td className="serif">{r.action === "correct" ? <>{r.before} → <strong>{r.after}</strong></> : r.before?.slice(0, 60)}</td></tr>)}
        </tbody></table></div>)}
    </div>
  );
}
