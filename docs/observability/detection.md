# Detection: watch the detector open and resolve alerts

The `detector` service (Step 5) checks every registered service against Prometheus once a
minute and opens and resolves alerts. It is deterministic code, never the LLM. The rules and
their thresholds are in
[`architecture/step-5-deterministic-detection.md`](../architecture/step-5-deterministic-detection.md).

There is no alerts API yet (Step 5, part 3), so this guide reads alerts straight from Postgres.

## 1. Start it

From the repo root:

```bash
docker compose up -d --build                 # --build: the backend image gained a dependency
docker compose exec api python -m app.dev.seed   # registers inventory-api as well
```

The seed registers three services in Demo Org's `checkout-api` application: `checkout-api` and
`inventory-api`, which the sample app runs, and `checkout-worker`, which sends no telemetry. A
service that has never reported is shown as "never seen", not alerted on.

Follow the detector:

```bash
docker compose logs -f detector
```

Each cycle logs one line, about 20 seconds past the minute, for the minute that just ended:

```text
INFO sentinel.detector cycle {"evaluated_at": "2027-01-01T15:12:00+00:00", "services": 3, "transitions": [], "errors": []}
```

`transitions` lists every alert that fired, updated, was held or resolved in that cycle.
`errors` lists rules it couldn't evaluate (for example, Prometheus down). A rule it couldn't
evaluate changes nothing: an outage of Prometheus never resolves an alert or raises a heartbeat
alert.

If the first cycle after `up` logs a database error, the API hadn't finished its migrations
yet. The next cycle retries.

## 2. Look at the alerts

Through the API, as any member of the organization (the seed's `dev-alice` here):

```bash
H=(-H 'X-User-ID: dev-alice' -H 'X-Organization-ID: 00000000-0000-4000-8000-000000000001')
curl -s "http://localhost:8000/api/v1/alerts?state=firing" "${H[@]}" | python3 -m json.tool
curl -s "http://localhost:8000/api/v1/alerts/<alert id>" "${H[@]}" | python3 -m json.tool
```

`GET /api/v1/alerts` is paginated (`limit`, `offset`), newest first, and filters by `state`
(`firing`, `resolved`), `application_id`, `service_id` and `rule`. Each alert carries the
`summary` sentence, the worst `observed_value`, the `threshold`, the `window_seconds` and the
exact PromQL in `query`. `GET /api/v1/alerts/{id}` adds `evidence`: the numbers and data
points the decision was based on.

Every alert also has `links`, all over the same range: from 15 minutes before it started to
when it resolved, or now while it is firing.

| Link | Opens |
|---|---|
| `dashboard` | The Service overview dashboard for that service and environment |
| `explore` | The alert's PromQL in Grafana Explore |
| `prometheus` | The same PromQL in the Prometheus UI |
| `traces` | A Tempo search for example requests: server errors (`error_rate`), requests slower than the threshold (`latency_p95`), or failed calls to the dependency (`dependency_failure`). `null` for `missing_heartbeat` and `traffic_drop`, which have no failing requests to show |

The links use `GRAFANA_PUBLIC_URL` and `PROMETHEUS_PUBLIC_URL` (defaults
`http://localhost:3000` and `http://localhost:9090`), the addresses your browser uses. Set them
in `.env` if you reach Grafana or Prometheus elsewhere.

Or straight from the database:

```bash
docker compose exec postgres psql -U sentinel -d sentinel -c "
  select s.name as service, a.rule, a.dependency, a.state, a.severity,
         a.started_at, a.resolved_at, a.data_missing_since, round(a.observed_value::numeric, 3) as value
  from alerts a join services s on s.id = a.service_id
  order by a.started_at desc limit 20"
```

(Use your `POSTGRES_USER` and `POSTGRES_DB` if you changed them in `.env`.)

## 3. Cause failures and watch them

Send steady traffic in one terminal (see [`grafana.md`](grafana.md), section 2):

```bash
python3 sample_apps/checkout/load.py --rps 5
```

Then, in another terminal, try the scenarios below. Reset chaos afterwards with
`curl -s -X POST localhost:8082/chaos -H 'Content-Type: application/json' -d '{}'`.

| Do this | Alerts | Fired after (measured) |
|---|---|---|
| Inventory fails 30%: `curl -s -X POST localhost:8082/chaos -H 'Content-Type: application/json' -d '{"error_rate": 0.3}'` | `error_rate` on `inventory-api` and on `checkout-api` (which answers 502), and `dependency_failure` on `checkout-api` with dependency `inventory-api` | 2–4 min |
| Inventory slow: `-d '{"latency_ms": 800}'` | `latency_p95` on both services | about 3 min |
| Stop inventory: `docker compose stop inventory-api` | `missing_heartbeat` (critical) and `traffic_drop` on `inventory-api`, and `error_rate` (critical) on `checkout-api` | 2–5 min |
| Stop the load script, after at least 30 minutes of traffic | `traffic_drop` on `checkout-api`, and on `inventory-api`, whose only traffic comes from checkout | about 6–7 min |

Stopping inventory gives no `dependency_failure`: calls that can't connect aren't recorded by
the sample app's HTTP instrumentation at all, so there is nothing to count. Checkout's
`error_rate` and inventory's `missing_heartbeat` report it instead. One failure raising several
alerts is expected for now; grouping them into one incident is Step 6.

How long it takes:

- **Firing** needs 2 consecutive breaching cycles, once the rule's window shows the problem:
  with 30% errors, the 5-minute error-rate window crosses 5% within the first minute, so the
  alert comes 2–3 minutes after you inject the failure.
- **`missing_heartbeat`** is the slowest, about 4–5 minutes: the collector keeps serving a
  silent series for 1 minute, the rule waits for 2 minutes of silence, then needs 2 breaching
  cycles.
- **An alert shows its worst reading.** The value, summary, evidence and severity are those of
  the worst breach while it fired, so after a 30% error spike it still says 30% and critical.
- **Resolving** needs 3 consecutive clear cycles, after the bad minutes have left the
  5-minute window. Expect about 7 minutes after you remove the failure.
- **`traffic_drop`** compares the last 10 minutes with the median of the hour before, and
  needs at least 30 minutes of that hour. It isn't judged until then.

## 4. Alerts that stay open while data is missing

Most rules need a minimum volume to judge (20 requests or calls in their window). When traffic
collapses during an incident, a firing alert is **held**, not resolved: its
`data_missing_since` column is set, and the alert only resolves on real clear evaluations once
traffic returns. So if you stop the load script and the chaos at the same time, the alerts stay
firing until you send traffic again. This is deliberate: an outage shouldn't look like a
recovery.

## 5. Change a service's thresholds

Each service can override the rules' defaults or turn rules off. Owners, admins and engineers
can change the settings (`manage_resources`); every member can read them. With the seed's ids:

```bash
H=(-H 'X-User-ID: dev-alice' -H 'X-Organization-ID: 00000000-0000-4000-8000-000000000001')
URL=http://localhost:8000/api/v1/applications/00000000-0000-4000-8000-000000000101/services/00000000-0000-4000-8000-000000000111/detection

curl -s "$URL" "${H[@]}" | python3 -m json.tool      # effective values, defaults, overrides

# checkout-api: alert on p95 only above 1 s, and on errors above 10% in a 10-minute window.
curl -s -X PUT "$URL" "${H[@]}" -H 'Content-Type: application/json' -d '{
  "latency_p95": {"threshold_seconds": 1.0},
  "error_rate": {"threshold": 0.10, "window_seconds": 600}
}' | python3 -m json.tool

# Back to the defaults.
curl -s -X PUT "$URL" "${H[@]}" -H 'Content-Type: application/json' -d '{}'
```

(Check the service id with `GET /api/v1/applications/<id>/services`. The seed's ids are in
the README.)

- **`PUT` replaces all the settings.** A rule or parameter left out goes back to its default,
  so read with `GET`, change what you need and send it back.
- **Only overrides are stored.** A parameter you never set follows the default, including when
  the default changes in a later release.
- **Turn a rule off** with `{"traffic_drop": {"enabled": false}}`, e.g. for a batch worker with
  no steady traffic. At the next cycle, its firing alerts for that service resolve, with
  "Resolved because the rule was disabled for this service." at the end of the summary. When
  you turn it back on it starts counting from zero.
- **Changes apply at the next cycle**, within a minute. A new threshold doesn't reset the
  breach and clear counts.
- **Validation** rejects (422, nothing changes) unknown rules or parameters, ratios outside
  0–1, windows that aren't whole minutes or are longer than an hour (6 hours for the
  traffic-drop baseline), `recent_seconds` not shorter than `baseline_seconds`, and
  `lookback_seconds` not longer than `timeout_seconds`.

