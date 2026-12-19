"""Optional second opinion from a locally running open-weight model (Ollama).

Only passages that the cheap signals already doubt are sent (at most MAX_PASSAGES per
page), so a page of clean text costs no model calls at all. The model is asked to point
out suspicious words; its answer can only *add* a yellow highlight with a suggestion.
It never edits text. If Ollama is not configured or fails, analysis continues without it.

Setup (any machine with ~4 GB free RAM; a GPU is optional):
    ollama pull qwen2.5:3b-instruct
    PGR_OLLAMA_URL=http://localhost:11434 PGR_OLLAMA_MODEL=qwen2.5:3b-instruct
"""
from __future__ import annotations

import json
import logging
import re

import httpx

from ..config import get_settings

log = logging.getLogger("pgr.llm")
MAX_PASSAGES = 4
PROMPT = """You check OCR output of a historical printed book. Do NOT modernise spelling.
Old spellings, archaic words, dialect and names are usually correct.
List only words that look like OCR misreadings (wrong letters, merged or split words).
Text:
<<<{passage}>>>
Answer with JSON only: {{"suspicious": [{{"word": "...", "likely": "...", "why": "..."}}]}}"""


def _passages(ocr, wflags) -> list[tuple[int, int]]:
    """Line ranges (word index spans) containing at least one flagged word."""
    lines: dict[tuple, list[int]] = {}
    for w in ocr.words:
        lines.setdefault((w.block, w.par, w.line), []).append(w.i)
    spans = []
    for idxs in lines.values():
        if any(i in wflags for i in idxs):
            spans.append((idxs[0], idxs[-1]))
    return spans[:MAX_PASSAGES]


def review_passages(ocr, wflags) -> list[dict]:
    s = get_settings()
    if not s.ollama_url:
        return []
    notes = []
    for a, b in _passages(ocr, wflags):
        words = ocr.words[max(0, a - 8) : b + 9]
        passage = " ".join(w.text for w in words)
        try:
            r = httpx.post(
                f"{s.ollama_url.rstrip('/')}/api/generate",
                json={"model": s.ollama_model, "prompt": PROMPT.format(passage=passage), "stream": False, "format": "json", "options": {"temperature": 0}},
                timeout=60,
            )
            r.raise_for_status()
            data = json.loads(r.json().get("response", "{}"))
        except Exception as e:  # never block the pipeline on the optional model
            log.warning("ollama review skipped: %r", e)
            return notes
        for item in data.get("suspicious", [])[:5]:
            word = str(item.get("word", "")).strip()
            for w in words:
                if word and re.sub(r"\W", "", w.text) == re.sub(r"\W", "", word):
                    likely = str(item.get("likely", "")).strip() or None
                    notes.append({"word_index": w.i, "message": f"A local language model thinks this may be misread{': ' + str(item.get('why'))[:120] if item.get('why') else ''}.", "suggestion": likely})
                    break
    return notes
