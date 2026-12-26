"""Contas de administrador

Revision ID: e4b7d2c9a6f1
Revises: c7e9a1b3d5f8
Create Date: 2026-12-26
"""

import sqlalchemy as sa
from alembic import op

revision = "e4b7d2c9a6f1"
down_revision = "c7e9a1b3d5f8"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("usuarios") as batch_op:
        batch_op.add_column(sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table("usuarios") as batch_op:
        batch_op.drop_column("is_admin")
