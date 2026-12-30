package telemetry

import (
	"context"
	"log/slog"
	"os"
	"strconv"

	"go.opentelemetry.io/contrib/bridges/otelslog"
	"go.opentelemetry.io/otel/sdk/resource"
	"go.opentelemetry.io/otel/trace"
)

// OTelLogsEnabled reports whether ENABLE_OTEL_LOGS is set to true. When it is,
// logs go to OpenTelemetry over OTLP. Otherwise they are printed to stdout for
// a log collector such as Vector or Fluent Bit to pick up.
func OTelLogsEnabled() bool {
	enabled, _ := strconv.ParseBool(os.Getenv("ENABLE_OTEL_LOGS"))
	return enabled
}

// NewLogger returns the service's logger. With otelLogs it sends records only
// to OpenTelemetry through the otelslog bridge, so nothing is printed; the
// service name travels as a resource attribute. Without it, records are
// printed to stdout as JSON with service.name, trace_id and span_id added.
func NewLogger(name string, otelLogs bool) *slog.Logger {
	if otelLogs {
		return otelslog.NewLogger(name)
	}
	// The default resource holds the same service.name the traces carry:
	// OTEL_SERVICE_NAME, or the SDK's unknown_service fallback.
	service, _ := resource.Default().Set().Value("service.name")
	return slog.New(traceHandler{slog.NewJSONHandler(os.Stdout, nil)}).
		With("service.name", service.AsString())
}

// traceHandler adds the trace and span IDs from the context to each record, so
// a log collector can link stdout logs to traces. Only the ...Context logging
// functions pass a context, so slog.Info records get no IDs.
type traceHandler struct {
	slog.Handler
}

func (h traceHandler) Handle(ctx context.Context, r slog.Record) error {
	if sc := trace.SpanContextFromContext(ctx); sc.IsValid() {
		r.AddAttrs(
			slog.String("trace_id", sc.TraceID().String()),
			slog.String("span_id", sc.SpanID().String()),
		)
	}
	return h.Handler.Handle(ctx, r)
}

func (h traceHandler) WithAttrs(attrs []slog.Attr) slog.Handler {
	return traceHandler{h.Handler.WithAttrs(attrs)}
}

func (h traceHandler) WithGroup(name string) slog.Handler {
	return traceHandler{h.Handler.WithGroup(name)}
}
