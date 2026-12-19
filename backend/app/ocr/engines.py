"""OCR engines. All free, open source and run locally on CPU.

  tesseract-best   Tesseract 5 LSTM, tessdata_best models (default; slower, most accurate)
  tesseract-fast   Tesseract 5 LSTM, tessdata_fast models (Ubuntu/Debian package default)
  tesseract-legacy Tesseract 5 legacy + LSTM combined (--oem 2, tessdata models)
  rapidocr         PaddleOCR PP-OCR models through ONNX Runtime (rapidocr_onnxruntime)

Every engine returns the same structure: text plus words with confidence (0-100) and
boxes in the coordinates of the image it was given.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # Tesseract's OpenMP threads thrash on shared CPUs

TESSDATA = {
    "tesseract-best": os.environ.get("PGR_TESSDATA_BEST", "/opt/tessdata_best"),
    "tesseract-fast": os.environ.get("PGR_TESSDATA_FAST", "/usr/share/tesseract-ocr/5/tessdata"),
    "tesseract-legacy": os.environ.get("PGR_TESSDATA_LEGACY", "/opt/tessdata_legacy"),
}


@dataclass
class OcrWord:
    i: int
    text: str
    conf: float
    box: list[int]
    block: int
    par: int
    line: int


@dataclass
class OcrOutput:
    engine: str
    engine_version: str
    text: str
    words: list[OcrWord] = field(default_factory=list)
    duration_ms: int = 0

    @property
    def mean_conf(self) -> float | None:
        if not self.words:
            return None
        return sum(w.conf for w in self.words) / len(self.words)


def available_engines() -> list[str]:
    out = []
    if shutil.which("tesseract"):
        for name, path in TESSDATA.items():
            if Path(path, "eng.traineddata").exists():
                out.append(name)
    try:
        import rapidocr_onnxruntime  # noqa: F401

        out.append("rapidocr")
    except ImportError:
        pass
    return out


def tesseract_version() -> str:
    try:
        return subprocess.run(["tesseract", "--version"], capture_output=True, text=True, timeout=10).stdout.split("\n")[0]
    except Exception:
        return "tesseract (unknown version)"


def words_to_text(words: list[OcrWord]) -> str:
    """Rebuild page text from words: newline between lines, blank line between paragraphs."""
    out: list[str] = []
    prev = None
    for w in words:
        key = (w.block, w.par, w.line)
        if prev is not None:
            if (w.block, w.par) != prev[:2]:
                out.append("\n\n")
            elif key != prev:
                out.append("\n")
            else:
                out.append(" ")
        out.append(w.text)
        prev = key
    return "".join(out).strip()


def run_tesseract(image: str | Path, lang: str = "eng", engine: str = "tesseract-best", psm: int = 3) -> OcrOutput:
    import pytesseract

    oem = "2" if engine == "tesseract-legacy" else "1"
    cfg = f"--oem {oem} --psm {psm} --tessdata-dir {TESSDATA[engine]} -c preserve_interword_spaces=0"
    t = time.perf_counter()
    data = pytesseract.image_to_data(str(image), lang=lang, config=cfg, output_type=pytesseract.Output.DICT)
    ms = int((time.perf_counter() - t) * 1000)
    words: list[OcrWord] = []
    for k in range(len(data["text"])):
        txt = (data["text"][k] or "").strip()
        conf = float(data["conf"][k])
        if not txt or conf < 0:
            continue
        words.append(
            OcrWord(
                i=len(words),
                text=txt,
                conf=conf,
                box=[int(data["left"][k]), int(data["top"][k]), int(data["width"][k]), int(data["height"][k])],
                block=int(data["block_num"][k]),
                par=int(data["par_num"][k]),
                line=int(data["line_num"][k]),
            )
        )
    return OcrOutput(engine=engine, engine_version=f"{tesseract_version()} ({Path(TESSDATA[engine]).name})", text=words_to_text(words), words=words, duration_ms=ms)


_rapid = None


def _reading_order(result: list) -> list:
    """Order detected lines top-to-bottom within columns, columns left-to-right.

    PP-OCR returns line boxes without layout; sorting by y alone interleaves the
    columns of a two-column page. Lines narrower than 55% of the text width are
    assigned to the left or right column by their centre.
    """
    if not result:
        return []
    xs0 = [min(p[0] for p in r[0]) for r in result]
    xs1 = [max(p[0] for p in r[0]) for r in result]
    left, right = min(xs0), max(xs1)
    width = max(1.0, right - left)
    mid = left + width / 2
    narrow = [(x1 - x0) < 0.55 * width for x0, x1 in zip(xs0, xs1)]
    two_col = sum(narrow) > 0.6 * len(result) and sum(1 for x0, n in zip(xs0, narrow) if n and x0 > mid - 0.05 * width) > 0.2 * len(result)

    def key(i):
        r = result[i]
        y = min(p[1] for p in r[0])
        if two_col and narrow[i]:
            col = 1 if (xs0[i] + xs1[i]) / 2 > mid else 0
        else:
            col = 0
        return (col, y, xs0[i]) if two_col else (y, xs0[i])

    return [result[i] for i in sorted(range(len(result)), key=key)]


def run_rapidocr(image: str | Path) -> OcrOutput:
    global _rapid
    from rapidocr_onnxruntime import RapidOCR

    if _rapid is None:
        _rapid = RapidOCR()
    t = time.perf_counter()
    result, _elapse = _rapid(str(image))
    ms = int((time.perf_counter() - t) * 1000)
    words: list[OcrWord] = []
    lines = _reading_order(result or [])
    # Group detected text lines into visual lines and paragraphs by vertical position.
    prev_bottom = None
    par = 1
    line_no = 0
    for box_pts, txt, score in lines:
        xs = [p[0] for p in box_pts]
        ys = [p[1] for p in box_pts]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        h = y1 - y0
        if prev_bottom is not None and y0 - prev_bottom > 1.2 * h:
            par += 1
        prev_bottom = y1
        line_no += 1
        toks = txt.split()
        if not toks:
            continue
        # RapidOCR returns line-level boxes; split proportionally to character counts.
        total = sum(len(t) for t in toks) + len(toks) - 1
        cx = x0
        for tok in toks:
            w = (x1 - x0) * len(tok) / max(1, total)
            words.append(OcrWord(i=len(words), text=tok, conf=round(float(score) * 100, 1), box=[int(cx), int(y0), int(w), int(h)], block=1, par=par, line=line_no))
            cx += w + (x1 - x0) / max(1, total)
    import rapidocr_onnxruntime

    return OcrOutput(engine="rapidocr", engine_version=f"rapidocr_onnxruntime {getattr(rapidocr_onnxruntime, '__version__', '')} (PP-OCR)", text=words_to_text(words), words=words, duration_ms=ms)


def run_engine(engine: str, image: str | Path, lang: str = "eng") -> OcrOutput:
    if engine == "rapidocr":
        return run_rapidocr(image)
    if engine in TESSDATA:
        return run_tesseract(image, lang=lang, engine=engine)
    raise ValueError(f"unknown OCR engine {engine}")
