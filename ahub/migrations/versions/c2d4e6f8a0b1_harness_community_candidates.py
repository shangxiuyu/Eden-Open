"""add read-only Harness community candidate queue

Revision ID: c2d4e6f8a0b1
Revises: a8f1c3d5e7b9
"""

from alembic import op
import sqlalchemy as sa


revision = "c2d4e6f8a0b1"
down_revision = "a8f1c3d5e7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "harness_community_candidates",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("repository_url", sa.String(), nullable=False),
        sa.Column("candidate_json", sa.JSON(), nullable=False),
        sa.Column("review_status", sa.String(), nullable=False),
        sa.Column("reviewed_by", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_id",
            "external_id",
            name="uq_harness_community_candidates_source_external",
        ),
    )
    op.create_index(
        "ix_harness_community_candidates_source_id",
        "harness_community_candidates",
        ["source_id"],
    )
    op.create_index(
        "ix_harness_community_candidates_review_status",
        "harness_community_candidates",
        ["review_status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_harness_community_candidates_review_status",
        table_name="harness_community_candidates",
    )
    op.drop_index(
        "ix_harness_community_candidates_source_id",
        table_name="harness_community_candidates",
    )
    op.drop_table("harness_community_candidates")
