import { api } from "@/lib/api";
import { fmtNum } from "@/lib/format";

type O = Record<string, number>;
const LABELS: [string, string][] = [["books", "Books in catalogue"], ["books_available", "Available books"], ["users", "Accounts"], ["active_users_30d", "Active accounts (30 days)"], ["active_volunteers_30d", "Active volunteers (30 days)"],
  ["projects", "Digitisation projects"], ["pages", "Scanned pages"], ["pages_reviewed", "Pages reviewed"], ["open_flags", "Open highlights"], ["corrections", "Volunteer actions"], ["jobs_queued", "Jobs queued"], ["jobs_running", "Jobs running"], ["jobs_failed", "Jobs failed"]];

export default async function AdminHome() {
  const o = await api<O>("/api/admin/overview");
  return (
    <>
      <h1 className="page-title" style={{ marginTop: 10 }}>Overview</h1>
      <p className="muted small">Live counts from the database.</p>
      <div className="cards" style={{ marginTop: 20 }}>{LABELS.map(([k, l]) => <div key={k} className="stat"><div className="v" style={{ color: k === "jobs_failed" && o[k] ? "var(--red)" : undefined }}>{fmtNum(o[k] ?? 0)}</div><div className="l">{l}</div></div>)}</div>
    </>
  );
}
