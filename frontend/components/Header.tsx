"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import SearchBox from "./SearchBox";

type Me = { display_name: string; role: string } | null;

export function useTheme() {
  const [theme, setTheme] = useState<string>("light");
  useEffect(() => { setTheme(document.documentElement.dataset.theme || "light"); }, []);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("pgr-theme", next);
    setTheme(next);
  };
  return { theme, toggle };
}

export default function Header() {
  const path = usePathname();
  const [me, setMe] = useState<Me>(null);
  const [open, setOpen] = useState(false);
  const { theme, toggle } = useTheme();
  useEffect(() => {
    fetch("/api/me").then((r) => (r.ok ? r.json() : null)).then(setMe).catch(() => setMe(null));
  }, [path]);
  useEffect(() => setOpen(false), [path]);
  if (path?.startsWith("/read/")) return null; // the reader is distraction-free
  const nav = [
    ["/search", "Browse"],
    ["/collections", "Collections"],
    ["/authors", "Authors"],
    ["/volunteer", "Volunteer"],
    ...(me ? [["/library", "My library"]] : []),
    ...(me && (me.role === "admin" || me.role === "reviewer") ? [["/admin", "Admin"]] : []),
  ];
  return (
    <header className="site-header">
      <div className="wrap bar">
        <Link href="/" className="brand" aria-label="Gutenberg Reimagined home">
          <span className="mark">Gutenberg <em>Reimagined</em></span>
        </Link>
        <nav className={`nav${open ? " open" : ""}`} aria-label="Main">
          {nav.map(([href, label]) => (
            <Link key={href} href={href} aria-current={path?.startsWith(href) ? "page" : undefined}>{label}</Link>
          ))}
        </nav>
        {path !== "/" && <div className="header-search"><SearchBox placeholder="Search books, authors, subjects" /></div>}
        <div className="row" style={{ marginLeft: path === "/" ? "auto" : undefined, flexWrap: "nowrap" }}>
          <button className="icon-btn" onClick={toggle} aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"} title="Light / dark">
            {theme === "dark" ? "☀" : "☾"}
          </button>
          {me ? (
            <Link className="icon-btn" href="/account" title="Account" style={{ textDecoration: "none" }}>{me.display_name.split(" ")[0]}</Link>
          ) : (
            <Link className="btn small" href={`/login?next=${encodeURIComponent(path || "/")}`}>Sign in</Link>
          )}
          <button className="icon-btn menu-toggle" aria-label="Menu" aria-expanded={open} onClick={() => setOpen(!open)}>☰</button>
        </div>
      </div>
    </header>
  );
}
