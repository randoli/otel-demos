#!/usr/bin/env bash
# Creates (or reuses) the kind cluster "otel-nodejs" and deploys the whole demo.
# Never deletes a cluster. Clean up with: kind delete cluster --name otel-nodejs
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NS=otel-node-demo
IMAGE=otel-brew-node:1.1.0
OPERATOR_CHART_VERSION=0.129.1

for tool in kind docker kubectl helm node npm; do
  command -v "$tool" >/dev/null || { echo "Missing prerequisite: $tool" >&2; exit 1; }
done
docker info >/dev/null

if kind get clusters | grep -Fxq 'otel-nodejs'; then
  echo 'Using existing kind cluster: otel-nodejs'
else
  kind create cluster --config "$ROOT/k8s/kind-config.yaml"
fi
kubectl config use-context kind-otel-nodejs

echo '=== Unit tests ==='
(cd "$ROOT/app" && npm ci --no-audit --no-fund && npm test)

echo "=== Build and load $IMAGE ==="
docker build -t "$IMAGE" "$ROOT/app"
kind load docker-image "$IMAGE" --name otel-nodejs

echo '=== Jaeger and Collector ==='
kubectl apply -f "$ROOT/k8s/namespace.yaml"
kubectl apply -f "$ROOT/k8s/jaeger.yaml"
kubectl apply -f "$ROOT/k8s/collector.yaml"
kubectl -n "$NS" rollout status deployment/jaeger --timeout=300s
kubectl -n "$NS" rollout status deployment/otel-collector --timeout=300s

echo "=== OpenTelemetry Operator (chart $OPERATOR_CHART_VERSION) ==="
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts --force-update
helm repo update open-telemetry
# kind has no cert-manager, so let the chart generate a self-signed webhook certificate.
helm upgrade --install otel-operator open-telemetry/opentelemetry-operator \
  --version "$OPERATOR_CHART_VERSION" \
  --namespace otel-operator --create-namespace \
  --set admissionWebhooks.certManager.enabled=false \
  --set admissionWebhooks.autoGenerateCert.enabled=true \
  --wait --timeout 8m
kubectl wait --for=condition=Established crd/instrumentations.opentelemetry.io --timeout=120s

echo '=== Applications ==='
# The Instrumentation must exist before the Operator-path Pod is created.
kubectl apply -f "$ROOT/k8s/instrumentation.yaml"
kubectl apply -f "$ROOT/k8s/sdk.yaml"
kubectl apply -f "$ROOT/k8s/operator.yaml"
kubectl -n "$NS" rollout status deployment/otel-brew-sdk --timeout=300s
kubectl -n "$NS" rollout status deployment/otel-brew-operator --timeout=300s
kubectl -n "$NS" get pods
echo 'Next: bash scripts/verify-kind.sh'
