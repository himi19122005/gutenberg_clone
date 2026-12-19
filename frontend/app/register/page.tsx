import type { Metadata } from "next";
import AuthForm from "@/components/AuthForm";
export const metadata: Metadata = { title: "Create an account" };
export default async function Register({ searchParams }: { searchParams: Promise<{ next?: string }> }) {
  const { next } = await searchParams;
  return <div className="wrap" style={{ maxWidth: 460, paddingTop: 48 }}><AuthForm mode="register" next={next} /></div>;
}
