"""Add detection_tracks, the detection worker's state between cycles (roadmap Step 5, part 2).

One row per (tenant, service, rule, dependency): the hysteresis counters, the evaluation time they
last advanced at, and for missing_heartbeat the service's last telemetry time. Also adds alerts.data_missing_since, set
while a firing alert is held because its rule has too little data to judge.

Note: the rule check constraint isn't detected by `alembic check`; tests/test_detection_worker.py
covers it.

Revision ID: 0006
Revises: 0005
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "detection_tracks",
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
        sa.Column("breaches", sa.Integer(), nullable=False),
        sa.Column("clears", sa.Integer(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "application_id", "service_id"],
            ["services.tenant_id", "services.application_id", "services.id"],
            name="fk_detection_tracks_tenant_application_service",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["organizations.id"], name=op.f("fk_detection_tracks_tenant_id_organizations")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detection_tracks")),
        sa.UniqueConstraint(
            "tenant_id",
            "service_id",
            "rule",
            "dependency",
            name=op.f("uq_detection_tracks_tenant_id_service_id_rule_dependency"),
        ),
    )
    with op.batch_alter_table("detection_tracks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_detection_tracks_application_id"), ["application_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_detection_tracks_service_id"), ["service_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_detection_tracks_tenant_id"), ["tenant_id"], unique=False)

    with op.batch_alter_table("alerts", schema=None) as batch_op:
        batch_op.add_column(sa.Column("data_missing_since", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("alerts", schema=None) as batch_op:
        batch_op.drop_column("data_missing_since")

    with op.batch_alter_table("detection_tracks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_detection_tracks_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_detection_tracks_service_id"))
        batch_op.drop_index(batch_op.f("ix_detection_tracks_application_id"))

    op.drop_table("detection_tracks")
