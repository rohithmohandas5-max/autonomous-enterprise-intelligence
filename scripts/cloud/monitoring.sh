#!/usr/bin/env bash
# Monitoring for the Cloud Run deployment. DRY RUN by default; --apply creates the resources.
#
#   PROJECT_ID=my-project SERVICE_HOST=aeip-xxxx.a.run.app ALERT_EMAIL=me@example.com \
#     bash scripts/cloud/monitoring.sh [--apply]
#
# Creates: an e-mail notification channel, a readiness uptime check, log-based metrics (5xx, Gemini
# failures and latency, failed sign-ins), alert policies (ops/monitoring/policy-*.json) and a 30-day
# retention on the _Default log bucket (the free default). Uptime checks and alerting stay within the
# free allotments at this scale (see docs/COST_ESTIMATE.md). Alert policies use `gcloud alpha`.
set -euo pipefail
APPLY=0; [ "${1:-}" = "--apply" ] && APPLY=1
: "${PROJECT_ID:?set PROJECT_ID}" "${SERVICE_HOST:?set SERVICE_HOST (Cloud Run host name, no https://)}"
: "${ALERT_EMAIL:?set ALERT_EMAIL (receives alerts)}"
DIR="$(cd "$(dirname "$0")/../../ops/monitoring" && pwd)"
run() { printf '+ %s\n' "$*"; if [ "$APPLY" = 1 ]; then "$@"; fi; }

echo "== Notification channel"
CHANNEL='<channel-id>'
run gcloud beta monitoring channels create --project "$PROJECT_ID" --type email \
  --display-name "AEIP alerts" --channel-labels "email_address=${ALERT_EMAIL}"
if [ "$APPLY" = 1 ]; then
  CHANNEL=$(gcloud beta monitoring channels list --project "$PROJECT_ID" \
    --filter "labels.email_address=${ALERT_EMAIL}" --format 'value(name)' | head -n 1)
fi

echo "== Uptime check on /api/v1/health/ready (every 5 minutes, 3 regions)"
run gcloud monitoring uptime create aeip-ready --project "$PROJECT_ID" --resource-type uptime-url \
  --resource-labels "host=${SERVICE_HOST},project_id=${PROJECT_ID}" --protocol https \
  --path /api/v1/health/ready --period 5 --timeout 10 --regions usa-oregon,europe,asia-pacific \
  --status-codes 200
UPTIME_CHECK_ID='<check-id>'
if [ "$APPLY" = 1 ]; then
  UPTIME_CHECK_ID=$(gcloud monitoring uptime list-configs --project "$PROJECT_ID" \
    --filter 'displayName=aeip-ready' --format 'value(name)' | head -n 1 | awk -F/ '{print $NF}')
fi

echo "== Log-based metrics"
R='resource.type="cloud_run_revision"'
run gcloud logging metrics create aeip_api_5xx --project "$PROJECT_ID" \
  --description "AEIP API responses with status >= 500 (AI routes excluded: they have their own alert)" \
  --log-filter "$R AND jsonPayload.http.status>=500 AND NOT jsonPayload.http.path:\"/api/v1/ai/\""
run gcloud logging metrics create aeip_ai_failures --project "$PROJECT_ID" \
  --description "Gemini calls that finally failed (after retries)" \
  --log-filter "$R AND jsonPayload.ai.status!=\"success\" AND jsonPayload.ai.status:*"
run gcloud logging metrics create aeip_login_failures --project "$PROJECT_ID" \
  --description "Failed sign-in attempts (audit events)" \
  --log-filter "$R AND jsonPayload.message:\"audit action=login outcome=failure\""
run gcloud logging metrics create aeip_ai_latency --project "$PROJECT_ID" \
  --config-from-file "$DIR/metric-ai-latency.yaml"

echo "== Alert policies"
for f in "$DIR"/policy-*.json; do
  tmp=$(mktemp)
  sed -e "s#\${CHANNEL}#${CHANNEL}#" -e "s#\${UPTIME_CHECK_ID}#${UPTIME_CHECK_ID}#" "$f" > "$tmp"
  run gcloud alpha monitoring policies create --project "$PROJECT_ID" --policy-from-file "$tmp"
  rm -f "$tmp"
done

echo "== Log retention: keep the free 30-day default on _Default"
run gcloud logging buckets update _Default --project "$PROJECT_ID" --location global --retention-days 30
