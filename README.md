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

## Run it locally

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
