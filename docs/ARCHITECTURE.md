# Architecture

```
                 ┌──────────────── browser ────────────────┐
                 │ Next.js 16 (React 19, TypeScript)       │
                 │ library · reader · volunteer · admin    │
                 └───────────────┬─────────────────────────┘
                                 │  /api/*  (same origin; Next rewrites to the API)
┌────────────────────────────────▼────────────────────────────────────────────┐
│ FastAPI (uvicorn workers)                                                    │
│  routers/catalog   public library: home, search, books, authors, downloads  │
│  routers/reader    editions (EPUB/HTML/TXT → chapters, TOC, in-book search)  │
│  routers/users     accounts, shelves, lists, progress, bookmarks, history    │
│  routers/volunteer tasks, highlights, page text, dashboard, community        │
│  routers/admin     catalogue sync, jobs, users, projects, QC, publication    │
└───────┬───────────────────────────────┬──────────────────────────────────────┘
        │ SQLAlchemy 2                  │ enqueue
┌───────▼────────────┐        ┌─────────▼──────────────────────────────────────┐
│ PostgreSQL 16      │◄───────┤ job workers  (python -m app.cli worker)         │
│  catalogue, users, │  jobs  │  catalog.*   full/incremental/retry/verify/    │
│  projects, pages,  │ table  │              availability                      │
│  versions, flags,  │ SKIP   │  covers.*    copy covers from PG (2 s spacing) │
│  corrections, jobs │ LOCKED │  pipeline.*  extract → OCR → analyse →         │
│  pg_trgm, unaccent │        │              QA → build ebook                  │
└────────────────────┘        │  tasks.expire                                  │
                              └──────────┬─────────────────────────────────────┘
                                         │ files
                              ┌──────────▼───────────┐
                              │ PGR_DATA_DIR         │ scans, page images, OCR JSON,
                              │                      │ ebooks, cached PG files, covers
                              └──────────────────────┘
```

## Why these choices

* **FastAPI + Python** for the backend because every OCR, image and language tool we need is a
  Python library or a CLI called from Python.
* **PostgreSQL** for everything, including search and the job queue. Search uses weighted
  `tsvector`s (title A, authors B, subjects/shelves C, summary D) with `unaccent`, prefix
  matching and `pg_trgm` for typo suggestions. On the full 79,828-book catalogue a search takes
  roughly 15–350 ms on this development machine, so a separate search engine is not justified
  yet. The queue is a table claimed with `FOR UPDATE SKIP LOCKED`: one less service to run,
  transactional with the data it changes, and easy to inspect from the admin screen. Celery +
  Redis would be the next step only if job volume outgrows this.
* **Next.js** server-renders library pages (fast first paint, shareable URLs, search engines),
  while the reader, proofreader and admin screens are client components.
* **No paid services.** OCR is Tesseract/RapidOCR, the dictionary is built from PG texts and
  Hunspell, the optional language model runs in a local Ollama.

## Data model (main tables)

Catalogue: `books` (id = PG number; community books get 10,000,000 + project id),
`authors`, `book_authors` (with MARC role), `subjects`, `bookshelves`, `book_formats`
(url, kind, size, status listed/ok/missing/error, last checked), `sync_runs`, `sync_errors`,
`catalog_changes` (new / metadata / formats / withdrawn per run).

Readers: `users` (role member/reviewer/admin, volunteer level 1–3), `library_items` (shelf),
`collections` + `collection_items`, `bookmarks`, `reading_progress`, `reading_history`,
`favorite_authors`.

Digitisation: `dig_projects` → `source_files` (uploaded scans, sha256) → `pages`
(original image, processed image, quality measures, risk score, token layer, current version)
→ `ocr_results` (immutable raw OCR words + boxes + confidences) → `flags` (highlights: word
range, box, red/yellow, reasons, *suggestion never applied automatically*, status) →
`page_text_versions` (append-only history: ocr / volunteer / reviewer / revert / page edit) →
`corrections` (who did what to which highlight, before/after, seconds, reverted?) → `tasks`
(kind, level, priority, estimated minutes, claim and expiry) → `qa_runs` → `publications`
(files, TOC, checks, reviewer) → a `books` row in the library. `achievements`, `audit_log`.

