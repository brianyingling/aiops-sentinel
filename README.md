# AIOps Sentinel — starter blueprint

A runnable foundation for the first vertical slice: tenant-scoped application registry,
incident/evidence APIs, PostgreSQL, Prometheus, OpenTelemetry Collector, and a
human-gated LangGraph investigation skeleton.

## Quick start

1. Copy `.env.example` to `.env` and change `POSTGRES_PASSWORD` and `APP_SECRET`.
2. Run `docker compose up --build`.
3. Open:
   - API docs: http://localhost:8000/docs
   - Prometheus: http://localhost:9090
4. Create an application:

```bash
curl -X POST http://localhost:8000/api/v1/applications \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-ID: demo-tenant' \
  -d '{"name":"demo-api","environment":"development"}'
```

The `X-Tenant-ID` header is a **local-development placeholder only**. Replace it with
a tenant identity derived from a validated JWT/OIDC token or scoped ingestion key
before exposing this service to users.

## What is included

- FastAPI API with application, incident, evidence and approval endpoints.
- SQLAlchemy models and PostgreSQL schema bootstrap.
- Tenant scoping in application queries (starter guard, not a complete security boundary).
- Docker Compose for API, PostgreSQL, Prometheus, and OpenTelemetry Collector.
- Example OpenTelemetry Collector pipeline.
- LangGraph workflow skeleton that investigates, plans, and pauses for approval.
- A deterministic remediation allowlist. No arbitrary shell execution.

## Project layout

- `backend/app/api/` — FastAPI routers; handlers delegate to services.
- `backend/app/services/` — one service per domain; all database access happens here.
- `backend/app/database/` — engine/session, SQLAlchemy models, `schema.sql`.
- `backend/app/tenants/` — tenant identity and request context.
- `backend/app/intelligence/` — LangGraph investigation workflow skeleton.
- `infrastructure/observability/` — Prometheus and OpenTelemetry Collector config.

See "Current layout and deviations" in `docs/AIOps_Sentinel_Roadmap_Updated.md` for how
this maps to the target repository structure.

## Important limitations before production

This is a scaffold, not a production-ready SaaS. Before production:
- Implement OIDC/JWT validation, organization membership RBAC, and scoped API keys.
- Enforce PostgreSQL row-level security and tenant-aware foreign keys.
- Add migrations (Alembic), rate limits, quotas, audit event immutability, retention,
  secret redaction, and per-tenant data isolation tests.
- Replace the development tenant header.
- Configure durable LangGraph checkpointing and resume approval through an authenticated
  endpoint. The included graph is intentionally minimal.
- Add authentication to Prometheus and restrict its network exposure.
- Add tests, tracing, structured logging, backups, and deployment hardening.

## API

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

Approval currently records a decision only. It deliberately does not execute a real
remediation. Connect a versioned runbook executor only after authorization, policy
validation, idempotency, preconditions, and audit controls are implemented.
