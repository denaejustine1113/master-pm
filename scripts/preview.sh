#!/usr/bin/env bash
# Private preview of Co-PM: real backend + web UI, SQLite, no API keys, no Docker.
# Works in GitHub Codespaces and on any Linux machine with Python 3.11+ and Node 20+.
#
#   bash scripts/preview.sh                 # install if needed, create the owner on first run, start the app
#   bash scripts/preview.sh --install-only  # only install and build (used while a codespace is being created)
#
# Preview data lives in .preview/ (ignored by git), separate from ./workspaces. Delete the folder to start over.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
root=$PWD
data=$root/.preview
py=$data/venv/bin/python
mkdir -p "$data"

[ -x "$py" ] || python3 -m venv "$data/venv"
"$py" -m pip install -q --disable-pip-version-check -r backend/requirements.txt
[ -d frontend/node_modules ] || (cd frontend && npm ci --no-audit --no-fund)
(cd frontend && npx vite build --outDir "$data/web" --emptyOutDir --logLevel warn)
[ "${1:-}" = "--install-only" ] && exit 0

# The preview has its own database, whatever this shell has set for a real install.
unset PM_DB_URL POSTGRES_HOST PM_PUBLIC_URL PM_TRUST_PROXY PM_COOKIE_SECURE
export PM_HOME=$data/workspaces
export PM_ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
url=http://localhost:5173
if [ -n "${CODESPACE_NAME:-}" ]; then
  # The browser is on the forwarded address, so its origin and host differ from localhost.
  host=$CODESPACE_NAME-5173.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}
  url=https://$host
  export PM_ALLOWED_ORIGINS=$PM_ALLOWED_ORIGINS,$url
fi

cd backend
if "$py" -m app.cli status | grep -q '^owner: none'; then
  echo
  echo "First run: choose a password for this preview (at least 12 characters; nothing shows while you type)."
  "$py" -m app.cli create-owner --username "${COPM_USER:-owner}"
fi

"$py" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --log-level warning &
api=$!
trap 'kill "$api" 2>/dev/null || true' EXIT
for _ in $(seq 60); do
  kill -0 "$api" 2>/dev/null || { echo "The backend stopped. Is something else using port 8000?" >&2; exit 1; }
  curl -fs --noproxy '*' http://127.0.0.1:8000/api/health >/dev/null && break
  sleep 0.5
done

echo
echo "Co-PM is running: $url"
echo "Sign in as '${COPM_USER:-owner}' with your preview password. Press Ctrl+C here to stop."
cd ../frontend
npx vite preview --outDir "$data/web" --host 127.0.0.1 --port 5173 --strictPort --logLevel warn
