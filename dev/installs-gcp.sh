#!/usr/bin/env bash
# One-time Google Cloud setup for .github/workflows/installs.yml. Run it in
# Google Cloud Shell (https://shell.cloud.google.com, gcloud is already
# signed in there):
#
#   bash installs-gcp.sh [PROJECT_ID]
#
# It makes (or reuses) a project, PROJECT_ID or qcdx-installs-<random>, with:
#   - BigQuery and the APIs keyless sign-in needs, no billing account (BigQuery's
#     free tier: 1 TB of queries a month, installs.yml uses a few MB a day)
#   - a service account 'installs' that may only run BigQuery jobs
#   - a workload identity pool 'github' with a provider 'qcdx' that trusts
#     GitHub's tokens from this repository only (by its id, which survives a
#     rename), and lets them act as 'installs'
# Then it prints the repository variables installs.yml reads. Safe to run again.

set -euo pipefail

REPO=cooldood155/QCDX

step() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }

REPO_ID="$(curl -fsSL "https://api.github.com/repos/$REPO" | python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')"
[ -n "$REPO_ID" ] || { echo "no id for $REPO from GitHub"; exit 1; }

PROJECT="${1:-}"
if [ -z "$PROJECT" ]; then
  PROJECT="$(gcloud projects list --filter="projectId:qcdx-installs-*" --format="value(projectId)" --limit=1)"
fi
if [ -z "$PROJECT" ]; then
  PROJECT="qcdx-installs-$(printf '%06d' $(( $(od -An -N4 -tu4 /dev/urandom) % 1000000 )))"
fi

if gcloud projects describe "$PROJECT" >/dev/null 2>&1; then
  step "project $PROJECT (there already)"
else
  step "project $PROJECT"
  gcloud projects create "$PROJECT" --name="QCDX installs"
fi
NUMBER="$(gcloud projects describe "$PROJECT" --format="value(projectNumber)")"

step "APIs"
gcloud services enable bigquery.googleapis.com iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  --project="$PROJECT"

ACCOUNT="installs@$PROJECT.iam.gserviceaccount.com"
step "service account $ACCOUNT"
if ! gcloud iam service-accounts describe "$ACCOUNT" --project="$PROJECT" >/dev/null 2>&1; then
  gcloud iam service-accounts create installs --project="$PROJECT" --display-name="QCDX installs badge"
  sleep 10
fi
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$ACCOUNT" \
  --role="roles/bigquery.jobUser" --condition=None >/dev/null

step "workload identity pool 'github', provider 'qcdx' ($REPO, id $REPO_ID)"
if ! gcloud iam workload-identity-pools describe github --project="$PROJECT" --location=global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools create github --project="$PROJECT" --location=global \
    --display-name="GitHub Actions"
fi
if ! gcloud iam workload-identity-pools providers describe qcdx --project="$PROJECT" --location=global \
    --workload-identity-pool=github >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers create-oidc qcdx --project="$PROJECT" --location=global \
    --workload-identity-pool=github --display-name="QCDX" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_id=assertion.repository_id" \
    --attribute-condition="assertion.repository_id == '$REPO_ID'"
fi
POOL="projects/$NUMBER/locations/global/workloadIdentityPools/github"
gcloud iam service-accounts add-iam-policy-binding "$ACCOUNT" --project="$PROJECT" \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/$POOL/attribute.repository_id/$REPO_ID" >/dev/null

step "done: now run this on your computer, in the repository (UCRT64 shell, .venv active)"
echo
echo "  bash \"Claude outputs/installs.sh\" $PROJECT $NUMBER"
echo
echo "It sets these repository variables (gh variable set):"
echo "  INSTALLS_GCP_PROJECT=$PROJECT"
echo "  INSTALLS_GCP_PROVIDER=$POOL/providers/qcdx"
echo "  INSTALLS_GCP_ACCOUNT=$ACCOUNT"
