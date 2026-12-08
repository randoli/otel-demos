'use strict';
// SDK path only. Loaded with `node --require ./tracing.js server.js`.
// Never preload this file in the Operator Deployment: the Operator injects its own copy of the SDK.
//
// Service name, resource attributes and the OTLP endpoint come from the standard
// OTEL_* environment variables set in k8s/sdk.yaml, so this file has no hard-coded hostnames.
const { NodeSDK } = require('@opentelemetry/sdk-node');
const { getNodeAutoInstrumentations } = require('@opentelemetry/auto-instrumentations-node');
const { OTLPTraceExporter } = require('@opentelemetry/exporter-trace-otlp-http');
const { OTLPMetricExporter } = require('@opentelemetry/exporter-metrics-otlp-http');
const { PeriodicExportingMetricReader } = require('@opentelemetry/sdk-metrics');

const sdk = new NodeSDK({
  // Both exporters read OTEL_EXPORTER_OTLP_ENDPOINT and append /v1/traces or /v1/metrics.
  traceExporter: new OTLPTraceExporter(),
  metricReader: new PeriodicExportingMetricReader({
    exporter: new OTLPMetricExporter(),
    exportIntervalMillis: 10000,
  }),
  // Same defaults the Operator's injected agent uses, so the two paths produce comparable spans.
  // Pino instrumentation adds trace_id, span_id and trace_flags to every log line written inside a span.
  instrumentations: [getNodeAutoInstrumentations()],
});

sdk.start();

// Flush buffered spans and metrics when Kubernetes stops the Pod.
process.once('SIGTERM', () => {
  sdk.shutdown()
    .catch((err) => console.error('OpenTelemetry shutdown failed', err))
    .finally(() => process.exit(0));
});
