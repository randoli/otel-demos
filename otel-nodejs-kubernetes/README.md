# Node.js on Kubernetes: OpenTelemetry Operator vs SDK, with Pino log correlation

One Express + Pino image runs as two Deployments:

- `otel-brew-sdk` preloads `app/tracing.js` with `node --require`. The OpenTelemetry SDK ships inside the image.
- `otel-brew-operator` runs plain `node server.js`. The OpenTelemetry Operator injects the Node.js agent when the Pod is created.

Both send traces and metrics over OTLP/HTTP to one Collector. Traces go to Jaeger, metrics to the Collector `debug` exporter. Pino writes JSON to stdout with `trace_id`, `span_id` and `trace_flags` on every line written inside a request.

## Tested versions

| Component | Version |
| --- | --- |
| kind | v0.30.0, node image `kindest/node:v1.34.0` (pinned by digest in `k8s/kind-config.yaml`) |
| OpenTelemetry Operator | Helm chart `0.129.1` (Operator `0.162.0`) |
| Node.js auto-instrumentation image | `autoinstrumentation-nodejs:0.82.0-1` |
| OpenTelemetry Collector | `opentelemetry-collector:0.162.0` (core distribution) |
| Jaeger | `2.23.0` |
| Node.js base image | `node:22.16.0-alpine3.22` |
| `@opentelemetry/auto-instrumentations-node` | `0.82.0` (same as the Operator image) |
| `@opentelemetry/sdk-node` | `0.300.0` |
| `@opentelemetry/api` | `1.10.0` |
| Express | `4.22.3` |
| Pino | `10.4.0` |

All versions are pinned. `app/package-lock.json` is committed and the image build uses `npm ci`.

## Prerequisites

Docker (4 CPU, 6 GiB RAM is enough), kind, kubectl, Helm 3, Node.js 22 and npm. The cluster needs internet access to pull the Operator, Collector, Jaeger and auto-instrumentation images.

## Run it

From this folder:

```bash
bash scripts/local-check.sh   # syntax, YAML, Collector config sync, unit tests
bash scripts/setup-kind.sh    # cluster, image, Jaeger, Collector, Operator, both apps
bash scripts/verify-kind.sh   # end-to-end checks
```

`setup-kind.sh` creates the kind cluster `otel-nodejs` if it does not exist and only uses the context `kind-otel-nodejs`. It never deletes a cluster. To clean up:

```bash
kind delete cluster --name otel-nodejs
```

`verify-kind.sh` checks that:

1. the Operator Pod has the `opentelemetry-auto-instrumentation-nodejs` init container and `NODE_OPTIONS`
2. a `GET /slow` request on each app writes a Pino line with a valid `trace_id`
3. Jaeger returns that same trace ID
4. the Collector received the custom metric `otel_brew_demo_requests` from both apps

## Look at it yourself

```bash
kubectl -n otel-node-demo exec deploy/otel-brew-operator -c api -- \
  node -e "fetch('http://127.0.0.1:8080/slow?ms=600').then(r => console.log(r.status))"
kubectl -n otel-node-demo logs deploy/otel-brew-operator -c api --tail=3
kubectl -n otel-node-demo port-forward svc/jaeger 16686:16686
```

Open http://127.0.0.1:16686, pick the service `otel-brew-operator` (or `otel-brew-sdk`), and paste the `trace_id` from the log line into the trace ID search box.

## Layout

```
app/          Express + Pino API, tracing.js for the SDK path, unit tests, Dockerfile
collector/    config.yaml, a readable copy of the Collector config in k8s/collector.yaml
k8s/          kind cluster, namespace, Jaeger, Collector, Instrumentation, both Deployments
scripts/      local checks, setup and end-to-end verification
images/       architecture diagram (PNG and editable HTML source)
```

## Notes

- `collector/config.yaml` and the ConfigMap in `k8s/collector.yaml` must stay identical. `local-check.sh` fails if they drift.
- Both paths set `OTEL_LOGS_EXPORTER=none`. Logs are read from stdout. Remove it only after you add a `logs` pipeline to the Collector, or the SDK sends log records that the Collector rejects with HTTP 404.
- `server.js` closes the HTTP server on `SIGTERM`. Without that, the Operator-injected Pod does not exit until `terminationGracePeriodSeconds` runs out. The article explains why.
- The demo does not measure performance overhead of either approach.
