"""Tentativas de cada conversão, para retomar a fila depois de um reinício

Revision ID: b6d8f1a3c5e7
Revises: a3c5e7f9b2d4
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "b6d8f1a3c5e7"
down_revision = "a3c5e7f9b2d4"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("conversion_jobs") as batch_op:
        batch_op.add_column(sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    with op.batch_alter_table("conversion_jobs") as batch_op:
        batch_op.drop_column("attempts")
