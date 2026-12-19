import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { apiOrNull } from "@/lib/api";
import type { User } from "@/lib/types";
import Library from "./Library";

export const metadata: Metadata = { title: "My library" };
export const dynamic = "force-dynamic";

export default async function LibraryPage() {
  const me = await apiOrNull<User>("/api/me");
  if (!me) redirect("/login?next=/library");
  return <div className="wrap"><h1 className="page-title">My library</h1><Library /></div>;
}
