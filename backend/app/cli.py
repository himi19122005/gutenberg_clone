"""Command line entry points: python -m app.cli <command>."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .db import SessionLocal


def _print_run(run) -> None:
    print(json.dumps({
        "id": run.id, "kind": run.kind, "status": run.status, "source_records": run.source_records,
        "inserted": run.inserted, "updated": run.updated, "unchanged": run.unchanged, "failed": run.failed,
        "withdrawn": run.withdrawn, "duplicates": run.duplicates, "format_changes": run.format_changes,
        "stats": run.stats,
        "seconds": (run.finished_at - run.started_at).total_seconds() if run.finished_at else None,
    }, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="pgr")
    sub = p.add_subparsers(dest="cmd", required=True)
    fs = sub.add_parser("sync-full", help="Import/refresh the whole catalogue from rdf-files.tar.bz2")
    fs.add_argument("--file", type=Path, help="use an already downloaded rdf-files.tar.bz2")
    fs.add_argument("--no-download", action="store_true")
    sub.add_parser("sync-incremental", help="Fetch today's new/updated books (today.rss)")
    sub.add_parser("sync-retry", help="Retry records that failed to import")
    av = sub.add_parser("check-availability", help="HEAD-check files of the least recently checked books")
    av.add_argument("--batch", type=int, default=200)
    vf = sub.add_parser("verify", help="Compare the database with the source feeds")
    vf.add_argument("--rdf", type=Path)
    vf.add_argument("--csv", type=Path)
    ca = sub.add_parser("create-admin")
    ca.add_argument("email")
    ca.add_argument("name")
    ca.add_argument("--password", required=True)
    sub.add_parser("worker", help="Run the background job worker")
    sub.add_parser("schedule", help="Enqueue the periodic jobs (run from cron)")
    args = p.parse_args(argv)

    if args.cmd == "worker":
        from .jobs import run_worker
        run_worker()
        return 0

    db = SessionLocal()
    try:
        if args.cmd == "sync-full":
            from .catalog.sync import full_sync
            _print_run(full_sync(db, args.file, download=not args.no_download))
        elif args.cmd == "sync-incremental":
            from .catalog.sync import incremental_sync
            _print_run(incremental_sync(db))
        elif args.cmd == "sync-retry":
            from .catalog.sync import retry_failed
            run = retry_failed(db)
            print("nothing to retry" if run is None else "")
            if run:
                _print_run(run)
        elif args.cmd == "check-availability":
            from .catalog.sync import check_availability
            _print_run(check_availability(db, args.batch))
        elif args.cmd == "verify":
            from .catalog.sync import verify_catalog
            _print_run(verify_catalog(db, args.rdf, args.csv))
        elif args.cmd == "create-admin":
            from .auth import create_user
            u = create_user(db, args.email, args.name, args.password, role="admin")
            u.volunteer_level = 3
            db.commit()
            print(f"admin {u.email} id={u.id}")
        elif args.cmd == "schedule":
            from .jobs import schedule_periodic
            print(schedule_periodic(db))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
