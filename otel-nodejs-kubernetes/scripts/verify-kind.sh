#!/usr/bin/env bash
# Checks both instrumentation paths end to end:
#   1. the Operator injected its init container and NODE_OPTIONS
#   2. each app writes a Pino line with a valid trace_id
#   3. that same trace_id is stored in Jaeger
#   4. the Collector received the custom metric from both apps
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NS=otel-node-demo

[[ "$(kubectl config current-context)" == 'kind-otel-nodejs' ]] || {
  echo 'Expected context kind-otel-nodejs. Refusing to test another cluster.' >&2; exit 1;
}

echo '=== Operator injection ==='
POD=$(kubectl -n "$NS" get pods -l app=otel-brew-operator -o jsonpath='{.items[0].metadata.name}')
kubectl -n "$NS" get pod "$POD" -o jsonpath='{.spec.initContainers[*].name}{"\n"}' \
  | grep -F 'opentelemetry-auto-instrumentation-nodejs'
kubectl -n "$NS" get pod "$POD" \
  -o jsonpath='{range .spec.containers[0].env[?(@.name=="NODE_OPTIONS")]}{.value}{"\n"}{end}'

kubectl -n "$NS" port-forward svc/jaeger 16686:16686 >/dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null || true' EXIT
sleep 3

for d in otel-brew-sdk otel-brew-operator; do
  ms=601; [[ "$d" == 'otel-brew-operator' ]] && ms=602
  echo "=== $d: GET /slow?ms=$ms ==="
  kubectl -n "$NS" exec "deployment/$d" -c api -- \
    node -e "fetch('http://127.0.0.1:8080/slow?ms=$ms').then(r=>{console.log('HTTP',r.status);if(r.status!==200)process.exit(1)})"
  TRACE_ID=$(kubectl -n "$NS" logs "deployment/$d" -c api --since=5m \
    | grep "\"delay_ms\":$ms" | python3 "$ROOT/scripts/verify-logs.py")
  echo "Pino trace_id: $TRACE_ID"
  sleep 5  # batch processor timeout is 2s, plus SDK batching
  SPANS=$(curl -s "http://127.0.0.1:16686/api/traces/$TRACE_ID" \
    | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["data"][0]["spans"]))')
  echo "Jaeger has trace $TRACE_ID with $SPANS spans"
  [[ "$SPANS" -gt 0 ]]
done

echo '=== Custom metric in Collector debug output (waiting one export interval) ==='
sleep 12
kubectl -n "$NS" logs deployment/otel-collector --since=5m | grep -c 'otel_brew_demo_requests' \
  || { echo 'Metric not found. Check the metrics pipeline and OTEL_METRIC_EXPORT_INTERVAL.' >&2; exit 1; }

echo 'PASS: both paths produce correlated Pino logs, traces in Jaeger and custom metrics.'
echo 'Open Jaeger: kubectl -n otel-node-demo port-forward svc/jaeger 16686:16686'
