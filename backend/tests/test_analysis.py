"""Error detection signals on hand-made OCR output (the lexicon is the real PG-corpus lexicon)."""
from __future__ import annotations

import pytest

from app.ocr.analysis import analyse_words, load_resources, run_together
from app.ocr.engines import OcrOutput, OcrWord


@pytest.fixture(scope="module")
def res():
    r = load_resources("en")
    if not r.uni:
        pytest.skip("lexicon not built (python -m app.ocr.lexicon_build)")
    return r


def ocr(text: str, conf: dict[str, float] | None = None) -> OcrOutput:
    words = []
    for line_no, line in enumerate(text.split("\n")):
        for t in line.split():
            words.append(OcrWord(i=len(words), text=t, conf=(conf or {}).get(t, 96.0), box=[0, line_no * 30, 10, 20], block=1, par=1, line=line_no))
    return OcrOutput(engine="test", engine_version="0", text=text, words=words)


def flagged(o: OcrOutput, res) -> dict[str, list[str]]:
    f = analyse_words(o, res)
    return {o.words[i].text: [r["signal"] for r in wf.reasons] for i, wf in f.items()}


def test_clean_sentence_has_no_flags(res):
    assert flagged(ocr("The king returned to his chambers and sat down by the fire."), res) == {}


def test_misread_word_flagged_with_suggestion(res):
    o = ocr("The king returned to his chumbers and sat down.")
    f = analyse_words(o, res)
    idx = [w.text for w in o.words].index("chumbers")
    assert idx in f
    assert f[idx].suggestion == "chambers"


def test_low_confidence_flags_even_known_words(res):
    out = flagged(ocr("He was very tired that night.", {"tired": 31.0}), res)
    assert "confidence" in out["tired"]


def test_quote_lookalike_and_lone_digit(res):
    out = flagged(ocr("¢It was late, and 1 thought of home."), res)
    assert "¢It" in out
    assert "1" in out


def test_run_together_words(res):
    assert run_together("asif", res) == "as if"
    assert run_together("Dandie", res) is None
    assert run_together("tablecloth", res) is None
    assert "asif" in flagged(ocr("He spoke asif he knew."), res)


def test_capitalised_unknown_word_treated_as_possible_name(res):
    o = ocr("They met Mr Pleydell in the hall.")
    f = analyse_words(o, res)
    i = [w.text for w in o.words].index("Pleydell")
    if i in f:  # allowed to flag, but only as a name check, never as a misspelling with a suggestion
        assert all(r["signal"] == "lexicon" for r in f[i].reasons)
        assert "name" in f[i].reasons[0]["message"]


def test_line_end_hyphenation_not_flagged(res):
    o = ocr("the great tradi-\ntion of the north")
    assert flagged(o, res) == {}
