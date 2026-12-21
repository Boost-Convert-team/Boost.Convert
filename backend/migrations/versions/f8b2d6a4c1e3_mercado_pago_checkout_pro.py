"""Mercado Pago Checkout Pro: PRO pago por período, via Pix ou cartão

Revision ID: f8b2d6a4c1e3
Revises: e1a7c3b5d9f2
Create Date: 2026-12-20

O PRO dado à mão continua sem prazo (pro_until vazio). Cada pagamento
aprovado soma um mês ou um ano a pro_until.
"""

import sqlalchemy as sa
from alembic import op

revision = "f8b2d6a4c1e3"
down_revision = "e1a7c3b5d9f2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("usuarios") as batch_op:
        batch_op.add_column(sa.Column("pro_until", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "billing_checkouts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("billing_cycle", sa.String(length=20), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_billing_checkouts_user_id", "billing_checkouts", ["user_id"])

    op.create_table(
        "billing_payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_payment_id", sa.String(length=40), nullable=False, unique=True),
        sa.Column("checkout_id", sa.String(length=36), sa.ForeignKey("billing_checkouts.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_billing_payments_checkout_id", "billing_payments", ["checkout_id"])
    op.create_index("ix_billing_payments_user_id", "billing_payments", ["user_id"])


def downgrade():
    op.drop_index("ix_billing_payments_user_id", table_name="billing_payments")
    op.drop_index("ix_billing_payments_checkout_id", table_name="billing_payments")
    op.drop_table("billing_payments")
    op.drop_index("ix_billing_checkouts_user_id", table_name="billing_checkouts")
    op.drop_table("billing_checkouts")

    with op.batch_alter_table("usuarios") as batch_op:
        batch_op.drop_column("pro_until")
