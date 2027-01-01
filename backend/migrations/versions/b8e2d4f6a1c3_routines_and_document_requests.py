"""Rotinas salvas e pedidos de documentos por link

Revision ID: b8e2d4f6a1c3
Revises: a9d3f7b1c5e2
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op

revision = "b8e2d4f6a1c3"
down_revision = "a9d3f7b1c5e2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "saved_routines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_saved_routines_user_id", "saved_routines", ["user_id"])

    op.create_table(
        "document_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("token", sa.String(64), nullable=False, unique=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("message", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_document_requests_user_id", "document_requests", ["user_id"])
    op.create_index("ix_document_requests_expires_at", "document_requests", ["expires_at"])

    op.create_table(
        "document_request_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("document_requests.id"), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_document_request_items_request_id", "document_request_items", ["request_id"])

    op.create_table(
        "document_request_files",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("document_request_items.id"), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("storage_filename", sa.String(80), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_document_request_files_item_id", "document_request_files", ["item_id"])


def downgrade():
    op.drop_table("document_request_files")
    op.drop_table("document_request_items")
    op.drop_table("document_requests")
    op.drop_table("saved_routines")
