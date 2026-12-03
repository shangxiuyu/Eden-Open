"""Safe, idempotent migration between local desktop data roots.

Desktop releases must keep user data stable even when the app bundle, product
name, or backend working directory changes. This module merges every compatible
SQLite table from an older data root into the active one, then copies supporting
files that are absent from the new root. It never replaces rows or files that
already exist in the active root.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


MIGRATION_TABLE = "desktop_data_migrations"
SUPPORT_DIRECTORIES = ("uploads", "articles", "tree", "web_captures", "mini_programs")
SUPPORT_FILES = ("ahub.yaml", "llm_config.yaml", "hermes_sessions.json", "kimi_sessions.json", "mimo_sessions.json")
COPY_BATCH_SIZE = 500


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _sqlite_connection(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    return sqlite3.connect(path)


def _table_info(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    return [
        {
            "name": str(row[1]),
            "type": str(row[2] or "").upper(),
            "not_null": bool(row[3]),
            "default": row[4],
            "primary_key": bool(row[5]),
        }
        for row in connection.execute(f"PRAGMA table_info({_quote(table)})")
    ]


def _user_tables(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
          AND name NOT LIKE 'sqlite_%'
          AND name != ?
        ORDER BY name
        """,
        (MIGRATION_TABLE,),
    ).fetchall()
    return [str(row[0]) for row in rows]


def _required_target_columns(target_columns: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        column["name"]: column
        for column in target_columns
        if column["not_null"] and column["default"] is None and not column["primary_key"]
    }


def _fallback_value(column: dict[str, Any]) -> Any:
    column_type = column["type"]
    if any(token in column_type for token in ("INT", "REAL", "NUM", "BOOL")):
        return 0
    if "JSON" in column_type:
        return "{}"
    return ""


