# AIOps Sentinel --- Product Roadmap & Implementation Plan

**Version:** 1.0 \| **Date:** December 24, 2026\
**Product:** Cloud SaaS application observability + AI-assisted SRE\
**Initial market:** Web applications and APIs\
**Safety model:** AI investigates and recommends; a human approves
production remediation.

## 1. Vision and principles

AIOps Sentinel helps engineering teams monitor applications, detect
incidents, investigate likely causes, and safely recover services. Its
value is trustworthy telemetry, reliable detection, evidence-backed
diagnosis, and verifiable recovery---not a chatbot guessing at
production problems.

Core principles: - Detection must continue to work if the AI provider is
unavailable. - Every material AI claim must link to inspectable
evidence. - Tenant isolation is foundational. - Logs, traces, and
customer telemetry are untrusted input, never instructions. - The model
receives neither unrestricted production credentials nor arbitrary
execution tools. - Production changes require explicit, auditable human
approval. - Executions require preconditions, idempotency, timeouts,
postconditions, and verification. - Build one end-to-end vertical slice
before expanding integrations or agent count.

## 2. MVP scope

**Include:** organizations/users/projects/applications; OpenTelemetry
ingestion; metrics, logs, traces; application health; threshold alerts;
basic anomaly detection; incident grouping and timeline; evidence-linked
AI investigation; allowlisted remediation proposals; human
approval/rejection; audit history; simulated failure demo.

**Defer:** autonomous production changes, arbitrary shell/SQL execution,
broad multi-cloud coverage, full Kubernetes operator, complex enterprise
billing, proprietary foundation model training, and large fleets of
agents.

## 3. Reference architecture

``` text
Customer apps / APIs
  -> OpenTelemetry SDK + Collector (OTLP)
  -> Ingestion gateway (auth, tenant binding, quotas, validation)
  -> Telemetry pipeline / queue
  -> Metrics (Prometheus; Mimir later) | Logs (Loki) | Traces (Tempo)
  -> Detection + correlation
  -> Incident service + evidence store
  -> LangGraph investigation (read-only, tenant-scoped tools)
  -> Policy validation
  -> Durable human approval
  -> Allowlisted runbook executor
  -> Recovery verification + audit trail
```

### Suggested technology

  Layer                     Initial choice
  ------------------------- -------------------------------------------------
  Frontend                  Next.js, React, TypeScript, Tailwind, ECharts
  API                       Python + FastAPI
  AI orchestration          LangGraph; OpenAI API behind a provider adapter
  Instrumentation           OpenTelemetry
  Metrics / logs / traces   Prometheus / Loki / Tempo
  Relational data           PostgreSQL
  Cache / coordination      Redis
  Event streaming           Start simple; Kafka / AWS MSK when justified
  Object storage            S3
  Containers                Docker
  AWS deployment            ECS Fargate initially; EKS only if needed
  Infrastructure as code    Terraform

Start with a modular backend, not a fleet of microservices. Split
deployables only when scale or team ownership requires it.

## 4. Current starter project and known gaps

The starter ZIP already created includes FastAPI, SQLAlchemy models,
application/incident/evidence endpoints, basic approval endpoints, a
minimal LangGraph skeleton, Docker Compose, PostgreSQL, Prometheus,
OpenTelemetry Collector configuration, and a reference audit schema.

It is a **development scaffold, not production-ready**. Address these
gaps: 1. `X-Tenant-ID` is a local placeholder. Replace it with tenant
identity derived from verified OIDC/JWT claims or a scoped ingestion
credential. 2. Approval currently records a decision; it does not
execute remediation. 3. Replace `create_all` bootstrap with Alembic
migrations. 4. Add tenant-aware foreign keys, PostgreSQL row-level
security (RLS), and cross-tenant tests. 5. Collector currently exports
to debug output; connect actual metrics/logs/traces backends. 6.
Restrict and authenticate Prometheus before any shared deployment. 7.
Add authentication, authorization, quotas, rate limits, audit events,
tests, and operational monitoring. 8. Upgrade the LangGraph skeleton
with durable checkpoints, bounded parallel investigations, explicit
reject/expire branches, and authenticated resume.

## 5. Immediate next steps

The selected development setup is **macOS with intermediate coding
experience**.

### Step 1 --- Start the local environment

-   Install Docker Desktop, Git, and a code editor.
-   Unzip the starter project.
-   Copy `.env.example` to `.env`; replace development
    passwords/secrets.
