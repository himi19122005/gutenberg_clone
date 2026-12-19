"use client";
import { useRouter } from "next/navigation";

export default function StartButtons({ projectId }: { projectId?: number }) {
  const router = useRouter();
  const go = (m: number) => router.push(`/volunteer/work?minutes=${m}${projectId ? `&project=${projectId}` : ""}`);
  return (
    <div className="time-picks" role="group" aria-label="How much time do you have?">
      {[5, 15, 30, 60].map((m) => (
        <button key={m} className={`btn${m === 5 ? " primary" : ""}`} onClick={() => go(m)}>
          <strong>{m}</strong><span className="small">minutes</span>
        </button>
      ))}
    </div>
  );
}
