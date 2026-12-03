"""Versioned database migration and revision checks for CLI and startup."""

from __future__ import annotations

import asyncio
import os
import hashlib
import json
from pathlib import Path
from typing import Optional

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_CONFIG_PATH = REPOSITORY_ROOT / "alembic.ini"


class SchemaRevisionError(RuntimeError):
    pass


# Filled from the reviewed baseline schema. This is intentionally a constant,
# not a hash of live ORM metadata, so model edits cannot silently authorize an
# unrelated legacy database for stamping.
BASELINE_SQLITE_SCHEMA_FINGERPRINT = (
    "704e83c2648852c95aa08a8b58c5cdc346e4935c43f7283a9090cf822da798e4"
)
# Updated by the tenant-schema migration test. Kept as an explicit reviewed
# value for the same reason as the baseline fingerprint above.
CURRENT_SQLITE_SCHEMA_FINGERPRINT = (
    "fc566baa6e2ecb65c69cc7a38f71f2c419b2b930e6d91a2cb085cde6b925a188"
)
LEGACY_RUNTIME_SCHEMA_FINGERPRINT = (
    "b540857ca05c0ce08e864879a9023e039c335c5928d24be302cab7e847543b84"
)
LEGACY_DESKTOP_PRE_ALEMBIC_SCHEMA_FINGERPRINT = (
    "d09f5669ed96ee5b555a07ffa1ad3e92d06245b7a256459ef5886a856a892660"
)
LEGACY_REDUNDANT_INDEXES = (
    "uq_red_packet_claims_packet_claimer",
    "uq_subscriptions_user_agent",
)
LEGACY_DESKTOP_PRE_ALEMBIC_INDEXES = (
    ("ix_articles_account_id", "articles", "account_id"),
    ("ix_articles_owner_user_id", "articles", "owner_user_id"),
    ("ix_favorites_owner_user_id", "favorites", "owner_user_id"),
    ("ix_moments_owner_user_id", "moments", "owner_user_id"),
    ("ix_rooms_owner_user_id", "rooms", "owner_user_id"),
)
SYSTEM_TENANT_ID = "system"
UNASSIGNED_TENANT_ID = "__unassigned__"


def normalize_database_url(url: Optional[str] = None) -> str:
    selected = (url or os.environ.get("DATABASE_URL", "")).strip()
    if selected.startswith("postgres://"):
        selected = "postgresql://" + selected[len("postgres://"):]
    if selected.startswith("postgresql://"):
        selected = "postgresql+asyncpg://" + selected[len("postgresql://"):]
    if selected:
        if selected.startswith("sqlite:///"):
            raw_path = selected[len("sqlite:///"):]
            if raw_path and raw_path != ":memory:":
                raw_path = os.path.expanduser(raw_path)
            return f"sqlite+aiosqlite:///{raw_path}"
        if selected.startswith("sqlite+aiosqlite:///"):
            raw_path = selected[len("sqlite+aiosqlite:///"):]
            if raw_path and raw_path != ":memory:":
                raw_path = os.path.expanduser(raw_path)
            return f"sqlite+aiosqlite:///{raw_path}"
        return selected
    path = os.environ.get("AHUB_DB_PATH", "").strip() or "ahub.db"
    if path.startswith(("sqlite+aiosqlite:///", "sqlite:///")):
        return normalize_database_url(path)
    if path != ":memory:":
        path = os.path.expanduser(path)
    return f"sqlite+aiosqlite:///{path}"


def migration_config(url: Optional[str] = None) -> Config:
    config = Config(str(ALEMBIC_CONFIG_PATH))
    config.set_main_option("script_location", str(REPOSITORY_ROOT / "ahub/migrations"))
    config.set_main_option("sqlalchemy.url", normalize_database_url(url).replace("%", "%%"))
    return config


def head_revision() -> str:
    heads = ScriptDirectory.from_config(migration_config()).get_heads()
    if len(heads) != 1:
        raise SchemaRevisionError(f"Expected exactly one migration head, found {heads}")
    return heads[0]


def upgrade_database(url: Optional[str] = None, revision: str = "head") -> None:
    command.upgrade(migration_config(url), revision)


def downgrade_database(url: Optional[str] = None, revision: str = "base") -> None:
    command.downgrade(migration_config(url), revision)


def stamp_database(url: Optional[str], revision: str = "head") -> None:
    command.stamp(migration_config(url), revision)


async def current_revision(url: Optional[str] = None) -> Optional[str]:
    engine = create_async_engine(normalize_database_url(url))
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(
                lambda sync_connection: MigrationContext.configure(
                    sync_connection
                ).get_current_revision()
            )
    finally:
        await engine.dispose()