-   Run `docker compose up --build`.
-   Check `/healthz`, `/docs`, and Prometheus.
-   Confirm all containers are healthy.

**Acceptance:** create and list an application through the API.

### Step 2 --- Make the registry and tenant model reliable

-   Add organizations, users, memberships, projects, applications, and
    services.
-   Add database constraints and Alembic migrations.
-   Define owner, admin, engineer, viewer, and approver roles.
-   Add pagination and consistent error responses.
-   Test duplicate names, invalid environments, and cross-tenant access.

**Acceptance:** users can register applications inside their
organization and cannot access another tenant's records.

### Step 3 --- Instrument a sample web API

Build a small FastAPI service with a health endpoint, business endpoint,
dependency call, and switches to simulate slow responses and failures.
Add OpenTelemetry metrics, traces, and structured logs. Use resource
attributes such as `service.name`, `service.version`, and
`deployment.environment`.

Never trust a tenant ID supplied in arbitrary telemetry attributes. The
ingestion gateway binds the authenticated credential to the tenant.

**Acceptance:** sample requests generate queryable metrics, logs, and
traces with consistent service identity.

**Implementation plan:** see
[`architecture/step-3-instrumented-sample-api.md`](architecture/step-3-instrumented-sample-api.md).
**Status:** done. The sample app is in `sample_apps/checkout/`. How to generate traffic, inject
failures and query the telemetry:
[`observability/sample-app-telemetry.md`](observability/sample-app-telemetry.md).

### Step 4 --- Connect observability backends

-   Prometheus for metrics.
-   Loki for logs.
-   Tempo for traces.
-   OpenTelemetry Collector as the receiver/processor.
-   Dashboards for request rate, errors, p50/p95/p99 latency, dependency
    latency, CPU, and memory.

**Acceptance:** users can inspect metrics, logs, and traces for one
application and time window.

**Implementation plan:** see
[`architecture/step-4-observability-backends.md`](architecture/step-4-observability-backends.md).
**Status:** done. Loki, Tempo and Grafana run in Compose, with configs and the Service overview
dashboard in `infrastructure/observability/`. Walkthrough:
[`observability/sample-app-telemetry.md`](observability/sample-app-telemetry.md).

### Step 5 --- Implement deterministic detection

Start with explainable rules: error rate threshold, p95 latency
threshold, traffic drop, missing heartbeat, and dependency failure. Then
add rolling median/MAD, time-of-day baselines, change-point detection,
and anomaly scores.

Do not begin with a complex ML model. Build a labeled test set and
measure false positives.

**Acceptance:** controlled failures produce scoped alerts with
timestamps, affected services, and telemetry links.

**Implementation plan:** see
[`architecture/step-5-deterministic-detection.md`](architecture/step-5-deterministic-detection.md).

### Step 6 --- Correlate alerts into incidents

Group by application, service dependencies, time window, trace context,
and deployment event. Deduplicate repeats. Add severity, status,
assignment, acknowledgement, resolution, reopening, and timeline.

**Acceptance:** one simulated outage creates one coherent incident, not
dozens of unrelated alerts.

### Step 7 --- Build AI investigation

LangGraph workflow: 1. Triage severity and scope. 2. Query relevant
metrics, logs, and representative traces. 3. Check
deployments/configuration changes. 4. Compare application and
infrastructure evidence. 5. Generate and rank hypotheses. 6. Include
supporting and contradicting evidence. 7. Request more evidence only
within fixed tool/time/token budgets. 8. Produce a structured report.

Agents may use only read-only, tenant-scoped tools. No unrestricted
database, cloud, shell, or network access. Each finding should include
evidence references, time window, affected service, and evidence
strength. Do not present uncalibrated model confidence as a statistical
probability.

**Acceptance:** known simulated failures produce reports whose claims
can be checked against source telemetry.

### Step 8 --- Add safe remediation proposals

Create a versioned catalog, initially limited to actions such as restart
a named service, scale within configured bounds, rollback to an
explicitly identified deployment, or apply a reviewed configuration
change.

Each proposal includes action/version, incident and tenant,
target/environment, exact parameters, rationale/evidence, risk,
preconditions, expected postconditions, expiry, idempotency key, and
canonical action hash.

The model selects from catalog entries; it does not invent executable
commands.

**Acceptance:** a proposal passes deterministic schema and policy
validation.

### Step 9 --- Approval, execution, and verification

