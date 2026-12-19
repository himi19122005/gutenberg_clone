"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call } from "@/lib/client";

export type Word = { i: number; text: string; ocr: string; box: [number, number, number, number]; line: [number, number, number]; conf: number };
export type FlagT = { id: number; kind: string; word_start: number; word_end: number; text: string; box: [number, number, number, number] | null; severity: "red" | "yellow"; score: number; reasons: { signal: string; message: string }[]; suggestion: string | null; status: string; resolution: string | null };
export type PageT = { id: number; seq: number; label: string | null; status: string; width: number; height: number; image: string; edit_mode: string; text: string; words: Word[]; flags: FlagT[]; quality: Record<string, unknown>; engine: string | null };
export type TaskT = { id: number; kind: string; kind_label: string; status: string; estimated_minutes: number; expires_at: string | null; project: { id: number; title: string; author: string | null; language: string }; page: PageT };

const SIGNAL: Record<string, string> = { confidence: "OCR confidence", lexicon: "Dictionary", pattern: "Unusual characters", context: "Context", structure: "Page structure", llm: "Language model" };

export default function Proofreader({ task, onDone }: { task: TaskT; onDone: (next: boolean) => void }) {
  const [page, setPage] = useState<PageT>(task.page);
  const [sel, setSel] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [zoom, setZoom] = useState(1);
  const [showGreen, setShowGreen] = useState(false);
  const [fullEdit, setFullEdit] = useState(false);
  const [fullText, setFullText] = useState(page.text);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [earned, setEarned] = useState<string[]>([]);
  const started = useRef(Date.now());
  const scanRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const open = page.flags.filter((f) => f.status === "open");
  const wordFlags = page.flags.filter((f) => f.kind === "word");
  const structFlags = page.flags.filter((f) => f.kind === "structure");
  const current = page.flags.find((f) => f.id === sel) ?? null;
  const flagByWord = useMemo(() => {
    const m = new Map<number, FlagT>();
    for (const f of wordFlags) for (let i = f.word_start; i <= f.word_end; i++) m.set(i, f);
    return m;
  }, [wordFlags]);
  const structByWord = useMemo(() => {
    const m = new Map<number, FlagT>();
    for (const f of structFlags) for (let i = f.word_start; i <= f.word_end; i++) if (!m.has(i)) m.set(i, f);
    return m;
  }, [structFlags]);
  const lines = useMemo(() => {
    const out: { key: string; words: Word[]; para: boolean }[] = [];
    let prev = "";
    let prevPara = "";
    for (const w of page.words) {
      const k = w.line.join("-");
      const p = `${w.line[0]}-${w.line[1]}`;
      if (k !== prev) { out.push({ key: k, words: [], para: prev !== "" && p !== prevPara }); prev = k; prevPara = p; }
      out[out.length - 1].words.push(w);
    }
    return out;
  }, [page.words]);

  const select = useCallback((f: FlagT | null) => {
    if (!f) { setSel(null); return; }
    setSel(f.id);
    setDraft(f.status === "open" ? (f.kind === "word" ? page.words.slice(f.word_start, f.word_end + 1).map((w) => w.text).join(" ") : f.text) : f.resolution ?? f.text);
    started.current = Date.now();
    setErr(null);
    // bring the region into view on the scan
    if (f.box && scanRef.current) {
      const s = scanRef.current;
      const scale = (s.clientWidth / page.width) * zoom;
      s.scrollTo({ top: Math.max(0, f.box[1] * scale - s.clientHeight / 3), left: Math.max(0, f.box[0] * scale - s.clientWidth / 3), behavior: "smooth" });
    }
  }, [page.words, page.width, zoom]);

  useEffect(() => { if (open.length && sel === null) select(open[0]); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function resolve(action: "confirm" | "correct" | "escalate") {
    if (!current) return;
    setBusy(true);
    setErr(null);
    try {
      const original = page.words.slice(current.word_start, current.word_end + 1).map((w) => w.text).join(" ");
      const act = action === "correct" && current.kind === "word" && draft.trim() === original ? "confirm" : action;
      const r = await call<{ flag: FlagT; text: string; earned: string[] }>(`/api/volunteer/flags/${current.id}`, {
        body: { action: act, text: act === "correct" ? draft : undefined, seconds: (Date.now() - started.current) / 1000, task_id: task.id },
      });
      if (r.earned?.length) setEarned(r.earned);
      const fresh = await call<PageT>(`/api/volunteer/pages/${page.id}`);
      setPage(fresh);
      setFullText(fresh.text);
      const nextOpen = fresh.flags.filter((f) => f.status === "open");
      const after = nextOpen.find((f) => f.word_start > current.word_start) ?? nextOpen[0] ?? null;
      if (after) select(after); else setSel(null);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function savePage() {
    setBusy(true);
    try {
      const r = await call<{ page: PageT }>(`/api/volunteer/pages/${page.id}/text`, { method: "PUT", body: { text: fullText, seconds: (Date.now() - started.current) / 1000 } });
      setPage(r.page);
      setFullEdit(false);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  async function submit(pageOk = true) {
    setBusy(true);
    try {
      await call(`/api/volunteer/tasks/${task.id}/submit`, { body: { page_ok: pageOk } });
      onDone(true);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  async function release() {
    await call(`/api/volunteer/tasks/${task.id}/release`, { method: "POST" });
    onDone(false);
  }

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (fullEdit) return;
      if (e.key === "Enter" && tag === "INPUT" && current?.status === "open") { e.preventDefault(); resolve("correct"); }
      if (e.key === "Escape" && tag === "INPUT") { (e.target as HTMLElement).blur(); return; }
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      if (e.key === "e" && current?.status === "open") { e.preventDefault(); inputRef.current?.focus(); inputRef.current?.select(); }
      const idx = open.findIndex((f) => f.id === sel);
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); select(open[Math.min(open.length - 1, idx + 1)] ?? null); }
      if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); select(open[Math.max(0, idx - 1)] ?? null); }
      if (e.key === "c" && current?.status === "open") resolve("confirm");
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });

  const scale = 1; // boxes are positioned in % of the original image
  const done = page.flags.length - open.length;
  const isCheckPage = task.kind === "spot_check" || task.kind === "full_check";
  const crop = current?.box ? `/api/volunteer/pages/${page.id}/image?x=${current.box[0]}&y=${current.box[1]}&w=${current.box[2]}&h=${current.box[3]}&padx=${current.kind === "word" ? 220 : 30}&pady=${current.kind === "word" ? 28 : 16}` : null;

  return (
    <div className="pr">
      <div className="pr-head">
        <div>
          <div className="kicker">{task.kind_label}</div>
          <strong className="serif" style={{ fontSize: "1.15rem" }}>{task.project.title}</strong>
          <span className="muted small"> · page {page.label ?? page.seq}{task.project.author ? ` · ${task.project.author}` : ""}</span>
        </div>
        <div className="row">
          {page.flags.length > 0 && <div className="small muted">{done} of {page.flags.length} checked</div>}
          <div className="progress" style={{ width: 120 }}><i style={{ width: `${page.flags.length ? (done / page.flags.length) * 100 : 0}%` }} /></div>
          <button className="btn small ghost" onClick={release}>Done for now</button>
          {(open.length === 0 || isCheckPage) && <button className="btn small primary" disabled={busy} onClick={() => submit(true)}>{isCheckPage ? "This page looks right" : "Submit page"}</button>}
          {isCheckPage && <button className="btn small" disabled={busy} onClick={() => submit(false)}>I see a problem</button>}
        </div>
      </div>
      {err && <div className="error" role="alert">{err}</div>}
      {earned.length > 0 && <div className="notice success">Achievement unlocked: {earned.join(", ").replaceAll("_", " ")} 🎉</div>}

      <div className="pr-body">
        {/* LEFT: the original scan */}
        <section className="pr-scan-wrap" aria-label="Original scanned page">
          <div className="pr-tools">
            <span className="small muted">Original scan</span><span className="spacer" />
            <button className="icon-btn" onClick={() => setZoom(Math.max(0.5, zoom - 0.25))} aria-label="Zoom out">−</button>
            <span className="small">{Math.round(zoom * 100)}%</span>
            <button className="icon-btn" onClick={() => setZoom(Math.min(4, zoom + 0.25))} aria-label="Zoom in">＋</button>
          </div>
          <div className="pr-scan" ref={scanRef}>
            <div className="pr-scan-inner" style={{ width: `${zoom * 100}%` }}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={page.image} alt={`Scan of page ${page.seq}`} />
              {page.flags.filter((f) => f.box && (f.status === "open" || f.id === sel)).map((f) => (
                <button key={f.id} className={`pr-box ${f.severity}${f.id === sel ? " sel" : ""}${f.kind === "structure" ? " struct" : ""}`}
                  style={{ left: `${(f.box![0] / page.width) * 100 * scale}%`, top: `${(f.box![1] / page.height) * 100}%`, width: `${(f.box![2] / page.width) * 100}%`, height: `${(f.box![3] / page.height) * 100}%` }}
                  onClick={() => select(f)} aria-label={`Highlighted: ${f.text}`} />
              ))}
            </div>
          </div>
        </section>

        {/* RIGHT: extracted text with highlights */}
        <section className="pr-text-wrap" aria-label="Extracted text">
          <div className="pr-tools">
            <span className="small muted">Extracted text</span><span className="spacer" />
            <span className="legend"><i className="red" />Likely error <i className="yellow" />Please verify {showGreen && <><i className="green" />No issue found</>}</span>
            <label className="small row" style={{ gap: 4 }}><input type="checkbox" checked={showGreen} onChange={(e) => setShowGreen(e.target.checked)} /> green</label>
            <button className="btn small ghost" onClick={() => { setFullEdit(!fullEdit); setFullText(page.text); }}>{fullEdit ? "Back to highlights" : "Edit whole page"}</button>
          </div>
          {fullEdit ? (
            <div className="pr-full">
              <p className="small muted">Edit anything on the page. Keep the original spelling and line breaks; only fix what differs from the scan.</p>
              <textarea value={fullText} onChange={(e) => setFullText(e.target.value)} rows={24} spellCheck={false} />
              <div className="row" style={{ marginTop: 10 }}><button className="btn primary small" disabled={busy} onClick={savePage}>Save page</button><button className="btn small ghost" onClick={() => setFullEdit(false)}>Cancel</button></div>
            </div>
          ) : page.edit_mode === "free" ? (
            <pre className="pr-text serif">{page.text}</pre>
          ) : (
            <div className="pr-text serif">
              {lines.map((ln) => (
                <div key={ln.key} className={`pr-line${ln.para ? " para" : ""}`}>
                  {ln.words.map((w) => {
                    const f = flagByWord.get(w.i);
                    const st = structByWord.get(w.i);
                    if (!w.text) return null;
                    const cls = f ? (f.status === "open" ? f.severity : "resolved") : showGreen ? "green" : "";
                    return (
                      <span key={w.i}>
                        <span className={`w ${cls}${f && f.id === sel ? " sel" : ""}${st && st.status === "open" ? " st" : ""}`} onClick={() => f ? select(f) : st ? select(st) : undefined} role={f ? "button" : undefined} tabIndex={f ? 0 : undefined}>{w.text}</span>{" "}
                      </span>
                    );
                  })}
                </div>
              ))}
              {page.words.length === 0 && <p className="muted">No text was recognised on this page.</p>}
            </div>
          )}
        </section>

        {/* Focus card */}
        <aside className="pr-card" aria-live="polite">
          {current ? (
            <>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <span className={`badge ${current.severity === "red" ? "red" : "yellow"}`}>{current.severity === "red" ? "Likely error" : "Please verify"}</span>
                <span className="tiny muted">{current.kind === "structure" ? "Page check" : "Word check"}</span>
              </div>
              {crop && (
                // eslint-disable-next-line @next/next/no-img-element
                <img className="pr-crop" src={crop} alt="The highlighted part of the scan" />
              )}
              <div className="tiny muted" style={{ marginTop: 10 }}>Extracted text</div>
              <div className="serif pr-ocr">{current.text}</div>
              <ul className="pr-reasons">
                {current.reasons.map((r, i) => <li key={i}><strong>{SIGNAL[r.signal] ?? r.signal}:</strong> {r.message}</li>)}
              </ul>
              {current.status === "open" ? (
                <>
                  {current.kind === "word" ? (
                    <>
                      <label className="field" style={{ marginTop: 12 }}><span>What does the scan say?</span>
                        <input ref={inputRef} type="text" value={draft} onChange={(e) => setDraft(e.target.value)} className="serif" style={{ fontSize: "1.1rem" }} /></label>
                      {current.suggestion && current.suggestion !== draft && <button className="chip" style={{ marginTop: 8 }} onClick={() => setDraft(current.suggestion!)}>Suggestion: <strong>{current.suggestion}</strong> (check the scan first)</button>}
                      <div className="row" style={{ marginTop: 14 }}>
                        <button className="btn primary small" disabled={busy} onClick={() => resolve("correct")}>Save ⏎</button>
                        <button className="btn small green" disabled={busy} onClick={() => resolve("confirm")}>It&apos;s correct (c)</button>
                        <button className="btn small ghost" disabled={busy} onClick={() => resolve("escalate")}>Not sure</button>
                      </div>
                    </>
                  ) : (
                    <div className="row" style={{ marginTop: 14 }}>
                      <button className="btn small green" disabled={busy} onClick={() => resolve("confirm")}>Looks fine</button>
                      <button className="btn small" onClick={() => { setFullEdit(true); setFullText(page.text); }}>Fix in page editor</button>
                      <button className="btn small ghost" disabled={busy} onClick={() => resolve("escalate")}>Not sure</button>
                    </div>
                  )}
                  <p className="tiny muted" style={{ marginTop: 12 }}>Type exactly what is printed, including old spellings. If a quote mark belongs to the next word, type both together (‘Well,). Keys: J/K next or previous, C it\u2019s correct, E edit, ⏎ save, Esc leave the box.</p>
                </>
              ) : (
                <p className="notice success" style={{ marginTop: 12 }}>{current.status === "corrected" ? <>Corrected to “{current.resolution}”.</> : current.status === "confirmed" ? "Marked as correct." : current.status === "escalated" ? "Passed to an experienced volunteer." : "Handled by a page edit."}</p>
              )}
            </>
          ) : open.length === 0 ? (
            <div className="empty" style={{ padding: 20 }}>
              <h3>{page.flags.length ? "All highlights checked" : "Nothing highlighted"}</h3>
              <p className="small">{isCheckPage ? "Glance over the scan and the text. If they match, confirm the page." : "Submit the page, or edit the whole page if you spotted anything else."}</p>
              <button className="btn primary" disabled={busy} onClick={() => submit(true)}>{isCheckPage ? "This page looks right" : "Submit page"}</button>
            </div>
          ) : (
            <p className="muted small">Choose a highlighted word to check it.</p>
          )}
          {open.length > 0 && <div className="pr-list"><div className="tiny muted" style={{ margin: "16px 0 6px" }}>To check</div>{open.slice(0, 40).map((f) => <button key={f.id} className={`pr-li ${f.severity}${f.id === sel ? " sel" : ""}`} onClick={() => select(f)}>{f.text.slice(0, 40) || "(blank)"}</button>)}</div>}
          <p className="tiny muted" style={{ marginTop: 18 }}><Link href={`/volunteer/projects/${task.project.id}`}>About this book</Link> · OCR: {page.engine}</p>
        </aside>
      </div>
    </div>
  );
}
