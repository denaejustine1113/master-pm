#!/usr/bin/env bash
# Restore a Co-PM backup made by deploy/backup.sh into this checkout's database and data folder.
#
#   deploy/restore.sh backups/20261214T101500Z            # into a fresh, empty install
#   deploy/restore.sh backups/20261214T101500Z --force    # REPLACE an existing install's data
#
# Steps: verify checksums -> start db -> stop api/web -> restore the database -> restore the files ->
# fix file ownership -> start everything -> verify the audit hash chain (exit 1 if it is not intact).
set -euo pipefail
cd "$(dirname "$0")/.."

SRC="${1:?Usage: deploy/restore.sh <backup folder> [--force]}"
FORCE=0; [ "${2:-}" = "--force" ] && FORCE=1
[ -f "$SRC/SHA256SUMS" ] || { echo "No SHA256SUMS in $SRC: not a backup folder." >&2; exit 1; }

echo "1/6 checking the backup's checksums"
(cd "$SRC" && sha256sum --check --quiet SHA256SUMS) || { echo "Checksums do not match: the backup is damaged. Nothing changed." >&2; exit 1; }
grep -q "intact" "$SRC/audit.txt" || echo "Warning: the audit chain was not reported intact when this backup was made."

echo "2/6 starting the database"
docker compose up -d --wait db

tables=$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from information_schema.tables where table_schema = '"'"'public'"'"'"' | tr -d '[:space:]')
if [ "${tables:-0}" != "0" ] && [ "$FORCE" != 1 ]; then
  echo "This install already has data ($tables tables). Re-run with --force to REPLACE it with the backup." >&2
  exit 1
fi

echo "3/6 stopping api and web"
docker compose stop web api >/dev/null 2>&1 || true

echo "4/6 restoring the database"
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < "$SRC/db.dump"

echo "5/6 restoring project files"
docker compose run --rm --no-deps -T --entrypoint sh init-data -c 'find /data -mindepth 1 -delete && tar -xzf - -C /data' < "$SRC/data.tgz"
docker compose run --rm --no-deps init-data >/dev/null           # ownership back to the app user

echo "6/6 starting everything and verifying the audit chain"
docker compose up -d --wait
docker compose exec -T api python -m app.cli audit-verify
docker compose exec -T api python -m app.cli status
echo "Restore complete from $SRC"
