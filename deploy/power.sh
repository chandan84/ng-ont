#!/usr/bin/env bash
# Turn everything on or off. Run in Cloud Shell:   bash deploy/power.sh up|down|status PROJECT_ID
# down: no container and no database machine runs, so only stored data is billed. Nothing is deleted.
set -euo pipefail
WHAT="${1:?up, down or status}"; PROJECT="${2:?project ID}"; REGION="${REGION:-us-central1}"
run() { gcloud run services update "$1" --project="$PROJECT" --region="$REGION" --scaling="$2" --quiet >/dev/null; echo "$1: $2"; }
sql() { gcloud sql instances patch ngont --project="$PROJECT" --activation-policy="$1" --quiet >/dev/null; echo "database: $1"; }
case "$WHAT" in
  up)
    sql ALWAYS
    run ngont-app auto; run ngont-n8n 1; run ngont-fuseki 1
    gcloud scheduler jobs resume ngont-nightly --project="$PROJECT" --location="$REGION" --quiet >/dev/null
    N="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
    for _ in $(seq 30); do curl -fsS "https://ngont-app-$N.$REGION.run.app/health" && { echo; exit 0; }; sleep 5; done
    echo "The app does not answer yet. Look at: gcloud run services logs read ngont-app --region=$REGION" >&2; exit 1 ;;
  down)
    gcloud scheduler jobs pause ngont-nightly --project="$PROJECT" --location="$REGION" --quiet >/dev/null
    run ngont-app 0; run ngont-n8n 0; run ngont-fuseki 0
    sql NEVER ;;
  status)
    gcloud run services list --project="$PROJECT" --region="$REGION" --filter='metadata.name~^ngont'
    gcloud sql instances describe ngont --project="$PROJECT" --format='value(state,settings.activationPolicy)' ;;
  *) echo "up, down or status" >&2; exit 2 ;;
esac
