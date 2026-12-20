# Completion report

Last updated: 19 December 2026. Statuses: **Tested and verified** (checked by running it, with
the evidence named) · **Implemented but untested** · **In development** · **Not started** ·
**Blocked**. "Automated test" means `backend/tests/` (27 tests, all passing:
`cd backend && pytest`). Nothing here is marked verified because code exists.

## Part one: the digital library

| Component | Status | Evidence / notes |
|---|---|---|
| Complete catalogue import from official PG feeds | **Tested and verified** | Full import of `rdf-files.tar.bz2` (feed of 15 Nov 2026): 79,828 records, 0 failed, 948 s. Verification run compared every record field by field with the feed: 79,828 = 79,828, 0 missing, 0 mismatches; all 79,769 ids in `pg_catalog.csv.gz` present. |
| Metadata per book (title, authors with roles, summary, language, subjects, shelves, LoC class, rights, files, covers, credits, publication notes) | **Tested and verified** | Parsed from RDF; automated test on real records (Pride and Prejudice, Frankenstein). |
| Genres, historical periods, literary movements | **Tested and verified** (as heuristics) | Derived from PG "Category:" shelves, LCSH, publication year or author dates, and a curated author → movement list. Heuristic: some books get no genre/period. |
| Ongoing sync: new books, changed metadata, changed file lists, withdrawn books, duplicates, retries, error log | **Tested and verified** | Automated test: re-import with no change, changed title, new book, broken record recorded as an error. Real run against PG: per-book refresh of 4 records (2 updated, 2 unchanged); `today.rss` fetched (empty on 19 Dec). 608 near-duplicates in 478 groups flagged. A crash in syncs with no changes was found by the tests and fixed. |
| Unavailable / missing files detection | **Tested and verified** | 202 records with no readable file marked unavailable with a reason; HEAD-check job run on 10 books against PG (all present). |
| Scheduled maintenance (daily incremental, retries, availability; weekly full) | **Tested and verified** (scheduler) / **Implemented but untested** (over days) | Automated test that the scheduler is idempotent. Not observed running for days. |
| Admin catalogue dashboard (totals, imported, failed, pending, recently synced, missing files, errors, changes, verification) | **Tested and verified** | Screenshot with live numbers; all numbers come from the database. |
| Homepage (search, featured, popular, recent, collections, genres, periods, authors, movements, random, languages) | **Tested and verified** | Real catalogue data; desktop and phone screenshots. |
| Search (title, author, subject, genre, language, period, movement, popularity, format; autocomplete; typo suggestions; sorting; pagination; facets) | **Tested and verified** | Across the full catalogue, ~15–350 ms per query on this machine; automated tests for search, suggestions and "did you mean". |
| Book pages (cover, details, formats, downloads, read button, related books, author info) | **Tested and verified** | Real pages; covers copied from PG to our server (626 pre-fetched for the most popular books, others on first view). |
| Downloads | **Tested and verified** | EPUB 3, EPUB 2, EPUB without images, Kindle KF8 and MOBI, HTML and text of *Moby-Dick* fetched through our server. A Kindle download bug (HTTP 500) was found this way and fixed. |
| Built-in reader (EPUB, HTML, text; font size, themes, spacing, width, TOC, chapters, bookmarks, progress, history, in-book search) | **Tested and verified** | Editions built from real PG files of 6 books (1342, 84, 2701, 11, 98, plus a community book); search inside a book; phone screenshot. |
| Accounts, shelves, lists (public/private), bookmarks, progress sync, history, favourite authors | **Tested and verified** | Automated API tests incl. persistence across new sessions, others can't edit your lists, login throttling. |
| Browsing without an account | **Tested and verified** | Automated test. |
| Light and dark themes, responsive layout | **Tested and verified** | Screenshots at 1440 px and 390 px; a header overflow on phones was found and fixed. |
| Accessibility audit (screen readers, contrast) | **Not started** | Skip link, labels and focus styles exist, but no audit was done. |
| Country-specific copyright restriction | **Not started** | Every book shows PG's rights statement and a US-law note. Blocking by country needs a GeoIP database and a legal decision. |

## Part two: digitisation and volunteering

