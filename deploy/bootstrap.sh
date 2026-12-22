#!/usr/bin/env bash
# Run ONCE in Google Cloud Shell, signed in as the project owner. Safe to run again.
#   bash deploy/bootstrap.sh PROJECT_ID you@gmail.com
# It lets GitHub Actions deploy this repo's dev branch without any key file, and stores your secrets.
set -euo pipefail
PROJECT="${1:?project ID}"; ADMIN="${2:?your Google email}"
REPO="${REPO:-chandan84/ng-ont}"; BRANCH="${BRANCH:-dev}"; REGION="${REGION:-us-central1}"
gcloud config set project "$PROJECT" >/dev/null
NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
REPO_ID="$(curl -fsS "https://api.github.com/repos/$REPO" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' 2>/dev/null || true)"
[ -n "$REPO_ID" ] || read -rp "GitHub repository ID (private repo: see 'id' in api.github.com/repos/$REPO while signed in): " REPO_ID

echo "== Services"
gcloud services enable run.googleapis.com sqladmin.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com \
  cloudtasks.googleapis.com cloudscheduler.googleapis.com storage.googleapis.com iam.googleapis.com iamcredentials.googleapis.com \
  sts.googleapis.com cloudresourcemanager.googleapis.com monitoring.googleapis.com compute.googleapis.com servicenetworking.googleapis.com

echo "== Terraform state and image storage"
STATE="$PROJECT-ngont-tfstate"
gcloud storage buckets describe "gs://$STATE" >/dev/null 2>&1 || gcloud storage buckets create "gs://$STATE" --location="$REGION" --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://$STATE" --versioning >/dev/null
gcloud artifacts repositories describe ngont --location="$REGION" >/dev/null 2>&1 || gcloud artifacts repositories create ngont --repository-format=docker --location="$REGION"
RULES="$(mktemp)"   # every deploy adds about 2 GB of images: keep the newest five of each
echo '[{"name":"old","action":{"type":"Delete"},"condition":{"olderThan":"7d"}},{"name":"newest","action":{"type":"Keep"},"mostRecentVersions":{"keepCount":5}}]' > "$RULES"
gcloud artifacts repositories set-cleanup-policies ngont --location="$REGION" --policy="$RULES" --no-dry-run >/dev/null

echo "== Deploy account for GitHub (no key)"
SA="ngont-deploy@$PROJECT.iam.gserviceaccount.com"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || { gcloud iam service-accounts create ngont-deploy --display-name="GitHub deploy"; sleep 10; }
for role in run.admin cloudsql.admin storage.admin secretmanager.admin cloudtasks.admin cloudscheduler.admin artifactregistry.writer \
            iam.serviceAccountAdmin iam.serviceAccountUser resourcemanager.projectIamAdmin monitoring.editor compute.networkAdmin servicenetworking.networksAdmin serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" --role="roles/$role" --condition=None >/dev/null
done
COND="assertion.repository_id=='$REPO_ID' && assertion.ref=='refs/heads/$BRANCH'"
MAP="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id"
gcloud iam workload-identity-pools describe github --location=global >/dev/null 2>&1 || gcloud iam workload-identity-pools create github --location=global
if gcloud iam workload-identity-pools providers describe repo --location=global --workload-identity-pool=github >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers update-oidc repo --location=global --workload-identity-pool=github --attribute-mapping="$MAP" --attribute-condition="$COND" >/dev/null
else
  gcloud iam workload-identity-pools providers create-oidc repo --location=global --workload-identity-pool=github \
    --issuer-uri=https://token.actions.githubusercontent.com --attribute-mapping="$MAP" --attribute-condition="$COND"
fi
POOL="projects/$NUMBER/locations/global/workloadIdentityPools/github"
gcloud iam service-accounts add-iam-policy-binding "$SA" --role=roles/iam.workloadIdentityUser --member="principalSet://iam.googleapis.com/$POOL/attribute.repository_id/$REPO_ID" >/dev/null

url() { echo "https://$1-$NUMBER.$REGION.run.app"; }
cat <<TXT

== Google sign-in. Do this now in the browser:
  1. https://console.cloud.google.com/auth/overview?project=$PROJECT
     App name ng-ont, audience External. Then Audience > Publish app. Only name and email are requested, so no review is needed.
     Who may enter is decided by the ng-ont user list, not here.
  2. Clients > Create client > Web application
     Authorized JavaScript origins:   $(url ngont-app)
     Authorized redirect URIs:        $(url ngont-n8n)/oauth2/callback
                                      $(url ngont-fuseki)/oauth2/callback
TXT
put() { # name, value
  gcloud secrets describe "$1" >/dev/null 2>&1 || gcloud secrets create "$1" --replication-policy=automatic >/dev/null
  printf %s "$2" | gcloud secrets versions add "$1" --data-file=- >/dev/null; echo "saved $1"
}
has() { gcloud secrets versions describe latest --secret="$1" >/dev/null 2>&1; }
read -rp "Client ID: " CLIENT_ID
has ngont-google-client-secret || { read -rsp "Client secret (hidden): " V; echo; put ngont-google-client-secret "$V"; }
has ngont-anthropic-key        || { read -rsp "Anthropic API key (hidden): " V; echo; put ngont-anthropic-key "$V"; }
for s in ngont-session-key ngont-n8n-key ngont-n8n-webhook ngont-db-app ngont-db-n8n; do has $s || put $s "$(openssl rand -hex 32)"; done
has ngont-proxy-cookie || put ngont-proxy-cookie "$(openssl rand -hex 16)"

cat <<TXT

== Last step. In GitHub: $REPO > Settings > Secrets and variables > Actions > Variables, add:
  GCP_PROJECT          $PROJECT
  GCP_REGION           $REGION
  GCP_WIF_PROVIDER     $POOL/providers/repo
  GCP_DEPLOY_SA        $SA
  GOOGLE_CLIENT_ID     $CLIENT_ID
  ADMIN_EMAILS         $ADMIN
Then push to $BRANCH, or run the "deploy" workflow again.
TXT
