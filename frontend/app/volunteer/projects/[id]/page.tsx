import Link from "next/link";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { apiOrNull } from "@/lib/api";
import StartButtons from "../../StartButtons";
import PageGrid from "./PageGrid";

export const metadata: Metadata = { title: "Digitisation project" };
export const dynamic = "force-dynamic";
type P = { id: number; title: string; author: string | null; language: string; year: number | null; description: string | null; status: string; difficulty: string; pages: number; pages_done: number; open_tasks: number; open_flags: number; volunteers: number;
  page_list: { id: number; seq: number; status: string; risk: number; label: string | null; open_flags: number; red: number }[] };

export default async function Project({ params }: { params: Promise<{ id: string }> }) {
  const p = await apiOrNull<P>(`/api/volunteer/projects/${Number((await params).id)}`);
  if (!p) notFound();
  const pct = p.pages ? Math.round((p.pages_done / p.pages) * 100) : 0;
  return (
    <div className="wrap">
      <div className="kicker" style={{ marginTop: 40 }}>Digitisation project · {p.status}</div>
      <h1>{p.title}</h1>
      <p className="muted serif" style={{ fontSize: "1.1rem" }}>{[p.author, p.year].filter(Boolean).join(", ")}</p>
      {p.description && <p className="serif" style={{ maxWidth: "65ch" }}>{p.description}</p>}
      <div className="cards" style={{ margin: "24px 0" }}>
        <div className="stat"><div className="v">{pct}%</div><div className="l">{p.pages_done} of {p.pages} pages done</div></div>
        <div className="stat"><div className="v">{p.open_flags}</div><div className="l">passages to check</div></div>
        <div className="stat"><div className="v">{p.open_tasks}</div><div className="l">open tasks</div></div>
        <div className="stat"><div className="v">{p.volunteers}</div><div className="l">volunteers so far</div></div>
      </div>
      {p.status === "proofreading" && <><h2 style={{ fontSize: "1.3rem" }}>Help with this book</h2><StartButtons projectId={p.id} /></>}
      {p.status === "published" && <p className="notice success">This book is finished and published. <Link href={`/books/${10_000_000 + p.id}`}>Read it in the library →</Link></p>}
      <h2 style={{ fontSize: "1.3rem", margin: "36px 0 12px" }}>Pages</h2>
      <p className="small muted">Green pages are done. Red and yellow pages have highlighted passages waiting. Choose any page to work on it.</p>
      <PageGrid pages={p.page_list} active={p.status === "proofreading"} />
    </div>
  );
}
