"""Add alerts, the results of deterministic detection (roadmap Step 5).

An alert references its service together with the application and tenant (composite foreign key),
so services gain UNIQUE (tenant_id, application_id, id) first; Postgres requires the referenced
columns to be unique before the foreign key can exist. A partial unique index allows at most one
firing alert per (tenant, service, rule, dependency).

Note: the rule/severity/state check constraints aren't detected by `alembic check`;
tests/test_alerts_model.py covers them.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Before alerts: its foreign key references these columns.
    with op.batch_alter_table("services", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            batch_op.f("uq_services_tenant_id_application_id_id"), ["tenant_id", "application_id", "id"]
        )

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("application_id", sa.String(length=36), nullable=False),
        sa.Column("service_id", sa.String(length=36), nullable=False),
        sa.Column(
            "rule",
            sa.Enum(
                "error_rate",
                "latency_p95",
                "traffic_drop",
                "missing_heartbeat",
                "dependency_failure",
                name="alert_rule",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("dependency", sa.String(length=200), nullable=False),
        sa.Column(
            "severity",
            sa.Enum("warning", "critical", name="alert_severity", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column(
            "state",
            sa.Enum("firing", "resolved", name="alert_state", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("observed_value", sa.Float(), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("window_seconds", sa.Integer(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "application_id", "service_id"],
            ["services.tenant_id", "services.application_id", "services.id"],
            name="fk_alerts_tenant_application_service",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "application_id"],
            ["applications.tenant_id", "applications.id"],
            name="fk_alerts_tenant_application",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], name=op.f("fk_alerts_tenant_id_organizations")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts")),
    )
    with op.batch_alter_table("alerts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_alerts_application_id"), ["application_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_alerts_service_id"), ["service_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_alerts_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_index("ix_alerts_tenant_started", ["tenant_id", "started_at"], unique=False)
        batch_op.create_index(
            "uq_alerts_one_firing",
            ["tenant_id", "service_id", "rule", "dependency"],
            unique=True,
            sqlite_where=sa.text("state = 'firing'"),
            postgresql_where=sa.text("state = 'firing'"),
        )


def downgrade() -> None:
    with op.batch_alter_table("alerts", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_alerts_one_firing",
            sqlite_where=sa.text("state = 'firing'"),
            postgresql_where=sa.text("state = 'firing'"),
        )
        batch_op.drop_index("ix_alerts_tenant_started")
        batch_op.drop_index(batch_op.f("ix_alerts_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_alerts_service_id"))
        batch_op.drop_index(batch_op.f("ix_alerts_application_id"))

    op.drop_table("alerts")

    # After alerts, whose foreign key depends on it.
    with op.batch_alter_table("services", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_services_tenant_id_application_id_id"), type_="unique")
