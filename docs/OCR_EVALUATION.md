# OCR and selective proofreading: what we measured

Everything in this file was measured in this repository on 19 December 2026, on a 4-core
Intel Xeon (2.3 GHz) cloud machine with no GPU. Raw outputs are in `eval/results/`; the
scripts are in `eval/`. Where a number is an estimate or a judgement, it says so.

## 1. Test material

* **90 English pages from 15 Project Gutenberg books** that PG hosts with their original page
  scans (`files/N/N-page-images/`), 6 pages per book, chosen to cover: clean prose (3 books),
  old typography (1668, 1785 and 1840 imprints), poetry, multi-column magazines, footnotes,
  tables and unusual punctuation. List: `eval/results/manifest-pg.json`.
  *Ground truth* is PG's own proofread HTML of the same book. A page is located in the book
  with word 4-gram anchors and trimmed to matching word runs (`eval/align.py`).
  4 of the 90 pages could not be located with any engine's output (an illustration page, two
  atlas map/table pages, a chapter-title page) and one more could not be located with every
  engine's output. They are reported as unaligned, not scored. Comparisons below use the
  **85 pages that every engine produced and that aligned**.
* **12 French newspaper pages** (1900s, multi-column) from a public GitHub copy of a
  PRImA/Europeana Newspapers subset, with page-level transcriptions. That ground truth covers
  only some regions, is in a different reading order and itself contains errors
  (e.g. "aujourd'hul"), so these pages are reported separately with an order-free measure and
  should be read as indicative only.
