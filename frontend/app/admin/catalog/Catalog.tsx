"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { call } from "@/lib/client";
import { fmtNum } from "@/lib/format";

type Run = { id: number; kind: string; status: string; started_at: string; finished_at: string | null; source_records: number; inserted: number; updated: number; unchanged: number; failed: number; withdrawn: number; duplicates: number; format_changes: number; stats: Record<string, unknown>; source_last_modified: string | null };
type C = { totals: Record<string, number>; formats: Record<string, number>; pending_sync_jobs: number; last_verification: Run | null; runs: Run[]; errors: { id: number; book_id: number; stage: string; message: string; attempts: number; at: string }[];
  changes: { book_id: number; change: string; detail: Record<string, unknown>; at: string; title: string }[]; recently_added: { id: number; title: string; authors: string; first_seen: string }[]; missing_files: { book_id: number; title: string; kind: string; url: string; http_status: number; checked: string }[] };

type AdminBook = { id: number; title: string; authors: string; available: boolean; reason: string | null; source: string; duplicate_group: number | null; updated_at: string | null; formats: { kind: string; status: string; http_status: number | null }[] };

function ManageBook() {
  const [num, setNum] = useState("");
  const [b, setB] = useState<AdminBook | null>(null);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState<string | null>(null);
  async function find(e?: React.FormEvent) {
    e?.preventDefault();
    setNote(null);
    try { setB(await call<AdminBook>(`/api/admin/books/${Number(num)}`)); } catch (err) { setB(null); setNote((err as Error).message); }
  }
  async function setAvailable(available: boolean) {
    if (!b) return;
    try { await call(`/api/admin/books/${b.id}`, { method: "PATCH", body: { is_available: available, reason } }); setReason(""); find(); setNote(available ? "The book is visible again." : "The book is hidden from the library."); }
    catch (err) { setNote((err as Error).message); }
  }
  async function refresh() {
    if (!b) return;
    try { const r = await call<{ job_id: number }>("/api/admin/catalog/sync", { body: { kind: "ids", ids: [b.id] } }); setNote(`Refreshing from Project Gutenberg (job #${r.job_id}).`); }
    catch (err) { setNote((err as Error).message); }
  }
  return (
    <div className="card" style={{ padding: 18, margin: "18px 0" }}>
      <form className="row" onSubmit={find}>
        <label className="small" htmlFor="booknum">Manage a book</label>
        <input id="booknum" type="text" className="input" style={{ width: 160 }} inputMode="numeric" placeholder="Ebook number" value={num} onChange={(e) => setNum(e.target.value.replace(/\D/g, ""))} />
        <button className="btn small" type="submit" disabled={!num}>Find</button>
        {note && <span className="small muted">{note}</span>}
      </form>
      {b && (
        <div style={{ marginTop: 14 }}>
          <p><Link href={`/books/${b.id}`}><strong>{b.title}</strong></Link> <span className="muted">{b.authors} · #{b.id} · {b.available ? "visible" : "hidden"}{b.duplicate_group ? ` · possible duplicate (group ${b.duplicate_group})` : ""}</span></p>
          {b.reason && <p className="small muted">{b.reason}</p>}
          <p className="small muted">Files: {b.formats.map((f) => `${f.kind} (${f.status}${f.http_status ? " " + f.http_status : ""})`).join(", ") || "none"}</p>
          <div className="row">
            <button className="btn small" onClick={refresh}>Refresh from Project Gutenberg</button>
            {b.available ? (
              <>
                <input type="text" className="input" style={{ minWidth: 260 }} placeholder="Reason for hiding (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
                <button className="btn small danger" disabled={!reason.trim()} onClick={() => setAvailable(false)}>Hide from library</button>
              </>
            ) : (
              <button className="btn small" onClick={() => setAvailable(true)}>Show in library</button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default function Catalog() {
  const [c, setC] = useState<C | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = () => call<C>("/api/admin/catalog").then(setC);
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, []);
  async function sync(kind: string) {
    try { const r = await call<{ job_id: number }>("/api/admin/catalog/sync", { body: { kind } }); setMsg(`Queued job #${r.job_id} (${kind}).`); load(); } catch (e) { setMsg((e as Error).message); }
  }
  if (!c) return <p className="muted">Loading…</p>;
  const v = c.last_verification;
  const vs = (v?.stats ?? {}) as Record<string, number | string>;
  return (
    <>
      <h1 className="page-title" style={{ marginTop: 10 }}>Catalogue synchronisation</h1>
      <div className="cards" style={{ margin: "20px 0" }}>
        <div className="stat"><div className="v">{fmtNum(c.totals.records)}</div><div className="l">records in database</div></div>
        <div className="stat"><div className="v">{fmtNum(c.totals.available)}</div><div className="l">available</div></div>
        <div className="stat"><div className="v">{fmtNum(c.totals.unavailable)}</div><div className="l">unavailable (no readable file / withdrawn)</div></div>
        <div className="stat"><div className="v">{fmtNum(c.errors.length)}</div><div className="l">open import errors</div></div>
        <div className="stat"><div className="v">{fmtNum(c.formats.missing ?? 0)}</div><div className="l">files found missing</div></div>
        <div className="stat"><div className="v">{fmtNum(c.pending_sync_jobs)}</div><div className="l">sync jobs pending</div></div>
      </div>
      {v && (
        <div className={`notice ${v.status === "verified" ? "success" : ""}`}>
          <strong>Last verification ({new Date(v.finished_at ?? v.started_at).toLocaleString()}): {v.status === "verified" ? "matches the source" : "differences found"}.</strong>{" "}
          Source RDF records: {fmtNum(Number(vs.rdf_records ?? 0))} · database: {fmtNum(Number(vs.db_records ?? 0))} · missing in database: {String(vs.missing_in_db_count ?? "?")} · field mismatches: {String(vs.field_mismatches ?? "?")}
          {vs.csv_records !== undefined && <> · CSV catalogue: {fmtNum(Number(vs.csv_records))} records, {String(vs.csv_ids_missing_in_db_count)} missing</>}
        </div>
      )}
      <div className="row" style={{ margin: "18px 0" }}>
        <button className="btn small" onClick={() => sync("incremental")}>Fetch today&apos;s new books</button>
        <button className="btn small" onClick={() => sync("full")}>Full re-import</button>
        <button className="btn small" onClick={() => sync("verify")}>Verify against source</button>
        <button className="btn small" onClick={() => sync("retry")}>Retry failed records</button>
        <button className="btn small" onClick={() => sync("availability")}>Check file availability</button>
        {msg && <span className="small muted">{msg}</span>}
      </div>
      <ManageBook />
      <h2 style={{ fontSize: "1.25rem", margin: "26px 0 10px" }}>Runs</h2>
      <div className="table-wrap"><table className="data"><thead><tr><th>#</th><th>Kind</th><th>Status</th><th>Started</th><th>Source</th><th>New</th><th>Updated</th><th>Unchanged</th><th>Failed</th><th>Withdrawn</th><th>Dupes</th><th>File changes</th></tr></thead><tbody>
        {c.runs.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.kind}</td><td><span className={`badge ${r.status === "done" || r.status === "verified" ? "green" : r.status === "running" ? "yellow" : "red"}`}>{r.status}</span></td><td className="nowrap">{new Date(r.started_at).toLocaleString()}</td>
          <td>{fmtNum(r.source_records)}</td><td>{fmtNum(r.inserted)}</td><td>{fmtNum(r.updated)}</td><td>{fmtNum(r.unchanged)}</td><td>{r.failed}</td><td>{r.withdrawn}</td><td>{r.duplicates}</td><td>{r.format_changes}</td></tr>)}
      </tbody></table></div>
      <h2 style={{ fontSize: "1.25rem", margin: "26px 0 10px" }}>Import errors</h2>
      {c.errors.length === 0 ? <p className="muted small">None.</p> : <table className="data"><tbody>{c.errors.map((e) => <tr key={e.id}><td>{e.book_id}</td><td>{e.stage}</td><td className="small">{e.message}</td><td>{e.attempts}×</td></tr>)}</tbody></table>}
      <h2 style={{ fontSize: "1.25rem", margin: "26px 0 10px" }}>Recently synchronised books</h2>
      <table className="data"><tbody>{c.recently_added.map((b) => <tr key={b.id}><td>{b.id}</td><td><Link href={`/books/${b.id}`}>{b.title}</Link></td><td className="muted">{b.authors}</td></tr>)}</tbody></table>
      <h2 style={{ fontSize: "1.25rem", margin: "26px 0 10px" }}>Changes detected</h2>
      {c.changes.length === 0 ? <p className="muted small">None yet.</p> : <table className="data"><tbody>{c.changes.map((x, i) => <tr key={i}><td>{x.book_id}</td><td>{x.title}</td><td>{x.change}</td><td className="tiny">{JSON.stringify(x.detail).slice(0, 160)}</td><td className="nowrap muted">{new Date(x.at).toLocaleDateString()}</td></tr>)}</tbody></table>}
      <h2 style={{ fontSize: "1.25rem", margin: "26px 0 10px" }}>Missing files</h2>
      {c.missing_files.length === 0 ? <p className="muted small">No missing files found so far.</p> : <table className="data"><tbody>{c.missing_files.map((m, i) => <tr key={i}><td>{m.book_id}</td><td>{m.title}</td><td>{m.kind}</td><td>{m.http_status}</td></tr>)}</tbody></table>}
    </>
  );
}
