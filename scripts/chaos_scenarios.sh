#!/usr/bin/env bash
#
# chaos_scenarios.sh - Idempotent, repeatable chaos scenarios for the
# AI SRE Control Plane. Runs under WSL/Git Bash on Windows hosts.
#
# Scenarios:
#   bad-deploy       - Inject HTTP 500 via fault-injection endpoint
#   oom-leak         - Simulate OOMKilled / CrashLoopBackOff via kubectl
#   db-pool-exhaustion - Saturate Postgres connections to trigger p99 spike/timeouts
#
# Requirements: kubectl, curl, psql (POSIX tools)
#
set -euo pipefail

NAMESPACE="${NAMESPACE:-ai-sre}"
API_GATEWAY_URL="${API_GATEWAY_URL:-http://localhost:8000}"
ORDERS_URL="${ORDERS_URL:-http://localhost:8001}"
PAYMENTS_URL="${PAYMENTS_URL:-http://localhost:8002}"
INTERNAL_SECRET="${INTERNAL_SECRET:-}"
PG_HOST="${PG_HOST:-localhost}"
PG_PORT="${PG_PORT:-5432}"
PG_USER="${PG_USER:-sre_app}"
PG_DB="${PG_DB:-sre_control_plane}"
PG_PASSWORD="${PG_PASSWORD:-${POSTGRES_PASSWORD:-}}"

if [[ -z "${INTERNAL_SECRET}" ]]; then
  echo "ERROR: INTERNAL_SECRET must be configured" >&2
  exit 1
fi

log() {
  echo "[chaos] $(date -u +%Y-%m-%dT%H:%M:%SZ) $*"
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    log "ERROR: required command '$1' not found on PATH"
    exit 1
  fi
}

for c in curl; do
  require_cmd "$c"
done

fault_injection() {
  local svc_url="$1"
  local fault="$2"
  local ms="${3:-0}"
  log "Injecting fault '$fault' into ${svc_url}"
  code=$(curl -s -o /dev/null -w "%{http_code}" \
    -X POST "${svc_url}/fault-injection" \
    -H "Content-Type: application/json" \
    -H "X-Internal-Secret: ${INTERNAL_SECRET}" \
    -d "{\"fault\":\"${fault}\",\"ms\":${ms}}" || echo "000")
  log "  -> HTTP ${code}"
}

scenario_bad_deploy() {
  log "=== Scenario: bad-deploy (HTTP 500 rollout) ==="
  fault_injection "${API_GATEWAY_URL}" "http_500" 0
  fault_injection "${ORDERS_URL}" "http_500" 0
  fault_injection "${PAYMENTS_URL}" "http_500" 0
  log "bad-deploy complete"
}

scenario_oom_leak() {
  log "=== Scenario: oom-leak (OOMKilled / CrashLoopBackOff) ==="
  if command -v kubectl >/dev/null 2>&1; then
    log "Rolling out memory-starved patch to api-gateway (simulated)"
    kubectl -n "${NAMESPACE}" patch deployment api-gateway \
      --type='json' -p='[{"op":"add","path":"/spec/template/spec/containers/0/resources/limits/memory","value":"16Mi"}]' \
      || log "kubectl patch skipped (cluster unreachable)"
  else
    log "kubectl not available; skipping oom-leak k8s injection"
  fi
  log "oom-leak complete"
}

scenario_db_pool_exhaustion() {
  log "=== Scenario: db-pool-exhaustion (PG connection saturation) ==="
  if [[ -z "${PG_PASSWORD}" ]]; then
    log "ERROR: PG_PASSWORD or POSTGRES_PASSWORD must be configured"
    return 1
  fi
  export PGPASSWORD="${PG_PASSWORD}"
  if command -v psql >/dev/null 2>&1; then
    log "Opening 50 idle connections to saturate pool (best-effort)"
    for i in $(awk 'BEGIN{for(i=1;i<=50;i++) print i}'); do
      psql -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" \
        -c "SELECT pg_sleep(30);" >/dev/null 2>&1 &
    done
    wait
    log "db-pool-exhaustion connections opened"
  else
    log "psql not available; skipping db-pool-exhaustion"
  fi
  log "db-pool-exhaustion complete"
}

usage() {
  echo "Usage: $0 {bad-deploy|oom-leak|db-pool-exhaustion|all}"
  exit 1
}

case "${1:-}" in
  bad-deploy)
    scenario_bad_deploy
    ;;
  oom-leak)
    scenario_oom_leak
    ;;
  db-pool-exhaustion)
    scenario_db_pool_exhaustion
    ;;
  all)
    scenario_bad_deploy
    scenario_oom_leak
    scenario_db_pool_exhaustion
    ;;
  *)
    usage
    ;;
esac