* **A whole 28-page book** for the end-to-end trials: W. P. Ker, *Sir Walter Scott: A Lecture
  at the Sorbonne* (PG #21250), uploaded to the application as a ZIP of its page scans.

None of these books are in the 300-text corpus the dictionary was built from (checked).

**Known biases of PG text as ground truth.** PG transcribers make choices the scan does not
show: long s (ſ) becomes s, spaced punctuation ("Scotland ;") is closed up, footnotes move
to the end of a chapter, hyphenated words are rejoined, a few printer's errors are fixed.
These count as "errors" below, so error rates for old typography and footnotes are
pessimistic. We did not try to correct for this.

## 2. OCR engines (85 English pages)

| Engine | CER (all chars) | WER | median page CER | median s/page | peak memory |
|---|---|---|---|---|---|
| **Tesseract 5 LSTM, tessdata_best, with our preprocessing** (default) | **9.8%** | **16.6%** | **2.6%** | 5.1 | 315 MB |
| Tesseract tessdata_best, no preprocessing | 14.7% | 23.5% | 2.7% | 6.5 | 219 MB |
| Tesseract tessdata_fast, with preprocessing | 10.1% | 17.2% | 3.4% | 2.0 | 306 MB |
| Tesseract legacy engine (`--oem 0`) | 10.6% | 18.6% | 3.2% | 2.5 | 335 MB |
| RapidOCR (PP-OCR via ONNX) | 18.0% | 24.2% | 7.7% | 7.9 | 5,305 MB |

The averages are pulled up by tables, footnote pages and 17th-century type. By page type
(character error rate, default engine vs the alternatives):

| Page type (pages) | Tess. best + prep | Tess. best raw | Tess. fast | Legacy | RapidOCR |
|---|---|---|---|---|---|
| Clean prose (17) | 2.2% | 2.0% | 2.4% | 2.3% | 7.2% |
| Poetry (11) | 1.4% | 1.3% | 1.3% | 1.5% | 2.1% |
| Unusual punctuation (6) | 0.8% | 0.8% | 0.9% | 0.8% | 6.5% |
| Multi-column (12) | **5.0%** | 12.5% | 4.7% | 5.5% | 11.8% |
| Tables (9) | **20.4%** | 35.4% | 21.6% | 21.2% | 43.5% |
| Footnotes (12) | 20.5% | 20.2% | 21.1% | 20.8% | 26.3% |
| Old typography (18) | 20.7% | 22.3% | 22.7% | 24.7% | 28.4% |

The whole 28-page Ker lecture (clean 1930s print): **1.06% CER, 3.0% WER** with the default engine.

French newspapers (12 pages, share of ground-truth words not found anywhere in the OCR text,
order-free): Tesseract best 44%, best raw 43%, fast 44%, legacy 51%, RapidOCR 76%.
Dense, degraded newspaper print is hard for all of these engines.

**What we concluded**
* Tesseract with `tessdata_best` is the best free engine we tried for book pages; `tessdata_fast`
  is almost as accurate at 2.5× the speed and is a sensible choice for big batches.
* Our preprocessing (deskew, contrast, upscaling small scans, column-aware ordering) matters a
  lot for multi-column pages and tables and costs nothing on clean prose.
* RapidOCR was clearly worse on these pages and needed 5 GB of memory.
* Old typography (long s, ligatures, worn type) is where OCR is weakest. A model trained on
  historical print (OCR-D/Calamari/Kraken) would be the next thing to evaluate.

Before the projection-profile deskew fix, a faulty skew estimate rotated many clean pages and
only 28 of 92 pages could be aligned. Those numbers were discarded.

## 3. Do confidence scores point at errors?

ROC AUC of (100 − word confidence) for telling wrong words from right ones, over every word
on the aligned English pages (0.5 = no better than chance, 1.0 = perfect):

| Engine | AUC | words | wrong words |
|---|---|---|---|
| Tesseract best + prep | 0.861 | 31,788 | 4,743 |
| Tesseract fast | 0.867 | 31,711 | 4,779 |
| Tesseract best raw | 0.860 | 32,213 | 6,380 |
| Tesseract legacy | 0.818 | 31,691 | 5,034 |
| RapidOCR | 0.753 | 30,654 | 5,835 |

Tesseract confidences are a useful but imperfect signal; RapidOCR's much less so. So
confidence is one signal among several, never proof.

## 4. Selective proofreading on the 85 pages

Question: if volunteers only look at highlighted words, how many errors do they get to see,
and how much do they have to read? "Recall" = share of wrong OCR words that are highlighted.
"Precision" = share of highlighted words that are really wrong. "Residual WER" = word errors
left if every highlighted error were fixed and nothing else (words the OCR dropped entirely
count as residual). Without any proofreading the WER is **18.1%** on these pages.

| Strategy | words to read | recall | precision | residual WER |
|---|---|---|---|---|
| Read everything (traditional) | 100% | 100% | 15% | ~0 (the floor is set by the proofreader) |
| **Our detector, final settings** | **20.3%** | **72.7%** | 53.5% | **6.5%** |
| Our detector, first settings (yellow ≥ 0.35, partial confidence < 80) | 10.7% | 49.8% | 69.6% | 10.1% |
| Red highlights only | 2.5% | 15.3% | 92.2% | 15.7% |
| Confidence < 90 only | 17.8% | 67.1% | 56.2% | 7.4% |
| Confidence < 80 only | 11.0% | 50.9% | 68.8% | 10.0% |
| Dictionary only | 4.6% | 23.4% | 75.5% | 14.4% |
| Structure checks only | 1.4% | 6.3% | 67.6% | 17.1% |
| Learned weighting, leave-one-book-out, cut-off 0.5 | 18.9% | 70.1% | 55.3% | 6.9% |
| Learned weighting, leave-one-book-out, cut-off 0.3 | 30.0% | 84.9% | 42.3% | 4.5% |

By page type with the final settings (share of words highlighted / share of errors caught):
clean prose 11.9% / 72.9%, poetry 4.6% / 62.5%, unusual punctuation 7.6% / 75.4%,
multi-column 20.2% / 73.2%, tables 21.3% / 82.4%, footnotes 16.3% / 47.6%,
old typography 40.4% / 80.9%.

**Important caveats**
* The final thresholds (highlight at combined score ≥ 0.30; confidence below 90 counts as a
  weak signal) were chosen *after* looking at these 85 pages, so the "final settings" row is
  somewhat optimistic. The leave-one-book-out rows are the honest out-of-sample reference:
  a logistic regression trained on 14 books and tested on the 15th each time. They show
  the hand-built detector is about as good as a model fitted to the data (AUC 0.830 vs 0.878).
* Several new signals (stray ¢/© next to words, lone digits among words, run-together words,
  mixed case) were added after inspecting misses on the Ker lecture, which is not part of these
  85 pages.
* Many "errors" on the hard page types are ground-truth conventions (see §1), which no detector
  can or should highlight. Footnote pages in particular look worse than they are.
* The context signal (an OCR-confusable word fits the sentence much better) adds little:
  without it recall drops by 1.1 points (72.7% → 71.6%) and precision rises (53.5% → 55.5%). The optional local language model
  (Ollama) was **not evaluated**: no model weights could be downloaded into this environment.

**What this means.** On ordinary printed books, highlighting about 12–20% of words lets
volunteers see roughly three quarters of the OCR's word errors. That is a large saving in
reading, but it does **not** match the accuracy of reading every word several times. The
design therefore keeps people in the loop beyond the highlights: every fifth page with no
highlights gets a one-minute spot check of the whole page; damaged or low-confidence pages go
to experienced volunteers as whole-page checks; any volunteer can open and edit the whole page;
and a reviewer reads the formatted book before it is published. For old typography (40% of
words highlighted) selective proofreading saves little, and those projects should be set to
"historical", which routes them to experienced volunteers.

## 5. The whole book through the application (Ker lecture, 28 pages, 5,965 words)

The book was uploaded three times as separate projects and each time a scripted volunteer
worked through every task **through the same web API the site uses** (`eval/oracle_volunteer.py`).
The script looks up each highlighted word in PG's proofread text, so it behaves like a careful,
perfect volunteer who **only** reviews highlights. Accuracy is then measured page by page
against PG's text (`eval/measure_project.py`, running heads removed).

| Run | Detector settings | highlights | words in highlights | WER before → after | CER before → after |
|---|---|---|---|---|---|
| 1 | first settings | 164 | about 2.8% | 3.01% → 2.02% | 1.06% → 0.90% |
| 2 | + new signals | 226 | about 3.8% | 3.01% → 1.54% | 1.06% → 0.83% |
| 3 | final settings | 610 | 10.3% | 3.01% → 1.46% | 1.06% → 0.92% |

Honest reading of these numbers:
* Highlight-only review halved the word error rate on this book; it did not remove all errors.
  The remaining differences include transcription conventions (the printer's spaced
  semicolons, which alone are about 20 of them, and accents PG restored), words split across a
  page break, and real misses, e.g. "WaEN" for "When" in a small-caps opening (caught after
  the new signals), "Biirger" for "Bürger", "Lg" for "La".
* The scripted volunteer is not perfect either: it maps highlights to PG's text automatically
  and sometimes gets punctuation around quotes and dashes wrong, which is why run 3 confirmed
  more highlights but its character error rate did not improve over run 2. Real volunteers
  will make different mistakes.
* Run 2 was tuned on this same book, so its gain over run 1 is optimistic.
* Each run finished with automatic QA, ebook build and a passing `epubcheck`; run 1's ebook was
  approved by a second account and published into the library (book 10000002).

**Human correction time was not measured.** The application records the seconds a volunteer
spends on each highlight (`corrections.seconds_spent`), but no people used it during
development. An *estimate*, not a measurement: if checking a highlight takes 5–10 seconds,
run 3's 610 highlights are 50–100 minutes for the whole book, against several hours for a
full read in each of several rounds.

## 6. How to repeat this

```sh
cd eval
python fetch_pg_pages.py --recs recs.pkl --out /data/eval/pg   # recs: parsed catalogue records; downloads scans + PG HTML at 2 s spacing
python run_ocr.py --manifest /data/eval/pg/manifest.json --out /data/eval/work --workers 3
python score.py --work /data/eval/work                 # writes /data/eval/work/results.json
# whole-book trial through a running application
python oracle_volunteer.py --project N --gt book.htm --token vol.token --expert-token exp.token --out run.json
python measure_project.py --project N --gt book.htm --out measure.json
```
