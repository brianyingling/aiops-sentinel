"""Organizations, users and memberships; tenant_id becomes a foreign key to organizations.

Existing rows hold free-form dev tenant ids (e.g. "demo-tenant") that cannot satisfy the new
foreign keys, so this revision refuses to run on a non-empty database instead of guessing.
Reset local data first: `docker compose down -v`.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-28 15:49:48.996959

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TENANT_SCOPED_TABLES = ("applications", "incidents", "evidence", "remediation_actions")


def _refuse_if_data_present() -> None:
    conn = op.get_bind()
    for table in TENANT_SCOPED_TABLES:
        if conn.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError(
                f"Revision 0002 needs empty tenant-scoped tables, but '{table}' has rows whose tenant_id "
                "is a free-form dev string. Reset local data (`docker compose down -v`) and retry."
            )


def upgrade() -> None:
    _refuse_if_data_present()

    op.create_table(
        "organizations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("external_id", name=op.f("uq_users_external_id")),
    )
    op.create_table(
        "memberships",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "owner",
                "admin",
                "engineer",
                "viewer",
                "approver",
                name="role",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], name=op.f("fk_memberships_organization_id_organizations")
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_memberships_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memberships")),
        sa.UniqueConstraint("organization_id", "user_id", name=op.f("uq_memberships_organization_id_user_id")),
    )
    with op.batch_alter_table("memberships", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_memberships_organization_id"), ["organization_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_memberships_user_id"), ["user_id"], unique=False)

    with op.batch_alter_table("applications", schema=None) as batch_op:
        batch_op.alter_column(
            "tenant_id", existing_type=sa.VARCHAR(length=128), type_=sa.String(length=36), existing_nullable=False
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_applications_tenant_id_organizations"), "organizations", ["tenant_id"], ["id"]
        )

    with op.batch_alter_table("evidence", schema=None) as batch_op:
        batch_op.alter_column(
            "tenant_id", existing_type=sa.VARCHAR(length=128), type_=sa.String(length=36), existing_nullable=False
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_evidence_tenant_id_organizations"), "organizations", ["tenant_id"], ["id"]
        )

    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.alter_column(
            "tenant_id", existing_type=sa.VARCHAR(length=128), type_=sa.String(length=36), existing_nullable=False
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_incidents_tenant_id_organizations"), "organizations", ["tenant_id"], ["id"]
        )

    with op.batch_alter_table("remediation_actions", schema=None) as batch_op:
        batch_op.alter_column(
            "tenant_id", existing_type=sa.VARCHAR(length=128), type_=sa.String(length=36), existing_nullable=False
        )
        batch_op.alter_column(
            "approved_by", existing_type=sa.VARCHAR(length=128), type_=sa.String(length=36), existing_nullable=True
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_remediation_actions_tenant_id_organizations"), "organizations", ["tenant_id"], ["id"]
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_remediation_actions_approved_by_users"), "users", ["approved_by"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("remediation_actions", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_remediation_actions_approved_by_users"), type_="foreignkey")
        batch_op.drop_constraint(batch_op.f("fk_remediation_actions_tenant_id_organizations"), type_="foreignkey")
        batch_op.alter_column(
            "approved_by", existing_type=sa.String(length=36), type_=sa.VARCHAR(length=128), existing_nullable=True
        )
        batch_op.alter_column(
            "tenant_id", existing_type=sa.String(length=36), type_=sa.VARCHAR(length=128), existing_nullable=False
        )

    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_incidents_tenant_id_organizations"), type_="foreignkey")
        batch_op.alter_column(
            "tenant_id", existing_type=sa.String(length=36), type_=sa.VARCHAR(length=128), existing_nullable=False
        )

    with op.batch_alter_table("evidence", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_evidence_tenant_id_organizations"), type_="foreignkey")
        batch_op.alter_column(
            "tenant_id", existing_type=sa.String(length=36), type_=sa.VARCHAR(length=128), existing_nullable=False
        )

    with op.batch_alter_table("applications", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_applications_tenant_id_organizations"), type_="foreignkey")
        batch_op.alter_column(
            "tenant_id", existing_type=sa.String(length=36), type_=sa.VARCHAR(length=128), existing_nullable=False
        )

    with op.batch_alter_table("memberships", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_memberships_user_id"))
        batch_op.drop_index(batch_op.f("ix_memberships_organization_id"))

    op.drop_table("memberships")
    op.drop_table("users")
    op.drop_table("organizations")
