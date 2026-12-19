"use client";
import { useEffect, useRef, useState } from "react";
import { palette } from "@/lib/format";

// Real cover when we have one cached; otherwise a typographic cover generated from the
// title (also shown while a cover is still being fetched from Project Gutenberg).
export default function Cover({ id, title, authors, src, large = false }: { id: number; title: string; authors: string; src?: string | null; large?: boolean }) {
  const [failed, setFailed] = useState(false);
  const img = useRef<HTMLImageElement>(null);
  // An image can fail before React hydrates and attaches onError; check once mounted.
  useEffect(() => {
    const el = img.current;
    if (el && el.complete && el.naturalWidth === 0) setFailed(true);
  }, []);
  const [bg, ink] = palette(id);
  const showImg = src && !failed;
  return (
    <div className={`cover${large ? " large" : ""}`}>
      {showImg ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img ref={img} src={src} alt="" loading="lazy" onError={() => setFailed(true)} />
      ) : (
        <div className="gen-cover" style={{ ["--c-bg" as string]: bg, ["--c-ink" as string]: ink }} aria-hidden>
          <span className="frame" />
          <span className="gt">{title.split(/[:;]/)[0]}</span>
          <span className="orn">❦</span>
          <span className="ga">{authors.split(";")[0] || "Anonymous"}</span>
        </div>
      )}
    </div>
  );
}
