#!/bin/sh
# Nightly backup: database dump + scans/ebooks. Keep 14 days locally; copy BACKUP_DIR off-site.
# The cached Project Gutenberg book files and covers (books/, covers/) are not backed up:
# they can be fetched again from PG.
set -eu
BACKUP_DIR=${BACKUP_DIR:-/var/backups/pgr}
DATA_DIR=${PGR_DATA_DIR:-/data/pgr}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$BACKUP_DIR"
pg_dump --format=custom --file="$BACKUP_DIR/db-$STAMP.dump" "${PGR_PG_DSN:-postgresql://pgr@localhost/pgr}"
tar -C "$DATA_DIR" -czf "$BACKUP_DIR/files-$STAMP.tar.gz" projects publications lexicon.pkl.gz
find "$BACKUP_DIR" -type f -mtime +14 -delete
echo "backup ok: $STAMP"
