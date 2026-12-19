import { redirect } from "next/navigation";
import { api } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function RandomBook({ searchParams }: { searchParams: Promise<{ language?: string; genre?: string }> }) {
  const sp = await searchParams;
  const qs = new URLSearchParams(Object.entries(sp).filter(([, v]) => v) as [string, string][]).toString();
  const r = await api<{ id: number }>(`/api/random${qs ? `?${qs}` : ""}`);
  redirect(`/books/${r.id}`);
}
