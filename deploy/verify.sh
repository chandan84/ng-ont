#!/usr/bin/env bash
# Check the running system from outside, as a stranger would see it.   bash deploy/verify.sh PROJECT_ID
set -uo pipefail
PROJECT="${1:?project ID}"; REGION="${REGION:-us-central1}"; BAD=0
N="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
u() { echo "https://ngont-$1-$N.$REGION.run.app"; }
is() { # what, wanted status codes, curl arguments
  local got; got="$(curl -s -o /dev/null -m 60 -w '%{http_code}' "${@:3}")"
  if [[ " $2 " == *" $got "* ]]; then echo "ok    $1"; else echo "BAD   $1: got $got, wanted $2"; BAD=1; fi
}
is "app answers"                          "200" "$(u app)/health"
is "rules need sign-in"                   "401" "$(u app)/api/rules"
is "audit needs sign-in"                  "401" "$(u app)/api/audit"
is "test login is off"                    "401 422" -X POST -H 'content-type: application/json' -d '{"email":"a@b.co"}' "$(u app)/api/login"
is "nightly job refuses strangers"        "401 403" -X POST "$(u app)/internal/nightly"
is "n8n asks for Google sign-in"          "302 403" "$(u n8n)/"
is "forged header does not skip sign-in"  "302 403" -H "X-Forwarded-Uri: /webhook/x" "$(u n8n)/rest/settings"
is "n8n webhook refuses without a secret" "403 404" -X POST "$(u n8n)/webhook/ngont"
is "Fuseki asks for Google sign-in"       "302 403" "$(u fuseki)/"
is "Fuseki data is closed"                "302 403" "$(u fuseki)/sop/query?query=ASK%7B%7D"
is "bucket is private"                    "401 403" "https://storage.googleapis.com/$PROJECT-ngont-store/ng-ont/release/current.json"
exit $BAD