Approval UI shows incident, hypotheses, evidence, exact
action/parameters, target, risk, and expected impact. Bind approval to
the exact action hash; edits invalidate approval. Check approver
permissions, expiry, and preconditions again at execution. Use
short-lived scoped credentials, versioned runbooks, timeouts,
idempotency, rollback where possible, and immutable audit events.

Verify recovery from telemetry; escalate if verification fails. The
initial executor should run only in a sandbox.

**Acceptance:** a human approves a test action, the sandbox executor
runs it, and the platform independently checks recovery.

## 6. Full product roadmap

Timelines depend on team size and integration complexity. Treat phases
as milestones, not guaranteed calendar estimates.

### Phase 0 --- Foundation and developer experience

**Goal:** repeatable local development. - Repository conventions,
configuration, secrets handling. - Alembic migrations and API
versioning. - CI: lint, format, type checks, tests, dependency
scanning. - Architecture decision records and setup documentation.

**Exit criteria:** new developer can run locally from README; CI runs on
every pull request; no secrets committed.

### Phase 1 --- Monitoring MVP

**Goal:** register an app and view telemetry. -
Tenant/project/application/service registry. - Authentication foundation
and scoped ingestion credentials. - OTel onboarding and Collector
pipeline. - Metrics/logs/traces backends. - Application overview,
service details, health history.

**Exit criteria:** sample app onboarded; all three telemetry types
visible; tenant boundaries tested; data traceable to source.

### Phase 2 --- Detection and incident management

**Goal:** telemetry becomes actionable incidents. - Thresholds and
baseline/anomaly detection. - Alert deduplication, grouping, dependency
context. - Incident lifecycle, timeline, assignment, notifications. -
Detection quality dashboards.

**Exit criteria:** simulated latency/error/dependency failures create
correctly grouped incidents; detection delay and false positives
measured.

### Phase 3 --- AI investigation and root-cause analysis

**Goal:** evidence-backed investigations. - Durable LangGraph workflow
and read-only tools. - Application/infrastructure investigators. -
Evidence aggregation and ranked hypotheses. - Bounded investigation
loops and cost budgets. - Investigation UI and regression evaluation
set.

**Exit criteria:** known incident cases investigated accurately;
material claims have valid evidence; safe degradation when model
provider is unavailable.

### Phase 4 --- Human-approved remediation

**Goal:** safe controlled action. - Versioned runbook catalog and
planner. - Deterministic policy validator. - Durable approval
pause/resume. - Scoped executor identity. - Preconditions,
postconditions, idempotency, timeouts. - Recovery verification and
immutable audit.

**Exit criteria:** no production action without valid approval; modified
action requires fresh approval; failures escalate; recovery is
independently verified.

### Phase 5 --- SaaS hardening and early launch

**Goal:** reliable service for design partners. - AWS deployment;
managed PostgreSQL/Redis; S3. - Ingestion quotas, rate limits,
retention, usage metering. - Tenant isolation and security testing. -
Backups and restore exercises. - Platform self-observability,
onboarding, support procedures. - Load and failure testing.

**Exit criteria:** restore tested; cross-tenant tests pass; agreed SLOs
validated; platform itself is monitored.

### Phase 6 --- Scale and enterprise

**Goal:** larger customers and complex environments. - Kafka/MSK, Mimir,
horizontally scaled Loki/Tempo. - Advanced retention/archive tiers. -
SSO/SAML, audit export, compliance evidence. - Private networking,
dedicated data planes, customer-managed keys where needed. - Kubernetes
and cloud integrations. - Multi-region disaster recovery. - Advanced
service maps and integrations.

**Exit criteria:** capacity tested against explicit ingest/query
targets; enterprise isolation documented; recovery objectives tested.

## 7. Suggested repository structure

``` text
aiops-sentinel/
├── frontend/                 # Next.js application
├── backend/
│   ├── app/
│   │   ├── api/ auth/ tenants/ applications/
│   │   ├── telemetry/ detection/ incidents/
│   │   └── remediation/ audit/
│   ├── migrations/
│   └── tests/
├── ai_engine/
│   ├── agents/ graph/ tools/ prompts/
│   └── schemas/ evaluation/
├── telemetry/
│   ├── collector/ dashboards/ alert_rules/
├── infrastructure/
│   ├── docker/ terraform/ aws/
├── sample_apps/
└── docs/
    ├── architecture/ api/ security/ runbooks/
```

