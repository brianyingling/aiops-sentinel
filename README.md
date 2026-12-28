# AIOps Sentinel — starter blueprint

A runnable foundation for the first vertical slice: tenant-scoped application registry,
incident/evidence APIs, PostgreSQL, Prometheus, OpenTelemetry Collector, and a
human-gated LangGraph investigation skeleton.

## Quick start

1. Copy `.env.example` to `.env` and change `POSTGRES_PASSWORD` and `APP_SECRET`.
2. Run `docker compose up --build`. The API container applies database migrations
   (`alembic upgrade head`) before starting.
3. Open:
   - API docs: http://localhost:8000/docs
   - Prometheus: http://localhost:9090
4. Create an organization (you become its owner), then an application inside it:

```bash
ORG_ID=$(curl -s -X POST http://localhost:8000/api/v1/organizations \
  -H 'Content-Type: application/json' -H 'X-User-ID: dev-alice' \
  -d '{"name":"Demo Org"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')

curl -X POST http://localhost:8000/api/v1/applications \
  -H 'Content-Type: application/json' \
  -H 'X-User-ID: dev-alice' -H "X-Organization-ID: $ORG_ID" \
  -d '{"name":"demo-api","environment":"development"}'
```

Identity is a **local-development placeholder only**. The API trusts the `X-User-ID`
header and creates a user the first time it sees one. `X-Organization-ID` picks which of
that user's organizations a request acts in, and is checked against their memberships.
Replace `get_authenticated_subject` in `backend/app/tenants/identity.py` with verified
OIDC/JWT validation before exposing this service to users.

## What is included

- FastAPI API with organization, application, incident, evidence and approval endpoints.
- SQLAlchemy models and Alembic migrations.
- Organizations, users and role-bearing memberships; every query is scoped to the caller's
  organization (starter guard, not a complete security boundary).
- Docker Compose for API, PostgreSQL, Prometheus, and OpenTelemetry Collector.
- Example OpenTelemetry Collector pipeline.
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
- `infrastructure/observability/` — Prometheus and OpenTelemetry Collector config.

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
- Add authentication to Prometheus and restrict its network exposure.
- Add tests, tracing, structured logging, backups, and deployment hardening.

## API

- `POST /api/v1/organizations` (caller becomes owner)
- `GET /api/v1/organizations` (caller's organizations and role in each)
- `POST /api/v1/applications`
- `GET /api/v1/applications`
- `GET /api/v1/applications/{application_id}`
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
