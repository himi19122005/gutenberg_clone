"use client";
import { useEffect, useState } from "react";
import { call } from "@/lib/client";

type U = { id: number; email: string; name: string; role: string; level: number; active: boolean; created_at: string; last_seen: string | null; corrections: number };
export default function Users() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<U[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const load = () => call<U[]>(`/api/admin/users${q ? `?q=${encodeURIComponent(q)}` : ""}`).then(setRows).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  async function patch(id: number, body: Record<string, unknown>) {
    try { await call(`/api/admin/users/${id}`, { method: "PATCH", body }); load(); } catch (e) { setErr((e as Error).message); }
  }
  return (
    <>
      <h1 className="page-title" style={{ marginTop: 10 }}>Users &amp; volunteers</h1>
      <form className="row" onSubmit={(e) => { e.preventDefault(); load(); }} style={{ margin: "14px 0" }}><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Email or name" style={{ maxWidth: 300 }} /><button className="btn small">Search</button></form>
      {err && <p className="error">{err}</p>}
      <div className="table-wrap"><table className="data"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Volunteer level</th><th>Actions</th><th>Joined</th><th>Active</th></tr></thead><tbody>
        {rows.map((u) => <tr key={u.id}><td>{u.name}</td><td>{u.email}</td>
          <td><select value={u.role} onChange={(e) => patch(u.id, { role: e.target.value })} style={{ width: "auto", padding: 4 }}><option>member</option><option>reviewer</option><option>admin</option></select></td>
          <td><select value={u.level} onChange={(e) => patch(u.id, { volunteer_level: Number(e.target.value) })} style={{ width: "auto", padding: 4 }}><option value={1}>1 newcomer</option><option value={2}>2 experienced</option><option value={3}>3 formatter</option></select></td>
          <td>{u.corrections}</td><td className="nowrap muted">{new Date(u.created_at).toLocaleDateString()}</td>
          <td><input type="checkbox" checked={u.active} onChange={(e) => patch(u.id, { is_active: e.target.checked })} aria-label="Active" /></td></tr>)}
      </tbody></table></div>
    </>
  );
}
