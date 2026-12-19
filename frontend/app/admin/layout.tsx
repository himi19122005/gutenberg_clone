import Link from "next/link";
import { redirect } from "next/navigation";
import { apiOrNull } from "@/lib/api";
import type { User } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  const me = await apiOrNull<User>("/api/me");
  if (!me) redirect("/login?next=/admin");
  if (me.role !== "admin" && me.role !== "reviewer") return <div className="wrap empty"><h3>Administrators only</h3><p>Your account does not have access to this area.</p></div>;
  return (
    <div className="wrap">
      <div className="tabs" style={{ marginTop: 16 }}>
        <Link href="/admin">Overview</Link><Link href="/admin/catalog">Catalogue sync</Link><Link href="/admin/projects">Digitisation</Link>
        <Link href="/admin/corrections">Corrections</Link><Link href="/admin/jobs">Jobs</Link>{me.role === "admin" && <Link href="/admin/users">Users</Link>}
      </div>
      {children}
    </div>
  );
}
