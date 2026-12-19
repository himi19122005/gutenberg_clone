# Research notes

What we looked at before building, and the decisions that came out of it. Facts marked
*(checked)* were read on the source site or measured in this repository during development
(December 2026). Everything else is labelled as background knowledge or as an assumption.

## 1. How Project Gutenberg distributes its catalogue

| Source | What it is | Used for |
|---|---|---|
| `https://www.gutenberg.org/cache/epub/feeds/rdf-files.tar.bz2` | One RDF/XML record per book: title, agents with roles, languages, subjects (LCSH, LCC), bookshelves, rights, every file with format/size/modified, auto summary (`marc520`), credits, download counts. Regenerated regularly. | **Full import and weekly full sync.** *(checked: 121 MB, 79,828 records on Nov 15 2026)* |
| `https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz` | Flat CSV of the catalogue. | **Independent cross-check** of the import. *(checked: 79,769 rows on Nov 8 2026)* |
| `https://www.gutenberg.org/cache/epub/feeds/today.rss` | Books added in the last day. | **Daily incremental sync**: the ids are fetched one by one as `/cache/epub/N/pgN.rdf`. |
| `/cache/epub/N/pgN.rdf` | One record. | Incremental sync and retries. |
| rsync mirror (PG documents rsync mirroring on its "Mirroring How-To" page; host names from background knowledge, check there) | The whole collection of files. | Optional for production (see DEPLOYMENT.md). Not used in development. |

Policies that shaped the design (read on gutenberg.org's robot-access and linking pages):

* **Automated access**: robots should use the feeds or a mirror, not crawl the website, and
  wait about 2 seconds between requests (PG's own example uses `wget -w 2`). → `PGR_PG_REQUEST_INTERVAL=2.0`,
  enforced process-wide in `app/services/pgclient.py`; the catalogue comes only from the feeds.
* **Linking**: PG asks sites not to deep-link to its book files and not to hot-link its images,
  but to link to the book's page and to host copies themselves. → Book files and covers are
  fetched once on demand, cached on our server and served from there; every book page also links
  to the official `gutenberg.org/ebooks/N` page.
* **Trademark** (background knowledge of PG's licence, not re-read here): redistributing files under the "Project Gutenberg" name brings PG's licence
  terms into play. → The site is branded "Gutenberg Reimagined", says it is not affiliated with
  PG, and keeps each file's licence header intact. *Before a public launch, the name and the
  wording on the About page should be checked against PG's trademark licence (an assumption we
  could not settle from code).*
* **Copyright**: PG's records carry a `rights` statement; almost all books are public domain in
  the USA, a few are copyrighted with permission. The library shows the statement on every book
  and notes that public-domain status is judged under US law. Territorial restriction (blocking
  by country) is **not** implemented; see the completion report.

**What the RDF taught us about data quality** *(checked during the full import)*: 608 records
are near-duplicates (same normalised title and first author, 478 groups); 202 records have no
readable file (audio-only or data files); titles sometimes carry raw MARC subfield codes
(`"Title : $b subtitle"`); summaries are machine generated and say so. All of these are handled
and counted rather than hidden.

## 2. Distributed Proofreaders (pgdp.net)

From the public home page *(checked)*: each page is shown as a scan beside its OCR text; a
first volunteer proofreads it, a second checks that work, there is a third proofreading round
and then two formatting rounds; a post-processor assembles the book; volunteers can
"smooth read" a finished book before it goes to PG. New volunteers register, confirm by email,
and are encouraged to do "at least a page a day" with "no commitment expected". The page
also mentioned a temporary limit on pages per volunteer in P1 and P2. The detailed guidelines
and round-access rules are behind a login, and the walkthrough is closed to robots, so we
could not read them here.

From background knowledge (not re-checked): later rounds require a track record and, for
some, an evaluation; guidelines are long and precise (keep spelling as printed, rejoin
end-of-line hyphens, remove running heads, mark uncertain readings).

**Where the effort goes in that model.** Every word of every page is read by people several
times, whatever the OCR quality. On a clean modern scan most of that reading confirms correct
text. Our measured numbers (OCR_EVALUATION.md) show modern Tesseract gets about 95% of words and
98% of characters right on clean prose pages (97% of words on a clean whole book), so the room
for improvement is in *which* words people read.

**What we changed** (and what we kept):

| PGDP | Gutenberg Reimagined |
|---|---|
| Whole page proofread, three rounds | Only highlighted words are reviewed; a sample of clean pages is spot-checked; volunteers can always open the whole page |
| Rounds unlock with experience | Tasks are sized (minutes) and levelled: newcomers get single-word checks, experienced volunteers get escalations, full checks and difficult typography |
| Page is the unit of work | A *highlight* is the unit; a task is "one page's highlights", estimated in minutes |
| Formatting rounds by hand | Automatic structure detection (headings, running heads, verse, tables, footnotes, page-break joins) then one human quality check |
| Post-processing by one volunteer | Automatic EPUB/HTML/TXT generation, epubcheck validation, and a second-person review |
| Same guideline for everyone | One sentence of guidance next to each highlight ("Type exactly what is printed…") |

Kept: the scan is always beside the text; the text is never "modernised"; a human approves
publication; every change is kept and attributable.

## 3. OCR and language tools (all free, all local)

| Tool | Notes | Decision |
|---|---|---|
| **Tesseract 5** (LSTM) with `tessdata_best` | Mature, word confidences, many languages, CPU only. | **Default engine.** |
| Tesseract `tessdata_fast` | ~2–3× faster, a little less accurate. | Option for big batches. |
| Tesseract legacy engine (`--oem 0`) | Old pattern matcher. | Evaluated; not recommended. |
| **RapidOCR** (PP-OCR models, ONNX runtime) | Strong text detection, no word-level confidences that track errors well. | Evaluated as an alternative engine. |
| OCRmyPDF | Wraps Tesseract to make searchable PDFs; we need words and boxes, not PDFs. | Not needed; `pdftoppm` extracts pages. |
| OCR-D | Research framework for historical print; heavy to install and run. | Not used; would be a good addition for blackletter. |
| Kraken / Calamari | Trainable engines for historical scripts. | Not evaluated (time); documented as an extension. |
| OpenCV | Deskew, binarisation, contrast, damage estimates. | Used for preprocessing and page-quality measures. |
| Hunspell (en_US, en_GB) | Dictionaries; expanded with `unmunch`. | Part of the lexicon. |
| SymSpell idea | Fast edit-distance suggestions. | Implemented as a small one-edit search; suggestions only. |
| **Corpus lexicon** | 300 popular English PG texts, 34.5 M tokens, 278,869 word types, 1.13 M bigrams. Built from PG itself, so it knows 18th/19th-century spellings. | Main dictionary and context model. *(checked: none of the evaluation books are in it)* |
| Ollama + a small open-weight model | Contextual check of hard lines. | Optional, off by default, never edits text. **Not evaluated here** (no model weights in this environment). |

Two lessons from experiments in this repo *(checked)*:
1. Tesseract with OpenMP threads on a shared CPU can take >2 minutes per page;
   `OMP_THREAD_LIMIT=1` and one process per core is far faster.
2. A skew estimator based on `minAreaRect` rotated many clean pages by −10° and wrecked OCR. It
   was replaced with a projection-profile search, verified on straight pages (0.0°) and on a
   page rotated +2° (estimated −2.0°).
