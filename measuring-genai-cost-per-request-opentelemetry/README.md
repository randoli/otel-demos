# Measuring GenAI cost per request with OpenTelemetry

Companion code for the article "Measuring GenAI cost per request with OpenTelemetry".

The example is a small math agent. A question goes to a model provider, the model calls four math tools as needed, and the agent returns the answer. Each model call is priced from a versioned price table. The cost, the token counts, and the run totals are sent as OpenTelemetry traces and metrics, which are stored in Jaeger and Prometheus.

Article: TODO link after publishing

## Layout

```
app/          the agent service (FastAPI), its tests, its price table, and a small web UI
collector/    OpenTelemetry Collector configuration
prometheus/   Prometheus scrape configuration and the recording and alert rules
k8s/          Kubernetes manifests: the telemetry stack, the agent, and an example secret
```

## Tested versions

- Kubernetes v1.36.1 on kind v0.32.0 (node image `kindest/node:v1.36.1`)
- OpenTelemetry Collector contrib 0.166.0
- Jaeger all-in-one 1.57.0
- Prometheus 3.16.0
- Python 3.11 (the app image is `python:3.11.11-slim-bookworm`)
- OpenTelemetry Python SDK and OTLP gRPC exporter 1.45.3, FastAPI 0.165.0, anthropic 2.16.0, langchain-anthropic 1.7.13

## Before you start

You need:

- Docker, running.
- kind and kubectl.
- Python 3.11, for the optional web UI.
- A Claude API key from your model provider account. Each question makes a few paid model calls.

## Replicate the example step by step

Run the commands from the root of this folder unless a step says otherwise. Replace `<your-cluster>` with the name of your kind cluster.

1. Create the kind cluster, if you don't have one:

   ```bash
   kind create cluster --name <your-cluster>
   ```

   Check that the node is ready: `kubectl --context kind-<your-cluster> get nodes` shows `Ready`.

2. Create the namespace:

   ```bash
   export CTX=kind-<your-cluster>
   export NS=genai-cost-demo
   kubectl --context $CTX create namespace $NS
   ```

3. Create the ConfigMaps for the price table and the telemetry settings:

   ```bash
   kubectl --context $CTX -n $NS create configmap math-agent-pricing --from-file=pricing.yaml=app/pricing.yaml
   kubectl --context $CTX -n $NS create configmap otel-collector-config --from-file=otel-collector-config.yaml=collector/otel-collector-config.yaml
   kubectl --context $CTX -n $NS create configmap prometheus-config --from-file=prometheus.yaml=prometheus/prometheus.yaml
   kubectl --context $CTX -n $NS create configmap prometheus-rules --from-file=rules.yaml=prometheus/rules.yaml
   ```

   Check: `kubectl --context $CTX -n $NS get configmap` lists all four.

4. Start the telemetry stack (Collector, Jaeger, Prometheus):

   ```bash
   kubectl --context $CTX -n $NS apply -f k8s/telemetry.yaml
   kubectl --context $CTX -n $NS rollout status deploy/otel-collector
   kubectl --context $CTX -n $NS rollout status deploy/jaeger
   kubectl --context $CTX -n $NS rollout status deploy/prometheus
   ```

   Check: all three deployments report `successfully rolled out`.

5. Create the API key secret. Copy `k8s/claude-api-secret.example.yaml` to a file outside this repository, replace `YOUR_KEY_HERE` with your key, and apply the copy:

   ```bash
   kubectl --context $CTX -n $NS apply -f <path-to-your-edited-copy>.yaml
   ```

   Check: `kubectl --context $CTX -n $NS get secret claude-api` shows the secret.

6. Build the agent image and load it into the kind cluster:

   ```bash
   docker build -t math-agent:0.2.0 app/
   kind load docker-image math-agent:0.2.0 --name <your-cluster>
   ```

   Check: `docker images math-agent` shows the tag `0.2.0`.

7. Deploy the agent and wait until it is ready:

   ```bash
   kubectl --context $CTX -n $NS apply -f k8s/app.yaml
   kubectl --context $CTX -n $NS rollout status deploy/math-agent
   ```

8. Ask a question. Forward the agent's port in one terminal, then send a question from another:

   ```bash
   kubectl --context $CTX -n $NS port-forward svc/math-agent 8000:8000
   curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' -d '{"question": "What is 12 times 7?"}'
   ```

   Check: the response contains an `answer` field with the result.

9. Look at the traces and the metrics. In two more terminals, forward the Jaeger and Prometheus ports:

   ```bash
   kubectl --context $CTX -n $NS port-forward svc/jaeger 16686:16686
   kubectl --context $CTX -n $NS port-forward svc/prometheus 9090:9090
   ```

   In Jaeger (http://localhost:16686), choose the service `math-agent` and open a run. In Prometheus (http://localhost:9090), query `app_llm_cost_usd_total`.

10. Optional: run the web UI from the `app` folder. The UI calls `http://localhost:8000/ask`, so keep the port-forward from step 8 running:

    ```bash
    cd app
    python3.11 -m venv .venv && source .venv/bin/activate
    pip install -r requirements-ui.txt
    streamlit run ui/streamlit_app.py
    ```

## Clean up

```bash
kubectl --context $CTX delete namespace $NS
kind delete cluster --name <your-cluster>
```

## Run the tests (optional)

The tests use a fake model with fixed token counts, so they make no provider calls.

```bash
cd app
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
```

## Notes

- Prices in `app/pricing.yaml` are placeholders from the provider's pricing page, dated in the file. Re-check them before you rely on the numbers.
- Telemetry never includes the question or the answer text.
- Libraries that support OpenTelemetry can add their own spans once tracing is set up, which can duplicate token counts. See the article for how to handle it.
