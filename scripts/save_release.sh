#!/usr/bin/env bash
# After /publish: commit the approved files and push them to your Git host.
# Run on the server, in the ng-ont folder. Safe to run again: no change means no commit.
#   bash scripts/save_release.sh SOP-PA-003 3
set -euo pipefail
cd "$(dirname "$0")/.."
doc="${1:?doc id}"; ver="${2:?version}"

exec 9>release/.lock          # same lock as /publish, so a half-finished release is never committed
flock 9

git add release/ontology.trig release/ontology.ttl mappings/
if ! git diff --cached --quiet -- release mappings; then
  git commit -q -m "release: $doc v$ver" -- release mappings
fi
git push -q origin HEAD       # also sends an earlier commit if its push failed