Create folders as code is added; do not over-engineer the repository
upfront.

## 8. Core data model

  Entity                    Purpose
  ------------------------- ------------------------------------------
  organizations             Tenant boundary and subscription
  users / memberships       Identity and organization roles
  projects                  Group applications
  applications / services   Registered workloads
  api_keys                  Hashed, scoped ingestion credentials
  alert_rules / alerts      Detection configuration and events
  incidents                 Correlated operational events
  investigations            AI and human investigation sessions
  evidence                  References to telemetry/deployment facts
  hypotheses                Candidate causes and supporting evidence
  remediation_actions       Exact proposed runbook action
  approvals                 Human decision and approver
  executions                Runbook execution record
  verifications             Post-action health assessment
  audit_events              Append-only sensitive-action history

Tenant security requirements: - Derive tenant from verified
authentication, never request body. - Scope every query by tenant. - Use
PostgreSQL RLS as defense in depth. - Use tenant-aware composite
constraints/foreign keys. - Isolate object-storage paths and
telemetry. - Test cross-tenant access for every resource. - Keep secrets
out of logs and model prompts.

## 9. API roadmap

Base path: `/api/v1`.

**Applications:** `POST/GET /applications`,
`GET/PATCH/DELETE /applications/{id}`, `GET /applications/{id}/health`,
`GET /applications/{id}/services`.

**Monitoring:** `GET /applications/{id}/metrics`, `/logs`, `/traces`,
`/latency`, `/errors`, `/health-history`.

**Incidents:** `GET/POST /incidents`, `GET /incidents/{id}`,
`/timeline`, `/evidence`, `/hypotheses`, and
`POST /incidents/{id}/investigations`.

**Remediation:** `GET /incidents/{id}/recommendations`,
`POST /remediations/{id}/approve`, `POST /remediations/{id}/reject`,
`GET /remediations/{id}/status`, `GET /audit-events`.

Approval endpoints authenticate the approver, verify role and tenant,
validate action hash/version/expiry, and record the decision. The
executor independently revalidates authorization and preconditions.

## 10. Frontend roadmap

Primary navigation: Overview, Applications, Monitoring, Incidents, AI
Investigations, Remediation, Audit, Settings.

Overview dashboard: - Application health and active incidents by
severity. - Availability, request rate, error rate, p95/p99 latency. -
Service health, anomalies, pending approvals.

Incident detail: - Summary/severity and timeline. - Metrics, logs,
traces. - AI investigation and hypotheses. - Supporting and
contradicting evidence. - Proposed remediation, approval, execution,
verification history.

Do not present hypotheses as established facts.

## 11. AI workflow and controls

``` text
Incident -> Triage -> Parallel read-only investigations
        -> Evidence aggregation -> Root-cause analysis
        -> Enough evidence?
           yes: remediation planning
           no: bounded additional investigation
        -> Policy validation -> Human approval
        -> Approved? -> Controlled executor
        -> Post-action verification -> Resolve or escalate
```

Roles: - Triage: classify severity and investigation scope. -
Application investigator: endpoint latency, errors, logs, traces,
deployments. - Infrastructure investigator: compute, memory, networking,
restarts, capacity. - Root-cause analyst: compare hypotheses and
evidence. - Remediation planner: select from predefined runbooks.

Keep authorization, policy validation, approval, and execution
deterministic---not LLM decisions. Persist graph state durably. Resume
approval through authenticated requests, not an in-memory worker. Handle
rejection, expiry, revocation, and superseded proposals. Bound tool
calls, retries, time, and model spend.

## 12. Security and reliability checklist

**Identity/access** - OIDC/OAuth2, verified JWT claims, RBAC, MFA for
privileged actions. - Scoped, revocable ingestion keys and short-lived
execution credentials.

**Data** - TLS, encryption at rest, managed keys. - Redaction,
retention/deletion policies, restricted raw telemetry access. - Minimize
data sent to model provider.

**AI** - Treat telemetry as untrusted prompt input. - Ignore
instructions embedded in logs/traces/tickets. - Allowlist tools and
enforce tenant scope server-side. - Validate structured model output. -
No credentials, arbitrary shell, arbitrary SQL, or arbitrary HTTP
tools. - Record relevant model/workflow/tool/evidence metadata. - Test
prompt injection, hallucination, and cross-tenant leakage.

