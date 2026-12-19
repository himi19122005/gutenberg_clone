import type { Metadata } from "next";
import Reader from "./Reader";
import "./reader.css";

export const metadata: Metadata = { title: "Reading" };

export default async function ReadPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <Reader bookId={Number(id)} />;
}
