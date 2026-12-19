"""Page assembly: running heads, paragraph joins across pages, titles, hyphenation."""
from __future__ import annotations

from app.ocr.analysis import load_resources
from app.pipeline import formatting


def test_running_signatures_and_removal():
    pages = [
        "SIR WALTER SCOTT 3\n\nfirst page text that goes on",
        "4 SIR WALTER SCOTT\n\nand on to the second page.",
        "SIR WALTER SCOTT 5\n\nThird page.",
        "6 : SIR WALTER SCOTT\n\nFourth page.",
    ]
    sigs = formatting.running_signatures(pages)
    assert "SIRWALTERSCOTT" in sigs
    for p in pages:
        paras = formatting.split_page(p, set(), sigs)
        assert not any("SCOTT" in x for x in paras)


def test_join_lines_rejoins_known_words_only():
    res = load_resources("en")
    assert formatting._join_lines("the tradi-\ntion of", res) == "the tradition of"
    assert formatting._join_lines("a well-\nknown man", res) in ("a well-known man", "a wellknown man")
    assert formatting._join_lines("a well-\nknown man", res) == "a well-known man"


def test_title_detection():
    paras = ["Sir Walter Scott", "When I was asked to choose a subject, I chose this one."]
    assert formatting._looks_like_title(paras[0], 0, paras)
    assert not formatting._looks_like_title("and went home", 0, paras)
    assert not formatting._looks_like_title("He went home.", 0, paras)