**Remediation** - Human approval for production. - Approval bound to
exact action parameters. - Recheck preconditions at execution time. -
Idempotency, timeouts, cancellation, rollback where feasible. -
Independent recovery verification and immutable audit trail.

## 13. Testing and evaluation

Build a sample API that can simulate increased latency, elevated 5xx
errors, CPU saturation, memory growth, database unavailability, slow
external dependencies, traffic spikes, queue backlog, and failed
deployment.

Measure: - Detection precision, recall, false-positive rate, and
delay. - Correct alert-to-incident grouping. - Root-cause accuracy and
evidence correctness. - Percentage of material claims with valid
evidence. - Unauthorized action attempts blocked. - Approval
identity/hash/expiry/tenant correctness. - Runbook success, timeout, and
idempotency. - Recovery verification accuracy. - Model/tool cost per
investigation. - Ingestion lag, API latency, queue depth, and
availability.

Maintain a version-controlled incident evaluation set and run it after
changes to models, prompts, tools, detection rules, or workflow logic.

## 14. Initial service objectives and cost controls

Initial design targets to validate---not guarantees: - Dashboard
availability: 99.9%. - Metric freshness: 15--30 seconds. - Fast-path
threshold detection: under 60 seconds. - Bounded AI investigation: under
2 minutes. - At-least-once telemetry delivery with deduplication. -
Durable, traceable approval and audit records.

Control cost with batching, compression, sampling, cardinality limits,
per-tenant quotas, retention tiers, background processing, durable
queues, idempotent consumers, relevant-evidence queries, and model/tool
budgets. Never send all telemetry to the LLM.

## 15. First end-to-end demo

1.  Start Sentinel locally.
2.  Register a sample FastAPI application.
3.  Send OpenTelemetry metrics, logs, and traces.
4.  Show normal health.
5.  Enable simulated latency or dependency failure.
6.  Detection creates an alert.
7.  Correlation creates one incident.
8.  AI investigates relevant telemetry.
9.  Incident page shows probable cause and evidence links.
10. AI proposes an allowlisted remediation.
11. Human reviews and approves.
12. Sandbox runbook executes.
13. Telemetry verifies recovery.
14. Audit page shows the full sequence.

This proves the product's core promise more effectively than a large
dashboard of static mock data.

## 16. Prioritized backlog

### Do next

-   [ ] Run starter project on the development Mac.
-   [ ] Confirm Docker services and API health.
-   [ ] Add Alembic migrations.
-   [ ] Replace development tenant header with verified authentication.
-   [ ] Add organization/project/application relationships and tenant
    tests.
-   [ ] Build sample instrumented FastAPI application.
-   [ ] Connect Collector to Prometheus, Loki, and Tempo.
-   [ ] Display metrics, logs, and traces.
-   [ ] Implement threshold detection.
-   [ ] Build incident grouping and timeline.
-   [ ] Add evidence-linked AI investigation.
-   [ ] Add remediation catalog and deterministic policy validation.
-   [ ] Build approval UI and durable workflow pause/resume.
-   [ ] Add sandbox executor and recovery verification.
-   [ ] Run security, load, and failure tests.

### Defer until the vertical slice works

-   [ ] Kafka/MSK.
-   [ ] Mimir scale-out.
-   [ ] Kubernetes remediation.
-   [ ] Multi-cloud support.
-   [ ] Enterprise SSO and dedicated data planes.
-   [ ] Advanced billing.
-   [ ] Large agent fleets and complex autonomous planning.

## 17. MVP definition of done

The MVP is ready for controlled design-partner testing when: - A
customer can create an organization and register an application. - The
application sends telemetry securely. - Users inspect metrics, logs, and
traces. - A known failure triggers a useful incident. - Related alerts
are grouped. - AI produces evidence-backed findings. - A remediation
comes from a versioned allowlist. - A permitted human approves the exact
action. - The executor uses scoped credentials and checks
preconditions. - Recovery is independently verified. - Sensitive steps
are auditable. - Cross-tenant isolation, failure handling, backups, and
restore have been tested.

## 18. Recommended immediate milestone

**Local Observability Vertical Slice**

Focus on one sample FastAPI service and one local Sentinel installation.
Deliver: 1. Reliable local startup. 2. Tenant-safe application
registration. 3. OpenTelemetry collection. 4. Metrics, logs, and traces
visible in their backends. 5. Basic application health page. 6. One
deterministic latency/error alert.

Once this works end to end, add incident correlation and AI
investigation. The AI layer should investigate real, trustworthy
evidence---not fabricated or incomplete context.

