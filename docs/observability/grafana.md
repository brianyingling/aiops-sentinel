# Grafana: send traffic, view it and read it

This guide covers the local Grafana that `docker compose up` starts at http://localhost:3000:

- how to sign in;
- how to send traffic to the sample app (`checkout-api` → `inventory-api`) and inject failures;
- what each panel of the **Service overview** dashboard shows, and what healthy and broken look
  like;
- how to go from a failing log line to its trace, and back.

The command-line version of the same material (PromQL, the Loki and Tempo APIs, the tenant
checks) is in [`sample-app-telemetry.md`](sample-app-telemetry.md). The design is in
[`architecture/step-4-observability-backends.md`](../architecture/step-4-observability-backends.md).

## 1. Sign in

Grafana has no default password. You pick one, and Compose passes it to Grafana:

```bash
openssl rand -base64 18                                         # or make one up
echo 'GRAFANA_ADMIN_PASSWORD=<your password>' >> .env           # .env is gitignored
docker compose up -d --build
```

Open http://localhost:3000 and sign in as **`admin`** with that password. Grafana opens on the
Service overview dashboard, which is also under **Dashboards → AIOps Sentinel**.

Grafana stores the password the first time it starts, in the `grafana-data` volume. Changing
`.env` later has no effect. To change it, reset it in the container, then update `.env` so it
still matches:

```bash
docker compose exec grafana grafana cli admin reset-admin-password <new password>
```

Grafana, Loki and Tempo bind to `127.0.0.1` only, so they are not reachable from other machines.

## 2. Send traffic

The services only produce telemetry when they receive requests. `sample_apps/checkout/load.py`
sends checkouts to `checkout-api`, each of which calls `inventory-api`. Run it from the repo
root:

```bash
python3 sample_apps/checkout/load.py                         # 5 requests/s until Ctrl-C
python3 sample_apps/checkout/load.py --rps 8 --duration 300  # 8 requests/s for 5 minutes
```

It needs only `httpx` (`pip install httpx`). Without that, run it inside the container:
`docker compose exec checkout-api python load.py --url http://localhost:8000`.
Every 5 seconds it prints a tally of status codes, e.g. `{'200': 935}`.

The script sends one request at a time. When requests are slow, it can't reach the rate you
asked for. With 300 ms of injected latency, `--rps 8` delivers about 3 requests per second, so
**Request rate** drops while latency is high. That comes from the load generator, not from the
service.

### Inject failures

While traffic is flowing, change each service's behaviour at runtime with `POST /chaos`.
`checkout-api` is on port 8081 and `inventory-api` on 8082:

- `latency_ms` (0–30000) adds a delay to every business request.
- `error_rate` (0–1) makes that fraction of business requests fail with a 500.
- Fields you leave out reset to 0, so `{}` turns chaos off.

```bash
# Slow and unreliable inventory
curl -s -X POST localhost:8082/chaos -H 'Content-Type: application/json' -d '{"latency_ms": 300, "error_rate": 0.3}'
# Checkout itself fails 20% of requests
curl -s -X POST localhost:8081/chaos -H 'Content-Type: application/json' -d '{"error_rate": 0.2}'
# Back to normal
curl -s -X POST localhost:8081/chaos -H 'Content-Type: application/json' -d '{}'
curl -s -X POST localhost:8082/chaos -H 'Content-Type: application/json' -d '{}'
# Current settings
curl -s localhost:8081/chaos; curl -s localhost:8082/chaos
```

### A scripted scenario

This runs four 2-minute phases (normal, inventory failing, checkout failing, normal), so one
dashboard view shows every failure mode next to a healthy baseline. It turns chaos off when it
finishes or when you press Ctrl-C:

```bash
chaos() { curl -s -X POST localhost:$1/chaos -H 'Content-Type: application/json' -d "$2"; echo; }
load() { python3 sample_apps/checkout/load.py --rps 8 --duration 120 | tail -1; }
(
  trap 'chaos 8081 "{}"; chaos 8082 "{}"' EXIT
  trap 'exit 130' INT TERM
  echo "$(date +%T) normal";            load
  echo "$(date +%T) inventory failing"; chaos 8082 '{"latency_ms": 300, "error_rate": 0.3}'; load
  echo "$(date +%T) checkout failing";  chaos 8082 '{}'; chaos 8081 '{"error_rate": 0.2}'; load
  echo "$(date +%T) normal";            chaos 8081 '{}'; load
)
```

