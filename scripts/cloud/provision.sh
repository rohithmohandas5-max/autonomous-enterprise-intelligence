#!/usr/bin/env bash
# OPTIONAL, PAID, NOT THE CURRENT TARGET (owner budget: Rs 0/month). The current deployment is Render Free +
# Neon Free (docs/DEPLOYMENT_GUIDE.md). Do not run with --apply; kept only as future infrastructure.
# Provision AEIP on Google Cloud (asia-south1). DRY RUN by default: prints every command, changes nothing.
#
#   PROJECT_ID=my-project PROFILE=lowest  bash scripts/cloud/provision.sh            # review the plan
#   PROJECT_ID=my-project PROFILE=lowest  bash scripts/cloud/provision.sh --apply    # create resources (BILLABLE)
#
# PROFILE=lowest     Cloud SQL db-g1-small (shared core, zonal, no SLA), Cloud Run min 0 / max 3
# PROFILE=resilient  Cloud SQL db-custom-1-3840 (dedicated core, regional HA, SLA), Cloud Run min 1 / max 5
#
# Prerequisites (done by the account owner): an existing project with billing linked, `gcloud auth login`,
# and approval of the cost estimate in docs/COST_ESTIMATE.md. The script never creates a project, never
# links billing and never creates service-account keys (GitHub Actions uses Workload Identity Federation).
# Secrets are generated on this machine and piped straight into Secret Manager: they are never printed.
set -euo pipefail

APPLY=0; [ "${1:-}" = "--apply" ] && APPLY=1
if [ "$APPLY" = 1 ] && [ "${AEIP_ALLOW_PAID_GCP:-}" != "I-ACCEPT-GOOGLE-CLOUD-CHARGES" ]; then
  echo "Refusing --apply: this creates PAID Google Cloud resources and is not the current deployment target." >&2
  echo "The current target is Render Free + Neon Free (Rs 0/month). See docs/DEPLOYMENT_GUIDE.md." >&2
  exit 3
fi
: "${PROJECT_ID:?set PROJECT_ID (the Google Cloud project ID, not its display name)}"
REGION="${REGION:-asia-south1}"
PROFILE="${PROFILE:-lowest}"
GITHUB_REPO="${GITHUB_REPO:-rohithmohandas5-max/autonomous-enterprise-intelligence}"
INSTANCE="${INSTANCE:-aeip-pg}"
SERVICE="${SERVICE:-aeip}"
JOB="${JOB:-aeip-pipeline}"
AR_REPO="${AR_REPO:-aeip}"
DB=aeip; OWNER=aeip
CONN="${PROJECT_ID}:${REGION}:${INSTANCE}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/aeip:bootstrap"

case "$PROFILE" in
  lowest)    TIER=db-g1-small;       AVAIL=ZONAL;    MIN=0; MAX=3 ;;
  resilient) TIER=db-custom-1-3840;  AVAIL=REGIONAL; MIN=1; MAX=5 ;;
  *) echo "PROFILE must be lowest or resilient" >&2; exit 2 ;;
esac

run() {  # print, and execute only with --apply
  printf '+ %s\n' "$*"
  if [ "$APPLY" = 1 ]; then "$@"; fi
}
secret_random() {  # create a secret holding a random password (value never printed)
  printf '+ create secret %s (random 32-byte value)\n' "$1"
  if [ "$APPLY" = 1 ]; then
    gcloud secrets describe "$1" --project "$PROJECT_ID" >/dev/null 2>&1 && { echo "  exists, kept"; return; }
    openssl rand -base64 32 | tr -d '\n' | gcloud secrets create "$1" --project "$PROJECT_ID" \
      --replication-policy=user-managed --locations="$REGION" --data-file=-
  fi
}

SA_RUN="aeip-run@${PROJECT_ID}.iam.gserviceaccount.com"
SA_JOB="aeip-job@${PROJECT_ID}.iam.gserviceaccount.com"
SA_DEPLOY="aeip-deployer@${PROJECT_ID}.iam.gserviceaccount.com"
[ "$APPLY" = 1 ] && echo "APPLYING to project $PROJECT_ID ($PROFILE). Resources below are billable." \
                 || echo "DRY RUN for project $PROJECT_ID ($PROFILE): nothing will be changed."

echo "== 1. APIs"
run gcloud services enable run.googleapis.com sqladmin.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com logging.googleapis.com \
  monitoring.googleapis.com --project "$PROJECT_ID"