------------------------------------------------------------------------

*End of roadmap.*

## Suggested Repository File Structure

The following structure separates the product UI, core API, AI workflow engine, infrastructure, telemetry configuration, and documentation. It is a target structure for the evolving product; the current starter project is smaller, so directories can be introduced incrementally.

```text
aiops-sentinel/
│
├── frontend/
│   ├── app/
│   ├── components/
│   ├── features/
│   │   ├── applications/
│   │   ├── monitoring/
│   │   ├── incidents/
│   │   ├── investigations/
│   │   └── remediation/
│   └── lib/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── auth/
│   │   ├── tenants/
│   │   ├── applications/
│   │   ├── telemetry/
│   │   ├── detection/
│   │   ├── incidents/
│   │   ├── intelligence/
│   │   ├── remediation/
│   │   ├── database/
│   │   └── integrations/
│   │
│   └── tests/
│
├── ai_engine/
│   ├── agents/
│   ├── graph/
│   ├── prompts/
│   ├── tools/
│   ├── evaluation/
│   └── schemas/
│
├── infrastructure/
│   ├── docker/
│   ├── terraform/
│   ├── aws/
│   └── observability/
│
├── telemetry/
│   ├── collectors/
│   ├── dashboards/
│   └── alert_rules/
│
├── docs/
│   ├── architecture/
│   ├── api/
│   ├── database/
│   └── runbooks/
│
├── docker-compose.yml
└── README.md
```

### Structure guidance

- `frontend/` contains the Next.js application, shared UI components, and feature-oriented screens and logic.
- `backend/` contains the FastAPI application and its domain modules. Keep API routing, authentication, tenant boundaries, persistence, and integrations clearly separated.
- `ai_engine/` contains LangGraph workflows, agent implementations, prompts, tool adapters, structured schemas, and evaluation cases. Keep deterministic policy and approval enforcement in trusted backend services rather than delegating those decisions to an LLM.
- `infrastructure/` contains local container definitions, Terraform, AWS deployment configuration, and supporting observability infrastructure.
- `telemetry/` contains OpenTelemetry Collector configuration, dashboards, and alert rules.
- `docs/` contains architecture decisions, API and database documentation, and operational runbooks.

**Migration note:** This is the intended growth structure, not a requirement to move everything immediately. Keep the existing starter working, then move modules as each capability is implemented. If using native `uv` project management, keep the backend's `pyproject.toml` and `uv.lock` in the backend project root.

### Current layout and deviations

Only directories that hold code today exist. The backend currently looks like this:

```text
backend/app/
├── api/            # FastAPI routers only; each handler calls one service method
├── services/       # ApplicationService, IncidentService, RemediationService (all DB access)
├── database/       # engine/session and SQLAlchemy models (schema via backend/migrations/)
├── tenants/        # tenant identity resolution and RequestContext (tenant_id, actor)
├── intelligence/   # LangGraph investigation workflow skeleton
├── schemas.py      # Pydantic request/response models
├── config.py
└── main.py         # app factory, ServiceError → HTTP handler, router mounting
infrastructure/observability/   # Collector, Prometheus, Loki, Tempo config; grafana/ provisioning + dashboards
sample_apps/checkout/           # instrumented sample workload: checkout-api → inventory-api
```

Deliberate deviations from the target structure above:

- **`services/` instead of per-domain packages.** Business and persistence logic lives in one `services/` package (one class per domain) rather than in `applications/`, `incidents/` and `remediation/` packages. Routes stay thin: services raise `NotFoundError` / `ConflictError`, which a single handler in `main.py` maps to 404 / 409. If a domain grows large enough to need its own models, schemas and services, it can be split into a domain package then.
- **AI workflow inside the backend.** The LangGraph skeleton lives in `backend/app/intelligence/` rather than a top-level `ai_engine/`, because the backend Docker image only copies `backend/`. Move it to `ai_engine/` once it is packaged separately (its own dependencies or an installable package the API imports).
- **Collector config under `infrastructure/observability/`.** The Prometheus and OpenTelemetry Collector configs are infrastructure for the local stack, so they live there rather than in `telemetry/collectors/`. `telemetry/` is reserved for product-facing dashboards and alert rules when they arrive. The Loki and Tempo configs and the Grafana provisioning and dashboards for the local stack (Step 4) live there too, in `infrastructure/observability/grafana/`.

