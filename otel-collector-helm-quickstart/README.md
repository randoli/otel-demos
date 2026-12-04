# OpenTelemetry Collector on Kubernetes with Helm: first pipeline

Installs the OpenTelemetry Collector with the official `open-telemetry/opentelemetry-collector` Helm chart and one values file, then proves the pipeline works end to end. Test traces, metrics and logs go in over OTLP, and you check the output in the `debug` exporter logs and the Collector's internal metrics.

Article: [Install the OpenTelemetry Collector on Kubernetes with Helm](https://www.randoli.io/blogs/install-opentelemetry-collector-kubernetes-helm/)

## Tested versions

| Component | Version |
| --- | --- |
| kind | v0.33.0 |
| Kubernetes (kind node image) | v1.37.0 (`kindest/node:v1.37.0@sha256:a1ed56cf...`) |
| Helm | v4.3.2 (chart requires 4.0+) |
| Chart `open-telemetry/opentelemetry-collector` | 0.183.2 |
| Collector image `opentelemetry-collector-k8s` | 0.165.0 |
| telemetrygen | v0.166.0 |
| curlimages/curl | 8.23.0 |

## Files

```
k8s/kind-config.yaml   kind cluster with a pinned node image
k8s/values.yaml        the only Helm values file: deployment mode, pinned image,
                       memory limit, OTLP receiver -> memory_limiter -> batch -> debug
test-data/span.json    one OTLP/JSON span for testing the HTTP receiver
```

## Run it

```bash
# 1. Cluster
kind create cluster --config k8s/kind-config.yaml

# 2. Chart repo
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
helm repo update open-telemetry

# 3. Install
helm upgrade --install otel-collector open-telemetry/opentelemetry-collector \
  --version 0.183.2 \
  --namespace observability --create-namespace \
  -f k8s/values.yaml
kubectl -n observability rollout status deploy/otel-collector --timeout=10m

# 4. Send 5 test traces over gRPC
kubectl run telemetrygen-traces -n observability --rm -i --restart=Never \
  --image=ghcr.io/open-telemetry/opentelemetry-collector-contrib/telemetrygen:v0.166.0 -- \
  traces --otlp-endpoint=otel-collector.observability.svc.cluster.local:4317 \
  --otlp-insecure --traces=5

# 5. Send one span over OTLP/HTTP JSON
kubectl run otlp-curl -n observability --rm -i --restart=Never \
  --image=curlimages/curl:8.23.0 --command -- sh -c 'sleep 2; curl -sS -w " HTTP %{http_code}\n" \
  -X POST http://otel-collector.observability.svc.cluster.local:4318/v1/traces \
  -H "Content-Type: application/json" --data-binary @-' < test-data/span.json
```

## Verify

```bash
kubectl -n observability logs deploy/otel-collector | grep -E "Everything is ready|info\sTraces"
```

Expected:

- `Everything is ready. Begin running and processing data.`
- Five lines with `"resource spans": 1, "spans": 2`, one per telemetrygen trace.
- One line with `"spans": 1` for the curl span. The curl command itself prints `{"partialSuccess":{}} HTTP 200`.

See the article for metrics, logs, the internal metrics check on port 8888, and troubleshooting.

## Notes

- The chart binds receivers to the pod IP, so `kubectl port-forward` to port 4318 fails with `connection refused` inside the pod. Test from a pod in the cluster, as above.
- On a slow network, the Collector image can take more than 10 minutes to pull inside the kind node. If `kind load docker-image` fails with `content digest ... not found`, pull inside the node instead: `docker exec otel-quickstart-control-plane crictl pull <image>`.

## Clean up

```bash
helm uninstall otel-collector -n observability
kind delete cluster --name otel-quickstart
```
