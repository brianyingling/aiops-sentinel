"""Restrict applications.environment to production / staging / development.

Existing values are normalized first: case and surrounding whitespace are ignored, and common
aliases are converted (prod -> production, stage/stg -> staging, dev/local -> development).
Anything still unrecognized stops the migration with the offending values listed, rather than
guessing what was meant.

Note: Alembic autogenerate doesn't detect CHECK constraints, so `alembic check` can't vouch for
this one; tests/test_migrations.py and tests/test_environment.py do.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ALLOWED = ("production", "staging", "development")
ALIASES = {
    "production": "production",
    "prod": "production",
    "staging": "staging",
    "stage": "staging",
    "stg": "staging",
    "development": "development",
    "dev": "development",
    "local": "development",
}
# The naming convention turns "environment" into ck_applications_environment, the name the model's
# Enum(name="environment", create_constraint=True) produces too.
CONSTRAINT = "environment"


def _normalize_existing_values() -> None:
    conn = op.get_bind()
    for alias, canonical in ALIASES.items():
        conn.execute(
            sa.text("UPDATE applications SET environment = :canonical WHERE lower(trim(environment)) = :alias"),
            {"canonical": canonical, "alias": alias},
        )
    unknown = (
        conn.execute(
            sa.text("SELECT DISTINCT environment FROM applications WHERE environment NOT IN :allowed").bindparams(
                sa.bindparam("allowed", expanding=True)
            ),
            {"allowed": list(ALLOWED)},
        )
        .scalars()
        .all()
    )
    if unknown:
        raise RuntimeError(
            f"Revision 0004: applications have unrecognized environment values {sorted(unknown)!r}. "
            f"Allowed: {list(ALLOWED)}. Update those rows (or add an alias to this migration) and retry."
        )


def upgrade() -> None:
    _normalize_existing_values()
    with op.batch_alter_table("applications") as batch_op:
        batch_op.create_check_constraint(CONSTRAINT, sa.column("environment").in_(ALLOWED))


def downgrade() -> None:
    with op.batch_alter_table("applications") as batch_op:
        batch_op.drop_constraint(op.f("ck_applications_environment"), type_="check")
