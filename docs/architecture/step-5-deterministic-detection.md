# Step 5 plan: deterministic detection

Status: **in progress.** Parts 1 (alert model and rule engine), 2 (detection worker) and 3 (alerts API, links and per-service settings) are done; see "Progress" at the end. This is the plan for roadmap Step 5 in
[`AIOps_Sentinel_Roadmap_Updated.md`](../AIOps_Sentinel_Roadmap_Updated.md). It builds on the
telemetry from [Step 3](step-3-instrumented-sample-api.md) and the backends from
[Step 4](step-4-observability-backends.md).

## Goal

From the roadmap:

> Start with explainable rules: error rate threshold, p95 latency threshold, traffic drop,
> missing heartbeat, and dependency failure. Then add rolling median/MAD, time-of-day baselines,
> change-point detection, and anomaly scores.
>
> Do not begin with a complex ML model. Build a labeled test set and measure false positives.
>
> **Acceptance:** controlled failures produce scoped alerts with timestamps, affected services,
> and telemetry links.

Until now, Sentinel only *stores* what runs (the registry) and *shows* telemetry (Grafana).
Step 5 makes Sentinel *notice* when something is wrong. The alerts it produces are what Step 6
groups into incidents and what Step 7 investigates.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Where detection runs | A **detection worker inside Sentinel** (`backend/app/detection/`), run as its own Compose service from the backend image | Rules are product data: scoped to a tenant, tied to registered services, and stored with their alerts. Prometheus alerting rules would put detection outside Sentinel, in static files, and make the labeled test set and the baselines harder. |
| How rules evaluate | **Pure functions** over time series: `evaluate(rule, series, now) → Finding`. Prometheus is only the data source. | The same code runs live and against recorded fixtures, so false positives can be measured offline and in CI. |
| No AI in the path | Detection is ordinary deterministic code. It never calls the LLM. | Roadmap principle: detection keeps working when the AI provider is down. |
| Matching telemetry to the registry | A registered `Service` matches series with `service_name = service.name` and `deployment_environment = application.environment` | These are the identity labels Steps 3–4 put on every series. |
| Alert lifecycle | One open alert per (tenant, service, rule, dependency). It moves `firing` → `resolved`, with hysteresis: it fires after **2** consecutive breaching evaluations and resolves after **3** consecutive clear ones. | Repeat breaches update one alert instead of creating many. Hysteresis stops one noisy minute from firing or resolving an alert. Grouping alerts *across* rules and services is Step 6. |
| Thresholds | Defaults in code for this step, with per-service overrides stored in the database (part 3) | Gives sensible behaviour without configuration, while keeping thresholds as tenant data. |
| Statistical methods | After the threshold rules, in their own part, measured against the same labeled set | The roadmap's order. Baselines are only worth adding if they beat thresholds on the test set. |

## The rules

The worker evaluates every rule for every registered service **once a minute**, over a trailing
window (default 5 minutes). Every rule needs a minimum amount of traffic, so a handful of
requests can't fire it. All numbers below are defaults.

| Rule | Fires when | Source series |
|---|---|---|
| `error_rate` | 5xx share of requests > **5%**, with ≥ 20 requests in the window | `http_server_request_duration_seconds_count` by status |
| `latency_p95` | p95 server latency > **500 ms**, with ≥ 20 requests | `http_server_request_duration_seconds_bucket` |
| `traffic_drop` | Request rate over the last 10 min < **50%** of the median rate over the previous hour, which must itself be ≥ 0.1 req/s | `http_server_request_duration_seconds_count` |
| `missing_heartbeat` | No series from the service for **2 min**, after it has reported at least once | Any series carrying the service's labels (`target_info`) |
| `dependency_failure` | Failed outgoing calls to one dependency > **10%**, with ≥ 20 calls; one alert per dependency (`server_address`) | `http_client_request_duration_seconds_count` with `error_type` |

Notes:

