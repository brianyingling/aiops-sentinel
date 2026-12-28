# Step 3 plan: instrument a sample web API

Status: **implemented.** How to run it: [`observability/sample-app-telemetry.md`](../observability/sample-app-telemetry.md). See "Implementation notes" at the end for where the build differs from this plan. This is the plan for roadmap Step 3 in
[`AIOps_Sentinel_Roadmap_Updated.md`](../AIOps_Sentinel_Roadmap_Updated.md), the first step of the
"Local Observability Vertical Slice" milestone.

## Goal

From the roadmap:

> Build a small FastAPI service with a health endpoint, business endpoint, dependency call, and
> switches to simulate slow responses and failures. Add OpenTelemetry metrics, traces, and
> structured logs. Use resource attributes such as `service.name`, `service.version`, and
> `deployment.environment`.
>
> **Acceptance:** sample requests generate queryable metrics, logs, and traces with consistent
> service identity.

Steps 1–2 built the registry, which records *what* runs. Step 3 produces *telemetry* from
something running, which Steps 4–6 (backends, detection, incidents) build on.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Dependency call | A second HTTP service, `inventory-api`, called by `checkout-api` | Traces show a real call between services. A slow in-process call would be simpler but shows no service-to-service span. |
| Metrics backend | Add a Prometheus exporter to the collector **in this step** | Meets "queryable" for metrics now. Logs and traces stay in the collector's debug output until Step 4 adds Loki and Tempo. |
| Location | `sample_apps/checkout/`, separate from `backend/` | It stands in for a *customer's* workload, so it shares no code with Sentinel. `sample_apps/` is in the roadmap's suggested structure. |
| Instrumentation style | Explicit OpenTelemetry SDK setup in code, not the `opentelemetry-instrument` wrapper | Easier to read and test, and it shows clearly where the resource attributes come from. |

## Scope

### 1. Sample app (`sample_apps/checkout/`)

One image, run as two Compose services:

- **`checkout-api`**
  - `GET /healthz`
  - `POST /checkout`, the business endpoint. Each checkout calls `inventory-api` over HTTP to
    reserve stock.
- **`inventory-api`**
  - `GET /healthz`
  - `POST /reserve`, the dependency.

`checkout-api` matches the service name the dev seed already registers for the `checkout-api`
application. That's the first link between the registry and incoming telemetry.

### 2. Failure switches

A local-only `POST /chaos` endpoint on each service sets, at runtime:

- `latency_ms`: extra delay added to business requests.
- `error_rate`: fraction of business requests (0–1) that fail with a 500.

No restart is needed, so failures can be switched on and off while traffic is flowing. Steps 5–6
need this to trigger detection and incidents on demand. The endpoint is for local development
only and must never be exposed.

### 3. OpenTelemetry instrumentation

- **Traces:** automatic instrumentation for FastAPI (incoming) and httpx (the outgoing call to
  `inventory-api`), so one checkout produces a single trace across both services.
- **Metrics:** HTTP request rate, errors and latency (from instrumentation), plus a business
  counter for checkouts by outcome.
- **Structured logs:** JSON lines, each carrying `trace_id` and `span_id`, so a log line links
  to its trace.
- **Resource attributes on all three signals**, so the service identity stays consistent:
  - `service.name`: `checkout-api` or `inventory-api`
  - `service.version`: from the image or app version
  - `deployment.environment`: one of `production`, `staging` or `development`, the same values
    Step 2 validates for applications
- **Delivery:** OTLP to the existing OpenTelemetry Collector (`otel-collector:4317`).

### 4. Collector and Prometheus

- Add a `prometheus` exporter to the collector's metrics pipeline, and have Prometheus scrape
  the collector.
- **Fix an existing bug:** `infrastructure/observability/prometheus.yml` scrapes
  `api:8000/metrics`, but the Sentinel API has no `/metrics` endpoint, so that target has always
  failed. Replace it with the collector scrape.
- Logs and traces keep going to the `debug` exporter (visible in `docker compose logs
  otel-collector`) until Step 4.

### 5. Tenant safety

The roadmap says: "Never trust a tenant ID supplied in arbitrary telemetry attributes. The
ingestion gateway binds the authenticated credential to the tenant."

- The collector **drops any `tenant*` attribute** arriving in telemetry (resource and record
  level), so nothing downstream can rely on a value the sender chose.
- Binding a credential to a tenant (scoped ingestion keys, the `api_keys` entity in the data
  model) belongs to the ingestion gateway, a later step. Step 3 doesn't invent tenant identity
  for telemetry.

### 6. Tests, traffic and docs

- **Tests** with in-memory OpenTelemetry exporters, checking:
  - a checkout produces spans in both services, sharing one trace id;
  - spans, metrics and logs carry the three resource attributes;
  - log lines include `trace_id` / `span_id`;
  - the chaos switches add latency and errors as configured.
- **CI** runs the sample app's lint and tests alongside the backend's.
- **Traffic script** (e.g. `sample_apps/checkout/load.py`) sends a steady stream of checkouts.
- **Docs:** a section in `docs/api/manual-testing.md` (or a sibling guide) on generating traffic,
  turning on chaos, querying metrics in Prometheus, and finding logs and traces in the collector
  output.

## Out of scope (later steps)

- Loki, Tempo and dashboards (Step 4).
- Detection rules and alerts (Step 5); incident correlation (Step 6).
- The ingestion gateway, scoped ingestion keys and tenant binding for telemetry.
- Instrumenting the Sentinel API itself.

## Done when

- `docker compose up` starts `checkout-api` and `inventory-api` alongside the existing stack.
- Running the traffic script produces:
  - **metrics** queryable in Prometheus (e.g. request rate and p95 latency per `service.name`);
  - **traces** in the collector output, with spans from both services under one trace id;
  - **logs** in the collector output, carrying the same trace id and service identity.
- Turning on chaos visibly raises latency and error rates in those metrics.
- No `tenant*` attribute from the sender survives the collector.

## Implementation notes

The plan held. These details were settled during the build:

- **Collector 0.167 rejects `resource_to_telemetry_conversion`.** The Prometheus exporter uses
  `resource_constant_labels.included` to copy `service.name`, `service.version` and
  `deployment.environment` onto series, as `service_name`, `service_version` and
  `deployment_environment`. The other resource attributes are still in `target_info`.
- **Tenant attributes are dropped with the `transform` processor** (`delete_matching_keys`,
  case-insensitive `^tenant`) at the resource, scope, span, span event, data point and log
  levels, in all three pipelines. This was checked end to end with forged spans and log records.
- **HTTP metrics use the stable semantic conventions** (`http.server.request.duration` and
  `http.client.request.duration`, in seconds), and `/healthz` and `/chaos` are excluded from them.
- **Business counter:** `checkout.orders` (Prometheus: `checkout_orders_total`) has `outcome`
  (`confirmed` or `failed`) and `reason` (`none`, `injected` or `inventory`) labels.
- **Error mapping:** an inventory failure (5xx, timeout or connection error) makes checkout
  return 502 `inventory_unavailable`. A chaos failure returns 500 `injected_failure`. The app's
  reason is recorded on the span as `app.error.code`, because the instrumentation already sets
  `error.type` to the status code.
- **Chaos routes** exist only when `CHAOS_ENABLED` is true. Compose sets it and publishes the
  sample ports on `127.0.0.1` only.
- **CI** has a `sample-checkout` job (lint, format, tests) and an `observability-config` job.
  That job validates the collector and Prometheus configs with the image tags Compose pins.
