#!/bin/sh
# For a one-server install: back up the shared folder (data/) and n8n's own data.
# With S3, turn on bucket versioning instead; with Postgres for n8n, use your database backups.
#   sh scripts/backup.sh /mnt/backups          run it daily, to a disk that is not this server's
# The n8n archive contains its encrypted logins: keep the folder private.
set -eu
umask 077
cd "$(dirname "$0")/.."
out="${1:?backup folder}/ng-ont-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$out"
if [ -d data ]; then tar -czf "$out/data.tgz" data; fi

engine="$(command -v podman || command -v docker || true)"
vol="${N8N_VOLUME:-$(basename "$PWD")_n8n_data}"
if [ -n "$engine" ] && "$engine" volume inspect "$vol" >/dev/null 2>&1; then
  "$engine" run --rm -v "$vol:/data:ro" docker.io/library/alpine tar -czf - -C /data . > "$out/n8n.tgz"
else
  echo "WARNING: n8n volume '$vol' not found, so n8n was NOT backed up. Set N8N_VOLUME." >&2
  missing=1
fi
for f in "$out"/*.tgz; do [ -f "$f" ] && tar -tzf "$f" >/dev/null; done    # readable, or fail loudly
echo "backup: $out"
exit "${missing:-0}"
