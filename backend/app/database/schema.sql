-- Reference schema sketch. Runtime starter creates equivalent core tables via SQLAlchemy.
-- Production: use Alembic migrations, composite tenant-aware FKs, RLS, and audit event tables.
CREATE TABLE IF NOT EXISTS audit_events (
  id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  actor_id text NOT NULL,
  event_type text NOT NULL,
  resource_type text NOT NULL,
  resource_id text NOT NULL,
  event_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_audit_tenant_created ON audit_events (tenant_id, created_at DESC);
