"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { call } from "@/lib/client";
import Proofreader, { type TaskT } from "@/components/Proofreader";

export default function Work({ minutes, project, pageId }: { minutes?: number; project?: number; pageId?: number }) {
  const [task, setTask] = useState<TaskT | null>(null);
  const [state, setState] = useState<"loading" | "anon" | "none" | "ready" | "error">("loading");
  const [msg, setMsg] = useState("");
  const [completed, setCompleted] = useState(0);
  const deadline = useRef(minutes ? Date.now() + minutes * 60_000 : null);

  const load = useCallback(async (claimPage?: number) => {
    setState("loading");
    try {
      await call("/api/me");
    } catch { setState("anon"); return; }
    try {
      const left = deadline.current ? Math.max(1, (deadline.current - Date.now()) / 60_000) : undefined;
      const r = claimPage
        ? await call<{ task: TaskT }>(`/api/volunteer/pages/${claimPage}/claim`, { method: "POST" })
        : await call<{ task: TaskT | null; message?: string }>("/api/volunteer/next", { body: { minutes: left, project_id: project } });
      if (!r.task) { setState("none"); setMsg((r as { message?: string }).message ?? ""); return; }
      setTask(r.task);
      setState("ready");
    } catch (e) { setMsg((e as Error).message); setState("error"); }
  }, [project]);

  useEffect(() => { load(pageId); }, [load, pageId]);

  if (state === "anon") return (
    <div className="empty" style={{ paddingTop: 70 }}><h3>Create a free account to start</h3><p>We credit every volunteer, and your progress is saved so you can stop at any time.</p>
      <div className="row" style={{ justifyContent: "center" }}><Link className="btn primary" href={`/register?next=${encodeURIComponent(`/volunteer/work?minutes=${minutes ?? 5}`)}`}>Create account</Link><Link className="btn" href={`/login?next=${encodeURIComponent(`/volunteer/work?minutes=${minutes ?? 5}`)}`}>Sign in</Link></div></div>
  );
  if (state === "loading") return <div className="empty" style={{ paddingTop: 70 }}><p>Finding a page that fits your time…</p></div>;
  if (state === "none" || state === "error") return (
    <div className="empty" style={{ paddingTop: 70 }}>
      <h3>{completed ? `Thank you! You finished ${completed} ${completed === 1 ? "page" : "pages"}.` : state === "error" ? "Something went wrong" : "Nothing to do right now"}</h3>
      <p>{msg}</p><div className="row" style={{ justifyContent: "center" }}><Link className="btn" href="/volunteer">Back to volunteering</Link><Link className="btn ghost" href="/volunteer/me">My contributions</Link></div>
    </div>
  );
  const timeUp = deadline.current !== null && Date.now() > deadline.current;
  return (
    <>
      {completed > 0 && <div className="notice success" style={{ marginTop: 14 }}>{completed} {completed === 1 ? "page" : "pages"} done this session. Thank you!</div>}
      <Proofreader key={task!.id} task={task!} onDone={(finished) => {
        if (finished) setCompleted((c) => c + 1);
        if (!finished || timeUp) { setState("none"); setMsg(finished ? "Your time is up. Every page helps." : "Your progress is saved. Come back any time."); return; }
        load();
      }} />
    </>
  );
}