A sample run, as counted by the script:

| Phase | checkout-api responses |
|---|---|
| Normal | 935 × 200 |
| Inventory slow (300 ms) and failing 30% | 255 × 200, 126 × 502 |
| Checkout failing 20% | 733 × 200, 182 × 500 |
| Normal | 920 × 200 |

Afterwards, set the time range to **Last 15 minutes** to see the whole run.

## 3. Find your way around the dashboard

At the top of the dashboard:

- **Environment** and **Service** select what every panel shows: one service in one
  environment. Use `development` and `checkout-api` to start.
- The **time picker** (top right) sets the window, e.g. *Last 15 minutes*. Drag across any
  graph to zoom into that period. Every panel follows.
- The dashboard **refreshes every 10 seconds**. New data appears **about 20–30 seconds** after
  the request: the app exports every 10 s and Prometheus scrapes every 15 s. Logs and traces
  arrive within a few seconds.
- Hover over a graph to see the values at that moment, in every panel at once (shared
  crosshair). Click a legend entry to show only that series.
- Hover over a panel title and open its menu (**⋮ → Explore**) to see and edit the query
  behind it.

The dashboard is read-only, because it is loaded from
`infrastructure/observability/grafana/dashboards/service-overview.json`. To change it, see
[section 6](#6-change-the-dashboard).

## 4. Read the panels

### Requests

| Panel | What it shows | Healthy | Unhealthy |
|---|---|---|---|
| **Request rate** | Requests per second, one line per route and status code (e.g. `/checkout 200`) | One flat line, `/checkout 200`, near the rate you send | Lines appear for `500` or `502`; the `200` line drops |
| **Error rate (5xx)** | Share of requests answered with a 5xx status, 0–100% | 0% | Any sustained value. In the scenario: about 33% during inventory failures, about 20% during checkout failures |
| **Latency p50 / p95 / p99** | Server-side request duration. p95 = 95% of requests were faster than this | A few milliseconds, lines close together | Lines rise together when everything is slow. A p99 far above p50 means a slow minority |
| **Checkout outcomes** | Orders per second by `outcome / reason` (checkout-api only) | Only `confirmed / none` | `failed / inventory`: inventory failed or timed out. `failed / injected`: checkout's own chaos |

### Dependencies

These show the calls the selected service *makes*. Only `checkout-api` makes any (to
`inventory-api`), so these panels are empty for `inventory-api`.

| Panel | What it shows | How to read it |
|---|---|---|
| **Dependency latency p50 / p95** | Duration of checkout's calls to inventory, from checkout's side | If this rises together with checkout's own latency, inventory is the cause |
| **Dependency errors** | Failed calls per second, by error type (`500`, a timeout or a connection error) | Non-zero means the dependency is failing, not checkout's own code |

### Resources

| Panel | What it shows | How to read it |
|---|---|---|
| **CPU** | CPU cores used by the process (1 = one full core), split into `user` and `system`, per instance | The sample app is tiny, so expect a few hundredths of a core |
| **Memory (RSS)** | Resident memory per instance | Flat is normal. Steady growth under constant load suggests a leak |

Each line is labelled with the instance id, which changes every time a container restarts. After
a restart you'll see one line end and a new one begin.

### Logs and traces

- **Logs**: the service's log records, newest first. Failures are logged at error level,
  e.g. `checkout failed: inventory unavailable`.
- **Recent error traces**: up to 20 traces in the window that contain an error span from the
  selected service.

### Telling the failure modes apart

With **Service** = `checkout-api`:

| You see | Likely cause | Confirm by |
|---|---|---|
| Latency up, **Dependency latency** up by the same amount, no errors | Inventory is slow | Switch **Service** to `inventory-api`: its own latency is up |
| 502s, **Dependency errors** non-zero, outcomes `failed / inventory` | Inventory is failing or timing out (checkout turns those into 502) | `inventory-api` shows its own 500s; `checkout failed: inventory unavailable` in the logs |
| 500s, **Dependency errors** zero, outcomes `failed / injected` | Checkout itself is failing | Error traces stop at checkout: no inventory span |
| Request rate drops, nothing else changes | Less traffic is arriving | Check the load generator, e.g. its tally |

Detection is deterministic, without AI (roadmap Step 5). These dashboards are for people
investigating an issue.

## 5. From a log line to its trace, and back

1. Set **Service** = `checkout-api` during a period with failures.
2. In **Logs**, click a `checkout failed: ...` line to expand it. Its fields include `trace_id`,
   `span_id` and the request's details (`sku`, `quantity`, `cause`).
3. Next to `trace_id`, click **View trace**. Tempo opens in a split view with the whole request:
   - `POST /checkout`: the request arriving at checkout-api (Server);
   - `POST`: checkout's call to inventory (Client);
   - `POST /reserve`: inventory handling it (Server), when the call reached inventory.

   Failed spans are marked red. Click a span to see its attributes, e.g.
   `http.response.status_code` and `app.error.code` (`injected_failure`,
   `inventory_unavailable`).
4. From a span, the **logs** link goes back to Loki filtered to that service and trace. The
   **metrics** links (**Request rate**, **p95 latency**) open that service's metrics around the
   time of the span.

You can also start from **Recent error traces**: click a trace id to open it.

To query freely, use **Explore** (compass icon in the left menu):

| Data source | Example query | Shows |
|---|---|---|
| Loki | `{service_name="checkout-api"} \|= "checkout failed"` | Failure log lines |
| Loki | `{service_name="checkout-api"} \| trace_id="<id>"` | Every log line of one request |
| Loki | `sum by (detected_level) (count_over_time({service_name="checkout-api"}[1m]))` | Log volume by level |
| Tempo | `{ resource.service.name = "checkout-api" && status = error }` (TraceQL) | Error traces |
| Tempo | `{ resource.service.name = "inventory-api" && duration > 200ms }` | Slow inventory requests |
| Prometheus | Any PromQL from [`sample-app-telemetry.md`](sample-app-telemetry.md#3-query-metrics-in-prometheus) | Metrics |

Loki labels are `service_name` and `deployment_environment`. Everything else on a log line
(`trace_id`, `sku`, `cause`, ...) is metadata you filter with `| name="value"`.

## 6. Change the dashboard

Edits made in the UI can't be saved over the provisioned dashboard. To change it:

1. On the dashboard, choose **Edit** (or **Save as** to work on a copy), make your changes.
2. **Export → Export as JSON**, then save the JSON over
   `infrastructure/observability/grafana/dashboards/service-overview.json`.
3. Keep the panels on the provisioned data sources (`prometheus`, `loki`, `tempo`) and filter
   every query by `$service` and `$env`. Then run the same check CI runs:
   `python infrastructure/observability/grafana/check_dashboards.py` (needs PyYAML).
4. Grafana reloads dashboards from disk; refresh the browser to see the change.

## 7. Troubleshooting

| Symptom | Fix |
|---|---|
| `docker compose` stops with `set GRAFANA_ADMIN_PASSWORD in .env` | Add the password to `.env` ([section 1](#1-sign-in)) |
| Login fails with the password from `.env` | Grafana kept the password from its first start. Reset it ([section 1](#1-sign-in)) |
| **Environment** / **Service** lists are empty | No metrics yet. Send traffic, wait about 30 s, reload the page |
| Every panel says *No data* | Check the time range covers the traffic. Check `docker compose ps` shows prometheus, loki, tempo and otel-collector running |
| Dependency panels empty | Expected for `inventory-api`, which calls nothing |
| Metrics show but **Logs** or **Recent error traces** is empty | Loki takes about 15 s after start to accept data: `curl -s localhost:3100/ready`. Error traces exist only while chaos is on |
| `/chaos` returns 404 | Chaos is only enabled in the Compose stack (`CHAOS_ENABLED=true`) |
| Request rate is lower than `--rps` | Requests are slow. The load script sends one at a time ([section 2](#2-send-traffic)) |
