package main

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"

	"github.com/randoli/otel-demos/how-to-monitor-go-applications-with-opentelemetry/telemetry"
)

var tracer = otel.Tracer("github.com/randoli/otel-demos/how-to-monitor-go-applications-with-opentelemetry/inventory")

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	// ENABLE_OTEL_LOGS=true sends logs over OTLP; otherwise they're printed to stdout.
	otelLogs := telemetry.OTelLogsEnabled()
	shutdown, err := telemetry.Setup(ctx, otelLogs)
	if err != nil {
		log.Fatalf("set up OpenTelemetry: %v", err)
	}
	defer func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := shutdown(ctx); err != nil {
			log.Printf("shut down OpenTelemetry: %v", err)
		}
	}()

	// Calls that pass a ctx (slog.InfoContext and so on) carry the trace and
	// span IDs of the span in that ctx, whichever way the logs go.
	slog.SetDefault(telemetry.NewLogger("github.com/randoli/otel-demos/how-to-monitor-go-applications-with-opentelemetry/inventory", otelLogs))

	mux := http.NewServeMux()
	mux.HandleFunc("GET /stock/{sku}", stock)

	port := os.Getenv("PORT")
	if port == "" {
		port = "8081"
	}
	// The server span joins checkout's trace because otelhttp reads the
	// incoming traceparent header.
	srv := &http.Server{Addr: ":" + port, Handler: otelhttp.NewHandler(mux, "inventory")}
	serveErr := make(chan error, 1)
	go func() { serveErr <- srv.ListenAndServe() }()
	log.Printf("inventory listening on %s", srv.Addr)

	select {
	case err := <-serveErr:
		log.Printf("serve: %v", err)
	case <-ctx.Done():
	}

	// Drain in-flight requests before the deferred telemetry shutdown runs.
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Printf("shut down server: %v", err)
	}
}

func stock(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	sku := r.PathValue("sku")

	available, err := queryStock(ctx, sku)
	if err != nil {
		slog.ErrorContext(ctx, "stock query failed", "sku", sku, "error", err)
		http.Error(w, "stock query failed", http.StatusInternalServerError)
		return
	}
	if available < 5 {
		slog.WarnContext(ctx, "low stock", "sku", sku, "available", available)
	}

	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]int{"available": available})
}

// queryStock stands in for a database query. The SKU "slow-123" is slow on purpose.
func queryStock(ctx context.Context, sku string) (int, error) {
	ctx, span := tracer.Start(ctx, "queryStock")
	defer span.End()
	span.SetAttributes(attribute.String("app.sku", sku))

	delay := 20 * time.Millisecond
	if sku == "slow-123" {
		delay = 800 * time.Millisecond
	}
	select {
	case <-time.After(delay):
		return 3, nil
	case <-ctx.Done():
		return 0, ctx.Err()
	}
}
