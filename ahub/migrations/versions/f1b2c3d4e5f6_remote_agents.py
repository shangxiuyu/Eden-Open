"""persist tenant-scoped hosted remote Agent registrations

Revision ID: f1b2c3d4e5f6
Revises: e4a1c6b8d902
"""

from alembic import op
import sqlalchemy as sa


revision = "f1b2c3d4e5f6"
down_revision = "e4a1c6b8d902"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remote_agents",
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("avatar", sa.String(), nullable=True),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("raw_fallback", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("agent_id"),
    )
    op.create_index("ix_remote_agents_tenant_id", "remote_agents", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_remote_agents_tenant_id", table_name="remote_agents")
    op.drop_table("remote_agents")