| Component | Status | Evidence / notes |
|---|---|---|
| Research: PG feeds and policies, PGDP workflow, OCR tools | **Tested and verified** (as far as public pages allow) | `docs/RESEARCH.md`. PGDP guidelines and round rules are behind a login and could not be read. |
| Upload scans (PDF, images, ZIP) and page extraction | **Tested and verified** | Real 28-page book uploaded 4 times via the API; ZIP of 6 17th-century pages; automated test with rendered pages; a non-image upload is refused. PDF path implemented with `pdftoppm`, covered only by code review, **not tested with a real PDF**. |
| OCR (Tesseract best/fast/legacy, RapidOCR) with preprocessing | **Tested and verified** | 102 real pages × 5 configurations; see `docs/OCR_EVALUATION.md`. A bad skew estimator was found by the evaluation and replaced. |
| Error detection: confidence, dictionary, context, structure, image boxes | **Tested and verified** | Measured on 85 aligned pages: highlights 20.3% of words and include 72.7% of the OCR's word errors (thresholds chosen on the same pages; leave-one-book-out reference: 18.9% / 70.1%). Unit tests for each signal. |
| Local LLM check (Ollama) | **Implemented but untested** | Optional, off by default, can only add notes. No model weights could be installed here. |
| Proofreading interface (scan left, text right, red/yellow/green, crop, reasons, correct / it's correct / not sure, zoom, whole-page view and edit, keyboard) | **Tested and verified** | Driven in a headless browser: confirm with the C key and a correction both saved and versioned. A key/auto-focus clash that typed "c" into the box was found and fixed. Screenshots desktop and phone. **Not yet tried by real people.** |
| Five-minute volunteering ("I have N minutes"), task sizing and levels, escalation, spot checks, full checks for damaged pages | **Tested and verified** | API trials: 28-page book done through tasks; level-2 tasks reserved for experienced volunteers; escalation and full-check paths exercised in automated test / code. |
| Version history, traceable corrections, revert | **Tested and verified** | Every change is a new version; reverting all 84 corrections of a project one by one restored all 28 pages exactly to the OCR text; automated test reverts and redoes a correction. |
| Volunteer dashboard, achievements, community page, optional leaderboard | **Tested and verified** | API test of the dashboard; leaderboard shows only volunteers who opt in. |
| Automatic QA when a book is finished | **Tested and verified** | Runs by itself when the last page is reviewed (automated test and a live run). |
| Formatting: running heads, page-break joins, headings, verse, tables, footnotes, hyphenation, section breaks | **Tested and verified** for headings, running heads, joins, verse / **Implemented but untested** for tables and footnotes on real books | On the Ker book: title found, running heads removed, paragraphs joined across pages. Italic/bold are **not detected from scans**; reviewers can add DP-style markup. |
| EPUB / HTML / TXT generation and validation | **Tested and verified** | Every build re-opened with our reader and checked with epubcheck 5.4.0 (passes; a deliberately broken file is rejected). |
| Human QC and publication into the library | **Tested and verified** | Builder cannot approve their own build (unless admin); members get 403; approved book appears in search, downloads and the reader. |
| Admin: users, roles, levels, projects, files, OCR jobs, corrections, audit log, hide/show a book | **Tested and verified** | Exercised through the API, automated tests (hide/show survives a sync) and screenshots. |
| Admin: retry failed jobs, recover interrupted jobs | **Tested and verified** | Automated tests: a failing job is retried after a delay, then marked failed; an admin re-queues and cancels it through the API; a job whose worker died is re-queued. (All 810 real jobs in the development database finished first time.) |
| Measuring human correction time | **Blocked** | The app records seconds per decision, but measuring it needs real volunteers. |

## Part three: running it

| Component | Status | Evidence / notes |
|---|---|---|
| Local try-out with Docker (`docker-compose.yml` in the root; Windows/Mac steps in the README) | **Tested and verified** on Linux, with one gap | Built and ran here on 20 Dec 2026: database, automatic schema setup, local admin sign-in, background worker, website on http://localhost:3000. The worker imported the full catalogue from gutenberg.org inside Docker in about 30 minutes (79,828 records). Search, book page, reader and a download worked. After `docker compose down` and `up` the data, sign-in and admin were kept, nothing was duplicated. Found and fixed: OpenCV crashed in the image (desktop build pulled in by RapidOCR). **Gap:** this workspace can't reach Debian's package servers, so the test image left out the OCR system packages (Tesseract, Poppler, Hunspell, Java); the image you build includes them, but that step and OCR inside Docker were not run here. Not tried on Windows, a Mac, or Apple Silicon. |
| Production configuration, env vars, Docker images, compose, nginx, backups | **Implemented but untested** | `deploy/`, `docs/DEPLOYMENT.md`. The app refuses to start in production with a default secret. The Docker images were **not built** here (no Docker in this environment). |
| Backups and restore | **Implemented but untested** | `deploy/backup.sh`; restore steps documented; no restore rehearsal done. |
| Public hosting | **Blocked** | Needs a server or cloud account, a domain and TLS (see DEPLOYMENT.md). Not available from this workspace. |
| Email verification and password reset | **Not started** | Needs an outbound email service. |
| Load testing | **Not started** | |

## Known limitations

* Selective proofreading catches about three quarters of OCR word errors on ordinary books in
  our measurements, not all of them; spot checks, whole-page checks and the final review are
  there for that reason. For 17th–18th-century type it saves little.
* The French newspaper test shows dense, degraded newspaper print is poorly handled by all free
  engines we tried.
* Book files are fetched from gutenberg.org on first use (2-second spacing), so the very first
  reader of a book waits a little.
* The "Project Gutenberg" name and trademark wording should be reviewed before launch.
