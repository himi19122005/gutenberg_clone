import Link from "next/link";
import type { Metadata } from "next";
export const metadata: Metadata = { title: "About" };
export default function About() {
  return (
    <div className="wrap serif" style={{ maxWidth: 720, fontSize: "1.08rem", lineHeight: 1.75 }}>
      <h1 className="page-title">About this project</h1>
      <p>Gutenberg Reimagined is an open-source library and digitisation platform built on the work of <a href="https://www.gutenberg.org/">Project Gutenberg</a> and its volunteers since 1971. It is independent and is not affiliated with or endorsed by Project Gutenberg.</p>
      <h2>The catalogue</h2>
      <p>The complete catalogue is imported from Project Gutenberg&apos;s official machine-readable feeds and kept in sync automatically. Book files are Project Gutenberg&apos;s own editions, copied to our servers when first requested (Project Gutenberg asks sites not to link directly to its files), with their licence intact.</p>
      <h2>Copyright</h2>
      <p>The books are in the public domain in the United States. Copyright laws differ around the world: if you are outside the USA, check the laws of your country before downloading or redistributing.</p>
      <h2>Volunteering</h2>
      <p>New books are digitised by volunteers with the help of free, open-source OCR. Instead of proofreading every word, volunteers check the passages the system is unsure about. <Link href="/volunteer/how">How it works →</Link></p>
    </div>
  );
}
