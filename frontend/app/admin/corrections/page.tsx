"use client";
import { useEffect, useState } from "react";
import { call } from "@/lib/client";

type C = { id: number; action: string; before: string | null; after: string | null; at: string; reverted: boolean; seconds: number | null; user: string; page_id: number; page: number; book: string };
export default function Corrections() {
  const [rows, setRows] = useState<C[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const load = () => call<C[]>("/api/admin/corrections?limit=300").then(setRows);
  useEffect(() => { load(); }, []);
  return (
    <>
      <h1 className="page-title" style={{ marginTop: 10 }}>Volunteer corrections</h1>
      <p className="muted small">Every decision is recorded with the text before and after. Undoing one re-opens the highlight and keeps the full history.</p>
      {err && <p className="error">{err}</p>}
      <div className="table-wrap"><table className="data"><thead><tr><th>When</th><th>Volunteer</th><th>Book / page</th><th>Action</th><th>Change</th><th>Time</th><th></th></tr></thead><tbody>
        {rows.map((c) => <tr key={c.id} style={{ opacity: c.reverted ? 0.5 : 1 }}><td className="nowrap muted">{new Date(c.at).toLocaleString()}</td><td>{c.user}</td><td>{c.book} · p.{c.page}</td><td>{c.action}</td>
          <td className="serif">{c.action === "correct" ? <>{c.before} → <strong>{c.after}</strong></> : (c.before ?? "").slice(0, 80)}</td><td className="muted">{c.seconds ? `${Math.round(c.seconds)}s` : ""}</td>
          <td>{!c.reverted && c.action === "correct" && <button className="btn small ghost danger" onClick={async () => { try { await call(`/api/admin/corrections/${c.id}/revert`, { method: "POST" }); load(); } catch (e) { setErr((e as Error).message); } }}>Undo</button>}{c.reverted && "undone"}</td></tr>)}
      </tbody></table></div>
    </>
  );
}
