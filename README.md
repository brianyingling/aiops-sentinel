# AIOps Sentinel — starter blueprint

A runnable foundation for the first vertical slice: tenant-scoped application registry,
incident/evidence APIs, PostgreSQL, an observability stack (OpenTelemetry Collector,
Prometheus, Loki, Tempo, Grafana), and a
human-gated LangGraph investigation skeleton.

## Quick start

1. Copy `.env.example` to `.env` and change `POSTGRES_PASSWORD`, `APP_SECRET` and
   `GRAFANA_ADMIN_PASSWORD`.
2. Run `docker compose up --build`. The API container applies database migrations
   (`alembic upgrade head`) before starting.
3. Open:
   - API docs: http://localhost:8000/docs
   - Prometheus: http://localhost:9090
   - Grafana: http://localhost:3000 (user `admin`, password `GRAFANA_ADMIN_PASSWORD`); opens on the
     Service overview dashboard. Loki (:3100) and Tempo (:3200) are on `127.0.0.1` for direct queries.
   - Sample app: http://localhost:8081/healthz (`checkout-api`) and http://localhost:8082/healthz (`inventory-api`)
4. Create an organization (you become its owner), a project in it, then an application:

```bash
H='X-User-ID: dev-alice'
ORG_ID=$(curl -s -X POST http://localhost:8000/api/v1/organizations -H "$H" \
  -H 'Content-Type: application/json' -d '{"name":"Demo Org"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')

PROJECT_ID=$(curl -s -X POST http://localhost:8000/api/v1/projects -H "$H" -H "X-Organization-ID: $ORG_ID" \
  -H 'Content-Type: application/json' -d '{"name":"Storefront"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')

curl -X POST http://localhost:8000/api/v1/applications -H "$H" -H "X-Organization-ID: $ORG_ID" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"demo-api\",\"environment\":\"development\",\"project_id\":\"$PROJECT_ID\"}"
```

