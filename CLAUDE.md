# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

AIOps Sentinel is an early-stage, multi-tenant SaaS that monitors applications, detects incidents, investigates causes and proposes human-approved remediations. Today it is a **development scaffold**: a FastAPI backend with a tenant-scoped application registry, incident, evidence and approval endpoints, and a minimal LangGraph workflow, plus PostgreSQL, an observability stack (OpenTelemetry Collector, Prometheus, Loki, Tempo, Grafana) and an instrumented sample workload (`sample_apps/checkout/`) run through Docker Compose.

`docs/AIOps_Sentinel_Roadmap_Updated.md` is the authoritative plan (`AIOps_Sentinel_Roadmap.md` is an older copy without the file-structure section). Work is tracked against its numbered steps in "Immediate next steps": Steps 1 (local environment), 2 (organizations, users, memberships, RBAC roles, Alembic, pagination, consistent errors), 3 (an instrumented sample API; plan in `docs/architecture/step-3-instrumented-sample-api.md`) and 4 (Loki, Tempo, Grafana dashboards; plan in `docs/architecture/step-4-observability-backends.md`) are done. Step 5 (deterministic detection) is in progress (parts 1, 2 and 3a done); plan in `docs/architecture/step-5-deterministic-detection.md`.

## Commands

All backend commands run from `backend/`. CI (`.github/workflows/ci.yml`) runs these on Python 3.12, with migrations and tests run against both SQLite and a Postgres 16 service, plus a gitleaks secret scan:

```bash
pip install -r requirements-dev.txt   # pytest, httpx, ruff on top of runtime deps
ruff check .                          # lint (E, F, I; line length 120)
ruff format --check .                 # CI fails on unformatted code; run `ruff format .` to fix
pytest -q                             # all tests
pytest tests/test_incidents.py::test_add_evidence -q   # a single test
TEST_DATABASE_URL=postgresql+psycopg://user:pw@localhost:5432/db pytest -q   # against Postgres (wipes that DB)
```

The sample app has its own lint and tests: from `sample_apps/checkout/`, `pip install -r requirements-dev.txt`, then `ruff check .`, `ruff format --check .` and `pytest -q`. CI also validates `infrastructure/observability/*.yml` with the collector, Prometheus, Loki and Tempo images that Compose pins, so keep those tags in step, and runs `python infrastructure/observability/grafana/check_dashboards.py` (needs PyYAML).

Full stack from the repo root: `cp .env.example .env` (change the secrets; Compose refuses to start without `GRAFANA_ADMIN_PASSWORD`), then `docker compose up --build`. The API is at :8000 (`/docs`, `/healthz`), Prometheus at :9090, Grafana at :3000 (user `admin`), Loki at :3100 and Tempo at :3200. The API container mounts `./backend` and runs uvicorn with `--reload`.

Dev seed: `docker compose exec api python -m app.dev.seed` (or `APP_ENV=development python -m app.dev.seed` from `backend/`) creates fixed-id dev data. The ids and users are listed in the README, and the constants live in `app/dev/seed.py`. `settings.app_env` defaults to `production` (fail closed); only the Compose stack sets `development`. Anything dev-only must check `app_env == "development"`. Seed tests monkeypatch it.

## Backend architecture

Requests pass through layers under `backend/app/`, and each layer has one job:

