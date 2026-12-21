"""Foto da conta Google no perfil

Revision ID: a3c5e7f9b2d4
Revises: f8b2d6a4c1e3
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "a3c5e7f9b2d4"
down_revision = "f8b2d6a4c1e3"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("usuarios") as batch_op:
        batch_op.add_column(sa.Column("picture_url", sa.String(length=500), nullable=True))


def downgrade():
    with op.batch_alter_table("usuarios") as batch_op:
        batch_op.drop_column("picture_url")