def _ensure_migration_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {_quote(MIGRATION_TABLE)} (
            source_path TEXT PRIMARY KEY,
            source_size INTEGER NOT NULL,
            source_mtime_ns INTEGER NOT NULL,
            migrated_at TEXT NOT NULL,
            table_counts_json TEXT NOT NULL
        )
        """
    )


def _source_fingerprint(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def _migration_is_current(connection: sqlite3.Connection, source_path: Path) -> bool:
    try:
        size, mtime_ns = _source_fingerprint(source_path)
    except OSError:
        return True
    row = connection.execute(
        f"""
        SELECT source_size, source_mtime_ns
        FROM {_quote(MIGRATION_TABLE)}
        WHERE source_path = ?
        """,
        (str(source_path),),
    ).fetchone()
    return bool(row and row[0] == size and row[1] == mtime_ns)


def _record_migration(connection: sqlite3.Connection, source_path: Path, table_counts: dict[str, int]) -> None:
    size, mtime_ns = _source_fingerprint(source_path)
    connection.execute(
        f"""
        INSERT INTO {_quote(MIGRATION_TABLE)} (
            source_path, source_size, source_mtime_ns, migrated_at, table_counts_json
        ) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(source_path) DO UPDATE SET
            source_size = excluded.source_size,
            source_mtime_ns = excluded.source_mtime_ns,
            migrated_at = excluded.migrated_at,
            table_counts_json = excluded.table_counts_json
        """,
        (
            str(source_path),
            size,
            mtime_ns,
            datetime.now().isoformat(timespec="seconds"),
            json.dumps(table_counts, ensure_ascii=True, sort_keys=True),
        ),
    )


def _copy_table(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    table: str,
) -> int | None:
    source_columns = _table_info(source, table)
    target_columns = _table_info(target, table)
    if not source_columns or not target_columns:
        return None

    source_names = {column["name"] for column in source_columns}
    target_names = {column["name"] for column in target_columns}
    copy_columns = [column["name"] for column in target_columns if column["name"] in source_names]
    if not copy_columns:
        return None

    missing_required = [
        name
        for name in _required_target_columns(target_columns)
        if name not in source_names
    ]
    if missing_required:
        return None

    column_metadata = {column["name"]: column for column in target_columns}
    required_columns = _required_target_columns(target_columns)
    select_sql = f"SELECT {', '.join(_quote(name) for name in copy_columns)} FROM {_quote(table)}"
    insert_sql = (
        f"INSERT OR IGNORE INTO {_quote(table)} "
        f"({', '.join(_quote(name) for name in copy_columns)}) "
        f"VALUES ({', '.join('?' for _ in copy_columns)})"
    )
    copied = 0
    source.row_factory = sqlite3.Row
    cursor = source.execute(select_sql)
    while rows := cursor.fetchmany(COPY_BATCH_SIZE):
        values = []
        for row in rows:
            values.append(tuple(
                _fallback_value(column_metadata[name])
                if row[name] is None and name in required_columns
                else row[name]
                for name in copy_columns
            ))
        before = target.total_changes
        target.executemany(insert_sql, values)
        copied += target.total_changes - before
    return copied


def _merge_supporting_files(source_root: Path, target_root: Path) -> int:
    copied = 0
    for relative_path in SUPPORT_FILES:
        source_path = source_root / relative_path
        target_path = target_root / relative_path
        if source_path.is_file() and not target_path.exists():
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_path, target_path)
            copied += 1

    for relative_path in SUPPORT_DIRECTORIES:
        source_path = source_root / relative_path
        target_path = target_root / relative_path
        if not source_path.is_dir():
            continue
        for source_file in source_path.rglob("*"):
            if not source_file.is_file():
                continue
            destination = target_path / source_file.relative_to(source_path)
            if destination.exists():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, destination)
            copied += 1
    return copied


def legacy_database_paths(raw_paths: str) -> list[Path]:
    try:
        entries = json.loads(raw_paths or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(entries, list):
        return []

    paths = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            continue
        try:
            candidate = Path(entry).expanduser().resolve()
        except OSError:
            continue
        if candidate in seen or not candidate.is_file():
            continue
        seen.add(candidate)
        paths.append(candidate)
    return paths


def merge_legacy_data_root(target_database_path: Path, source_database_paths: Iterable[Path]) -> dict[str, Any]:
    """Merge all compatible local data without overwriting the active data root."""
    target_database_path = target_database_path.resolve()
    if not target_database_path.is_file():
        return {"databases": 0, "rows": 0, "files": 0, "tables": {}}

    result: dict[str, Any] = {"databases": 0, "rows": 0, "files": 0, "tables": {}}
    target_root = target_database_path.parent
    with _sqlite_connection(target_database_path) as target:
        target.execute("PRAGMA busy_timeout = 30000")
        _ensure_migration_table(target)
        target_tables = set(_user_tables(target))

        for source_database_path in source_database_paths:
            source_database_path = source_database_path.resolve()
            if source_database_path == target_database_path or _migration_is_current(target, source_database_path):
                continue

            try:
                with _sqlite_connection(source_database_path, readonly=True) as source:
                    table_counts: dict[str, int] = {}
                    for table in _user_tables(source):
                        if table not in target_tables:
                            continue
                        copied = _copy_table(source, target, table)
                        if copied is not None:
                            table_counts[table] = copied

                    copied_files = _merge_supporting_files(source_database_path.parent, target_root)
                    try:
                        from ahub.mini_program_data_migrator import MiniProgramDataMigrator
                        target_mp_data = target_root / ".ahub" / "mini_program_data"
                        source_mp_data = source_database_path.parent / ".ahub" / "mini_program_data"
                        if source_mp_data.is_dir():
                            MiniProgramDataMigrator.auto_merge_all(target_mp_data, extra_roots=[str(source_mp_data)])
                    except Exception as mp_err:
                        print(f"[DesktopMigration] mini program merge warning: {mp_err}", flush=True)

                    _record_migration(target, source_database_path, table_counts)
                    target.commit()
                    result["databases"] += 1
                    result["rows"] += sum(table_counts.values())
                    result["files"] += copied_files
                    result["tables"][str(source_database_path)] = table_counts
            except (OSError, sqlite3.Error) as error:
                print(f"[DesktopMigration] skipped {source_database_path}: {error}", flush=True)

    return result


def migrate_legacy_data_from_environment(target_database_path: str) -> dict[str, Any]:
    source_paths = legacy_database_paths(os.environ.get("AHUB_LEGACY_DB_PATHS", ""))
    if not source_paths:
        return {"databases": 0, "rows": 0, "files": 0, "tables": {}}

    result = merge_legacy_data_root(Path(target_database_path), source_paths)
    if result["databases"]:
        print(
            "[DesktopMigration] merged "
            f"{result['rows']} rows and {result['files']} files "
            f"from {result['databases']} legacy data root(s)",
            flush=True,
        )
    return result
