"""drop C4 (dsl/workspace) columns from architecture_snapshots

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SCHEMA = "archdiscovery"


def _columns(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(table, schema=SCHEMA)}


def upgrade() -> None:
    existing = _columns("architecture_snapshots")
    for name in ("dsl", "workspace"):
        if name in existing:
            op.drop_column("architecture_snapshots", name, schema=SCHEMA)


def downgrade() -> None:
    existing = _columns("architecture_snapshots")
    if "dsl" not in existing:
        op.add_column(
            "architecture_snapshots",
            sa.Column("dsl", sa.Text(), nullable=True),
            schema=SCHEMA,
        )
    if "workspace" not in existing:
        op.add_column(
            "architecture_snapshots",
            sa.Column("workspace", sa.JSON(), nullable=True),
            schema=SCHEMA,
        )
