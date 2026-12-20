# Gutenberg Reimagined

A modern, open-source home for the public-domain books of Project Gutenberg, and a new way to
help digitise more of them.

* **The library**: all 79,828 records of the Project Gutenberg catalogue, imported from PG's
  official feeds and checked record by record against them, kept up to date automatically.
  Fast search with typo help, book pages, downloads in every format PG offers, and a
  distraction-free reader with themes, bookmarks, progress sync and search inside the book.
  No account needed to read.
* **Volunteering in minutes**: instead of proofreading every word of every page, volunteers
  check only the words the system highlights (red: probably wrong, yellow: please verify), with
  the exact spot on the scan shown next to the text. "I have 5 minutes" is a valid way to help.
* **Free tools only**: Tesseract OCR, OpenCV, Hunspell and a dictionary built from PG's own
  texts; an optional local language model through Ollama. No paid AI or OCR services.
* **Measured, not assumed**: see [docs/OCR_EVALUATION.md](docs/OCR_EVALUATION.md). On 85 real
  PG page scans the highlights cover about 20% of words and include about 73% of the OCR's word
  errors; whole-page checks, spot checks and a final review cover the rest.

Status of every component, with the evidence: [COMPLETION_REPORT.md](COMPLETION_REPORT.md).

This project is not affiliated with or endorsed by Project Gutenberg.

## Documentation

| | |
|---|---|
| [docs/RESEARCH.md](docs/RESEARCH.md) | PG's feeds and policies, Distributed Proofreaders, OCR options, decisions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | components, data model, pipeline, sync, security |
| [docs/OCR_EVALUATION.md](docs/OCR_EVALUATION.md) | experiments and results |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | production setup, backups, monitoring |

## Try it on your computer (Windows or Mac)

You need about 6 GB of free disk space and an internet connection. Nothing else is
installed on your computer apart from Docker Desktop; everything runs inside it.

1. **Install Docker Desktop** from docker.com and start it.
   On Windows, accept its offer to turn on WSL 2 if it asks, then restart.
   Wait until Docker Desktop says it is running.
2. **Get the code.** Either run `git clone https://github.com/himi19122005/gutenberg_clone`
   or, on the GitHub page, choose **Code → Download ZIP** and unzip it.
3. **Open a terminal in that folder.**
   * Windows: open the folder in File Explorer, right-click an empty spot and choose
     **Open in Terminal** (or type `powershell` in the address bar and press Enter).
   * Mac: open Terminal, type `cd ` (with a space), drag the folder onto the window, press Enter.
4. **Start it:**
   ```sh
   docker compose up --build
   ```
   The first time takes a while (it downloads and builds about 3 GB). Leave this window open;
   closing it or pressing Ctrl+C stops the site.
5. **Open http://localhost:3000** in your browser.

On the first start the site imports Project Gutenberg's whole catalogue in the background
(about 120 MB from gutenberg.org, then roughly 15–60 minutes of processing depending on your
computer). The library stays empty until the import finishes, then all books appear at once.
You can follow it with `docker compose logs -f worker`.

**Sign in as the local administrator:** `admin@example.org`, password `change-me-please`.
These are fixed for local use, and the site is only reachable from your own computer.
To use other values, change `LOCAL_ADMIN_EMAIL` and `LOCAL_ADMIN_PASSWORD` in
`docker-compose.yml` before the first start.

Useful commands (run in the same folder, in a second terminal window):

| What | Command |
|---|---|
| Start again later (no rebuild) | `docker compose up` |
| Run in the background | `docker compose up -d`, then `docker compose stop` to stop |
| See what the background worker is doing | `docker compose logs -f worker` |
| Better error highlighting for proofreading (optional, downloads ~300 books at 2 s each, about 15 min) | `docker compose exec worker sh -c "python -m app.ocr.lexicon_build fetch --out /data/pgr/corpus --n 300 && python -m app.ocr.lexicon_build build --corpus /data/pgr/corpus --out /data/pgr/lexicon.pkl.gz"` |
| Delete everything, including the imported catalogue | `docker compose down -v` |

To try volunteering, go to **Admin → Digitisation**, create a project and upload page scans
(a ZIP of images or a PDF). After OCR finishes, the pages appear under **Volunteer**.

This setup is for trying the site out. For a public server, use `deploy/docker-compose.yml`
and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Run it locally without Docker (for development)

Requirements: Python 3.12+, Node 22, PostgreSQL 16, Tesseract 5 (+ `tessdata_best`),
poppler-utils, hunspell dictionaries, Java 11+ (for epubcheck).

```sh
# database
createuser pgr -P && createdb -O pgr pgr            # password: pgr (or set PGR_DATABASE_URL)
# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.cli create-admin you@example.org "Your Name" --password "a-long-password"
python -m app.cli sync-full          # ~120 MB download from gutenberg.org, ~15 minutes
python -m app.cli verify
uvicorn app.main:app --port 8000 &
OMP_THREAD_LIMIT=1 python -m app.cli worker &
# word lexicon for the error detector (downloads ~300 PG texts at 2 s spacing)
python -m app.ocr.lexicon_build fetch --out /data/pgr/corpus --n 300
python -m app.ocr.lexicon_build build --corpus /data/pgr/corpus --out /data/pgr/lexicon.pkl.gz
# frontend
cd ../frontend && npm ci && npm run dev               # http://localhost:3000
```

Tests: `cd backend && pytest` (uses a separate `pgr_test` database it creates and resets).

## Layout

```
backend/   FastAPI app, catalogue sync, OCR + analysis, task allocation, formatting, ebooks, tests
frontend/  Next.js app: library, reader, volunteer and admin screens
eval/      OCR evaluation and whole-book trial scripts, results in eval/results/
deploy/    Dockerfiles, docker-compose, nginx, backup script, .env example
docs/      research, architecture, evaluation, deployment
```

## Licence

Code: MIT. Book texts and metadata come from Project Gutenberg and keep PG's licence and
rights statements.
