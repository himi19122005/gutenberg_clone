"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

export default function Footer() {
  const path = usePathname();
  if (path?.startsWith("/read/")) return null;
  return (
    <footer className="site-footer">
      <div className="wrap cols">
        <div>
          <div className="brand" style={{ marginBottom: 10 }}><span className="mark">Gutenberg <em>Reimagined</em></span></div>
          <p style={{ maxWidth: "46ch" }}>
            An independent, open-source library and volunteer platform. Books and catalogue data come from{" "}
            <a href="https://www.gutenberg.org/" rel="noopener">Project Gutenberg</a>, whose volunteers made them; this site is not affiliated with or endorsed by Project Gutenberg.
            Texts are public domain in the USA; check the law where you live before downloading.
          </p>
        </div>
        <div><h4>Read</h4><Link href="/search">Browse all books</Link><Link href="/collections">Collections</Link><Link href="/authors">Authors</Link><Link href="/random">Surprise me</Link></div>
        <div><h4>Help</h4><Link href="/volunteer">Volunteer</Link><Link href="/volunteer/how">How proofreading works</Link><Link href="/about">About this project</Link></div>
        <div><h4>You</h4><Link href="/library">My library</Link><Link href="/account">Account</Link><Link href="/volunteer/me">My contributions</Link></div>
      </div>
    </footer>
  );
}
