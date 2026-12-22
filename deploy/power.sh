#!/usr/bin/env bash
# Turn everything on or off. Run in Cloud Shell:   bash deploy/power.sh up|down|status PROJECT_ID
# down: no container and no database machine runs, so only stored data is billed. Nothing is deleted.
set -euo pipefail
WHAT="${1:?up, down or status}"; PROJECT="${2:?project ID}"; REGION="${REGION:-us-central1}"
run() { gcloud run services update "$1" --project="$PROJECT" --region="$REGION" --scaling="$2" --quiet >/dev/null && echo "$1: $2"; }
sql() { gcloud sql instances patch ngont --project="$PROJECT" --activation-policy="$1" --quiet >/dev/null && echo "database: $1"; }
nightly() { # Google refuses to pause a paused job, so look first. That keeps a second try working
  local now; now="$(gcloud scheduler jobs describe ngont-nightly --project="$PROJECT" --location="$REGION" --format='value(state)')" || return 1
  [ "$now" = "$2" ] || gcloud scheduler jobs "$1" ngont-nightly --project="$PROJECT" --location="$REGION" --quiet >/dev/null || return 1
  echo "nightly job: $2"
}
case "$WHAT" in
  up)
    sql ALWAYS
    run ngont-app auto; run ngont-n8n 1; run ngont-fuseki 1
    nightly resume ENABLED
    N="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
    for _ in $(seq 30); do curl -fsS "https://ngont-app-$N.$REGION.run.app/health" && { echo; exit 0; }; sleep 5; done
    echo "The app does not answer yet. Look at: gcloud run services logs read ngont-app --region=$REGION" >&2; exit 1 ;;
  down)
    LEFT=""                                       # one failure must not leave the rest running and billed
    nightly pause PAUSED || LEFT="$LEFT nightly-job"
    for s in ngont-app ngont-n8n ngont-fuseki; do run "$s" 0 || LEFT="$LEFT $s"; done
    sql NEVER || LEFT="$LEFT database"
    [ -z "$LEFT" ] || { echo "Still on:$LEFT. Run this command again." >&2; exit 1; } ;;
  status)
    gcloud run services list --project="$PROJECT" --region="$REGION" --filter='metadata.name~^ngont'
    gcloud sql instances describe ngont --project="$PROJECT" --format='value(state,settings.activationPolicy)' ;;
  *) echo "up, down or status" >&2; exit 2 ;;
esac
