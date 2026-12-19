"use client";
import Link from "next/link";
import { useState } from "react";
import { call } from "@/lib/client";

export default function AuthForm({ mode, next }: { mode: "login" | "register"; next?: string }) {
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    const f = new FormData(e.currentTarget);
    try {
      if (mode === "login") await call("/api/auth/login", { body: { email: f.get("email"), password: f.get("password") } });
      else await call("/api/auth/register", { body: { email: f.get("email"), password: f.get("password"), display_name: f.get("name") } });
      window.location.href = safeNext;
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <form className="form panel" onSubmit={submit} style={{ maxWidth: "none" }}>
      <h1 style={{ fontSize: "2rem", marginBottom: 6 }}>{mode === "login" ? "Welcome back" : "Join the library"}</h1>
      <p className="muted small">{mode === "login" ? "Sign in to sync your library, bookmarks and reading progress." : "Free. Save books, keep your place across devices, and help digitise new ones. Reading never requires an account."}</p>
      <div className="stack">
        {mode === "register" && <label className="field"><span>Your name</span><input type="text" name="name" required maxLength={80} autoComplete="nickname" placeholder="How you'd like to be credited" /></label>}
        <label className="field"><span>Email</span><input type="email" name="email" required autoComplete="email" /></label>
        <label className="field"><span>Password</span><input type="password" name="password" required minLength={mode === "register" ? 8 : 1} autoComplete={mode === "login" ? "current-password" : "new-password"} />{mode === "register" && <span className="tiny muted">At least 8 characters.</span>}</label>
        {err && <div className="error" role="alert">{err}</div>}
        <button className="btn primary" disabled={busy} style={{ width: "100%" }}>{busy ? "One moment…" : mode === "login" ? "Sign in" : "Create account"}</button>
        <p className="small muted" style={{ textAlign: "center" }}>
          {mode === "login" ? <>New here? <Link href={`/register?next=${encodeURIComponent(safeNext)}`}>Create an account</Link></> : <>Already have an account? <Link href={`/login?next=${encodeURIComponent(safeNext)}`}>Sign in</Link></>}
        </p>
      </div>
    </form>
  );
}
