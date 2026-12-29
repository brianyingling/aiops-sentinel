# Sample app telemetry: generate, break and inspect it

The sample app in `sample_apps/checkout/` stands in for a customer workload. `checkout-api`
calls `inventory-api` over HTTP, and both send traces, metrics and logs over OTLP to the
OpenTelemetry Collector. The collector sends metrics to Prometheus, logs to Loki and traces to
Tempo, and Grafana shows all three.

The design and decisions are in
[`architecture/step-3-instrumented-sample-api.md`](../architecture/step-3-instrumented-sample-api.md)
(the sample app) and
[`architecture/step-4-observability-backends.md`](../architecture/step-4-observability-backends.md)
(the backends and dashboards).

For a Grafana walkthrough (signing in, a scripted failure scenario, what each dashboard panel
means and how to tell failure modes apart), see [`grafana.md`](grafana.md).

```text
load.py ──▶ checkout-api :8081 ──HTTP──▶ inventory-api :8082
               │                            │
               └────────── OTLP ────────────┴──▶ otel-collector ──▶ Prometheus :9090 (metrics)
                                                               ├──▶ Loki :3100 (logs)
                                                               └──▶ Tempo :3200 (traces)
                                                                       ▲
                                              Grafana :3000 ───────────┘ (queries all three)
```

## 1. Start the stack

Grafana needs an admin password. If your `.env` predates Step 4, add one (any value; it is
only for your local Grafana), otherwise every `docker compose` command stops with
`set GRAFANA_ADMIN_PASSWORD in .env`:

```bash
echo 'GRAFANA_ADMIN_PASSWORD=pick-a-local-password' >> .env
```

```bash
docker compose up -d --build
curl -s localhost:8081/healthz    # {"status":"ok","service":"checkout-api"}
curl -s localhost:8082/healthz    # {"status":"ok","service":"inventory-api"}
```

Both ports bind to `127.0.0.1` only, because they also expose the chaos switches.

`docker compose up -d --build` also starts Loki, Tempo and Grafana, and restarts the
collector and Prometheus if their configs changed. Loki, Tempo and Grafana bind to `127.0.0.1`
too. Loki reports ready about 15 seconds after it starts:

```bash
curl -s localhost:3100/ready    # ready
curl -s localhost:3200/ready    # ready
curl -s localhost:3000/api/health
```

All three keep 72 hours of data, in the `loki-data`, `tempo-data` and `prometheus-data`
volumes. `docker compose down -v` deletes them.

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

## 4. The Service overview dashboard

Open http://localhost:3000 and sign in as `admin` with your `GRAFANA_ADMIN_PASSWORD`. The home
page is the **Service overview** dashboard (also under **Dashboards → AIOps Sentinel**). Pick an
**Environment** and a **Service** at the top, and a time window at the top right. Every panel
is filtered to that one service:

| Row | Panels |
|---|---|
| Requests | Request rate by route and status; error rate (5xx share); p50 / p95 / p99 latency; checkout outcomes (checkout-api only) |
| Dependencies | Latency and errors of the service's outgoing calls (checkout-api → inventory-api; empty for inventory-api, which calls nothing) |
| Resources | CPU (cores used, by user/system mode) and resident memory, per instance |
| Logs and traces | The service's log records; recent traces with an error span |

The dashboard is provisioned read-only from
`infrastructure/observability/grafana/dashboards/service-overview.json`. To change it, edit a
copy in the UI, export the JSON (**Export → Export as JSON**), save it over that file and
commit it. CI checks that every panel uses a provisioned data source and is filtered by
`$service` and `$env`.

## 5. Break things on purpose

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

On the dashboard (with **Service** = `checkout-api`), the inventory latency shows up within
about 30 seconds in both **Latency** and **Dependency latency**, and inventory failures show up
in **Error rate**, **Dependency errors** and **Checkout outcomes** (`failed / inventory`).

## 6. Follow a request from its logs to its trace

