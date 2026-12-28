"""Projects and services; tenant-aware composite foreign keys.

- projects: organization-scoped groups of applications. Every organization that already has
  applications gets a "Default" project, and its applications are moved into it, so existing
  data survives (no reset needed).
- applications.project_id: required, referencing (tenant_id, id) of projects.
- services: components of an application.
- Parent rows get UNIQUE (tenant_id, id), and child references become composite
  (tenant_id, parent_id) foreign keys, replacing the single-column ones, so the database itself
  rejects cross-tenant links.

Order matters: a composite FK needs its target UNIQUE constraint to exist first.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28
"""

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_PROJECT_NAME = "Default"

# (child table, child column, parent table, old single-column FK name, new composite FK name)
REFERENCES = [
    (
        "incidents",
        "application_id",
        "applications",
        "fk_incidents_application_id_applications",
        "fk_incidents_tenant_application",
    ),
    ("evidence", "incident_id", "incidents", "fk_evidence_incident_id_incidents", "fk_evidence_tenant_incident"),
    (
        "remediation_actions",
        "incident_id",
        "incidents",
        "fk_remediation_actions_incident_id_incidents",
        "fk_remediation_actions_tenant_incident",
    ),
]


def _backfill_default_projects() -> None:
    conn = op.get_bind()
    projects = sa.table(
        "projects",
        sa.column("id", sa.String),
        sa.column("tenant_id", sa.String),
        sa.column("name", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    tenants = conn.execute(sa.text("SELECT DISTINCT tenant_id FROM applications")).scalars().all()
    now = datetime.now(timezone.utc)
    for tenant_id in tenants:
        project_id = str(uuid.uuid4())
        conn.execute(
            projects.insert().values(id=project_id, tenant_id=tenant_id, name=DEFAULT_PROJECT_NAME, created_at=now)
        )
        conn.execute(
            sa.text("UPDATE applications SET project_id = :project_id WHERE tenant_id = :tenant_id"),
            {"project_id": project_id, "tenant_id": tenant_id},
        )


def upgrade() -> None:
    # 1. Projects, then attach every existing application to its organization's Default project.
    op.create_table(
        "projects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], name=op.f("fk_projects_tenant_id_organizations")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_projects_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "name", name=op.f("uq_projects_tenant_id_name")),
    )
    op.create_index(op.f("ix_projects_tenant_id"), "projects", ["tenant_id"], unique=False)

    with op.batch_alter_table("applications") as batch_op:
        batch_op.add_column(sa.Column("project_id", sa.String(length=36), nullable=True))
    _backfill_default_projects()

    # 2. Unique (tenant_id, id) targets on parents; applications.project_id becomes required.
    with op.batch_alter_table("applications") as batch_op:
        batch_op.alter_column("project_id", existing_type=sa.String(length=36), nullable=False)
        batch_op.create_index(op.f("ix_applications_project_id"), ["project_id"], unique=False)
        batch_op.create_unique_constraint(op.f("uq_applications_tenant_id_id"), ["tenant_id", "id"])
        batch_op.create_foreign_key(
            "fk_applications_tenant_project", "projects", ["tenant_id", "project_id"], ["tenant_id", "id"]
        )
    with op.batch_alter_table("incidents") as batch_op:
        batch_op.create_unique_constraint(op.f("uq_incidents_tenant_id_id"), ["tenant_id", "id"])

    # 3. Replace single-column parent references with composite tenant-aware ones.
    for child, column, parent, old_fk, new_fk in REFERENCES:
        with op.batch_alter_table(child) as batch_op:
            batch_op.drop_constraint(old_fk, type_="foreignkey")
            batch_op.create_foreign_key(new_fk, parent, ["tenant_id", column], ["tenant_id", "id"])

    # 4. Services.
    op.create_table(
        "services",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("application_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "application_id"],
            ["applications.tenant_id", "applications.id"],
            name="fk_services_tenant_application",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], name=op.f("fk_services_tenant_id_organizations")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_services")),
        sa.UniqueConstraint("application_id", "name", name=op.f("uq_services_application_id_name")),
    )
    op.create_index(op.f("ix_services_application_id"), "services", ["application_id"], unique=False)
    op.create_index(op.f("ix_services_tenant_id"), "services", ["tenant_id"], unique=False)


def downgrade() -> None:
    op.drop_table("services")

    for child, column, parent, old_fk, new_fk in reversed(REFERENCES):
        with op.batch_alter_table(child) as batch_op:
            batch_op.drop_constraint(new_fk, type_="foreignkey")
            batch_op.create_foreign_key(old_fk, parent, [column], ["id"])

    with op.batch_alter_table("incidents") as batch_op:
        batch_op.drop_constraint(op.f("uq_incidents_tenant_id_id"), type_="unique")
    with op.batch_alter_table("applications") as batch_op:
        batch_op.drop_constraint("fk_applications_tenant_project", type_="foreignkey")
        batch_op.drop_constraint(op.f("uq_applications_tenant_id_id"), type_="unique")
        batch_op.drop_index(op.f("ix_applications_project_id"))
        batch_op.drop_column("project_id")

    op.drop_table("projects")