echo "== 2. Artifact Registry (keeps the 5 newest images)"
run gcloud artifacts repositories create "$AR_REPO" --repository-format=docker --location="$REGION" --project "$PROJECT_ID"
printf '%s\n' '[{"name":"keep-5","action":{"type":"Keep"},"mostRecentVersions":{"keepCount":5}},' \
  '{"name":"delete-old","action":{"type":"Delete"},"condition":{"olderThan":"2592000s"}}]' > /tmp/aeip-ar-policy.json
run gcloud artifacts repositories set-cleanup-policies "$AR_REPO" --location="$REGION" --project "$PROJECT_ID" \
  --policy=/tmp/aeip-ar-policy.json --no-dry-run

echo "== 3. Secrets (Secret Manager, replicated in $REGION only)"
secret_random aeip-postgres-password      # owner role: migrations and pipeline job only
secret_random aeip-app-db-password        # runtime role aeip_app: the API
secret_random aeip-readonly-db-password   # read-only role: validated SQL only
printf '+ create secret aeip-gemini-api-key (typed in, hidden; optional)\n'
if [ "$APPLY" = 1 ] && ! gcloud secrets describe aeip-gemini-api-key --project "$PROJECT_ID" >/dev/null 2>&1; then
  read -rsp "Gemini API key (empty to skip; the analyst then returns ai_not_configured): " KEY; echo
  if [ -n "$KEY" ]; then
    printf '%s' "$KEY" | gcloud secrets create aeip-gemini-api-key --project "$PROJECT_ID" \
      --replication-policy=user-managed --locations="$REGION" --data-file=-
  fi
  unset KEY
fi

echo "== 4. Cloud SQL for PostgreSQL 16 ($TIER, $AVAIL), encrypted connections only, no authorised networks"
run gcloud sql instances create "$INSTANCE" --project "$PROJECT_ID" --region "$REGION" \
  --database-version=POSTGRES_16 --edition=ENTERPRISE --tier="$TIER" --availability-type="$AVAIL" \
  --storage-type=SSD --storage-size=10 --storage-auto-increase \
  --backup-start-time=20:30 --enable-point-in-time-recovery --retained-backups-count=7 \
  --retained-transaction-log-days=7 --ssl-mode=ENCRYPTED_ONLY --deletion-protection \
  --database-flags=log_min_duration_statement=2000,password_encryption=scram-sha-256
run gcloud sql databases create "$DB" --instance "$INSTANCE" --project "$PROJECT_ID"
printf '+ gcloud sql users create %s --instance %s --password=<from secret aeip-postgres-password>\n' "$OWNER" "$INSTANCE"
if [ "$APPLY" = 1 ]; then
  gcloud sql users create "$OWNER" --instance "$INSTANCE" --project "$PROJECT_ID" \
    --password="$(gcloud secrets versions access latest --secret aeip-postgres-password --project "$PROJECT_ID")"
fi

echo "== 5. Service accounts (least privilege)"
for sa in aeip-run aeip-job aeip-deployer; do
  run gcloud iam service-accounts create "$sa" --project "$PROJECT_ID" --display-name "AEIP $sa"
done
for sa in "$SA_RUN" "$SA_JOB"; do
  run gcloud projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:$sa" --role roles/cloudsql.client --condition=None
done
RUN_SECRETS="aeip-app-db-password aeip-readonly-db-password"
if [ "$APPLY" = 0 ] || gcloud secrets describe aeip-gemini-api-key --project "$PROJECT_ID" >/dev/null 2>&1; then
  RUN_SECRETS="$RUN_SECRETS aeip-gemini-api-key"
fi
for s in $RUN_SECRETS; do
  run gcloud secrets add-iam-policy-binding "$s" --project "$PROJECT_ID" --member "serviceAccount:$SA_RUN" --role roles/secretmanager.secretAccessor
done
for s in aeip-postgres-password aeip-app-db-password aeip-readonly-db-password; do
  run gcloud secrets add-iam-policy-binding "$s" --project "$PROJECT_ID" --member "serviceAccount:$SA_JOB" --role roles/secretmanager.secretAccessor
done
run gcloud artifacts repositories add-iam-policy-binding "$AR_REPO" --location "$REGION" --project "$PROJECT_ID" \
  --member "serviceAccount:$SA_DEPLOY" --role roles/artifactregistry.writer
run gcloud projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:$SA_DEPLOY" --role roles/run.developer --condition=None
for sa in "$SA_RUN" "$SA_JOB"; do
  run gcloud iam service-accounts add-iam-policy-binding "$sa" --project "$PROJECT_ID" \
    --member "serviceAccount:$SA_DEPLOY" --role roles/iam.serviceAccountUser
