package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/metric"
	"golang.org/x/sync/errgroup"

	"github.com/randoli/otel-demos/how-to-monitor-go-applications-with-opentelemetry/telemetry"
)

var (
	tracer = otel.Tracer("github.com/randoli/otel-demos/how-to-monitor-go-applications-with-opentelemetry/checkout")
	meter  = otel.Meter("github.com/randoli/otel-demos/how-to-monitor-go-applications-with-opentelemetry/checkout")
)

type server struct {
	client       *http.Client
	inventoryURL string
	orders       metric.Int64Counter
	background   sync.WaitGroup // work that continues after the response, such as confirmations
}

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
		// Use a fresh context: ctx is already cancelled once a signal arrives.
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := shutdown(ctx); err != nil {
			log.Printf("shut down OpenTelemetry: %v", err)
		}
	}()

	// Calls that pass a ctx (slog.InfoContext and so on) carry the trace and
	// span IDs of the span in that ctx, whichever way the logs go.
	slog.SetDefault(telemetry.NewLogger("github.com/randoli/otel-demos/how-to-monitor-go-applications-with-opentelemetry/checkout", otelLogs))

	orders, err := meter.Int64Counter("checkout.orders",
		metric.WithDescription("Orders placed successfully."),
		metric.WithUnit("{order}"))
	if err != nil {
		log.Fatalf("create counter: %v", err)
	}

	s := &server{
		// otelhttp.NewTransport starts a client span for each outgoing request
		// and adds the traceparent header, so inventory joins the same trace.
		client:       &http.Client{Transport: otelhttp.NewTransport(http.DefaultTransport)},
		inventoryURL: envOr("INVENTORY_URL", "http://localhost:8081"),
		orders:       orders,
	}

	mux := http.NewServeMux()
	mux.HandleFunc("POST /checkout", s.checkout)

	srv := &http.Server{
		Addr: ":" + envOr("PORT", "8080"),
		// otelhttp.NewHandler starts a server span for each request and puts it in r.Context().
		Handler: otelhttp.NewHandler(mux, "checkout"),
	}
	serveErr := make(chan error, 1)
	go func() { serveErr <- srv.ListenAndServe() }()
	log.Printf("checkout listening on %s", srv.Addr)

	select {
	case err := <-serveErr:
		log.Printf("serve: %v", err)
	case <-ctx.Done():
	}

	// Shut down in order: stop accepting requests and drain in-flight ones,
	// wait for background work, then (deferred above) flush telemetry.
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Printf("shut down server: %v", err)
	}
	s.background.Wait()
}

func (s *server) checkout(w http.ResponseWriter, r *http.Request) {
	// r.Context() holds the server span that otelhttp started. Everything below
	// receives ctx (or a context derived from it), so it all joins one trace.
	ctx := r.Context()
	sku := r.URL.Query().Get("sku")
	if sku == "" {
		http.Error(w, "sku is required", http.StatusBadRequest)
		return
	}

	// Check stock and look up the price at the same time. errgroup gives each
	// goroutine gctx, a child of ctx that is cancelled if either call fails.
	var (
		stock int
		price float64
	)
	g, gctx := errgroup.WithContext(ctx)
	g.Go(func() (err error) {
		stock, err = s.checkStock(gctx, sku)
		return err
	})
	g.Go(func() (err error) {
		price, err = lookupPrice(gctx, sku)
		return err
	})
	if err := g.Wait(); err != nil {
		slog.ErrorContext(ctx, "checkout failed", "sku", sku, "error", err)
		http.Error(w, "checkout failed", http.StatusBadGateway)
		return
	}
	if stock == 0 {
		http.Error(w, "out of stock", http.StatusConflict)
		return
	}

	s.orders.Add(ctx, 1)
	slog.InfoContext(ctx, "order placed", "sku", sku, "price", price)

	// Send the confirmation after responding. WithoutCancel keeps the trace
	// (so the span appears in this request's trace) but is not cancelled
	// when the request ends. The timeout bounds the work, and the WaitGroup
	// lets main wait for it on shutdown.
	s.background.Go(func() {
		ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
		defer cancel()
		if err := sendConfirmation(ctx, sku); err != nil {
			slog.ErrorContext(ctx, "confirmation failed", "sku", sku, "error", err)
		}
	})

	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{"sku": sku, "price": price, "status": "placed"})
}

func (s *server) checkStock(ctx context.Context, sku string) (int, error) {
	// NewRequestWithContext, not NewRequest: the transport reads the current
	// span from ctx to build the traceparent header.
	req, err := http.NewRequestWithContext(ctx, http.MethodGet,
		s.inventoryURL+"/stock/"+url.PathEscape(sku), nil)
	if err != nil {
		return 0, err
	}
	resp, err := s.client.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return 0, fmt.Errorf("inventory returned %s", resp.Status)
	}
	var body struct {
		Available int `json:"available"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		return 0, err
	}
	return body.Available, nil
}

// lookupPrice simulates a price lookup and shows a manual span.
func lookupPrice(ctx context.Context, sku string) (float64, error) {
	ctx, span := tracer.Start(ctx, "lookupPrice")
	defer span.End()
	span.SetAttributes(attribute.String("app.sku", sku))

	select {
	case <-time.After(30 * time.Millisecond):
		return 19.99, nil
	case <-ctx.Done():
		return 0, ctx.Err()
	}
}

// sendConfirmation simulates sending an email after the response is written.
func sendConfirmation(ctx context.Context, sku string) error {
	ctx, span := tracer.Start(ctx, "sendConfirmation")
	defer span.End()

	select {
	case <-time.After(50 * time.Millisecond):
		slog.InfoContext(ctx, "confirmation email sent", "sku", sku)
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
