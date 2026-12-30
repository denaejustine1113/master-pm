#!/usr/bin/env bash
# Connect a preview copy of Co-PM (scripts/preview.sh) to Claude: asks for an OpenRouter key, checks it, saves it on
# this computer only, and restarts Co-PM if it runs in the background. The check is free. Your projects aren't touched.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
file=$PWD/.preview/openrouter.key
unit=${COPM_UNIT:-copm-preview}

echo "Paste your OpenRouter key and press Enter. Nothing shows while you paste."
echo "You can make one at https://openrouter.ai/keys"
read -rs key || true
echo
key=${key//[[:space:]]/}
if [[ ! $key =~ ^[A-Za-z0-9_-]{20,}$ ]]; then
  echo "That doesn't look like a key, so nothing was saved. Run this again and paste the whole key." >&2
  exit 1
fi

# The key goes to curl on standard input, so it never shows in the list of running programs.
code=$(printf 'header = "Authorization: Bearer %s"\n' "$key" |
  curl -s -o /dev/null -w '%{http_code}' --max-time 20 --config - "${COPM_KEY_CHECK_URL:-https://openrouter.ai/api/v1/key}") || code=000
case $code in
  200) ;;
  401 | 403) echo "OpenRouter didn't accept that key, so nothing was saved. Check it and run this again." >&2; exit 1 ;;
  *) echo "Couldn't reach OpenRouter to check the key (code $code), so nothing was saved. Try again in a minute." >&2; exit 1 ;;
esac

mkdir -p "$(dirname "$file")"
(umask 077; printf '%s\n' "$key" >"$file.new")
mv "$file.new" "$file"
echo "The key works and is saved on this computer."

if systemctl --user is-active --quiet "$unit" 2>/dev/null; then
  echo "Restarting Co-PM. This takes about a minute."
  systemctl --user restart "$unit"
  for _ in $(seq 180); do
    if systemctl --user is-active --quiet "$unit" && curl -fs --noproxy '*' http://localhost:5173/api/health >/dev/null; then
      echo "Done. Go back to Co-PM in your browser and reload the page."
      exit 0
    fi
    sleep 1
  done
  echo "Co-PM didn't come back within three minutes. The key is saved." >&2
  exit 1
fi
echo "Now restart Co-PM: press Ctrl+C where it is running, then run: bash $PWD/scripts/preview.sh"