The separation the spec asks for is literal: original scans (`source_files`, `pages.image_path`),
raw OCR (`ocr_results`), machine suggestions (`flags.suggestion`), volunteer corrections
(`corrections` + `page_text_versions`), final text (the version a published `publications`
row was built from). A revert adds a new version; nothing is deleted.

## The digitisation pipeline

1. Admin creates a project and uploads PDFs, images or a ZIP of images (sha256 de-duplicated, 1 GB cap, type sniffed).
2. `pipeline.extract`: PDF pages rendered at 300 dpi grey with `pdftoppm`; images copied.
3. `pipeline.ocr` per page: measure quality (contrast, noise, skew, columns, damage); deskew,
   contrast-boost and upscale where needed; OCR; keep words with boxes and confidences.
4. Analysis (`app/ocr/analysis.py`), independent signals combined as a noisy-OR score per word:
   * **A. confidence** – low / partial OCR confidence;
   * **B. dictionary and patterns** – unknown to the PG-corpus lexicon + Hunspell (with
     morphology and end-of-line hyphen joining), names treated gently, letter/digit mixes,
     stray symbols that are usually quote marks (¢ ©), mixed case, run-together words
     ("asif"), lone digits among words, punctuation inside words;
   * **C. context** – a known word whose OCR-confusion neighbour ("bad"→"had") fits the
     bigram context 80× better; optionally a local LLM reviews already-flagged lines (it can
     only add notes, never change text);
   * **D. structure** – garbage lines, duplicate lines/sentences, unbalanced quotes/brackets,
     broken sentences, footnote markers without notes; running heads and page numbers are
     recorded (not flagged) for the formatter;
   * **E. image link** – every highlight carries its box on the scan, so the UI crops exactly
     that region.
   Score ≥ 0.70 → red, ≥ 0.30 → yellow (a confidence below 90 counts as a weak signal), else green. Colours are review *priority*. Thresholds come from the evaluation in OCR_EVALUATION.md.
5. Tasks: a page with highlights gets a *verify* task (level 1; level 2 for projects marked
   historical/hard or pages with more than 15 red highlights; minutes estimated from the count);
   a damaged page (damage score > 0.5) or one with mean confidence below 60 gets a whole-page
   *full check* for experienced volunteers; garbage-text structure gets a *difficult* task;
   every fifth page with no highlights gets a one-minute *spot check*; other clean pages are
   marked reviewed. "Not sure" on a highlight escalates it to a level-2 *difficult* task;
   "this page has other problems" on a spot check creates a level-2 *full check*.
6. Volunteers choose how many minutes they have; `next_task` picks the best task that fits
   their level and time (priority, then oldest).
7. When the last page is reviewed, `pipeline.qa` runs automatically (reviewed pages, open red
   highlights, escalations, empty/duplicate pages, page-number order, unknown words, hyphen
   consistency). If it passes, `pipeline.build` assembles the book (`app/pipeline/formatting.py`)
   and writes EPUB 3, HTML and TXT, then checks them (EPUB re-opened with our reader, `epubcheck`).
8. A reviewer other than the builder approves or rejects the draft; approval publishes it into the
   library with its files. Earlier drafts are marked superseded.

## Catalogue synchronisation

* `catalog.full` (weekly): download `rdf-files.tar.bz2` with `If-Modified-Since`, stream-parse,
  upsert changed records only (content hash excludes download counts), record changes, mark
  books that disappeared as unavailable, recompute duplicate groups and search vectors.
* `catalog.incremental` (daily): ids from `today.rss` → per-book RDF.
* `catalog.retry`, `catalog.availability` (HEAD checks of file URLs, least recently checked
  first, 2 s apart), `catalog.verify` (DB vs RDF feed field by field, plus the CSV id list).
* Every run is a `sync_runs` row with counts; errors are `sync_errors` rows the admin can retry.

## Security

bcrypt (12 rounds) password hashes; JWT in an HttpOnly, SameSite=Lax cookie (`Secure` required in
production); role checks on every admin/reviewer route; volunteers can only act on tasks they
hold; per-account login throttle plus nginx rate limits; uploaded HTML from PG books is
sanitised with `nh3` before display; strict security headers from Next.js; the app refuses to
start in production with a default secret or insecure cookies.
