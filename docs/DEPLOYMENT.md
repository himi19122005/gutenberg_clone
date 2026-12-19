# Deployment

## What you need

| Component | Minimum | Comfortable for a public launch |
|---|---|---|
| Server | 2 vCPU, 4 GB RAM | 4–8 vCPU, 16 GB RAM (OCR is CPU-bound; one Tesseract page ≈ 2–6 s per core with `tessdata_best`) |
| Disk | 20 GB | 100 GB+ (scans and page images grow with projects; cached PG files grow with reading) |
| PostgreSQL | 16 with `pg_trgm` and `unaccent` | managed PostgreSQL with point-in-time recovery |
| Java | 11+ (for epubcheck) | same |
| GPU | not needed | only if you enable a larger Ollama model |
| Domain + TLS certificate | required (cookies are `Secure` in production) | Let's Encrypt |

The full catalogue (79,828 books, ~2 million file records) takes about **1.2 GB** in PostgreSQL (measured: 1,171 MB for the whole development database)
including indexes, and a full import took **~16 minutes** on the development machine.

## Option A: Docker Compose (one server)

```sh
git clone https://github.com/himi19122005/gutenberg_clone && cd gutenberg_clone
cp deploy/.env.example deploy/.env        # set POSTGRES_PASSWORD, PGR_SECRET_KEY, domain
mkdir -p deploy/tls                       # fullchain.pem + privkey.pem
docker compose -f deploy/docker-compose.yml up -d --build
# first admin
docker compose -f deploy/docker-compose.yml exec api python -m app.cli create-admin you@example.org "Your Name" --password "a-long-password"
# word lexicon for error detection (downloads ~300 PG texts at PG's 2-second pace, ~15 min)
docker compose -f deploy/docker-compose.yml exec worker sh -c \
  "python -m app.ocr.lexicon_build fetch --out /data/pgr/corpus --n 300 && \
   python -m app.ocr.lexicon_build build --corpus /data/pgr/corpus --out /data/pgr/lexicon.pkl.gz"
# full catalogue import (downloads rdf-files.tar.bz2, ~120 MB) and verification
docker compose -f deploy/docker-compose.yml exec worker python -m app.cli sync-full
docker compose -f deploy/docker-compose.yml exec worker python -m app.cli verify
```

The `scheduler` service enqueues the periodic jobs every hour; each job type runs at most once
per period: daily incremental sync (today.rss), daily retry of failed records, daily
availability checks of book files, hourly expiry of abandoned task claims, and a weekly full
sync.

## Option B: without Docker

1. Ubuntu 24.04: `apt install postgresql-16 tesseract-ocr tesseract-ocr-eng tesseract-ocr-fra poppler-utils hunspell-en-us hunspell-en-gb hunspell-tools default-jre-headless nodejs npm nginx`
2. `git clone --depth 1 https://github.com/tesseract-ocr/tessdata_best /opt/tessdata_best`
3. `python3 -m venv /opt/pgr-venv && /opt/pgr-venv/bin/pip install -r backend/requirements.txt`
4. Create the database and user, then in `backend/`: `alembic upgrade head`.
5. Run as systemd services (one unit each, `Restart=always`, `Environment=OMP_THREAD_LIMIT=1`
   plus the variables in `deploy/.env.example`):
   * `uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4 --proxy-headers`
   * `python -m app.cli worker` (one per 1–2 CPU cores)
   * `cd frontend && npm ci && npx next build && npx next start -p 3000` with `API_URL=http://127.0.0.1:8000`
   * cron: `0 * * * * cd /srv/pgr/backend && /opt/pgr-venv/bin/python -m app.cli schedule`
6. nginx: `deploy/nginx.conf` (change the upstream names `api`/`web` to `127.0.0.1:8000`/`127.0.0.1:3000`).

## Environment variables

All backend settings use the `PGR_` prefix; see `backend/app/config.py` for the full list.

| Variable | Purpose |
|---|---|
| `PGR_ENV=production` | turns on the startup safety checks |
| `PGR_DATABASE_URL` | SQLAlchemy URL, `postgresql+psycopg://…` |
| `PGR_SECRET_KEY` | ≥ 32 random characters; signs session tokens |
| `PGR_COOKIE_SECURE=true` | session cookie only over HTTPS |
| `PGR_CORS_ORIGINS` | the site's public origin |
| `PGR_DATA_DIR` | scans, page images, ebooks, cached PG files |
| `PGR_PG_REQUEST_INTERVAL` | seconds between requests to gutenberg.org (keep ≥ 2) |
| `PGR_PG_USER_AGENT` | identify your site to PG |
| `PGR_PG_FILES_MIRROR_URL` | optional: serve book files from your own mirror |
| `PGR_TESSDATA_BEST` | path of the `tessdata_best` models |
| `PGR_OLLAMA_URL`, `PGR_OLLAMA_MODEL` | optional local language model |
| `API_URL` (frontend) | where Next.js finds the API |

## Serving book files

By default a book file is fetched from gutenberg.org the first time someone reads or
downloads it (2 s spacing, conditional requests) and kept in `PGR_DATA_DIR/books`. That fits
PG's linking policy (no hot-linking) and keeps storage small. For heavy traffic, run an rsync
mirror of the PG collection following PG's "Mirroring How-To" page, serve it from your own
file host, and set `PGR_PG_FILES_MIRROR_URL`. The whole collection is large (on the order of
a terabyte, background knowledge; check the mirroring page), so most sites should start with
the on-demand cache.

## Backups and recovery

* `deploy/backup.sh` nightly: `pg_dump --format=custom` + a tarball of `projects/`,
  `publications/` and the lexicon. Copy `BACKUP_DIR` off the server (object storage).
  Cached PG files and covers are not backed up; they can be fetched again.
* Restore: `pg_restore --clean --if-exists -d pgr db-<stamp>.dump`, untar the files into
  `PGR_DATA_DIR`, start the services. Then run `python -m app.cli verify`.
* Test a restore at least once a month on a spare machine.
* A volunteer mistake never needs a restore: an admin reverts the correction (Admin →
  Corrections) or a page to any earlier version; history is append-only.

## Interrupted work

* A worker killed mid-job leaves the job `running`; workers put jobs back in the queue after 15
  minutes without a heartbeat (`recover_stale`) and retry with back-off up to 3 attempts.
* Failed jobs are listed in Admin → Jobs with their error, and can be retried one by one or all
  at once. Admin → Catalogue shows failed and pending catalogue records and retries them.
* A volunteer who walks away keeps their task for 30 minutes (`PGR_TASK_CLAIM_MINUTES`);
  then it is released to someone else, with their saved decisions kept.

## Logging and monitoring

* uvicorn and the workers log to stdout (journald or Docker logs). Every API response carries
  `Server-Timing`; 500s are logged with a traceback and return a plain message.
* `GET /api/health` returns database status and queue length; point an uptime checker at it and
  alert when `queued_jobs` keeps growing.
* Admin → Overview shows catalogue counts, failed jobs, sync runs and volunteer activity.
* For more, put Prometheus' postgres exporter on the database and alert on disk use of
  `PGR_DATA_DIR`.

## Before a public launch

* Review the "Project Gutenberg" trademark terms and the wording of the About page (see RESEARCH.md).
* Decide whether to restrict access by country for books whose public-domain status is US-only
  (not implemented; needs a GeoIP database and a legal decision).
* Add email verification and password reset (needs an outbound mail service; not built).
* Load-test the search and reader endpoints on the production database.