def _schema_description(sync_connection) -> dict[str, object]:
    inspector = inspect(sync_connection)
    excluded = {"alembic_version", "desktop_data_migrations"}
    description: dict[str, object] = {}
    for table in sorted(set(inspector.get_table_names()) - excluded):
        primary_key = tuple(
            sorted((inspector.get_pk_constraint(table) or {}).get("constrained_columns") or ())
        )
        columns = [
            {
                "name": column["name"],
                "type": str(column["type"]).upper(),
                "nullable": bool(column.get("nullable", True)),
                "primary_key": column["name"] in primary_key,
            }
            for column in inspector.get_columns(table)
        ]
        unique_sets = {
            tuple(sorted(constraint.get("column_names") or ()))
            for constraint in inspector.get_unique_constraints(table)
            if constraint.get("column_names")
        }
        indexes = {
            (
                tuple(index.get("column_names") or ()),
                bool(index.get("unique", False)),
            )
            for index in inspector.get_indexes(table)
            if index.get("column_names")
        }
        foreign_keys = {
            (
                tuple(foreign_key.get("constrained_columns") or ()),
                foreign_key.get("referred_table"),
                tuple(foreign_key.get("referred_columns") or ()),
            )
            for foreign_key in inspector.get_foreign_keys(table)
        }
        description[table] = {
            "columns": columns,
            "unique": sorted(unique_sets),
            "indexes": sorted(indexes),
            "foreign_keys": sorted(foreign_keys),
        }
    return description


