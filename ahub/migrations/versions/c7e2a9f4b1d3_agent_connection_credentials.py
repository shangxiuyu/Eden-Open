"""add tenant-scoped remote agent connection credentials

Revision ID: c7e2a9f4b1d3
Revises: b4d9c1e7a2f0
"""

from alembic import op
import sqlalchemy as sa


revision = "c7e2a9f4b1d3"
down_revision = "b4d9c1e7a2f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_connection_credentials",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("secret_hash", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_connection_credentials_tenant_id", "agent_connection_credentials", ["tenant_id"])
    op.create_index("ix_agent_connection_credentials_agent_id", "agent_connection_credentials", ["agent_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_connection_credentials_agent_id", table_name="agent_connection_credentials")
    op.drop_index("ix_agent_connection_credentials_tenant_id", table_name="agent_connection_credentials")
    op.drop_table("agent_connection_credentials")