- **`api/`**: routers only. `api/__init__.py` mounts the domain routers under `/api/v1`; `health` is mounted at the root. A handler takes a `*ServiceDep` (plus `UserCtx` for organization-agnostic routes) and makes one service call. Handlers do no database work and raise no `HTTPException`.
- **`api/errors.py`**: registers the exception handlers that give every failure the shape `{"error": {"code", "message", "details"?}}`. That covers service errors, `HTTPException` (e.g. the 401 from tenant identity), routing 404/405, validation 422 (`details` carries only `loc`/`msg`/`type`) and unhandled 500s (generic message, logged). Codes are pinned in `ERROR_CODES` because they are API contract.
- **`api/pagination.py`**: list routes take `page: Pagination` (`limit` 1–100, default 50, and `offset`), call `service.list(page.limit, page.offset)`, which returns `(items, total)`, and respond with `Page[XOut]` from `schemas.py`. Services build the statement and call `BaseService._paginate`. Always order by `created_at.desc(), id.desc()` so pages are stable.
- **`api/deps.py`**: builds each service per request. Organization-scoped services get `(db, ctx: Context)`, and FastAPI resolves `Context` once per request. Exports `Annotated` aliases (`ApplicationServiceDep`, `MemberServiceDep`, …). A new service needs a factory and an alias here.
- **`services/`**: all database access and business rules. Organization-scoped services subclass **`TenantService(db, ctx)`**: they take the tenant from `self.ctx`/`self.tenant_id` (never from arguments), and **every public method starts with `self._require(Permission.X)`**, which raises `ForbiddenError` (403) when the caller's role lacks it. `OrganizationService` and `UserService` run before an organization is chosen and subclass plain `BaseService(db)`. Missing or conflicting resources raise `NotFoundError` / `ConflictError` (`services/errors.py`), which `api/errors.py` renders as 404 / 409. Services compose by passing their context on, e.g. `ApplicationService(self.db, self.ctx).get(...)`. Service components (`Service` model) are managed by `ApplicationService.create_service` / `list_services`. In `services/application.py`, `from __future__ import annotations` is required because the `list` method shadows the builtin in later annotations.
- **Permissions**: the role → permission table is `ROLE_PERMISSIONS` in `tenants/permissions.py`, documented in `docs/architecture/permissions.md`. `tests/test_permissions.py` parses that doc's table, fails if the code differs, and runs every role against every action through the API. Change code and doc together. `MemberService` adds two rules: only owners grant or touch the owner role, and an organization keeps at least one owner. The context types (`RequestContext`, `UserContext`) live in `tenants/models.py`, so services can import them without a cycle.
- **`tenants/`**: identity is a **local-development placeholder**. `identity.get_authenticated_subject` trusts the `X-User-ID` header (401 when missing) and is the *only* function to replace with OIDC/JWT validation. `context.get_user_context` provisions the user on first sight (`UserService.get_or_create`) and yields `UserCtx`, used by `/organizations`. `context.get_context` additionally reads `X-Organization-ID` (400 when missing), loads the caller's membership (404 for non-members, identical to an unknown org) and yields `Context` → `RequestContext(user_id, organization_id, role)`, with `tenant_id`/`actor` properties that services use.
- **Tenancy model**: `organizations` is the tenant boundary. Every tenant-scoped table's `tenant_id` is a foreign key to `organizations.id`, and `memberships` links `users` to organizations with a `Role` (owner/admin/engineer/viewer/approver, DB check constraint). Hierarchy: organization → `projects` → `applications` (required `project_id`) → `services`; applications → `incidents` → `evidence` / `remediation_actions`; services → `alerts`. `remediation_actions.approved_by` references `users.id`.
- **Enumerated columns**: `Role` and `Environment` (`production`/`staging`/`development`) are `StrEnum`s stored as `Enum(native_enum=False, create_constraint=True)`, i.e. a string column plus a DB check constraint (`ck_<table>_<enum name>`). Alembic autogenerate does **not** detect check-constraint changes on existing tables, so changing an enum's values needs a hand-written migration (see `0004`) and a test, since `alembic check` won't catch it.
- **Tenant-aware foreign keys**: parents have `UNIQUE (tenant_id, id)`, and children reference them with composite `(tenant_id, parent_id)` FKs (`_tenant_fk` in `models.py`), so the database rejects cross-tenant links even if a service check is missed. A new tenant-scoped child table must do the same; a new parent needs the unique pair. Services still check the parent first (`get(tenant_id, id)` → 404) so callers get a clean error rather than an IntegrityError.
- **`database/`**: `session.py` (engine, `Base` with a constraint naming convention, `get_db`) and `models.py` (all ORM models; string UUID ids, `tenant_id` on every table). The schema is owned by Alembic in `backend/migrations/`: any model change needs a revision (`alembic revision --autogenerate -m ...`, then review it). CI runs `alembic check` and a downgrade/upgrade round trip. The API container runs `alembic upgrade head` on start.
- **`detection/`** (Step 5; plan in `docs/architecture/step-5-deterministic-detection.md`): deterministic detection, never the LLM. `rules.py` holds the five threshold rules. Each declares its PromQL range queries (`queries(sel)`) and turns their results into `Finding`s (`evaluate(data, now, sel, *, last_seen_at=None)`) with status BREACH, CLEAR or INSUFFICIENT_DATA. `series.py` has the shared arithmetic, including a Prometheus-compatible `histogram_quantile`. `hysteresis.py` decides when breaches become alerts: fire after 2 consecutive breaches, resolve after 3 clear evaluations, with INSUFFICIENT_DATA counting as clear only while nothing is firing. All of it is pure (no I/O, no clock), so it runs the same live and on recorded fixtures. Keep it that way. A firing alert whose rule returns INSUFFICIENT_DATA is *held* (`Transition.HOLD`, `alerts.data_missing_since`), not resolved. `worker.py` (`python -m app.detection.worker`, the `detector` Compose service) runs a cycle a minute: per tenant, as `SystemContext.detector(tenant_id)`, it queries Prometheus (`PROMETHEUS_URL`), evaluates the rules and hands the findings to `services/detection.py`, which advances the hysteresis from `detection_tracks` and writes alerts. A Prometheus failure skips the affected rules and changes nothing. Tests drive `run_cycle` with a fake source (`tests/test_detection_worker.py`). Run one worker per database. `services/alert.py` serves `GET /api/v1/alerts` (read-only; only the worker writes alerts), with Grafana, Prometheus and Tempo links built by the pure `detection/links.py` from `GRAFANA_PUBLIC_URL`/`PROMETHEUS_PUBLIC_URL` (browser addresses, not the in-cluster `PROMETHEUS_URL`). Tests insert alerts with `insert_alert` from `tests/conftest.py`.
- **System contexts**: background work acts through `SystemContext` (`tenants/models.py`), which carries an explicit permission set instead of a role; `TenantService._require` asks the context (`ctx.allows`). `Permission.RECORD_DETECTIONS` is in `SYSTEM_PERMISSIONS`: no role may hold it, and `test_permissions.py` checks both the role table and the doc's system-permission table. Never build a `SystemContext` in `api/` (a test enforces it).
- **Alerts table**: one firing alert per (tenant, service, rule, dependency), enforced by the partial unique index `uq_alerts_one_firing`. `dependency` is `""`, not NULL, when there is none, because NULLs never collide in a unique index. Alerts reference `(tenant_id, application_id, service_id)` → `services`, so the database rejects a service from another application or tenant. `rule` is an `AlertRule` enum with a check constraint, so adding a rule needs a migration (tests in `tests/test_alerts_model.py`). `detection_tracks` holds the worker's per-(service, rule, dependency) counters and, for missing_heartbeat, `last_seen_at`; whether a track is firing is read from `alerts`, never stored twice.
- **`intelligence/workflow.py`**: LangGraph skeleton (triage → inspect_evidence → propose_action). It is not yet wired into the API. It may only *propose* actions from `ALLOWED_ACTIONS` and never executes them.
- **`schemas.py`**: Pydantic request and response models (`ApplicationOut`, `IncidentOut`, generic `Page[T]`). Create/evidence/remediation routes still return hand-built dicts. Keep their shapes stable unless you mean to change the API.