Or skip this and use the [seed data](#development-seed-data).

Identity is a **local-development placeholder only**. The API trusts the `X-User-ID`
header and creates a user the first time it sees one. `X-Organization-ID` picks which of
that user's organizations a request acts in, and is checked against their memberships.
Replace `get_authenticated_subject` in `backend/app/tenants/identity.py` with verified
OIDC/JWT validation before exposing this service to users.

### Development seed data

For known, reusable ids, seed the dev database (safe to re-run; it only creates missing rows):

```bash
docker compose exec api python -m app.dev.seed
```

It refuses to run unless `APP_ENV=development`. The Compose stack sets that by default, and
the app itself defaults to `production`. If it reports `APP_ENV is 'production'`, your `api`
container predates the setting: recreate it with `docker compose up -d` and seed again.

For a step-by-step walkthrough of exercising the API with this data (curl commands for reads,
writes, tenant isolation, remediation decisions and error cases), see
[`docs/api/manual-testing.md`](docs/api/manual-testing.md).

| What | Id / `X-User-ID` |
|---|---|
| Demo Org (`X-Organization-ID`) | `00000000-0000-4000-8000-000000000001` |
| Other Org (`X-Organization-ID`) | `00000000-0000-4000-8000-000000000002` |
| Demo Org members, one per role | `dev-owner`, `dev-admin`, `dev-engineer`, `dev-viewer`, `dev-approver` |
| Owner of Other Org, for cross-tenant checks | `dev-outsider` |
| Project `Storefront` (Demo Org) | `00000000-0000-4000-8000-000000000011` |
| Application `checkout-api` (in Storefront) | `00000000-0000-4000-8000-000000000101` |
| Services of `checkout-api` | `checkout-api` `…000111`, `checkout-worker` `…000112` (sends no telemetry), `inventory-api` `…000113` |
| Incident on `checkout-api` | `00000000-0000-4000-8000-000000000201` |
| Pending remediation, to approve as `dev-approver` | `00000000-0000-4000-8000-000000000301` |
| Pending remediation, to approve as `dev-owner` | `00000000-0000-4000-8000-000000000302` |
| Pending remediation, to reject | `00000000-0000-4000-8000-000000000303` |

```bash
DEMO=00000000-0000-4000-8000-000000000001
curl http://localhost:8000/api/v1/applications -H 'X-User-ID: dev-viewer' -H "X-Organization-ID: $DEMO"
curl http://localhost:8000/api/v1/applications -H 'X-User-ID: dev-outsider' -H "X-Organization-ID: $DEMO"   # 404
```

Each seeded user has a different role, and roles are enforced: for example, `dev-viewer` gets
`403` creating anything, and only `dev-approver` and `dev-owner` can decide remediations. See
[`docs/architecture/permissions.md`](docs/architecture/permissions.md) for the full table.
Re-running the seed doesn't reset rows you've changed (e.g. an approved remediation); to start
over, run `docker compose down -v`, then `up` and seed again.

## What is included

- FastAPI API with organization, application, incident, evidence and approval endpoints.
- SQLAlchemy models and Alembic migrations.
- Organizations, users and role-bearing memberships; every query is scoped to the caller's
  organization (starter guard, not a complete security boundary), and the database rejects
  cross-tenant links.
- Role-based permissions (owner, admin, engineer, approver, viewer) enforced in the service
  layer; see [`docs/architecture/permissions.md`](docs/architecture/permissions.md).
- Docker Compose for API, PostgreSQL, the observability stack and the sample app.
- An instrumented sample workload (`sample_apps/checkout/`): `checkout-api` calling
  `inventory-api`, with traces, metrics and JSON logs over OTLP and runtime chaos switches.
  The collector sends metrics to Prometheus, logs to Loki and traces to Tempo, and drops any
  sender-supplied `tenant*` attributes. Grafana is provisioned with all three data sources
  (logs and traces link to each other) and a Service overview dashboard: rate, errors,
  p50/p95/p99, dependency latency, CPU, memory, logs and error traces for one service. How to
  read it: [`docs/observability/grafana.md`](docs/observability/grafana.md). See [`docs/observability/sample-app-telemetry.md`](docs/observability/sample-app-telemetry.md).
- Deterministic detection (no LLM): a `detector` service evaluates error-rate, p95-latency,
  traffic-drop, missing-heartbeat and dependency-failure rules against Prometheus every minute
  and opens and resolves alerts. `GET /api/v1/alerts` lists them, each with links to its
  dashboard, query and traces in Grafana. Thresholds can be changed, and rules turned off, per
  service (`PUT .../services/{id}/detection`). How to watch and tune it:
  [`docs/observability/detection.md`](docs/observability/detection.md).
- LangGraph workflow skeleton that investigates, plans, and pauses for approval.
- A deterministic remediation allowlist. No arbitrary shell execution.

## Database migrations

Schema changes go through Alembic (`backend/migrations/`). From `backend/`:

```bash
alembic revision --autogenerate -m "add projects"   # after changing app/database/models.py; review the file
alembic upgrade head                                 # apply (uses DATABASE_URL)
alembic downgrade -1                                 # roll back one revision
alembic check                                        # fails if models and migrations disagree (CI runs this)
```

Reset your local Postgres volume with `docker compose down -v` if it predates migrations
(tables made by `create_all`), or if it holds data from before revision `0002`. That
revision refuses to run over the old free-form tenant ids.

## Project layout

- `backend/app/api/` — FastAPI routers; handlers delegate to services.
- `backend/app/services/` — one service per domain; all database access happens here.
- `backend/app/database/` — engine/session and SQLAlchemy models.
- `backend/migrations/` — Alembic environment and revisions.
- `backend/app/tenants/` — tenant identity and request context.
- `backend/app/intelligence/` — LangGraph investigation workflow skeleton.
- `infrastructure/observability/` — Collector, Prometheus, Loki and Tempo config; Grafana
  provisioning and dashboards in `grafana/`.
- `sample_apps/checkout/` — instrumented sample workload (separate from the backend; own tests).

See "Current layout and deviations" in `docs/AIOps_Sentinel_Roadmap_Updated.md` for how
this maps to the target repository structure.

## Important limitations before production

This is a scaffold, not a production-ready SaaS. Before production:
- Implement OIDC/JWT validation, organization membership RBAC, and scoped API keys.
- Enforce PostgreSQL row-level security and tenant-aware foreign keys.
- Add rate limits, quotas, audit event immutability, retention,
  secret redaction, and per-tenant data isolation tests.
- Replace the development identity headers.
- Configure durable LangGraph checkpointing and resume approval through an authenticated
  endpoint. The included graph is intentionally minimal.
- Add authentication to Prometheus, Loki and Tempo and restrict their network exposure.
- Separate tenants in Loki and Tempo (`X-Scope-OrgID`), set by the ingestion gateway from the
  sender's credential. Today both run single-tenant.
- Match detection to telemetry by the ingestion tenant. Today the detector finds a service's
  metrics by service name and environment only, so two organizations that register the same
  name in the same environment alert on each other's metrics.
- Add tests, tracing, structured logging, backups, and deployment hardening.

## API

- `POST /api/v1/organizations` (caller becomes owner)
- `GET /api/v1/organizations` (caller's organizations and role in each)
- `GET /api/v1/members`, `POST /api/v1/members`, `PATCH /api/v1/members/{user_id}`, `DELETE /api/v1/members/{user_id}`
- `POST /api/v1/projects`, `GET /api/v1/projects`, `GET /api/v1/projects/{project_id}`
- `POST /api/v1/applications` (requires `project_id`; `environment` is `production` (default), `staging` or `development`)
- `GET /api/v1/applications` (optional `?project_id=` filter)
- `GET /api/v1/applications/{application_id}`
- `POST /api/v1/applications/{application_id}/services`, `GET /api/v1/applications/{application_id}/services`
- `POST /api/v1/incidents`
- `GET /api/v1/incidents`
- `GET /api/v1/incidents/{incident_id}`
- `POST /api/v1/incidents/{incident_id}/evidence`
- `POST /api/v1/remediations/{action_id}/approve`
- `POST /api/v1/remediations/{action_id}/reject`
- `GET /healthz`

List endpoints are paginated with `limit` (1–100, default 50) and `offset` (default 0), and
return `{"items": [...], "total": N, "limit": 50, "offset": 0}`.

Every error has the same shape. `code` is stable (`unauthorized`, `not_found`, `conflict`,
`validation_error`, …), and `details` appears only on validation errors:

```json
{"error": {"code": "not_found", "message": "Application not found"}}
```

Approval currently records a decision only. It deliberately does not execute a real
remediation. Connect a versioned runbook executor only after authorization, policy
validation, idempotency, preconditions, and audit controls are implemented.
