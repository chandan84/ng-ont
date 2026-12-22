#!/bin/sh
# Copy the live release from the shared store into its own Git repo: a readable history outside the bucket.
#   sh scripts/save_release.sh             once
#   sh scripts/save_release.sh --watch     every minute (the "saver" service in docker-compose.yml)
# RELEASES_GIT_URL must be a PRIVATE repo: the files hold your approved rules.
# It keeps nothing. Run it on one server; if that server stops, start it on any other and it catches up.
set -eu
: "${RELEASES_GIT_URL:?set RELEASES_GIT_URL to a private repo}"
dir="${SAVE_DIR:-/tmp/ng-ont-releases}"
self="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
export GIT_TERMINAL_PROMPT=0

save() {
  rm -rf "$dir"
  git clone -q --depth 1 "$RELEASES_GIT_URL" "$dir" 2>/dev/null || { echo "cannot reach the releases repo" >&2; return 1; }
  python -m ngont.store release-to "$dir" || return 1
  cd "$dir"
  git add ontology.trig ontology.ttl
  git diff --cached --quiet && return 0
  git -c user.name="ng-ont saver" -c user.email="saver@ng-ont.invalid" commit -q -m "approved facts $(date -u +%FT%TZ)"
  git push -q origin HEAD || return 1
  echo "saved $(git rev-parse --short HEAD)"
}

if [ "${1:-}" = "--watch" ]; then
  while :; do
    sh "$self" || echo "not saved, trying again in a minute" >&2
    sleep "${SAVE_EVERY:-60}"
  done
else
  save
fi
