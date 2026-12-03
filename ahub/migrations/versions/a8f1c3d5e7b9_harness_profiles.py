"""add versioned DeepSeek Harness profiles

Revision ID: a8f1c3d5e7b9
Revises: f1b2c3d4e5f6
"""

from alembic import op
import sqlalchemy as sa


revision = "a8f1c3d5e7b9"
down_revision = "f1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "harness_profiles",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_harness_profiles_tenant_name"),
    )
    op.create_index("ix_harness_profiles_tenant_id", "harness_profiles", ["tenant_id"])
    op.create_table(
        "harness_profile_revisions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("profile_id", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("source_revision", sa.Integer(), nullable=True),
        sa.Column("manifest_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id"], ["harness_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "profile_id",
            "revision",
            name="uq_harness_profile_revisions_profile_revision",
        ),
    )
    op.create_index(
        "ix_harness_profile_revisions_profile_id",
        "harness_profile_revisions",
        ["profile_id"],
    )
    op.create_index(
        "ix_harness_profile_revisions_tenant_id",
        "harness_profile_revisions",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_harness_profile_revisions_tenant_id",
        table_name="harness_profile_revisions",
    )
    op.drop_index(
        "ix_harness_profile_revisions_profile_id",
        table_name="harness_profile_revisions",
    )
    op.drop_table("harness_profile_revisions")
    op.drop_index("ix_harness_profiles_tenant_id", table_name="harness_profiles")
    op.drop_table("harness_profiles")
