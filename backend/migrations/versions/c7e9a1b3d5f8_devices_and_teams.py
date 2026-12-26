"""Aparelhos conectados, plano Equipe e convites

Revision ID: c7e9a1b3d5f8
Revises: b6d8f1a3c5e7
Create Date: 2026-12-26
"""

import sqlalchemy as sa
from alembic import op

revision = "c7e9a1b3d5f8"
down_revision = "b6d8f1a3c5e7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "account_devices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_account_devices_user_id", "account_devices", ["user_id"])

    op.create_table(
        "teams",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False, unique=True),
        sa.Column("seats", sa.Integer(), nullable=False),
        sa.Column("paid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "team_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("email", sa.String(200), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=True, unique=True),
        sa.Column("invited_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("team_id", "email", name="uq_team_members_team_email"),
    )
    op.create_index("ix_team_members_team_id", "team_members", ["team_id"])

    with op.batch_alter_table("conversion_jobs") as batch_op:
        batch_op.add_column(sa.Column("device_id", sa.String(36), nullable=True))

    with op.batch_alter_table("billing_checkouts") as batch_op:
        batch_op.add_column(sa.Column("team_seats", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("team_seconds", sa.BigInteger(), nullable=True))
        batch_op.add_column(
            sa.Column("adds_seats", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade():
    with op.batch_alter_table("billing_checkouts") as batch_op:
        batch_op.drop_column("adds_seats")
        batch_op.drop_column("team_seconds")
        batch_op.drop_column("team_seats")

    with op.batch_alter_table("conversion_jobs") as batch_op:
        batch_op.drop_column("device_id")

    op.drop_table("team_members")
    op.drop_table("teams")
    op.drop_table("account_devices")
