import type { Metadata } from "next";
import Work from "./Work";
export const metadata: Metadata = { title: "Proofreading" };
export default async function WorkPage({ searchParams }: { searchParams: Promise<{ minutes?: string; project?: string; page?: string }> }) {
  const sp = await searchParams;
  return <div className="wrap" style={{ maxWidth: 1600 }}><Work minutes={sp.minutes ? Number(sp.minutes) : undefined} project={sp.project ? Number(sp.project) : undefined} pageId={sp.page ? Number(sp.page) : undefined} /></div>;
}
