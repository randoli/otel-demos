# Go Checkout OpenTelemetry Demo

Two small Go services for a shop: **checkout** takes orders and calls **inventory** to check stock. They send traces, metrics and logs with OpenTelemetry (OTLP over HTTP) to an OpenTelemetry Collector, which forwards them to your observability backend, such as Randoli APM. This is the demo for the Randoli article [How to Monitor Go Applications with OpenTelemetry](https://www.randoli.io/blogs/how-to-monitor-go-applications-with-opentelemetry/).

It shows:

- **OTLP exporters configured from environment variables.** The code never names an endpoint or service name. `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_SERVICE_NAME` decide them.
- **`otelhttp`** on both the HTTP servers and the HTTP client, so one trace covers both services.
- **Logs through `log/slog`, two ways.** By default they're printed to stdout as JSON with `trace_id` and `span_id`, for a log collector such as Vector or Fluent Bit. With `ENABLE_OTEL_LOGS=true` they go over OTLP through the `otelslog` bridge instead. Either way, each log line carries the trace ID of the request that wrote it.
- **Go runtime metrics** such as `go.goroutine.count` and `go.memory.used`.
- **Passing `context.Context`** into goroutines, outgoing requests and background work, so traces stay connected.

## Project structure

```
how-to-monitor-go-applications-with-opentelemetry/
├── telemetry/otel.go     # OpenTelemetry SDK setup, shared by both services
├── telemetry/log.go      # Logger: stdout JSON with trace IDs, or OTLP
├── checkout/main.go      # POST /checkout?sku=...
├── inventory/main.go     # GET /stock/{sku}
├── Dockerfile            # Builds either service (SERVICE build arg)
└── k8s/demo.yaml         # Namespace, both services and a load generator
```

## What happens on a request

1. `POST /checkout?sku=...` arrives at checkout. `otelhttp` starts a server span.
2. Two goroutines run at the same time: one calls inventory over HTTP (`checkStock`), the other simulates a price lookup (`lookupPrice`).
3. Inventory simulates a database query (`queryStock`). The SKU `slow-123` takes 800 ms on purpose, and every SKU has low stock, so inventory always logs a warning.
4. Checkout counts the order (`checkout.orders` metric), logs it, responds, and then sends a confirmation email in the background (`sendConfirmation`). That span still belongs to the request's trace.

## Tested with

- Go 1.26
- `go.opentelemetry.io/otel` and the SDK v1.48.0
- `otelhttp` and `runtime` instrumentation v0.73.0, `otelslog` bridge v0.21.1
- Kubernetes 1.37 on kind, OpenTelemetry Collector v0.167 (contrib)

## Prerequisites

- A Kubernetes cluster with an OpenTelemetry Collector that accepts OTLP over HTTP (port 4318)
- A container registry the cluster can pull from
- Go 1.26 or later, to build locally (the current OpenTelemetry Go modules require it)

## Deploying

Build and push both images. One Dockerfile builds either service:

```bash
docker build --build-arg SERVICE=checkout  -t REGISTRY/go-checkout-demo-checkout:v0.1.0 .
docker build --build-arg SERVICE=inventory -t REGISTRY/go-checkout-demo-inventory:v0.1.0 .
docker push REGISTRY/go-checkout-demo-checkout:v0.1.0
docker push REGISTRY/go-checkout-demo-inventory:v0.1.0
```

In `k8s/demo.yaml`, set the two `image:` fields and `OTEL_EXPORTER_OTLP_ENDPOINT` (your Collector's OTLP/HTTP endpoint), then apply it:

```bash
kubectl apply -f k8s/demo.yaml
```

The `loadgen` Deployment sends an order every second, including the slow SKU `slow-123`, so data shows up in your backend within a minute or two.

## What to look at

- **checkout** and **inventory** as two services, with checkout calling inventory.
- A `slow-123` trace: the long `queryStock` span inside inventory explains the slow checkout request.
- The "low stock" warning logs from inventory, each with `service.name` and linked to its trace by `trace_id`.
- Go runtime metrics (goroutines, memory, GC goal) for each service.

## Environment variables

| Variable | Example | What it does |
|---|---|---|
| `OTEL_SERVICE_NAME` | `checkout` | Service name shown in your backend |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector.observability:4318` | Your Collector's OTLP/HTTP endpoint |
| `OTEL_RESOURCE_ATTRIBUTES` | `deployment.environment.name=demo` | Extra attributes on all telemetry |
| `OTEL_METRIC_EXPORT_INTERVAL` | `15000` | Metric export interval in milliseconds (default 60000) |
| `ENABLE_OTEL_LOGS` | `false` (default) | `true` sends logs over OTLP and prints nothing. `false` prints JSON logs with `service.name`, `trace_id` and `span_id` to stdout. |
| `PORT` | `8080` | Port the service listens on |
| `INVENTORY_URL` | `http://inventory:8081` | checkout only: where inventory runs |
