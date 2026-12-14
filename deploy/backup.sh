#!/usr/bin/env bash
# Back up Co-PM: the Postgres database and every project file, with checksums.
#
#   deploy/backup.sh               # online backup (the app keeps running)
#   deploy/backup.sh --stop-app    # stop api+web during the backup, for a perfectly consistent copy
#
# Writes PM_BACKUP_DIR/<UTC timestamp>/ with db.dump, data.tgz, audit.txt, info.txt and SHA256SUMS.
# Keeps the newest PM_BACKUP_KEEP backups (default 14). Run from anywhere; it uses this repository's .env.
set -euo pipefail
cd "$(dirname "$0")/.."

env_value() {   # read KEY from .env (ignoring comments); fall back to the environment, then a default
  local v=""
  [ -f .env ] && v=$(grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//; s/^"(.*)"$/\1/')
  echo "${!1:-${v:-$2}}"
}

BACKUP_DIR=$(env_value PM_BACKUP_DIR ./backups)
KEEP=$(env_value PM_BACKUP_KEEP 14)
STOP=0; [ "${1:-}" = "--stop-app" ] && STOP=1

docker compose ps --status running --services | grep -qx db || { echo "The db service is not running (docker compose up -d db)." >&2; exit 1; }

TS=$(date -u +%Y%m%dT%H%M%SZ)
OUT="$BACKUP_DIR/$TS"
mkdir -p "$OUT"; chmod 700 "$OUT"

restart() { [ "$STOP" = 1 ] && docker compose start api web >/dev/null 2>&1 || true; }
if [ "$STOP" = 1 ]; then
  echo "Stopping api and web for a consistent backup..."
  docker compose stop web api >/dev/null
  trap restart EXIT
fi

echo "1/4 database -> $OUT/db.dump"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' > "$OUT/db.dump"

echo "2/4 project files -> $OUT/data.tgz"
docker compose run --rm --no-deps -T --entrypoint tar init-data -czf - -C /data . > "$OUT/data.tgz"

echo "3/4 audit chain at backup time"
if docker compose ps --status running --services | grep -qx api; then
  docker compose exec -T api python -m app.cli audit-verify | tee "$OUT/audit.txt"
else
  docker compose run --rm --no-deps -T api python -m app.cli audit-verify | tee "$OUT/audit.txt"
fi

echo "4/4 checksums"
{
  echo "created_utc=$TS"
  echo "git_commit=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "schema=$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"' | tr -d '[:space:]')"
} > "$OUT/info.txt"
(cd "$OUT" && sha256sum db.dump data.tgz audit.txt info.txt > SHA256SUMS)
chmod 600 "$OUT"/*

# Retention: keep the newest $KEEP backup folders.
ls -1d "$BACKUP_DIR"/*/ 2>/dev/null | sort | head -n -"$KEEP" | xargs -r rm -rf
echo "Backup complete: $OUT"
