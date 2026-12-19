"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { call } from "@/lib/client";

type P = { id: number; title: string; author: string | null; status: string; pages: number; pages_done: number; open_flags: number; volunteers: number; difficulty: string };
export default function Projects() {
  const router = useRouter();
  const [rows, setRows] = useState<P[]>([]);
  const [show, setShow] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { call<P[]>("/api/admin/projects").then(setRows); }, []);
  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget).entries()) as Record<string, string>;
    try {
      const p = await call<P>("/api/admin/projects", { body: { ...f, original_year: f.original_year ? Number(f.original_year) : null } });
      router.push(`/admin/projects/${p.id}`);
    } catch (e) { setErr((e as Error).message); }
  }
  return (
    <>
      <div className="row" style={{ marginTop: 10 }}><h1 className="page-title" style={{ margin: 0 }}>Digitisation projects</h1><span className="spacer" /><button className="btn primary" onClick={() => setShow(!show)}>New project</button></div>
      {show && (
        <form className="panel stack" onSubmit={create} style={{ margin: "20px 0", maxWidth: 720 }}>
          <label className="field"><span>Title *</span><input type="text" name="title" required /></label>
          <div className="row" style={{ alignItems: "flex-start" }}>
            <label className="field" style={{ flex: 2 }}><span>Author</span><input type="text" name="author_name" /></label>
            <label className="field" style={{ flex: 1 }}><span>Year first published</span><input type="number" name="original_year" /></label>
          </div>
          <div className="row" style={{ alignItems: "flex-start" }}>
            <label className="field" style={{ flex: 1 }}><span>Language</span><input type="text" name="language" defaultValue="en" /></label>
            <label className="field" style={{ flex: 1 }}><span>OCR language model</span><select name="ocr_lang" defaultValue="eng"><option value="eng">English</option><option value="fra">French</option><option value="deu">German</option><option value="spa">Spanish</option><option value="lat">Latin</option><option value="eng+fra">English + French</option></select></label>
            <label className="field" style={{ flex: 1 }}><span>Typography</span><select name="difficulty" defaultValue="normal"><option value="easy">Easy</option><option value="normal">Normal</option><option value="historical">Historical (long s, black letter)</option><option value="hard">Hard</option></select></label>
          </div>
          <label className="field"><span>Description for volunteers</span><textarea name="description" rows={3} /></label>
          <label className="field"><span>Source of the scans</span><input type="text" name="source_notes" placeholder="e.g. Internet Archive item …, scanned by …" /></label>
          <label className="field"><span>Public-domain clearance</span><input type="text" name="clearance_note" placeholder="Reference for why this edition is public domain" /></label>
          {err && <p className="error">{err}</p>}
          <button className="btn primary">Create project</button>
        </form>
      )}
      <div className="table-wrap" style={{ marginTop: 20 }}><table className="data"><thead><tr><th>#</th><th>Title</th><th>Status</th><th>Pages</th><th>Open highlights</th><th>Volunteers</th></tr></thead><tbody>
        {rows.map((p) => <tr key={p.id}><td>{p.id}</td><td><Link href={`/admin/projects/${p.id}`}>{p.title}</Link><div className="tiny muted">{p.author}</div></td><td><span className="badge">{p.status}</span></td><td>{p.pages_done}/{p.pages}</td><td>{p.open_flags}</td><td>{p.volunteers}</td></tr>)}
      </tbody></table></div>
      {rows.length === 0 && <div className="empty"><h3>No projects yet</h3><p>Create a project, then upload a PDF or page images.</p></div>}
    </>
  );
}