Each service writes **JSON log lines** to stdout. Every line carries the service identity, and
lines written during a request also carry `trace_id` and `span_id`:

```bash
docker compose logs inventory-api --tail 3
# {"timestamp": "...", "level": "INFO", "logger": "checkout_app.inventory-api", "message": "stock reserved",
#  "service.name": "inventory-api", "service.version": "0.1.0", "deployment.environment": "development",
#  "trace_id": "b153b3316cfa9cdf5a29537367288b8e", "span_id": "161442dddfd70e02", "sku": "sku-123", "quantity": 5}
```

The same records go over OTLP to Loki, and the spans go to Tempo.

**In Grafana** (with some checkout failures switched on, as in section 5):

1. On the dashboard's **Logs** panel, or in **Explore → Loki** with
   `{service_name="checkout-api"} |= "checkout failed"`, expand a line. Its fields include
   `trace_id`, with a **View trace** link.
2. **View trace** opens the trace in Tempo: `POST /checkout` (Server, checkout-api) → `POST`
   (Client, the call to inventory) → `POST /reserve` (Server, inventory-api).
3. On a span, **Logs for this span** goes back to Loki, filtered to that service and trace id.
   **Related metrics** opens the service's request rate and p95 latency.
4. **Recent error traces** on the dashboard (or **Explore → Tempo**, TraceQL
   `{ resource.service.name = "checkout-api" && status = error }`) lists failing traces directly.

**From the command line**, against the same APIs Grafana uses:

```bash
# Logs: Loki labels are service_name and deployment_environment. trace_id, span_id and the
# log's own fields are structured metadata, filterable with `| field="value"`.
curl -s -G localhost:3100/loki/api/v1/query_range \
  --data-urlencode 'query={service_name="checkout-api"} |= "checkout failed"' --data-urlencode limit=3

# Traces: search with TraceQL, then fetch one trace by id
curl -s -G localhost:3200/api/search \
  --data-urlencode 'q={ resource.service.name = "checkout-api" && status = error }' --data-urlencode limit=3
curl -s localhost:3200/api/v2/traces/<trace_id>
```

Tempo's search results drop leading zeros from trace ids (`2fcd…` for Loki's `02fcd…`). Fetching a
trace works with either form.

## 7. Tenant attributes are dropped

Telemetry is untrusted: a sender must not choose its own tenant. The collector deletes every
attribute whose key starts with `tenant` (case-insensitive), at the resource, scope, span,
span event, data point and log record levels, before anything is exported. To see it, send a
forged span:

```bash
# 4318 (OTLP/HTTP) is published by Compose
NOW=$(date +%s)000000000
curl -s -X POST localhost:4318/v1/traces -H 'Content-Type: application/json' -d '{"resourceSpans":[{
  "resource":{"attributes":[{"key":"service.name","value":{"stringValue":"forged"}},{"key":"tenant.id","value":{"stringValue":"evil"}}]},
  "scopeSpans":[{"scope":{"name":"x"},"spans":[{"traceId":"5b8efff798038103d269b633813fc60c","spanId":"eee19b7ec3c1b174",
  "name":"forged-span","kind":1,"startTimeUnixNano":"'$NOW'","endTimeUnixNano":"'$NOW'",
  "attributes":[{"key":"Tenant_ID","value":{"stringValue":"evil"}},{"key":"keep.me","value":{"stringValue":"yes"}}]}]}]}]}'
sleep 10
curl -s localhost:3200/api/v2/traces/5b8efff798038103d269b633813fc60c | grep -oE '"key":"[^"]+"'
# service.name and keep.me appear; tenant.id and Tenant_ID are gone.
```

Logs are filtered the same way before they reach Loki, and metrics before Prometheus.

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
context, the process CPU and memory metrics and the chaos switches. CI also validates the
collector, Prometheus, Loki and Tempo configs with the same image versions Compose uses, and
runs `infrastructure/observability/grafana/check_dashboards.py` on the dashboards.