| Rule | Parameters |
|---|---|
| `error_rate` | `threshold` (0.05), `min_requests` (20), `window_seconds` (300), `critical_multiplier` (4) |
| `latency_p95` | `threshold_seconds` (0.5), `min_requests` (20), `window_seconds` (300) |
| `traffic_drop` | `drop_ratio` (0.5), `recent_seconds` (600), `baseline_seconds` (3600), `min_baseline_rps` (0.1) |
| `missing_heartbeat` | `timeout_seconds` (120), `lookback_seconds` (600) |
| `dependency_failure` | `threshold` (0.1), `min_calls` (20), `window_seconds` (300) |

If a stored override stops validating after an upgrade, the detector uses that rule's defaults
and logs `stored settings are invalid` in each cycle's `errors` until you fix it with a `PUT`.

## 6. Troubleshooting

- **No alerts, and `"services": 0`:** the seed hasn't run in this database. Run it.
- **`"services": 3` but nothing fires:** check that the sample app is sending metrics. In
  Prometheus, `http_server_request_duration_seconds_count{service_name="checkout-api"}` should
  have data. Check that the registered application's environment (`development` for the seed)
  matches `deployment_environment` on the series.
- **`errors` mention Prometheus:** `docker compose ps prometheus`; the detector reaches it at
  `http://prometheus:9090` (`PROMETHEUS_URL`).
- **Heartbeat alerts take about 5 minutes:** expected, see section 3. The collector forgets a
  silent series after `metric_expiration` (1 minute) in
  `infrastructure/observability/otel-collector.yml`, and the rule's timeout is 2 minutes.
- **Cycles are late or skipped in the log:** the Docker VM was paused (for example, the Mac
  slept). Each cycle judges the latest finished minute and never counts one twice, so alerts
  are only delayed.
- **Tenancy caveat:** telemetry carries no tenant yet, so two organizations that register the
  same service name in the same environment both alert on that service's metrics. Fine for the
  local stack; fixed by the ingestion gateway later.
