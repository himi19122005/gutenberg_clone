"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { call } from "@/lib/client";
import { fmtSize } from "@/lib/format";

type Check = { code: string; ok: boolean; blocking: boolean; message: string; detail: unknown };
type Pub = { id: number; version: number; status: string; checks: Record<string, unknown>; toc: { title: string }[]; review_note: string | null; created_at: string; published_at: string | null };
type D = {
  id: number; title: string; author: string | null; status: string; pages: number; pages_done: number; open_flags: number; open_tasks: number; volunteers: number; ocr_lang: string; source_notes: string | null; clearance_note: string | null;
  files: { id: number; filename: string; size: number; mime: string; pages: number | null; status: string; error: string | null }[];
  pages_detail: { id: number; seq: number; status: string; risk: number; label: string | null; damage: number | null; mean_conf: number | null; open_flags: number; flags: number }[];
  ocr_jobs: Record<string, number>; tasks: { kind: string; status: string; count: number }[]; flags: { severity: string; status: string; count: number }[];
  qa: { id: number; passed: boolean; results: { checks: Check[]; pages: number; corrections: number }; at: string } | null; publications: Pub[]; library_book_id: number | null;
};
const STAGES = ["setup", "processing", "proofreading", "formatting", "qc", "published"];

export default function ProjectAdmin({ id }: { id: number }) {
  const [d, setD] = useState<D | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => call<D>(`/api/admin/projects/${id}`).then(setD), [id]);
  useEffect(() => { load(); const t = setInterval(load, 8000); return () => clearInterval(t); }, [load]);
  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(label); setMsg(null);
    try { await fn(); await load(); } catch (e) { setMsg((e as Error).message); } finally { setBusy(null); }
  }
  async function upload(e: React.ChangeEvent<HTMLInputElement>) {
    if (!e.target.files?.length) return;
    const form = new FormData();
    Array.from(e.target.files).forEach((f) => form.append("files", f));
    await act("upload", () => call(`/api/admin/projects/${id}/files`, { form }));
    e.target.value = "";
  }
  if (!d) return <p className="muted">Loading…</p>;
  const ocrDone = d.pages_detail.filter((p) => p.status !== "pending_ocr").length;
  return (
    <>
      <div className="kicker" style={{ marginTop: 10 }}>Project #{d.id}</div>
      <h1 style={{ fontSize: "2rem" }}>{d.title}</h1>
      <p className="muted">{d.author} · OCR model {d.ocr_lang} · <Link href={`/volunteer/projects/${d.id}`}>volunteer view</Link></p>
      <div className="row" style={{ margin: "16px 0", gap: 6 }}>
        {STAGES.map((s, i) => <span key={s} className={`badge${s === d.status ? " accent" : STAGES.indexOf(d.status) > i ? " green" : ""}`}>{i + 1}. {s}</span>)}
      </div>
      {msg && <div className="error">{msg}</div>}

      <section className="panel" style={{ margin: "18px 0" }}>
        <h3>1 · Source files</h3>
        <p className="small muted">Upload a PDF, a ZIP of page images, or images (PNG, JPEG, TIFF). Originals are kept unchanged; pages are extracted at 300 dpi and OCR runs in the background.</p>
        <input type="file" multiple accept=".pdf,.zip,.png,.jpg,.jpeg,.tif,.tiff" onChange={upload} disabled={!!busy} />
        {busy === "upload" && <span className="small muted"> Uploading…</span>}
        {d.files.length > 0 && <table className="data" style={{ marginTop: 12 }}><tbody>{d.files.map((f) => <tr key={f.id}><td>{f.filename}</td><td>{fmtSize(f.size)}</td><td>{f.pages ?? "…"} pages</td><td><span className={`badge ${f.status === "failed" ? "red" : f.status === "extracted" ? "green" : "yellow"}`}>{f.status}</span> {f.error}</td></tr>)}</tbody></table>}
      </section>

      <section className="panel" style={{ margin: "18px 0" }}>
        <h3>2 · OCR and analysis</h3>
        <p className="small">{ocrDone} of {d.pages} pages processed · jobs: {Object.entries(d.ocr_jobs).map(([k, v]) => `${v} ${k}`).join(", ") || "none"}</p>
        <div className="progress"><i style={{ width: `${d.pages ? (ocrDone / d.pages) * 100 : 0}%` }} /></div>
        <p className="small" style={{ marginTop: 10 }}>Highlights: {d.flags.map((f) => `${f.count} ${f.severity} ${f.status}`).join(" · ") || "none yet"}</p>
        <button className="btn small" disabled={!!busy} onClick={() => act("reprocess", () => call(`/api/admin/projects/${id}/reprocess`, { method: "POST" }))}>Re-queue unprocessed pages</button>
      </section>

      <section className="panel" style={{ margin: "18px 0" }}>
        <h3>3 · Volunteer review</h3>
        <p className="small">{d.pages_done} of {d.pages} pages reviewed · {d.open_flags} highlights open · {d.volunteers} volunteers</p>
        <p className="small muted">Tasks: {d.tasks.map((t) => `${t.count} ${t.kind} ${t.status}`).join(" · ") || "none"}</p>
        <div className="row">
          {d.status === "processing" && <button className="btn small" onClick={() => act("status", () => call(`/api/admin/projects/${id}/status`, { body: { status: "proofreading" } }))}>Open for volunteers</button>}
        </div>
        <details style={{ marginTop: 10 }}><summary className="small">Pages ({d.pages_detail.length})</summary>
          <table className="data"><thead><tr><th>Page</th><th>Status</th><th>Risk</th><th>Damage</th><th>Mean conf.</th><th>Highlights</th></tr></thead><tbody>
            {d.pages_detail.map((p) => <tr key={p.id}><td><Link href={`/volunteer/work?page=${p.id}`}>{p.seq}{p.label ? ` (p.${p.label})` : ""}</Link></td><td>{p.status}</td><td>{p.risk?.toFixed(2)}</td><td>{p.damage?.toFixed(2)}</td><td>{p.mean_conf?.toFixed(0)}</td><td>{p.open_flags}/{p.flags}</td></tr>)}
          </tbody></table></details>
      </section>

      <section className="panel" style={{ margin: "18px 0" }}>
        <h3>4 · Automated quality checks</h3>
        <button className="btn small" disabled={!!busy} onClick={() => act("qa", () => call(`/api/admin/projects/${id}/qa`, { method: "POST" }))}>{busy === "qa" ? "Checking…" : "Run checks"}</button>
        {d.qa && (
          <div style={{ marginTop: 12 }}>
            <p className={`notice ${d.qa.passed ? "success" : ""}`}>{d.qa.passed ? "All blocking checks passed." : "Some blocking checks failed."} <span className="tiny muted">{new Date(d.qa.at).toLocaleString()}</span></p>
            <ul className="small">{d.qa.results.checks.map((c) => <li key={c.code}>{c.ok ? "✓" : c.blocking ? "✗" : "!"} {c.message}{c.detail && Array.isArray(c.detail) && c.detail.length > 0 ? <span className="tiny muted"> {JSON.stringify(c.detail).slice(0, 200)}</span> : null}</li>)}</ul>
          </div>
        )}
      </section>

      <section className="panel" style={{ margin: "18px 0" }}>
        <h3>5 · Formatting and ebook files</h3>
        <p className="small muted">Builds EPUB 3, HTML and plain text from the approved page text: running headers removed, hyphenation rejoined, headings, footnotes, verse and tables detected. Each file is then opened again to check it.</p>
        <button className="btn small" disabled={!!busy} onClick={() => act("build", () => call(`/api/admin/projects/${id}/build`, { method: "POST" }))}>{busy === "build" ? "Building…" : "Build ebook files"}</button>
        {d.publications.map((p) => (
          <div key={p.id} className="panel" style={{ marginTop: 12, background: "var(--paper)" }}>
            <div className="row"><strong>Version {p.version}</strong><span className={`badge ${p.status === "published" ? "green" : p.status === "rejected" ? "red" : "yellow"}`}>{p.status}</span><span className="tiny muted">{new Date(p.created_at).toLocaleString()}</span></div>
            <p className="small">Files: <a href={`/api/admin/publications/${p.id}/files/epub`}>EPUB</a> · <a href={`/api/admin/publications/${p.id}/files/html`}>HTML</a> · <a href={`/api/admin/publications/${p.id}/files/txt`}>Text</a> · {p.toc.length} chapters</p>
            <p className="tiny muted">Checks: {p.checks.ok ? "passed" : "failed"} · {JSON.stringify(p.checks.structure ?? {})} · epubcheck: {typeof p.checks.epubcheck === "object" ? `exit ${(p.checks.epubcheck as { returncode: number }).returncode}` : String(p.checks.epubcheck)}</p>
            {p.status === "draft" && (
              <div className="row">
                <button className="btn small green" disabled={!!busy} onClick={() => act("review", () => call(`/api/admin/publications/${p.id}/review`, { body: { approve: true } }))}>Approve and publish</button>
                <button className="btn small" disabled={!!busy} onClick={() => { const note = prompt("What needs fixing?") ?? undefined; act("review", () => call(`/api/admin/publications/${p.id}/review`, { body: { approve: false, note } })); }}>Send back</button>
              </div>
            )}
            {p.review_note && <p className="small">Review note: {p.review_note}</p>}
          </div>
        ))}
        {d.library_book_id && <p className="notice success" style={{ marginTop: 12 }}>Published. <Link href={`/books/${d.library_book_id}`}>Open it in the library →</Link></p>}
      </section>
    </>
  );
}
