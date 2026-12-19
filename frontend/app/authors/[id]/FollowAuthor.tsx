"use client";
import { useEffect, useState } from "react";
import { call } from "@/lib/client";

export default function FollowAuthor({ id }: { id: number }) {
  const [state, setState] = useState<"anon" | "off" | "on" | null>(null);
  useEffect(() => {
    call<{ id: number }[]>("/api/me/authors").then((l) => setState(l.some((a) => a.id === id) ? "on" : "off")).catch(() => setState("anon"));
  }, [id]);
  if (state === null || state === "anon") return null;
  return (
    <button className={`btn${state === "on" ? "" : " primary"}`} onClick={async () => {
      await call(`/api/me/authors/${id}`, { method: state === "on" ? "DELETE" : "PUT" });
      setState(state === "on" ? "off" : "on");
    }}>{state === "on" ? "♥ Favourite" : "♡ Add to favourites"}</button>
  );
}
