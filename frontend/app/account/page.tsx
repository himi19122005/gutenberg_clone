import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { apiOrNull } from "@/lib/api";
import type { User } from "@/lib/types";
import Account from "./Account";

export const metadata: Metadata = { title: "Account" };
export const dynamic = "force-dynamic";

export default async function AccountPage() {
  const me = await apiOrNull<User>("/api/me");
  if (!me) redirect("/login?next=/account");
  return <div className="wrap" style={{ maxWidth: 640 }}><h1 className="page-title">Account</h1><Account me={me} /></div>;
}