done

echo "== 6. Workload Identity Federation for GitHub Actions (only $GITHUB_REPO, only the main branch)"
PROJECT_NUMBER=$( [ "$APPLY" = 1 ] && gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)' || echo '<project-number>')
run gcloud iam workload-identity-pools create github --project "$PROJECT_ID" --location global --display-name "GitHub Actions"
run gcloud iam workload-identity-pools providers create-oidc aeip-repo --project "$PROJECT_ID" --location global \
  --workload-identity-pool github --issuer-uri https://token.actions.githubusercontent.com \
  --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
  --attribute-condition "assertion.repository == '${GITHUB_REPO}' && assertion.ref == 'refs/heads/main'"
run gcloud iam service-accounts add-iam-policy-binding "$SA_DEPLOY" --project "$PROJECT_ID" \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/${GITHUB_REPO}"

echo "== 7. First image (built locally with Docker; later images come from the deploy workflow)"
run gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
run docker build -f docker/production.Dockerfile --build-arg REQUIREMENTS=requirements.txt -t "$IMAGE" .
run docker push "$IMAGE"

COMMON_ENV="POSTGRES_HOST=/cloudsql/${CONN},POSTGRES_DB=${DB},POSTGRES_USER=${OWNER},APP_DB_USER=aeip_app,READONLY_DB_USER=aeip_readonly,DB_POOL_SIZE=4,DB_MAX_OVERFLOW=2"
echo "== 8. Pipeline job (migrations, roles, warehouse build); owner credentials live only here"
run gcloud run jobs create "$JOB" --project "$PROJECT_ID" --region "$REGION" --image "$IMAGE" \
  --service-account "$SA_JOB" --set-cloudsql-instances "$CONN" --cpu 2 --memory 4Gi --task-timeout 3600 --max-retries 0 \
  --command python --args "scripts/run_pipeline.py,--bootstrap-only" \
  --set-env-vars "$COMMON_ENV" \
  --set-secrets "POSTGRES_PASSWORD=aeip-postgres-password:latest,APP_DB_PASSWORD=aeip-app-db-password:latest,READONLY_DB_PASSWORD=aeip-readonly-db-password:latest"

echo "== 9. API service (runtime role only; the app enforces its own sign-in, so the URL is public)"
GEMINI_SECRET=""
if [ "$APPLY" = 0 ] || gcloud secrets describe aeip-gemini-api-key --project "$PROJECT_ID" >/dev/null 2>&1; then
  GEMINI_SECRET=",GEMINI_API_KEY=aeip-gemini-api-key:latest"
fi
run gcloud run deploy "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --image "$IMAGE" \
  --service-account "$SA_RUN" --add-cloudsql-instances "$CONN" --allow-unauthenticated \
  --cpu 1 --memory 1Gi --concurrency 40 --min-instances "$MIN" --max-instances "$MAX" --timeout 120 \
  --cpu-boost --execution-environment gen2 \
  --set-env-vars "$COMMON_ENV" \
  --set-secrets "APP_DB_PASSWORD=aeip-app-db-password:latest,READONLY_DB_PASSWORD=aeip-readonly-db-password:latest${GEMINI_SECRET}"
echo "   Then: set PUBLIC_BASE_URL to the service URL (gcloud run services update $SERVICE --update-env-vars PUBLIC_BASE_URL=...)."

echo "== 10. Budget alert (notifies only; it does NOT cap or stop spending)"
if [ -n "${BILLING_ACCOUNT:-}" ]; then
  BUDGET_INR="${BUDGET_INR:-$([ "$PROFILE" = lowest ] && echo 4500 || echo 17500)}"
  run gcloud billing budgets create --billing-account "$BILLING_ACCOUNT" --display-name "AEIP ${PROFILE}" \
    --budget-amount "${BUDGET_INR}INR" --filter-projects "projects/${PROJECT_ID}" \
    --threshold-rule percent=0.5 --threshold-rule percent=0.9 --threshold-rule percent=1.0 \
    --threshold-rule percent=1.0,basis=forecasted-spend
else
  echo "   skipped: set BILLING_ACCOUNT (and optionally BUDGET_INR) to create the budget"
fi

echo "== 11. Monitoring (uptime check, log-based metrics, alert policies): scripts/cloud/monitoring.sh"
echo "Done. Next: load data (docs/DEPLOYMENT_GUIDE.md §5), create the first administrator, run the deploy workflow."
