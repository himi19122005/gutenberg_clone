"use client";
import { useState } from "react";
import { call } from "@/lib/client";
import type { User } from "@/lib/types";

export default function Account({ me }: { me: User }) {
  const [name, setName] = useState(me.display_name);
  const [board, setBoard] = useState(me.show_on_leaderboard);
  const [msg, setMsg] = useState<string | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    await call("/api/me", { method: "PATCH", body: { display_name: name, show_on_leaderboard: board } });
    setMsg("Saved.");
  }
  return (
    <form className="panel stack" onSubmit={save}>
      <p className="muted small">Signed in as {me.email}{me.role !== "member" ? ` · ${me.role}` : ""} · volunteer level {me.volunteer_level}</p>
      <label className="field"><span>Display name (used in volunteer credits)</span><input type="text" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} /></label>
      <label className="row small"><input type="checkbox" checked={board} onChange={(e) => setBoard(e.target.checked)} /> Show me on the volunteer leaderboard</label>
      {msg && <div className="notice success">{msg}</div>}
      <div className="row"><button className="btn primary">Save</button><span className="spacer" />
        <button type="button" className="btn ghost" onClick={async () => { await call("/api/auth/logout", { method: "POST" }); window.location.href = "/"; }}>Sign out</button></div>
    </form>
  );
}
