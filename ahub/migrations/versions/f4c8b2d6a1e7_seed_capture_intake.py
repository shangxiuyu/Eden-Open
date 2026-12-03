"""add the captured-conversation intake store

Revision ID: f4c8b2d6a1e7
Revises: e3b7a1c9d2f4

Deliberately carries no tenant_id.  Captured conversations are single-machine
data: a tenant_id column would pull these tables into the hosted-mode tenant
sweep, and `require_assigned_tenant_data` runs unconditionally at hosted
startup — one unassigned row would set db_ready=False and degrade the whole
boot.  Also deliberately avoids the append-only trigger pattern from
audit_events: this table must accept supersede updates, and a trigger hit
inside the tenant sweep's single transaction aborts assignment for every table.
"""

from alembic import op
import sqlalchemy as sa


revision = "f4c8b2d6a1e7"
down_revision = "e3b7a1c9d2f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "captured_conversations",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("capture_key", sa.String(), nullable=False),
        sa.Column("source_host", sa.String(), nullable=False),
        sa.Column("conversation_id", sa.String(), nullable=False),
        sa.Column("id_kind", sa.String(), nullable=False, server_default="unknown"),
        sa.Column("url", sa.Text(), nullable=False, server_default=""),
        sa.Column("title", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_kind", sa.String(), nullable=False, server_default="unknown"),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content_revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_updated_at", sa.DateTime(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "capture_key",
            "source_host",
            "conversation_id",
            name="uq_captured_conversations_key_host_conv",
        ),
    )
    op.create_index(
        "ix_captured_conversations_host_updated",
        "captured_conversations",
        ["source_host", "source_updated_at"],
    )
    op.create_index(
        "ix_captured_conversations_updated",
        "captured_conversations",
        ["source_updated_at"],
    )

    op.create_table(
        "captured_conversation_aliases",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("conversation_pk", sa.String(), nullable=False),
        sa.Column("capture_key", sa.String(), nullable=False),
        sa.Column("source_host", sa.String(), nullable=False),
        sa.Column("alias", sa.String(), nullable=False),
        sa.Column("alias_kind", sa.String(), nullable=False, server_default="url"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_pk"], ["captured_conversations.id"],
            name="fk_captured_conversation_aliases_conversation_pk",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "capture_key",
            "source_host",
            "alias",
            name="uq_captured_conversation_aliases_key_host_alias",
        ),
    )
    op.create_index(
        "ix_captured_conversation_aliases_conversation_pk",
        "captured_conversation_aliases",
        ["conversation_pk"],
    )

    op.create_table(
        "captured_messages",
        sa.Column("seq", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("conversation_pk", sa.String(), nullable=False),
        sa.Column("message_key", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("content_hash", sa.String(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("ingest_revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("superseded_at", sa.DateTime(), nullable=True),
        sa.Column("is_canary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("quality_flags_json", sa.JSON(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_pk"], ["captured_conversations.id"],
            name="fk_captured_messages_conversation_pk",
        ),
        sa.PrimaryKeyConstraint("seq"),
        sa.UniqueConstraint(
            "conversation_pk", "message_key", name="uq_captured_messages_conv_key"
        ),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ix_captured_messages_conversation_pk", "captured_messages", ["conversation_pk"]
    )
    op.create_index(
        "ix_captured_messages_conv_seq", "captured_messages", ["conversation_pk", "seq"]
    )
    op.create_index(
        "ix_captured_messages_conv_ordinal",
        "captured_messages",
        ["conversation_pk", "ordinal"],
    )

    op.create_table(
        "captured_distill_cursors",
        sa.Column("conversation_pk", sa.String(), nullable=False),
        sa.Column("last_distilled_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_distilled_message_key", sa.String(), nullable=True),
        sa.Column("last_run_id", sa.String(), nullable=True),
        sa.Column("last_distilled_at", sa.DateTime(), nullable=True),
        sa.Column("last_summary", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("lease_until", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["conversation_pk"], ["captured_conversations.id"],
            name="fk_captured_distill_cursors_conversation_pk",
        ),
        sa.PrimaryKeyConstraint("conversation_pk"),
    )


def downgrade() -> None:
    op.drop_table("captured_distill_cursors")
    op.drop_index("ix_captured_messages_conv_ordinal", table_name="captured_messages")
    op.drop_index("ix_captured_messages_conv_seq", table_name="captured_messages")
    op.drop_index("ix_captured_messages_conversation_pk", table_name="captured_messages")
    op.drop_table("captured_messages")
    op.drop_index(
        "ix_captured_conversation_aliases_conversation_pk",
        table_name="captured_conversation_aliases",
    )
    op.drop_table("captured_conversation_aliases")
    op.drop_index("ix_captured_conversations_updated", table_name="captured_conversations")
    op.drop_index(
        "ix_captured_conversations_host_updated", table_name="captured_conversations"
    )
    op.drop_table("captured_conversations")
