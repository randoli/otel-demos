'use strict';
// OTel Brew API, adapted from fullstack-mern-demo/backend.
// There is no OpenTelemetry SDK setup in this file. The same image runs in two ways:
//   SDK path:      node --require ./tracing.js server.js
//   Operator path: node server.js, with the agent injected by the OpenTelemetry Operator
const express = require('express');
const pino = require('pino');
const { metrics } = require('@opentelemetry/api');

const app = express();
const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

// Application metrics use only the API package. If no SDK is registered (unit tests),
// these calls are no-ops. Keep attributes low-cardinality: route, method, status code.
const meter = metrics.getMeter('otel-brew-demo', '1.1.0');
const requestCounter = meter.createCounter('otel_brew_demo_requests', {
  description: 'Completed demo HTTP requests',
  unit: '1',
});
const slowDelay = meter.createHistogram('otel_brew_demo_slow_delay', {
  description: 'Delay requested on the /slow endpoint',
  unit: 'ms',
});

const counters = { espresso: 0, coldbrew: 0, pastries: 0, customers: 0 };
const validItems = new Set(Object.keys(counters));

app.use(express.json());

// Named functions give readable span names ("middleware - countRequests"
// instead of "middleware - <anonymous>").
app.use(function countRequests(req, res, next) {
  res.once('finish', () => {
    requestCounter.add(1, {
      'http.request.method': req.method,
      'http.response.status_code': res.statusCode,
      'http.route': req.route?.path || 'unmatched',
    });
  });
  next();
});

app.use(function logRequest(req, res, next) {
  // Runs inside the HTTP server span, so Pino adds trace_id and span_id.
  logger.info({ method: req.method, path: req.path }, 'request received');
  next();
});

app.get('/health', (req, res) => {
  res.json({ status: 'ok', service: process.env.OTEL_SERVICE_NAME || 'otel-brew' });
});

app.get('/counters', (req, res) => res.json(counters));

app.post('/counters/:item', (req, res) => {
  const { item } = req.params;
  if (!validItems.has(item)) {
    logger.warn({ item }, 'invalid counter');
    return res.status(400).json({ error: 'invalid item' });
  }
  counters[item] += 1;
  logger.info({ item, count: counters[item] }, 'counter incremented');
  return res.json({ ...counters });
});

app.get('/slow', async (req, res) => {
  const requested = Number(req.query.ms ?? 350);
  const delayMs = Number.isFinite(requested) ? Math.max(0, Math.min(2000, requested)) : 350;
  await new Promise((resolve) => setTimeout(resolve, delayMs));
  slowDelay.record(delayMs, { 'http.route': '/slow' });
  logger.warn({ delay_ms: delayMs }, 'simulated slow request');
  res.json({ delayed_ms: delayMs });
});

app.get('/fail', (req, res) => {
  logger.error({ reason: 'demo-only' }, 'simulated failure');
  res.status(500).json({ error: 'simulated failure' });
});

if (require.main === module) {
  const port = Number(process.env.PORT || 8080);
  const server = app.listen(port, '0.0.0.0', () => logger.info({ port }, 'server listening'));

  // Close the server on SIGTERM so the process can exit on its own.
  // The Operator's injected agent adds its own SIGTERM listener that flushes telemetry
  // but does not exit, so without this the Pod waits for terminationGracePeriodSeconds.
  process.once('SIGTERM', () => {
    logger.info('SIGTERM received, closing HTTP server');
    server.close();
  });
}

module.exports = { app };
