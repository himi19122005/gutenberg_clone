"use client";
import { Fragment, useEffect, useState } from "react";
import { call } from "@/lib/client";

type J = { id: number; kind: string; status: string; attempts: number; max_attempts: number; payload: Record<string, unknown>; last_error: string; result: unknown; created_at: string; finished_at: string | null; locked_by: string | null; heartbeat_at: string | null };
export default function Jobs() {
  const [d, setD] = useState<{ counts: { kind: string; status: string; count: number }[]; jobs: J[] } | null>(null);
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const load = () => call<typeof d>(`/api/admin/jobs?limit=200${status ? `&status=${status}` : ""}`).then(setD);
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, [status]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <p className="muted">Loading…</p>;
  return (
    <>
      <h1 className="page-title" style={{ marginTop: 10 }}>Background jobs</h1>
      <p className="muted small">Catalogue syncs, OCR, cover copies and ebook builds. Failed jobs retry automatically with back-off; you can re-queue them here. Jobs whose worker stops responding are re-queued after 15 minutes.</p>
      <div className="row" style={{ margin: "14px 0" }}>
        {["", "queued", "running", "failed", "done"].map((s) => <button key={s} className={`chip${status === s ? " on" : ""}`} onClick={() => setStatus(s)}>{s || "all"}</button>)}
        <span className="spacer" />
        <button className="btn small" onClick={async () => { await call("/api/admin/jobs/retry-failed", { method: "POST" }); load(); }}>Retry all failed</button>
      </div>
      <div className="chips" style={{ marginBottom: 16 }}>{d.counts.map((c) => <span key={c.kind + c.status} className="chip">{c.kind} · {c.status} <span className="c">{c.count}</span></span>)}</div>
      <div className="table-wrap"><table className="data"><thead><tr><th>#</th><th>Kind</th><th>Status</th><th>Attempts</th><th>Payload</th><th>Created</th><th></th></tr></thead><tbody>
        {d.jobs.map((j) => <Fragment key={j.id}>
          <tr onClick={() => setOpen(open === j.id ? null : j.id)} style={{ cursor: "pointer" }}><td>{j.id}</td><td>{j.kind}</td><td><span className={`badge ${j.status === "done" ? "green" : j.status === "failed" ? "red" : "yellow"}`}>{j.status}</span></td><td>{j.attempts}/{j.max_attempts}</td><td className="tiny">{JSON.stringify(j.payload)}</td><td className="nowrap muted">{new Date(j.created_at).toLocaleString()}</td>
            <td>{["failed", "cancelled", "running"].includes(j.status) && <button className="btn small" onClick={async (e) => { e.stopPropagation(); await call(`/api/admin/jobs/${j.id}/retry`, { method: "POST" }); load(); }}>Retry</button>}
              {j.status === "queued" && <button className="btn small ghost" onClick={async (e) => { e.stopPropagation(); await call(`/api/admin/jobs/${j.id}/cancel`, { method: "POST" }); load(); }}>Cancel</button>}</td></tr>
          {open === j.id && <tr><td colSpan={7}><pre className="tiny" style={{ whiteSpace: "pre-wrap" }}>{j.last_error || JSON.stringify(j.result, null, 1)}</pre></td></tr>}
        </Fragment>)}
      </tbody></table></div>
    </>
  );
}