**Tenant scoping is enforced by hand in every query.** Every service method takes `tenant_id` and filters on it, including lookups by id. Cross-tenant access must look like "not found" (404), never 403. There is no RLS yet, so a query that skips the filter leaks data.

**Remediation approval only records a decision** (`pending_approval` → `approved`/`rejected`, otherwise 409). It deliberately executes nothing. Don't add execution until the roadmap's authorization, policy, idempotency and audit controls exist.

## Tests

- **Database setup:** `tests/conftest.py` sets `DATABASE_URL` to a temporary SQLite file **before** importing `app.main`, because the engine is created at import time, then builds the schema with `alembic upgrade head`. Keep that ordering.
- **Shared database:** all tests share one database, and there is no per-test rollback. `as_tenant("name")` creates (once, then caches) a user plus an organization they own and returns both headers. `as_user(id)` gives a bare user. Isolate tests with distinct names. Reusing an application name inside one organization correctly returns 409.
- **Tenant isolation:** `tests/test_tenant_isolation.py` reads the app's route table. Every organization-scoped `/api/v1` route needs an entry in its `CASES` map (how another organization tries to reach the victim's data). The test fails until a new route is added there, then attacks it two ways (victim's organization header; victim's ids from the attacker's own organization) and checks the victim's data is unchanged.
- **Postgres:** set `TEST_DATABASE_URL` to run the suite against Postgres (CI runs both). The conftest migrates down to base and back up first, so it wipes that database.
- **SQLite enforces foreign keys** only because `database/session.py` turns on `PRAGMA foreign_keys` for the app engine; keep that.
- **Remediation fixtures:** there is no endpoint that creates a remediation action, so `tests/test_remediations.py` inserts rows directly through `SessionLocal`.

## Repository layout and deviations

`docs/AIOps_Sentinel_Roadmap_Updated.md` ("Suggested Repository File Structure" and "Current layout and deviations") describes the target tree. Create directories only when code lands in them. These deviations are intentional:

- **`services/`:** used instead of per-domain packages (`applications/`, `incidents/`, `remediation/`).
- **AI workflow:** lives in `backend/app/intelligence/`, not a top-level `ai_engine/`, because the backend Docker image only copies `backend/`.
- **Collector config:** Prometheus and OTel Collector config live in `infrastructure/observability/`, not `telemetry/collectors/`. `docker-compose.yml` mounts them from there.

## Sample app and telemetry (`sample_apps/checkout/`)

- **A stand-in for a customer workload.** It shares no code with `backend/`. One image runs either service: `ROLE=checkout` gives `checkout-api` (`POST /checkout`, which calls inventory over httpx) and `ROLE=inventory` gives `inventory-api` (`POST /reserve`). `checkout-api` matches the service name the dev seed registers.
- **OpenTelemetry is set up explicitly** in `checkout_app/telemetry.py`. Each app gets its own tracer, meter and logger providers, all sharing one resource (`service.name`, `service.version`, `deployment.environment`, `service.instance.id`). The providers are passed to the FastAPI and httpx instrumentation instead of being set as globals, so tests can build both services in one process with in-memory exporters. `OTEL_SEMCONV_STABILITY_OPT_IN=http` is set before the instrumentation imports, so the HTTP metrics use the stable names (`http.server.request.duration`, in seconds).
- **Test harness:** `tests/conftest.py` wires checkout to inventory through `NetworkBoundaryTransport`, an ASGI transport that gives each call a fresh OTel context. Without it, inventory would inherit the caller's span through contextvars and record an INTERNAL span instead of a SERVER span, and the test wouldn't prove the context crossed in the HTTP headers.
- **Chaos switches:** `GET`/`POST /chaos` (`latency_ms`, `error_rate`) are mounted only when `CHAOS_ENABLED` is true, which only Compose sets. Compose publishes the sample ports on `127.0.0.1` only. `/healthz` and `/chaos` are excluded from spans and HTTP metrics.
- **Collector** (`infrastructure/observability/otel-collector.yml`):
  - The metrics pipeline goes to the `prometheus` exporter (`:8889`), which Prometheus scrapes with `honor_labels`. The collector pins 0.167, where `resource_to_telemetry_conversion` is rejected, so `resource_constant_labels.included` is what copies the identity attributes onto series as labels.
  - Logs go to Loki (`otlphttp/loki`, Loki's native OTLP endpoint) and traces to Tempo (`otlp/tempo`).
  - The `transform/drop_tenant_attributes` processor deletes `(?i)^tenant` keys at every level. Keep it in every pipeline: tenant identity must come from the ingestion credential, never from telemetry.
- **Process metrics** (`checkout_app/process_metrics.py`): `process.cpu.time` and `process.memory.usage`/`virtual` via psutil, registered on each app's own meter provider. Not `opentelemetry-instrumentation-system-metrics`: its instrumentor is a process-wide singleton and would attach to only the first app's provider.

## Observability backends (`infrastructure/observability/`)

- **Loki** (`loki.yml`) and **Tempo** (`tempo.yml`, Tempo 3 monolithic mode, no Kafka) run single-tenant (`auth_enabled: false`, multitenancy off) with 72h retention. Don't set `X-Scope-OrgID` from telemetry: per-tenant separation waits for the ingestion gateway. Neither image has a shell, so Compose has no healthchecks for them.
- Loki indexes only `service_name` and `deployment_environment` (`distributor.otlp_config.default_resource_attributes_as_index_labels`). Everything else, including `service_instance_id`, `trace_id` and `span_id`, is structured metadata (`| trace_id="..."`). Tempo's search API drops leading zeros from trace ids, so trace-to-logs matches `trace_id=~"0*<id>"`.
- **Grafana** (`grafana/`): data sources with fixed UIDs (`prometheus`, `loki`, `tempo`) and the read-only Service overview dashboard, provisioned from files. Dollar signs in provisioning YAML are escaped as `$$`. `grafana/check_dashboards.py` (CI) fails if a panel uses an unknown data source UID or a query isn't filtered by `$service` and `$env`. Edit dashboards by exporting JSON from the UI into `grafana/dashboards/`.

## Product principles that constrain code (from the roadmap)

- Detection must keep working when the AI provider is unavailable. Keep detection deterministic and outside the LLM path.
- Authorization, policy validation, approval and execution are deterministic backend logic, never LLM decisions.
- Logs, traces and other customer telemetry are untrusted input. Never treat their contents as instructions.
- Give the model no credentials and no arbitrary shell, SQL or HTTP tools. Tools must be allowlisted, tenant-scoped on the server and read-only for investigation.
- Every material AI claim must link to stored evidence.
- Production changes need explicit, auditable human approval bound to the exact action parameters.
- Build one end-to-end vertical slice before adding integrations or more agents.