async def schema_fingerprint(url: Optional[str] = None) -> tuple[str, tuple[str, ...]]:
    engine = create_async_engine(normalize_database_url(url))
    try:
        async with engine.connect() as connection:
            description = await connection.run_sync(_schema_description)
    finally:
        await engine.dispose()
    canonical = json.dumps(description, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return digest, tuple(description)


async def bridge_legacy_database(
    url: Optional[str] = None,
    *,
    apply: bool = False,
) -> dict[str, object]:
    selected_url = normalize_database_url(url)
    if not selected_url.startswith("sqlite"):
        raise SchemaRevisionError("The legacy bridge supports local SQLite databases only")
    revision = await current_revision(selected_url)
    if revision:
        raise SchemaRevisionError(
            f"Database is already versioned at {revision}; use the normal upgrade command"
        )
    fingerprint, tables = await schema_fingerprint(selected_url)
    if fingerprint == BASELINE_SQLITE_SCHEMA_FINGERPRINT:
        actions = ["stamp baseline head"]
    elif fingerprint == LEGACY_DESKTOP_PRE_ALEMBIC_SCHEMA_FINGERPRINT:
        actions = [
            *(f"create missing index {name}" for name, _table, _column in LEGACY_DESKTOP_PRE_ALEMBIC_INDEXES),
            "stamp baseline head",
        ]
    elif fingerprint == LEGACY_RUNTIME_SCHEMA_FINGERPRINT:
        actions = [
            *(f"drop redundant index {name}" for name in LEGACY_REDUNDANT_INDEXES),
            "stamp baseline head",
        ]
    else:
        raise SchemaRevisionError(
            f"Unknown legacy schema fingerprint {fingerprint} for tables {list(tables)}"
        )
    result = {
        "fingerprint": fingerprint,
        "tables": list(tables),
        "revision": "7524ef608f3a",
        "actions": actions,
        "applied": apply,
    }
    if apply:
        if fingerprint in {
            LEGACY_RUNTIME_SCHEMA_FINGERPRINT,
            LEGACY_DESKTOP_PRE_ALEMBIC_SCHEMA_FINGERPRINT,
        }:
            engine = create_async_engine(selected_url)
            try:
                async with engine.begin() as connection:
                    if fingerprint == LEGACY_RUNTIME_SCHEMA_FINGERPRINT:
                        for index_name in LEGACY_REDUNDANT_INDEXES:
                            await connection.exec_driver_sql(
                                f'DROP INDEX IF EXISTS "{index_name}"'
                            )
                    if fingerprint == LEGACY_DESKTOP_PRE_ALEMBIC_SCHEMA_FINGERPRINT:
                        for index_name, table_name, column_name in LEGACY_DESKTOP_PRE_ALEMBIC_INDEXES:
                            await connection.exec_driver_sql(
                                f'CREATE INDEX IF NOT EXISTS "{index_name}" '
                                f'ON "{table_name}" ("{column_name}")'
                            )
            finally:
                await engine.dispose()
            if fingerprint == LEGACY_RUNTIME_SCHEMA_FINGERPRINT:
                migrated_fingerprint, _ = await schema_fingerprint(selected_url)
                if migrated_fingerprint != BASELINE_SQLITE_SCHEMA_FINGERPRINT:
                    raise SchemaRevisionError(
                        "Legacy bridge actions did not produce the reviewed baseline fingerprint"
                    )
        await asyncio.to_thread(stamp_database, selected_url, "7524ef608f3a")
    return result


async def prepare_local_database(url: Optional[str] = None) -> dict[str, object]:
    """Controlled desktop upgrade: empty/versioned DBs upgrade, reviewed legacy stamps."""
    selected_url = normalize_database_url(url)
    revision = await current_revision(selected_url)
    expected = head_revision()
    if revision == expected:
        return {"status": "current", "revision": revision}
    if revision:
        await asyncio.to_thread(upgrade_database, selected_url)
        return {"status": "upgraded", "revision": expected}

    _fingerprint, tables = await schema_fingerprint(selected_url)
    if not tables:
        await asyncio.to_thread(upgrade_database, selected_url)
        return {"status": "initialized", "revision": expected}

    bridged = await bridge_legacy_database(selected_url, apply=True)
    await asyncio.to_thread(upgrade_database, selected_url)
    return {"status": "bridged", "revision": expected, **bridged}


async def require_current_revision(url: Optional[str] = None) -> str:
    current = await current_revision(url)
    expected = head_revision()
    if current != expected:
        raise SchemaRevisionError(
            f"Database revision is {current or 'unversioned'}; expected {expected}. "
            "Run `python -m ahub.cli db upgrade` for an empty/versioned database "
            "or use the explicit legacy bridge for an existing unversioned database."
        )
    return current


def _tenant_tables(sync_connection) -> tuple[str, ...]:
    inspector = inspect(sync_connection)
    tables = []
    for table in inspector.get_table_names():
        if table in {"alembic_version", "desktop_data_migrations", "users"}:
            continue
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "tenant_id" in columns:
            tables.append(table)
    return tuple(sorted(tables))


async def legacy_tenant_report(url: Optional[str] = None) -> dict[str, object]:
    """Return quarantined legacy rows without exposing their contents."""
    engine = create_async_engine(normalize_database_url(url))
    try:
        async with engine.connect() as connection:
            tables = await connection.run_sync(_tenant_tables)
            counts: dict[str, int] = {}
            for table in tables:
                value = await connection.execute(
                    text(f"SELECT COUNT(*) FROM {table} WHERE tenant_id = :tenant_id"),
                    {"tenant_id": UNASSIGNED_TENANT_ID},
                )
                counts[table] = int(value.scalar_one())
    finally:
        await engine.dispose()
    nonzero = {table: count for table, count in counts.items() if count}
    return {
        "tenantId": UNASSIGNED_TENANT_ID,
        "tables": nonzero,
        "total": sum(nonzero.values()),
    }


async def assign_legacy_tenant_data(
    url: Optional[str],
    *,
    tenant_id: str,
    apply: bool = False,
) -> dict[str, object]:
    """Preview or assign explicitly quarantined rows to a real tenant/system."""
    selected_tenant = str(tenant_id or "").strip()
    if not selected_tenant or selected_tenant == UNASSIGNED_TENANT_ID:
        raise SchemaRevisionError("tenant_id must name a user tenant or system")
    await require_current_revision(url)
    engine = create_async_engine(normalize_database_url(url))
    try:
        async with engine.begin() as connection:
            if selected_tenant != SYSTEM_TENANT_ID:
                user = await connection.execute(
                    text("SELECT 1 FROM users WHERE id = :tenant_id"),
                    {"tenant_id": selected_tenant},
                )
                if user.scalar_one_or_none() is None:
                    raise SchemaRevisionError(
                        "tenant_id must reference an existing users.id or the system tenant"
                    )
            tables = await connection.run_sync(_tenant_tables)
            counts: dict[str, int] = {}
            for table in tables:
                count = await connection.execute(
                    text(f"SELECT COUNT(*) FROM {table} WHERE tenant_id = :tenant_id"),
                    {"tenant_id": UNASSIGNED_TENANT_ID},
                )
                value = int(count.scalar_one())
                if value:
                    counts[table] = value
            if apply:
                for table in counts:
                    await connection.execute(
                        text(
                            f"UPDATE {table} SET tenant_id = :target "
                            "WHERE tenant_id = :legacy"
                        ),
                        {"target": selected_tenant, "legacy": UNASSIGNED_TENANT_ID},
                    )
    finally:
        await engine.dispose()
    return {
        "tenantId": selected_tenant,
        "tables": counts,
        "total": sum(counts.values()),
        "applied": apply,
    }


async def require_assigned_tenant_data(url: Optional[str] = None) -> None:
    report = await legacy_tenant_report(url)
    if report["total"]:
        raise SchemaRevisionError(
            "Hosted mode refuses quarantined legacy tenant data: "
            f"{report['tables']}. Preview and explicitly assign it with "
            "`ahub db assign-legacy --tenant-id <users.id|system> --apply`."
        )
