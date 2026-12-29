# Step 4 plan: connect observability backends

Status: **implemented.** How to use it: [`observability/sample-app-telemetry.md`](../observability/sample-app-telemetry.md). See "Implementation notes" at the end for where the build differs from this plan. This is the plan for roadmap Step 4 in
[`AIOps_Sentinel_Roadmap_Updated.md`](../AIOps_Sentinel_Roadmap_Updated.md), the second step of
the "Local Observability Vertical Slice" milestone. It builds on the sample workload from
[Step 3](step-3-instrumented-sample-api.md).

## Goal

From the roadmap:

> - Prometheus for metrics.
> - Loki for logs.
> - Tempo for traces.
> - OpenTelemetry Collector as the receiver/processor.
> - Dashboards for request rate, errors, p50/p95/p99 latency, dependency latency, CPU, and
>   memory.
>
> **Acceptance:** users can inspect metrics, logs, and traces for one application and time
> window.

After Step 3, metrics are queryable in Prometheus, but logs and traces exist only in the
collector's `debug` output. Step 4 stores all three signals in queryable backends and puts them
behind one UI, so Steps 5–7 (detection, incidents, AI investigation) have real telemetry
backends to read evidence from.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Logs backend | Loki, receiving **OTLP directly** from the collector (`otlphttp` exporter to Loki's `/otlp` endpoint) | Loki 3.x accepts OTLP natively. No Loki-specific exporter is needed, and the resource attributes (`service.name`, `deployment.environment`) become labels. |
| Traces backend | Tempo, receiving OTLP from the collector | The collector already speaks OTLP. Tempo is the trace store the roadmap names. |
| UI | Grafana, with data sources and dashboards **provisioned from files** in the repo | Reproducible: `docker compose up` gives the same UI every time, and dashboard changes are reviewed as code. |
| CPU and memory | Add OpenTelemetry **process metrics** to the sample app (`opentelemetry-instrumentation-system-metrics`, process metrics only) | These series carry the same `service_name` / `deployment_environment` labels as the HTTP metrics, so one dashboard filter covers everything. cAdvisor would need its own label mapping and is unreliable on Docker Desktop for Mac. |
| Tenancy in Loki and Tempo | **Single tenant** for now (`auth_enabled: false` in Loki; Tempo multitenancy off) | Both support per-tenant data via `X-Scope-OrgID`, but that value must come from an authenticated ingestion credential, which doesn't exist until the ingestion gateway. Setting it from telemetry would break the Step 3 rule. |
| Storage | Local filesystem volumes with short retention (e.g. 72h) | Enough for a development stack; object storage belongs to deployment work. |
| Exposure | Loki, Tempo and Grafana published on `127.0.0.1` only; Grafana admin password from `.env` | Matches how Step 3 publishes the sample apps. No default credentials in the repo. |

## Scope

### 1. Loki and Tempo in Compose

- Add `loki` and `tempo` services, with config files in `infrastructure/observability/`
  (`loki.yml`, `tempo.yml`) next to the existing collector and Prometheus configs, and a named
  volume each.
- Pin image tags, as Compose already does for Prometheus and the collector, and keep the CI
  validation jobs on the same tags.
- Readiness checks (`/ready`) so dependent services start in order.

### 2. Collector pipelines

- **Logs:** `debug` → `otlphttp/loki`.
- **Traces:** `debug` → `otlp/tempo`.
- **Metrics:** unchanged (`prometheus` exporter, scraped by Prometheus).
- `transform/drop_tenant_attributes` stays in **every** pipeline, before any exporter.
- The `debug` exporter is dropped from the pipelines (or kept at `basic` verbosity) once the
  backends receive the data, so the collector log stays readable.

### 3. Sample app: process metrics

- Enable process CPU and memory metrics in `checkout_app/telemetry.py`, using the app's own
  `MeterProvider` (no globals, matching the Step 3 setup).
- Extend the telemetry tests to check the process metrics carry the three resource attributes.
- The exact metric names depend on the instrumentation version; confirm them during the build and
  record them in the telemetry guide.

### 4. Grafana

- Add a `grafana` service with provisioning files under
  `infrastructure/observability/grafana/` (data sources and dashboards).
- **Data sources** with fixed UIDs, so dashboards can reference them:
  - Prometheus (`http://prometheus:9090`).
  - Loki, with a derived field that turns a log's `trace_id` into a link to Tempo.
  - Tempo, with trace-to-logs (filter Loki by `service_name` and trace id) and trace-to-metrics
    links.
- Anonymous access off; the admin password comes from a new `GRAFANA_ADMIN_PASSWORD` in
  `.env.example`.

### 5. "Service overview" dashboard

Variables for `deployment_environment` and `service_name`, so a user picks one application and
a time window. Panels:

| Panel | Source |
|---|---|
| Request rate (by route and status) | `http_server_request_duration_seconds_count` |
| Error rate (5xx share) | same, filtered on `http_response_status_code` |
| p50 / p95 / p99 latency | `histogram_quantile` over `http_server_request_duration_seconds_bucket` |
| Dependency latency and errors | `http_client_request_duration_seconds_*` (checkout → inventory) |
| Checkout outcomes | `checkout_orders_total` by `outcome` / `reason` |
| CPU and memory | the process metrics from section 3 |
| Logs | Loki, filtered by the selected service |
| Recent error traces | Tempo search for the selected service with error status |

The dashboard is JSON in the repo, provisioned read-only. Edits in the UI are exported and
committed, not saved in Grafana's database.

### 6. Tests, CI and docs

- **CI:**
  - Validate `loki.yml` and `tempo.yml` with each image's config check where one exists.
    Otherwise start the container and wait for `/ready`.
  - Keep the existing collector `validate` and `promtool check config` jobs.
  - A small check on the dashboard and data-source files: the JSON parses, every panel uses a
    provisioned data-source UID, and the expected variables exist.
- **End-to-end check during the build:** run the traffic script, turn on chaos, and confirm each
  dashboard panel shows data and the log ↔ trace links work.
- **Docs:** extend `docs/observability/sample-app-telemetry.md` with a Grafana walkthrough. Open
  the dashboard, pick `checkout-api`, inject failures, then follow a failing request from its log
  line to its trace in Tempo. Update the README (URLs and ports), CLAUDE.md and the roadmap
  status.

## Out of scope (later steps)

- Per-tenant data separation in Loki and Tempo, and the ingestion gateway that binds a credential
  to a tenant.
- Alerting rules and detection (Step 5); incident correlation (Step 6).
- Sentinel's backend querying Loki, Tempo or Prometheus as evidence tools (Step 7).
- Exemplars, Tempo's metrics generator and service graphs. Useful, but not needed for the
  acceptance criteria.
- Object storage, high availability and production retention.
- Instrumenting the Sentinel API itself.

## Done when

- `docker compose up` also starts Loki, Tempo and Grafana, all healthy.
- With the traffic script running:
  - the Service overview dashboard shows rate, errors, p50/p95/p99, dependency latency, CPU and
    memory for a selected service and time window;
  - logs for that service are searchable in Loki, and a log line links to its trace;
  - traces are searchable in Tempo, show spans from both services under one trace id, and link
    back to their logs.
- Turning on chaos visibly changes the error and latency panels.
- No `tenant*` attribute from the sender reaches Loki, Tempo or Prometheus.

## Implementation notes

The plan mostly held. These details were settled during the build:

- **Versions:** Loki 3.7.11, Tempo 3.1.2 and Grafana 13.4.1, pinned in Compose and in CI.
  Tempo 3 dropped the `ingester` and `compactor` blocks. Monolithic mode needs no Kafka, and
  retention is `backend_worker.compaction.block_retention`. Prometheus also keeps 72h now, on a
  `prometheus-data` volume.
- **No readiness checks in Compose.** The Loki and Tempo images have no shell, so Compose can't
  run a healthcheck inside them. The collector's exporters retry until the backends are up.
  Both still serve `/ready` for manual checks.
- **Process metrics are written in the app** (`checkout_app/process_metrics.py`, using psutil)
  rather than taken from `opentelemetry-instrumentation-system-metrics`. That package's
  instrumentor is a process-wide singleton, so it would attach to only the first meter provider
  and break the two-services-in-one-process tests. The metrics keep the semantic-convention
  names: `process.cpu.time` (by `cpu.mode`), `process.memory.usage` and
  `process.memory.virtual`. In Prometheus they are `process_cpu_time_seconds_total`,
  `process_memory_usage_bytes` and `process_memory_virtual_bytes`.
- **Loki labels:** Loki's default OTLP label list includes `service.instance.id`, which changes
  on every restart. The list is set to `service.name` and `deployment.environment` only. Instance
  id, `trace_id`, `span_id` and log attributes are structured metadata.
- **Trace-to-logs:** Tempo's search API drops leading zeros from trace ids, while Loki stores all
  32 hex digits. The link query therefore matches `trace_id=~"0*<id>"`. Fetching a trace from
  Tempo works with either form.
- **Dashboard check:** `infrastructure/observability/grafana/check_dashboards.py` runs in CI. It
  also requires every query to be filtered by `$service` and `$env`, so no panel can silently
  show other services' data.
- **New required secret:** Compose refuses to start without `GRAFANA_ADMIN_PASSWORD` in `.env`.
- **Verified end to end** in a separate Compose project:
  - Every dashboard query returns data for `checkout-api`, through Grafana's query API as well as
    the backends directly. For `inventory-api`, the dependency and checkout-outcome panels are
    empty, which is correct.
  - Chaos shows in latency (about 200ms added), error rate and dependency errors.
  - One trace in Tempo holds the three spans from both services, and the matching log lines in
    Loki carry its trace id.
  - Forged `tenant*` attributes in spans, logs and resources didn't reach Tempo or Loki;
    `keep.me` did.
  - Not verified: the click-through links in the Grafana UI. These run in the browser, so only
    the queries behind them were tested.