- **Missing heartbeat only applies after first contact.** A registered service that has never
  sent telemetry (the dev seed's `checkout-worker`) shows as "never seen", not as a permanent
  alert. The worker records `last_seen_at` per service.
- **The collector must forget dead series quickly.** Its Prometheus exporter keeps serving a
  series for `metric_expiration` (default 5 min) after the last update, which would hide a dead
  service for 5 minutes. The build sets it to about 1 minute and checks a stopped container is
  detected within 3.
- **Severity:** `critical` for `missing_heartbeat`, and for `error_rate` above 4× its
  threshold; `warning` otherwise. The rule records why it chose the severity.

## Scope

The step is split into five parts, each its own PR.

### 1. Alert model and rule engine

- An `alerts` table, tenant-scoped with the usual composite foreign keys to `applications` and
  `services`:
  - `rule`, `dependency` (nullable), `severity`, `state` (`firing` / `resolved`)
  - `started_at`, `resolved_at`, `last_evaluated_at`
  - `observed_value`, `threshold`, `window_seconds`
  - `query`: the exact PromQL that produced the value
  - `evidence`: a small JSON snapshot of the data points the decision was based on, so the
    alert stays explainable after Prometheus' 72h retention, and so Step 7 can cite it
  - a partial unique index allowing one open alert per (tenant, service, rule, dependency)
- `Rule`, `Series` and `Finding` types, and the five rules as pure functions, unit-tested on
  synthetic series: each breaches, stays clear, respects its minimum volume and handles gaps.
- The hysteresis state machine, also pure and tested.

### 2. Detection worker

- `python -m app.detection.worker`, a new `detector` service in Compose using the backend image.
- Each cycle:
  1. list the registered services across organizations;
  2. run the range queries against Prometheus (`PROMETHEUS_URL`);
  3. evaluate the rules;
  4. open, update or resolve alerts.
- **Tenant handling:** the worker isn't a user request, so it gets a `SystemContext` for one
  tenant at a time. Only the worker process can build one, never a request. It carries the
  tenant and an actor of `system:detector`, and grants only the detection permissions (read the
  registry, write alerts). Every query stays filtered by that tenant.
- **Failure handling:** if Prometheus can't be reached or a query fails, the cycle records the
  error and changes no alert. In particular, it doesn't resolve alerts or fire heartbeats
  because the data is missing.
- The dev seed registers `inventory-api` as a second service of the demo application, so both
  sample services are monitored.

### 3. Alerts API and links

- `GET /api/v1/alerts` (filter by `state`, `application_id`, `service_id`, `rule`; paginated,
  newest first) and `GET /api/v1/alerts/{id}`, needing `READ`, so every role can see alerts.
- Per-service threshold overrides:
  - `GET` and `PUT /api/v1/applications/{id}/services/{service_id}/detection` (`MANAGE_RESOURCES`);
  - validated against each rule's parameter schema.
- The permissions doc table and `test_permissions.py` are updated together, and every new route
  gets an entry in `test_tenant_isolation.py`'s `CASES`.
- **Telemetry links** in each alert response, built from `GRAFANA_URL` and `PROMETHEUS_URL`:
  - the Service overview dashboard with `var-env`, `var-service` and the alert's time range
    (`from` = 15 min before it started, `to` = resolved or now);
  - the rule's PromQL in Grafana Explore, over the same range;
  - for `error_rate`, `latency_p95` and `dependency_failure`: a Tempo search for error or slow
    traces of that service in that range.

### 4. Labeled test set and false-positive report

- **Fixtures:** `backend/tests/detection/fixtures/`, Prometheus range-query results saved as
  JSON, each with labels saying which rule should fire, for which service, during which
  minutes.
- **Recorded from chaos scenarios:** a script runs a scenario against the local stack (the
  four-phase scenario from [`observability/grafana.md`](../observability/grafana.md), plus
  slow-only, low-traffic, stopped-container and quiet-baseline runs) and saves the data with its
  labels.
- **Replay:** the fixtures run through the same engine with the clock simulated. A report
  counts, per rule:
  - detections, misses and false positives;
  - time to detect and time to resolve.
- **CI** replays the fixtures. It fails if a labeled failure is missed, or if any quiet-baseline
  fixture fires anything. The report itself is printed, and its numbers are recorded in this
  plan's implementation notes.

### 5. Statistical baselines

- **Rolling median and MAD** (median absolute deviation) for latency and traffic:
  - a value is anomalous when it is more than *k* MADs from the trailing median;
  - this replaces or complements the fixed thresholds, whichever does better on the test set.
- **Time-of-day baselines:** compare a value with the same time on previous days. This needs
  days of history, so it is tested on synthetic multi-day fixtures.
- **Change-point detection** (CUSUM) for sustained shifts that stay under the thresholds.
- **Anomaly score:** each finding gets a score, in MADs or CUSUM units, presented as "how
  unusual", never as a probability.
- Kept only where the labeled set shows fewer false positives or earlier detection than the
  thresholds, with the comparison recorded.

## Tenancy caveat

Telemetry still carries no tenant. The ingestion gateway that binds a credential to a tenant
comes later. Until then, the worker finds a service's metrics by name and environment, so **two
organizations that register the same service name in the same environment would see each
other's metrics** in their alerts. This is acceptable for the local stack, where one
organization owns the sample services. It must be fixed, by matching on the ingestion tenant,
before real tenants share a deployment. The README's production limitations will list it.

## Out of scope (later steps)

- Correlating alerts into incidents, deduplicating across services, and timelines (Step 6).
- Notifications (email, Slack, webhooks) and on-call routing.
- Log-based and trace-based rules; this step is metrics only.
- AI investigation of alerts (Step 7).
- ML models beyond the simple statistics above.
- The ingestion gateway and tenant binding for telemetry.

## Done when

- With the stack running and the dev seed loaded, these controlled failures produce one alert
  each, firing within about 3 minutes, on the right service, with a timestamp and working links
  to the dashboard and the triggering query:
  - inventory `error_rate` 0.3: `dependency_failure` on checkout-api (dependency
    `inventory-api`) and `error_rate` on both services;
  - inventory `latency_ms` 800: `latency_p95` on both;
  - stopping inventory-api's container: `missing_heartbeat` on inventory-api, within about 5
    minutes (collector expiry, the 2-minute timeout, then 2 breaches);
  - stopping the load script: `traffic_drop` on checkout-api.
- Each alert resolves on its own within a few minutes of the failure ending.
- `GET /api/v1/alerts` shows them to every role in the owning organization, and to no one
  else.
- The labeled replay runs in CI with no misses and no false positives on the quiet fixtures,
  and the per-rule report is recorded.

## Progress

### Part 1: alert model and rule engine (done)

- **Code:** `backend/app/detection/`:
  - `rules.py`: the five rules;
  - `series.py`: series types and shared arithmetic;
  - `hysteresis.py`: the fire/resolve state machine.
- **Schema:** the `alerts` table in migration `0005`.
- **Tests:** `tests/test_detection_rules.py`, `tests/test_detection_hysteresis.py` and
  `tests/test_alerts_model.py`, passing on SQLite and Postgres.

Settled during the build:

- **Rule interface:** every rule has `queries(sel) → {name: QuerySpec}` and
  `evaluate(data, now, sel, *, last_seen_at=None) → [Finding]`. The queries return per-minute
  values (`increase(...[1m])`, step 60s), and a rule only counts points inside its own window.
  So the worker can over-fetch, and gaps are simply missing points.
- **p95 is computed in Python** from the summed bucket increases, with the same interpolation as
  Prometheus' `histogram_quantile`. The alert's evidence then holds the bucket counts the number
  came from.
- **Heartbeat** uses `max(timestamp(target_info{...}))`, the time of the service's last sample,
  together with the `last_seen_at` the worker remembers. That covers the time after the series
  has left Prometheus' lookback.
- **INSUFFICIENT_DATA counts as clear** in the hysteresis. A firing alert whose evidence goes
  away (for example, traffic stops) resolves rather than firing forever, and the traffic and
  heartbeat rules report the stop itself.
- **`dependency` is `""`, not NULL,** when there is none, so the partial unique index
  `uq_alerts_one_firing` (state = firing) also prevents duplicates for rules without a
  dependency.
- **Alerts reference `(tenant_id, application_id, service_id)`** → `services`. The migration
  first adds `UNIQUE (tenant_id, application_id, id)` to `services`, which Postgres requires
  before the foreign key can exist.
- **Left for part 2:** where the hysteresis counters and `last_seen_at` are stored between
  cycles, so a worker restart doesn't reset them.


### Part 2: detection worker (done)

- **Code:**
  - `backend/app/detection/worker.py`: `python -m app.detection.worker`, the `detector` Compose
    service. `run_cycle` does one cycle against any telemetry source, and `Prometheus` is the
    real one.
  - `backend/app/services/detection.py`: `DetectionService`, which turns findings into tracks
    and alerts.
  - `SystemContext` in `backend/app/tenants/models.py`.
- **Schema:** migration `0006` adds `detection_tracks` and `alerts.data_missing_since`.
- **Tests:** `tests/test_detection_worker.py` drives whole cycles against a fake source that
  answers the rules' PromQL from a per-minute scenario. Every cycle uses a fresh session, so the
  tests also prove the state survives a restart.

Settled during the build:

- **Where the state lives:** `detection_tracks`, one row per (tenant, service, rule, dependency).
  It holds the hysteresis counters, the evaluation time they last advanced at and, for
  `missing_heartbeat`, `last_seen_at`. Whether a track is firing isn't stored: it is whether a
  firing alert exists, so the two can't disagree.
- **Missing data holds a firing alert.** Part 1 counted INSUFFICIENT_DATA as clear, so a
  collapse in traffic during an outage would resolve the very alerts describing it. Now the
  hysteresis has a `HOLD` transition: while an alert is firing, too little data adds neither a
  breach nor a clear, and the alert's `data_missing_since` is set. While nothing is firing,
  INSUFFICIENT_DATA still counts as clear, so sparse traffic never opens an alert. A
  dependency that disappears from the results altogether (no calls at all) is treated the same
  way.
- **`traffic_drop` is CLEAR, not INSUFFICIENT_DATA, when traffic flows but there is no usable
  baseline.** Otherwise a held traffic-drop alert would stay open for up to an hour after
  traffic returned, until the baseline hour refilled.
- **One count per minute.** Evaluation times are aligned to the minute and delayed 20 s
  (`DETECTION_DELAY_SECONDS`) so the minute has been exported and scraped. A track ignores an
  evaluation at or before the one it last advanced at. Found live: a restarted worker ran a
  cycle at once, judged the minute its predecessor had just judged, and fired an alert a cycle
  early.
- **Permissions:** the worker acts per tenant as `SystemContext.detector(tenant_id)`, with `read`
  plus the system-only `record_detections`. No role holds that permission, so no person can
  write alerts. `test_permissions.py` checks it against the doc. Listing the tenants that
  have services is the only cross-tenant read, and it returns ids only.
- **An alert shows its worst observation.** `started_at` is when the alert fired (the second
  breach). A later breach replaces the summary, value, evidence and severity only if it is at
  least as bad (lower is worse for `traffic_drop`, higher for the rest). Milder breaches and
  clears leave them. Found live: refreshing on every breach left a 30% error spike showing
  7.2% and "warning", the last breach on the way down.
- **`dependency_failure` can't see refused connections.** The httpx instrumentation records
  no client metric for a call that never connects. With inventory stopped, checkout's calls
  to it simply vanished from the metric. The caller's `error_rate` and the dependency's
  `missing_heartbeat` cover that case, so the rule stays as it is. The "Done when" list is
  adjusted below.
- **Failures:** a query error skips that rule for that service. An unreachable Prometheus ends
  the cycle. Either way nothing that rule owns changes. An unexpected error in one service is
  logged and rolled back, and the other services are still evaluated.
- **The collector** forgets a silent series after 1 minute (`metric_expiration`, default 5).
- **One worker per database.** Re-evaluating a minute is harmless, but two concurrent workers
  could race to open the same alert. The partial unique index would reject the second, and
  that service's cycle would roll back.

Verified live on the full Compose stack (a separate Compose project), with 5 requests/s from
`load.py`:

| Failure (start) | Alerts fired (cycle) | Resolved |
|---|---|---|
| Healthy traffic, 8 min | none | |
| Inventory `error_rate` 0.3 (15:14) | `error_rate` on both services (15:16), `dependency_failure` checkout → `inventory-api` (15:18) | 15:26–15:27 |
| Detector restarted mid-incident (15:16:48) | no change: the minute it re-judged was ignored | |
| Inventory `latency_ms` 800 (15:28) | `latency_p95` on both (15:31) | 15:40 |
| `inventory-api` stopped (15:46:47) | checkout `error_rate`, critical (15:49); inventory `missing_heartbeat`, critical, and `traffic_drop` (15:51) | heartbeat 15:55, after restart at 15:51:49; the rest 15:59 |
| Load stopped (15:59:50) | `traffic_drop` on checkout-api (16:06) and inventory-api (16:07) | |

No alert fired outside the failures, and none fired twice for one failure. The recovery
phases were 8 minutes, so every alert resolved before the next failure started. A second run on the worst-observation fix: a
5-minute inventory `error_rate` 0.3 spike left checkout's and inventory's `error_rate` alerts
resolved at their peaks (28% and 27%) and critical. Resuming the load resolved both
`traffic_drop` alerts after about 8 minutes.

### Part 3a: alerts API and links (done)

Part 3 is split in two: 3a reads alerts, 3b adds the per-service threshold overrides.

- **Code:** `api/alerts.py`, `services/alert.py` (`AlertService`, read-only; `READ`, so every
  role) and `detection/links.py` (pure link builder).
- **Routes:** `GET /api/v1/alerts` (filters `state`, `application_id`, `service_id`, `rule`;
  paginated) and `GET /api/v1/alerts/{id}`, which adds `evidence`. Both are in
  `test_tenant_isolation.py`'s `CASES`; "list alerts" is in `test_permissions.py`. No new
  permission, so the permissions table is unchanged.
- **Order:** `started_at desc, id desc`. Alerts have no `created_at`: one is created when it
  fires.
- **Filters on unknown ids return an empty page**, not 404: they reveal nothing, and there is
  no parent to look up for `rule` or `state`.
- **Links use new settings**, `GRAFANA_PUBLIC_URL` and `PROMETHEUS_PUBLIC_URL`, because
  `PROMETHEUS_URL` is the in-cluster address (`http://prometheus:9090`) the worker queries and a
  browser can't open. The plan named `GRAFANA_URL` and `PROMETHEUS_URL`.
- **Links:** `dashboard`, `explore` (the alert's PromQL), `prometheus` (the same in the
  Prometheus UI, an addition to the plan) and `traces` (TraceQL in Explore; `null` for
  `missing_heartbeat` and `traffic_drop`). The range is 15 minutes before `started_at` to
  `resolved_at` or now, and never shorter than 15 minutes.
- **Trace queries:** `error_rate` searches the service's server spans with error status,
  `latency_p95` server spans slower than the threshold, and `dependency_failure` the service's
  client spans to `server.address = <dependency>` with error status. Checked: Tempo accepts all
  three, and the sample app's client span carries `server.address` and error status on a 500.
- **Not verified:** opening the Grafana links in a browser.

### Part 3b: per-service detection settings (done)

- **Code:** `detection/settings.py` (pure: one Pydantic model per rule, and `rules_for`, which
  applies a service's stored settings to the base rules), `services/detection_settings.py`
  (the API side), `DetectionService.rule_settings()` and `disable()` (the worker side).
- **Schema:** migration `0007` adds `detection_settings`, one row per (tenant, service, rule):
  `enabled`, `params` (overrides only), `updated_at`, `updated_by`. Composite tenant FK to
  `services`; rule check constraint tested in `tests/test_detection_settings.py`.
- **Routes:** `GET` (`read`) and `PUT` (`manage_resources`)
  `/api/v1/applications/{id}/services/{service_id}/detection`. The plan had `manage_resources`
  for both; reading is `read`, like every other view of the organization. Both are in the
  isolation `CASES` and the permission actions.
- **`PUT` replaces** every rule's settings; `{}` resets. Every rule gets a row, so the last
  change's author is kept after a reset. `GET` shows `enabled`, `effective`, `defaults` and
  `overrides` per rule.
- **Editable parameters** are every rule parameter except `latency_p95.quantile` (the rule is
  p95 by name). Bounds: ratios in (0, 1); windows whole minutes, 1–60 min (traffic-drop
  baseline 10 min–6 h); checks between parameters run on the effective values
  (`recent_seconds < baseline_seconds`, `lookback_seconds > timeout_seconds`).
- **`enabled`** (an addition to the plan): a disabled rule isn't queried or evaluated, and at
  the next cycle its firing alerts resolve, with the summary saying so, and its counters reset.
  Otherwise nothing would ever resolve them.
- **The worker** loads a tenant's settings in one query per cycle. New values apply at the
  next cycle without resetting the hysteresis counts. A stored override that no longer
  validates falls back to that rule's defaults and is reported in the cycle's `errors`.
