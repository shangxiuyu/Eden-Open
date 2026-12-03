"""add tenant-scoped upload object metadata

Revision ID: d8f3b0a5c2e4
Revises: c7e2a9f4b1d3
"""

from alembic import op
import sqlalchemy as sa


revision = "d8f3b0a5c2e4"
down_revision = "c7e2a9f4b1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "upload_objects",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("room_id", sa.String(), nullable=True),
        sa.Column("object_key", sa.String(), nullable=False),
        sa.Column("original_name", sa.String(), nullable=False),
        sa.Column("mime_type", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("object_key"),
    )
    op.create_index("ix_upload_objects_tenant_id", "upload_objects", ["tenant_id"])
    op.create_index("ix_upload_objects_room_id", "upload_objects", ["room_id"])


def downgrade() -> None:
    op.drop_index("ix_upload_objects_room_id", table_name="upload_objects")
    op.drop_index("ix_upload_objects_tenant_id", table_name="upload_objects")
    op.drop_table("upload_objects")
