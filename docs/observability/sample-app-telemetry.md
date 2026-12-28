# Sample app telemetry: generate, break and inspect it

The sample app in `sample_apps/checkout/` stands in for a customer workload. `checkout-api`
calls `inventory-api` over HTTP, and both send traces, metrics and logs over OTLP to the
OpenTelemetry Collector. The collector exposes the metrics to Prometheus. Logs and traces go
to the collector's debug output until Step 4 adds Loki and Tempo.

The design and decisions are in
[`architecture/step-3-instrumented-sample-api.md`](../architecture/step-3-instrumented-sample-api.md).

```text
load.py ──▶ checkout-api :8081 ──HTTP──▶ inventory-api :8082
               │                            │
               └────────── OTLP ────────────┴──▶ otel-collector ──▶ Prometheus :9090 (metrics)
                                                               └──▶ debug output (logs, traces)
```

## 1. Start the stack

```bash
docker compose up -d --build
curl -s localhost:8081/healthz    # {"status":"ok","service":"checkout-api"}
curl -s localhost:8082/healthz    # {"status":"ok","service":"inventory-api"}
```

Both ports bind to `127.0.0.1` only, because they also expose the chaos switches.

If your stack predates this step, `docker compose up -d --build` also restarts the collector
and Prometheus with their new configs. To restart only those two:
`docker compose restart otel-collector prometheus`.

## 2. Generate traffic

```bash
docker compose exec checkout-api python load.py --url http://localhost:8000              # 5 req/s until Ctrl-C
docker compose exec checkout-api python load.py --url http://localhost:8000 --rps 20 --duration 60
```

It prints a tally of status codes every 5 seconds. The script needs only `httpx`, so it can
also run from your machine against `http://localhost:8081` (the default `--url`).

## 3. Query metrics in Prometheus

Open http://localhost:9090. **Status → Targets** should show `otel-collector` as UP. The
metrics arrive about 10–25 seconds after traffic starts: the SDK exports every 10 seconds and
Prometheus scrapes every 15.

Every series carries the service identity as labels: `service_name`, `service_version` and
`deployment_environment`. `job` is the service name too.

| Question | PromQL |
|---|---|
| Request rate per service | `sum by (service_name) (rate(http_server_request_duration_seconds_count[1m]))` |
| Error rate (5xx share) per service | `sum by (service_name) (rate(http_server_request_duration_seconds_count{http_response_status_code=~"5.."}[1m])) / sum by (service_name) (rate(http_server_request_duration_seconds_count[1m]))` |
| p95 latency per service (seconds) | `histogram_quantile(0.95, sum by (service_name, le) (rate(http_server_request_duration_seconds_bucket[1m])))` |
| checkout-api's calls to inventory, p95 | `histogram_quantile(0.95, sum by (le) (rate(http_client_request_duration_seconds_bucket[1m])))` |
| Checkouts by outcome | `sum by (outcome, reason) (rate(checkout_orders_total[1m]))` |
| Every resource attribute of each service | `target_info` |

Health checks and `/chaos` calls are not recorded as requests, so they don't skew these
numbers.

## 4. Break things on purpose

Each service has `GET /chaos` (read the settings) and `POST /chaos` (replace them):

- `latency_ms`: 0–30000, delay added to each business request.
- `error_rate`: 0–1, the fraction of business requests that fail with a 500.

Fields you leave out reset to 0, so `{}` turns chaos off. Changes apply at once, with no
restart, so run them while `load.py` is sending traffic:

```bash
# Slow inventory down: checkout's p95 and its client-call p95 both rise
curl -s -X POST localhost:8082/chaos -H 'Content-Type: application/json' -d '{"latency_ms": 400}'

# Fail half of the inventory calls: inventory returns 500s, so checkout returns 502s and
# counts outcome="failed", reason="inventory"
curl -s -X POST localhost:8082/chaos -H 'Content-Type: application/json' -d '{"error_rate": 0.5}'

# Fail checkout itself (reason="injected"); inventory isn't called at all
curl -s -X POST localhost:8081/chaos -H 'Content-Type: application/json' -d '{"error_rate": 0.2}'

# Back to normal
curl -s -X POST localhost:8081/chaos -H 'Content-Type: application/json' -d '{}'
curl -s -X POST localhost:8082/chaos -H 'Content-Type: application/json' -d '{}'
```

Chaos exists only when `CHAOS_ENABLED=true`, which only the Compose stack sets. Without it,
`/chaos` returns 404.

## 5. Find logs and traces

Each service writes **JSON log lines** to stdout. Every line carries the service identity, and
lines written during a request also carry `trace_id` and `span_id`:

```bash
docker compose logs inventory-api --tail 3
# {"timestamp": "...", "level": "INFO", "logger": "checkout_app.inventory-api", "message": "stock reserved",
#  "service.name": "inventory-api", "service.version": "0.1.0", "deployment.environment": "development",
#  "trace_id": "b153b3316cfa9cdf5a29537367288b8e", "span_id": "161442dddfd70e02", "sku": "sku-123", "quantity": 5}
```

The same records go over OTLP to the collector, which prints them along with the **spans**:

```bash
docker compose logs otel-collector --no-log-prefix | grep -A8 'Body: Str(checkout confirmed)' | tail -9
```

To follow one request across both services, take a `trace_id` from a log line and search for it:

```bash
T=b153b3316cfa9cdf5a29537367288b8e   # a trace_id from a log line
docker compose logs otel-collector --no-log-prefix | grep -B3 -A3 "Trace ID       : $T" | grep -E 'Trace ID|Parent ID|Name|Kind'
```

That shows three spans in one trace: `POST /checkout` (Server, checkout-api) → `POST` (Client,
the call to inventory) → `POST /reserve` (Server, inventory-api, whose parent is the client
span). The logs from both services carry the same trace id.

## 6. Tenant attributes are dropped

Telemetry is untrusted: a sender must not choose its own tenant. The collector deletes every
attribute whose key starts with `tenant` (case-insensitive), at the resource, scope, span,
span event, data point and log record levels, before anything is exported. To see it, send a
forged span:

```bash
# 4318 (OTLP/HTTP) is published by Compose
curl -s -X POST localhost:4318/v1/traces -H 'Content-Type: application/json' -d '{"resourceSpans":[{
  "resource":{"attributes":[{"key":"service.name","value":{"stringValue":"forged"}},{"key":"tenant.id","value":{"stringValue":"evil"}}]},
  "scopeSpans":[{"scope":{"name":"x"},"spans":[{"traceId":"5b8efff798038103d269b633813fc60c","spanId":"eee19b7ec3c1b174",
  "name":"forged-span","kind":1,"startTimeUnixNano":"1","endTimeUnixNano":"2",
  "attributes":[{"key":"Tenant_ID","value":{"stringValue":"evil"}},{"key":"keep.me","value":{"stringValue":"yes"}}]}]}]}]}'
sleep 6
docker compose logs otel-collector --no-log-prefix --since 30s | grep -iE 'forged|tenant|keep.me'
# Only service.name, the span name and keep.me appear: tenant.id and Tenant_ID are gone.
```

Binding telemetry to a tenant through the sender's credential belongs to the ingestion gateway,
a later step.

## Running the sample app's tests

From `sample_apps/checkout/`:

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest -q
```

The tests run both services in one process with in-memory exporters. They check the
cross-service trace, the resource attributes on all three signals, the metrics, the log trace
context and the chaos switches. CI also validates the collector and Prometheus configs with the
same image versions Compose uses.
