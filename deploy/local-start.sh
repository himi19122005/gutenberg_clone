#!/bin/sh
# Start the API for a local try-out (docker-compose.yml in the repository root).
# 1. bring the database schema up to date
# 2. on the very first start, create a local admin account and queue the catalogue import
#    (the worker downloads Project Gutenberg's catalogue feed, ~120 MB, and imports it in the
#    background; the site works meanwhile and fills up as the import finishes)
# 3. start the API
set -e
alembic upgrade head
python - <<'PY'
import os
from sqlalchemy import func, select
from app.auth import create_user
from app.db import SessionLocal
from app.jobs import enqueue
from app.models import Book, Job, User

db = SessionLocal()
email = os.environ.get("LOCAL_ADMIN_EMAIL", "admin@example.org")
if not db.scalar(select(func.count()).select_from(User)):
    u = create_user(db, email, "Local admin", os.environ.get("LOCAL_ADMIN_PASSWORD", "change-me-please"), role="admin")
    u.volunteer_level = 3
    print(f"created local admin account {email}")
if os.environ.get("LOCAL_AUTO_IMPORT", "1") == "1" and not db.scalar(select(func.count()).select_from(Book)) \
        and not db.scalar(select(func.count()).select_from(Job).where(Job.kind == "catalog.full")):
    enqueue(db, "catalog.full", priority=10)
    print("queued the first catalogue import; the worker will run it (about 15-30 minutes)")
db.commit()
PY
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2
