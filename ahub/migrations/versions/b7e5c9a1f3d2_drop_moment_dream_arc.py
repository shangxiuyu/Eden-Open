"""drop the Moment persona/dream arc and add the heartbeat channel column

Revision ID: b7e5c9a1f3d2
Revises: f4c8b2d6a1e7

Moments no longer run their own scheduler. The AI heartbeat now decides in a
single prompt whether to post to the feed or send the user a private message,
which replaced the weekly invitation, the self-authored persona, and the
"dream" arc that turned a persona's ambition into an auto-written 公众号 serial
or an auto-deployed mini-program. Three tables go with them.

`agent_heartbeat_interactions.channel` records where a proactive message
landed. Only "chat" rows can be answered by replying in a room, and only chat
rows carry the ignored/negative signal used to score an agent's next attempt.

Dropping these tables destroys every stored persona and all serial progress;
there is no backup. That is intentional and was confirmed with the user.
"""

from alembic import op
import sqlalchemy as sa


revision = "b7e5c9a1f3d2"
down_revision = "f4c8b2d6a1e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("moment_invites")
    op.drop_table("agent_dreams")
    op.drop_table("agent_personas")

    with op.batch_alter_table("agent_heartbeat_interactions") as batch:
        batch.add_column(
            sa.Column("channel", sa.String(), nullable=False, server_default="chat")
        )
        batch.create_index(
            "ix_agent_heartbeat_interactions_channel", ["channel"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("agent_heartbeat_interactions") as batch:
        batch.drop_index("ix_agent_heartbeat_interactions_channel")
        batch.drop_column("channel")

    op.create_table(
        "agent_personas",
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("persona", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("agent_id"),
    )
    op.create_index(
        "ix_agent_personas_tenant_id", "agent_personas", ["tenant_id"], unique=False
    )

    op.create_table(
        "agent_dreams",
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("artifact_ref", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("progress_json", sa.JSON(), nullable=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("agent_id"),
    )
    op.create_index(
        "ix_agent_dreams_tenant_id", "agent_dreams", ["tenant_id"], unique=False
    )

    op.create_table(
        "moment_invites",
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("week_key", sa.String(), nullable=False),
        sa.Column("invited_at", sa.DateTime(), nullable=True),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("agent_id"),
    )
    op.create_index(
        "ix_moment_invites_tenant_id", "moment_invites", ["tenant_id"], unique=False
    )
