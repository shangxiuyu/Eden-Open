"""make tenant ownership explicit and non-null

Revision ID: b4d9c1e7a2f0
Revises: 7524ef608f3a
Create Date: 2026-08-01 10:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = "b4d9c1e7a2f0"
down_revision: Union[str, Sequence[str], None] = "7524ef608f3a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SYSTEM_TENANT_ID = "system"
UNASSIGNED_TENANT_ID = "__unassigned__"
_LEGACY_TENANT_IDS = ("WebUser", "guest", "local-default")


_OWNER_COLUMNS = (
    ("agent_accounts", "owner_user_id", True),
    ("agent_deletions", "owner_user_id", True),
    ("agent_dreams", "owner_user_id", True),
    ("agent_heartbeat_interactions", "owner_user_id", True),
    ("agent_heartbeat_settings", "owner_user_id", False),
    ("agent_mails", "owner_user_id", True),
    ("agent_ownership", "owner_user_id", True),
    ("articles", "owner_user_id", True),
    ("favorite_contact_settings", "owner_user_id", False),
    ("favorites", "owner_user_id", True),
    ("miniprogram_ownership", "owner_user_id", True),
    ("moments", "owner_user_id", True),
    ("rooms", "owner_user_id", True),
    ("agent_mail_jobs", "owner_user_id", True),
)

_DERIVED_TENANT_TABLES = (
    "messages",
    "session_mini_program_states",
    "agent_heartbeat_states",
    "agent_personas",
    "agent_moment_settings",
    "moment_invites",
    "red_packets",
    "red_packet_claims",
    "webagent_adapters",
)


def _index_exists(table: str, name: str) -> bool:
    if context.is_offline_mode():
        return name.startswith("ix_")
    return any(index.get("name") == name for index in sa.inspect(op.get_bind()).get_indexes(table))


def _unique_constraint_exists(table: str, name: str) -> bool:
    if context.is_offline_mode():
        return name in {
            "uq_subscriptions_user_agent",
            "uq_token_operations_actor_key",
        }
    return any(
        constraint.get("name") == name
        for constraint in sa.inspect(op.get_bind()).get_unique_constraints(table)
    )


def _rename_column(table: str, old_name: str, indexed: bool) -> None:
    with op.batch_alter_table(table) as batch:
        if indexed and _index_exists(table, f"ix_{table}_{old_name}"):
            batch.drop_index(f"ix_{table}_{old_name}")
        batch.alter_column(
            old_name,
            new_column_name="tenant_id",
            existing_type=sa.String(),
        )
    if indexed:
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"], unique=False)


def _add_tenant_column(table: str) -> None:
    with op.batch_alter_table(table) as batch:
        batch.add_column(sa.Column("tenant_id", sa.String(), nullable=True))


def _require_tenant_column(table: str, *, create_index: bool = True) -> None:
    with op.batch_alter_table(table) as batch:
        batch.alter_column("tenant_id", existing_type=sa.String(), nullable=False)
    if create_index:
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"], unique=False)


def _normalise_direct_tenant(table: str) -> None:
    op.get_bind().execute(
        sa.text(
            f"""
            UPDATE {table}
            SET tenant_id = CASE
                WHEN tenant_id IS NULL OR trim(tenant_id) = '' THEN :unassigned
                WHEN tenant_id IN :legacy_ids THEN :unassigned
                WHEN tenant_id = :system THEN :system
                WHEN EXISTS (SELECT 1 FROM users WHERE users.id = {table}.tenant_id)
                    THEN tenant_id
                ELSE :unassigned
            END
            """
        ).bindparams(sa.bindparam("legacy_ids", expanding=True)),
        {
            "unassigned": UNASSIGNED_TENANT_ID,
            "legacy_ids": list(_LEGACY_TENANT_IDS),
            "system": SYSTEM_TENANT_ID,
        },
    )


def _normalise_wallet_tenants() -> None:
    op.get_bind().execute(
        sa.text(
            """
            CREATE TEMPORARY TABLE wallets_migrated AS
            SELECT tenant_id, SUM(balance) AS balance, MAX(updated_at) AS updated_at
            FROM (
                SELECT
                    CASE
                        WHEN tenant_id IS NULL OR trim(tenant_id) = '' THEN :unassigned
                        WHEN tenant_id IN :legacy_ids THEN :unassigned
                        WHEN tenant_id IN ('__platform__', '__redpacket__', :system) THEN :system
                        WHEN EXISTS (SELECT 1 FROM users WHERE users.id = wallets.tenant_id)
                            THEN tenant_id
                        ELSE :unassigned
                    END AS tenant_id,
                    balance,
                    updated_at
                FROM wallets
            )
            GROUP BY tenant_id
            """
        ).bindparams(sa.bindparam("legacy_ids", expanding=True)),
        {
            "unassigned": UNASSIGNED_TENANT_ID,
            "legacy_ids": list(_LEGACY_TENANT_IDS),
            "system": SYSTEM_TENANT_ID,
        },
    )
    op.get_bind().execute(sa.text("DELETE FROM wallets"))
    op.get_bind().execute(
        sa.text(
            """
            INSERT INTO wallets (tenant_id, balance, updated_at)
            SELECT tenant_id, balance, updated_at FROM wallets_migrated
            """
        )
    )
    op.get_bind().execute(sa.text("DROP TABLE wallets_migrated"))


def _set_derived_tenant(table: str, select_sql: str) -> None:
    op.get_bind().execute(
        sa.text(
            f"UPDATE {table} SET tenant_id = COALESCE(({select_sql}), :unassigned)"
        ),
        {"unassigned": UNASSIGNED_TENANT_ID},
    )


def upgrade() -> None:
    # Preserve the existing owner values under their semantically explicit name.
    for table, column, indexed in _OWNER_COLUMNS:
        _rename_column(table, column, indexed)

    # These identifiers were tenant identifiers in practice, even though the old
    # schema called them user/actor ids.
    with op.batch_alter_table("subscriptions") as batch:
        if _unique_constraint_exists("subscriptions", "uq_subscriptions_user_agent"):
            batch.drop_constraint("uq_subscriptions_user_agent", type_="unique")
        for legacy_index in ("uq_subscriptions_user_agent", "ux_subscription_user_agent"):
            if _index_exists("subscriptions", legacy_index):
                batch.drop_index(legacy_index)
        batch.alter_column("user_id", new_column_name="tenant_id", existing_type=sa.String())
        batch.create_unique_constraint("uq_subscriptions_tenant_agent", ["tenant_id", "agent_id"])
    op.create_index("ix_subscriptions_tenant_id", "subscriptions", ["tenant_id"], unique=False)
    with op.batch_alter_table("wallets") as batch:
        batch.alter_column("user_id", new_column_name="tenant_id", existing_type=sa.String())
    with op.batch_alter_table("token_transactions") as batch:
        batch.alter_column("user_id", new_column_name="tenant_id", existing_type=sa.String())
    op.create_index("ix_token_transactions_tenant_id", "token_transactions", ["tenant_id"], unique=False)
    with op.batch_alter_table("token_operations") as batch:
        for legacy_constraint in (
            "uq_token_operations_actor_key",
            "uq_token_operation_actor_key",
        ):
            if _unique_constraint_exists("token_operations", legacy_constraint):
                batch.drop_constraint(legacy_constraint, type_="unique")
        if _index_exists("token_operations", "ix_token_operations_actor_id"):
            batch.drop_index("ix_token_operations_actor_id")
        batch.alter_column("actor_id", new_column_name="tenant_id", existing_type=sa.String())
        batch.create_unique_constraint("uq_token_operations_tenant_key", ["tenant_id", "idempotency_key"])
    op.create_index("ix_token_operations_tenant_id", "token_operations", ["tenant_id"], unique=False)

    for table in _DERIVED_TENANT_TABLES:
        _add_tenant_column(table)

    # Directly owned resources must only retain known tenants. Ambiguous values
    # are deliberately quarantined, never made public or silently assigned.
    for table, _column, _indexed in _OWNER_COLUMNS:
        _normalise_direct_tenant(table)
    for table in ("subscriptions", "token_transactions", "token_operations"):
        _normalise_direct_tenant(table)
    _normalise_wallet_tenants()
    op.get_bind().execute(
        sa.text(
            "UPDATE wallets SET tenant_id = :system "
            "WHERE tenant_id IN ('__platform__', '__redpacket__')"
        ),
        {"system": SYSTEM_TENANT_ID},
    )
    op.get_bind().execute(
        sa.text(
            "UPDATE token_transactions SET tenant_id = :system "
            "WHERE tenant_id IN ('__platform__', '__redpacket__')"
        ),
        {"system": SYSTEM_TENANT_ID},
    )

    _set_derived_tenant(
        "messages",
        "SELECT rooms.tenant_id FROM rooms WHERE rooms.id = messages.room_id",
    )
    op.get_bind().execute(
        sa.text(
            """
            UPDATE session_mini_program_states
            SET tenant_id = CASE
                WHEN (SELECT tenant_id FROM rooms WHERE rooms.id = session_mini_program_states.session_id)
                   = (SELECT tenant_id FROM miniprogram_ownership
                      WHERE miniprogram_ownership.app_id = session_mini_program_states.app_id)
                THEN (SELECT tenant_id FROM rooms WHERE rooms.id = session_mini_program_states.session_id)
                ELSE :unassigned
            END
            """
        ),
        {"unassigned": UNASSIGNED_TENANT_ID},
    )
    _set_derived_tenant(
        "agent_heartbeat_states",
        "SELECT rooms.tenant_id FROM rooms WHERE rooms.id = agent_heartbeat_states.room_id",
    )
    for table in ("agent_personas", "agent_moment_settings", "moment_invites"):
        _set_derived_tenant(
            table,
            f"SELECT agent_ownership.tenant_id FROM agent_ownership "
            f"WHERE agent_ownership.agent_id = {table}.agent_id",
        )
    _set_derived_tenant(
        "red_packets",
        "SELECT rooms.tenant_id FROM rooms WHERE rooms.id = red_packets.room_id",
    )
    _set_derived_tenant(
        "red_packet_claims",
        "SELECT red_packets.tenant_id FROM red_packets "
        "WHERE red_packets.id = red_packet_claims.red_packet_id",
    )
    # A web adapter is platform configuration, never shared anonymous tenant data.
    op.get_bind().execute(
        sa.text("UPDATE webagent_adapters SET tenant_id = :system"),
        {"system": SYSTEM_TENANT_ID},
    )

    # Mail can be inferred from the recipient agent when the legacy owner was
    # absent/unknown; jobs inherit their parent mail's resulting tenant.
    op.get_bind().execute(
        sa.text(
            """
            UPDATE agent_mails
            SET tenant_id = (
                SELECT agent_ownership.tenant_id FROM agent_ownership
                WHERE agent_ownership.agent_id = agent_mails.to_agent_id
            )
            WHERE tenant_id = :unassigned
              AND EXISTS (
                SELECT 1 FROM agent_ownership
                WHERE agent_ownership.agent_id = agent_mails.to_agent_id
            )
            """
        ),
        {"unassigned": UNASSIGNED_TENANT_ID},
    )
    op.get_bind().execute(
        sa.text(
            """
            UPDATE agent_mail_jobs
            SET tenant_id = (
                SELECT agent_mails.tenant_id FROM agent_mails
                WHERE agent_mails.id = agent_mail_jobs.mail_id
            )
            WHERE EXISTS (SELECT 1 FROM agent_mails WHERE agent_mails.id = agent_mail_jobs.mail_id)
            """
        )
    )

    for table, _column, _indexed in _OWNER_COLUMNS:
        _require_tenant_column(table, create_index=False)
    for table in ("subscriptions", "token_transactions", "token_operations"):
        _require_tenant_column(table, create_index=False)
    for table in _DERIVED_TENANT_TABLES:
        _require_tenant_column(table)


def _has_rows(table: str) -> bool:
    return bool(op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).scalar())


def downgrade() -> None:
    # The baseline cannot represent tenant ownership for these tables. Refuse a
    # downgrade rather than preserving rows while silently dropping that boundary.
    populated_added_columns = [table for table in _DERIVED_TENANT_TABLES if _has_rows(table)]
    if populated_added_columns:
        raise RuntimeError(
            "Refusing tenant-schema downgrade because it would discard tenant ownership "
            f"from populated tables: {', '.join(populated_added_columns)}"
        )

    for table in _DERIVED_TENANT_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_tenant_id")
            batch.drop_column("tenant_id")

    with op.batch_alter_table("token_operations") as batch:
        batch.drop_constraint("uq_token_operations_tenant_key", type_="unique")
        batch.drop_index("ix_token_operations_tenant_id")
        batch.alter_column("tenant_id", new_column_name="actor_id", existing_type=sa.String())
        batch.create_unique_constraint("uq_token_operations_actor_key", ["actor_id", "idempotency_key"])
    op.create_index("ix_token_operations_actor_id", "token_operations", ["actor_id"], unique=False)
    with op.batch_alter_table("token_transactions") as batch:
        batch.drop_index("ix_token_transactions_tenant_id")
        batch.alter_column("tenant_id", new_column_name="user_id", existing_type=sa.String())
    with op.batch_alter_table("wallets") as batch:
        batch.alter_column("tenant_id", new_column_name="user_id", existing_type=sa.String())
    with op.batch_alter_table("subscriptions") as batch:
        batch.drop_constraint("uq_subscriptions_tenant_agent", type_="unique")
        batch.drop_index("ix_subscriptions_tenant_id")
        batch.alter_column("tenant_id", new_column_name="user_id", existing_type=sa.String())
        batch.create_unique_constraint("uq_subscriptions_user_agent", ["user_id", "agent_id"])

    for table, column, indexed in reversed(_OWNER_COLUMNS):
        with op.batch_alter_table(table) as batch:
            if indexed:
                batch.drop_index(f"ix_{table}_tenant_id")
            batch.alter_column("tenant_id", new_column_name=column, existing_type=sa.String())
        if indexed:
            op.create_index(f"ix_{table}_{column}", table, [column], unique=False)
