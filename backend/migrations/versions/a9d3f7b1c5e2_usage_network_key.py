"""Limite grátis por internet para quem converte sem conta

Revision ID: a9d3f7b1c5e2
Revises: e4b7d2c9a6f1
Create Date: 2026-12-29
"""

import sqlalchemy as sa
from alembic import op

revision = "a9d3f7b1c5e2"
down_revision = "e4b7d2c9a6f1"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("daily_usages") as batch_op:
        batch_op.add_column(sa.Column("network_key", sa.String(64), nullable=True))
        batch_op.create_index("ix_daily_usages_network_key", ["network_key"])


def downgrade():
    with op.batch_alter_table("daily_usages") as batch_op:
        batch_op.drop_index("ix_daily_usages_network_key")
        batch_op.drop_column("network_key")
