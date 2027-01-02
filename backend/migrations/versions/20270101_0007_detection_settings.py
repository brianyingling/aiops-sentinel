"""Add detection_settings, per-service detection rule settings (roadmap Step 5, part 3b).

One row per (tenant, service, rule): whether the rule runs and its parameter overrides (only the
values that differ from the defaults in app/detection/rules.py), plus who changed them and when.

Note: the rule check constraint isn't detected by `alembic check`; tests/test_detection_settings.py
covers it.

Revision ID: 0007
Revises: 0006
Create Date: 2027-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, Sequence[str], None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "detection_settings",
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
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "application_id", "service_id"],
            ["services.tenant_id", "services.application_id", "services.id"],
            name="fk_detection_settings_tenant_application_service",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["organizations.id"], name=op.f("fk_detection_settings_tenant_id_organizations")
        ),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name=op.f("fk_detection_settings_updated_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detection_settings")),
        sa.UniqueConstraint(
            "tenant_id", "service_id", "rule", name=op.f("uq_detection_settings_tenant_id_service_id_rule")
        ),
    )
    with op.batch_alter_table("detection_settings", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_detection_settings_application_id"), ["application_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_detection_settings_service_id"), ["service_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_detection_settings_tenant_id"), ["tenant_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("detection_settings", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_detection_settings_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_detection_settings_service_id"))
        batch_op.drop_index(batch_op.f("ix_detection_settings_application_id"))

    op.drop_table("detection_settings")
