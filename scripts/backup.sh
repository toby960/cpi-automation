#!/usr/bin/env bash
# Back up the local development database (PostgreSQL custom format) and the local
# document store. Production must use the managed database's encrypted, scheduled
# backups and object-storage versioning instead (docs/SECURITY_AND_PRIVACY.md).
set -euo pipefail
cd "$(dirname "$0")/.."

DB="${DB_NAME:-construction_ops}"
OUT_DIR="${BACKUP_DIR:-backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT_DIR"
chmod 700 "$OUT_DIR"

DUMP="$OUT_DIR/${DB}-${STAMP}.dump"
docker compose exec -T postgres pg_dump -U postgres -d "$DB" --format=custom --no-owner > "$DUMP"
chmod 600 "$DUMP"

STORAGE="${OBJECT_STORAGE_LOCAL_PATH:-storage}"  # relative to the repo root, as in config
if [ -d "$STORAGE" ]; then
  tar -czf "$OUT_DIR/documents-${STAMP}.tar.gz" -C "$(dirname "$STORAGE")" "$(basename "$STORAGE")"
  chmod 600 "$OUT_DIR/documents-${STAMP}.tar.gz"
fi

shasum -a 256 "$OUT_DIR"/*"${STAMP}"* > "$OUT_DIR/SHA256SUMS-${STAMP}"
echo "Backup written: $DUMP"
