#!/usr/bin/env bash
# Prove a backup can be restored: restore the newest (or given) dump into a scratch
# database named *_restore_check, then compare row counts of every table with the
# source database. Never touches the source database.
set -euo pipefail
cd "$(dirname "$0")/.."

SOURCE="${DB_NAME:-construction_ops}"
TARGET="${SOURCE}_restore_check"
DUMP="${1:-$(ls -t "${BACKUP_DIR:-backups}"/"${SOURCE}"-*.dump 2>/dev/null | head -1)}"
[ -n "$DUMP" ] && [ -f "$DUMP" ] || { echo "No dump found; run scripts/backup.sh first" >&2; exit 1; }
case "$TARGET" in *_restore_check) ;; *) echo "Refusing target $TARGET" >&2; exit 1 ;; esac

psql_c() { docker compose exec -T postgres psql -U postgres -v ON_ERROR_STOP=1 "$@"; }
psql_c -d postgres -qc "DROP DATABASE IF EXISTS \"$TARGET\" WITH (FORCE)"
psql_c -d postgres -qc "CREATE DATABASE \"$TARGET\""
docker compose exec -T postgres pg_restore -U postgres -d "$TARGET" --no-owner --exit-on-error < "$DUMP"

COUNTS="select string_agg(format('%s=%s', relname, n), ',' order by relname) from (
  select c.relname, (xpath('/row/n/text()', query_to_xml(format('select count(*) as n from public.%I', c.relname), false, true, '')))[1]::text::bigint as n
  from pg_class c join pg_namespace s on s.oid = c.relnamespace
  where s.nspname = 'public' and c.relkind = 'r') t"
SRC="$(psql_c -d "$SOURCE" -tAc "$COUNTS")"
DST="$(psql_c -d "$TARGET" -tAc "$COUNTS")"
REV="$(psql_c -d "$TARGET" -tAc "select version_num from alembic_version")"

TRIG_SQL="select count(*) from pg_trigger where not tgisinternal"
if [ "$(psql_c -d "$SOURCE" -tAc "$TRIG_SQL")" != "$(psql_c -d "$TARGET" -tAc "$TRIG_SQL")" ]; then
  echo "Restore MISMATCH: append-only triggers were not restored" >&2; exit 1
fi

if [ "$SRC" = "$DST" ]; then
  echo "Restore OK: $(echo "$DST" | tr ',' '\n' | wc -l | tr -d ' ') tables match row-for-row, append-only triggers present (schema revision $REV) from $DUMP"
else
  echo "Restore MISMATCH (rows written after the backup also cause this):" >&2
  diff <(echo "$SRC" | tr ',' '\n') <(echo "$DST" | tr ',' '\n') >&2 || true
  exit 1
fi
