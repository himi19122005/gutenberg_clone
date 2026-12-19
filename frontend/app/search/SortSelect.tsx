"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

export default function SortSelect({ value }: { value: string }) {
  const router = useRouter();
  const path = usePathname();
  const sp = useSearchParams();
  return (
    <label className="small muted row" style={{ gap: 6 }}>
      Sort
      <select value={value} style={{ width: "auto", padding: "6px 10px" }} onChange={(e) => {
        const p = new URLSearchParams(sp.toString());
        p.set("sort", e.target.value);
        p.delete("page");
        router.push(`${path}?${p.toString()}`);
      }}>
        <option value="relevance">Best match</option>
        <option value="popular">Most read</option>
        <option value="title">Title A–Z</option>
        <option value="author">Author A–Z</option>
        <option value="newest">Newest on Gutenberg</option>
        <option value="oldest">Oldest on Gutenberg</option>
      </select>
    </label>
  );
}
