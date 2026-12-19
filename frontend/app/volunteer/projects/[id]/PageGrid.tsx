"use client";
import { useRouter } from "next/navigation";

type Pg = { id: number; seq: number; status: string; label: string | null; open_flags: number; red: number };
export default function PageGrid({ pages, active }: { pages: Pg[]; active: boolean }) {
  const router = useRouter();
  return (
    <div className="page-grid">
      {pages.map((p) => {
        const done = p.status === "reviewed" || p.status === "approved";
        const cls = done ? p.status : p.red > 0 ? "hot" : p.open_flags > 0 ? "warm" : "";
        return done || !active ? (
          <span key={p.id} className={cls} title={`Page ${p.seq}: ${p.status}`}>{p.label ?? p.seq}</span>
        ) : (
          <button key={p.id} className={cls} title={`Page ${p.seq}: ${p.open_flags} to check`} onClick={() => router.push(`/volunteer/work?page=${p.id}`)}>{p.label ?? p.seq}</button>
        );
      })}
    </div>
  );
}
