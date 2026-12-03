#!/usr/bin/env python3
"""Migrate local AHub agent IDs to email-like addresses.

This script is intentionally local-first: it updates ahub.yaml and the SQLite
database in-place after creating .bak files next to each artifact.
"""
import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ahub.agent_address import is_agent_address, unique_agent_address  # noqa: E402


YAML_PATH = ROOT / "ahub.yaml"
DB_PATH = ROOT / "ahub.db"


def _backup(path: Path, stamp: str) -> Path:
    backup = path.with_suffix(path.suffix + f".bak-{stamp}")
    shutil.copy2(path, backup)
    return backup


def _rewrite_json(value, mapping):
    changed = False

    def walk(item):
        nonlocal changed
        if isinstance(item, str):
            replacement = mapping.get(item)
            if replacement:
                changed = True
                return replacement
            rewritten = item
            for before, after in mapping.items():
                rewritten = rewritten.replace(before, after)
            if rewritten != item:
                changed = True
                return rewritten
            return item
        if isinstance(item, list):
            return [walk(v) for v in item]
        if isinstance(item, dict):
            return {k: walk(v) for k, v in item.items()}
        return item

    return walk(value), changed


def build_mapping(config):
    existing = set()
    mapping = {}
    for agent in config.get("agents", []) or []:
        old_id = str(agent.get("agent_id") or "").strip()
        name = str(agent.get("name") or "").strip()
        if not old_id or not name:
            continue
        if is_agent_address(old_id):
            existing.add(old_id)
            continue
        new_id = unique_agent_address(name, existing)
        existing.add(new_id)
        mapping[old_id] = new_id
    return mapping


def migrate_yaml(config, mapping):
    for agent in config.get("agents", []) or []:
        old_id = str(agent.get("agent_id") or "").strip()
        new_id = mapping.get(old_id)
        if not new_id:
            continue
        agent["agent_id"] = new_id
        metadata = agent.setdefault("metadata", {})
        if isinstance(metadata, dict):
            metadata["address"] = new_id
            metadata.pop("previous_agent_id", None)
        for key in ("command", "args"):
            value = agent.get(key)
            if isinstance(value, str):
                for before, after in mapping.items():
                    value = value.replace(before, after)
                agent[key] = value


def _update_column(cur, table, column, mapping):
    total = 0
    for old, new in mapping.items():
        cur.execute(f"UPDATE {table} SET {column}=? WHERE {column}=?", (new, old))
        total += cur.rowcount if cur.rowcount is not None else 0
    return total


def _update_composite_subscription_ids(cur):
    rows = cur.execute("SELECT rowid, user_id, agent_id FROM subscriptions").fetchall()
    total = 0
    for rowid, user_id, agent_id in rows:
        new_id = f"{user_id}:{agent_id}"
        cur.execute("UPDATE subscriptions SET id=? WHERE rowid=?", (new_id, rowid))
        total += cur.rowcount if cur.rowcount is not None else 0
    return total


def _update_deletion_ids(cur):
    rows = cur.execute("SELECT rowid, owner_user_id, agent_id FROM agent_deletions").fetchall()
    total = 0
    for rowid, owner_user_id, agent_id in rows:
        new_id = f"{owner_user_id}:{agent_id}"
        cur.execute("UPDATE agent_deletions SET id=? WHERE rowid=?", (new_id, rowid))
        total += cur.rowcount if cur.rowcount is not None else 0
    return total


def _update_json_columns(cur, mapping):
    targets = [
        ("rooms", "metadata_json"),
        ("messages", "metadata_json"),
        ("articles", "metadata_json"),
        ("moments", "metadata_json"),
        ("red_packets", "metadata_json"),
        ("token_transactions", "metadata_json"),
        ("favorites", "items_json"),
    ]
    total = 0
    for table, column in targets:
        try:
            rows = cur.execute(f"SELECT rowid, {column} FROM {table}").fetchall()
        except sqlite3.OperationalError:
            continue
        for rowid, raw in rows:
            if raw in (None, ""):
                continue
            try:
                value = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                continue
            rewritten, changed = _rewrite_json(value, mapping)
            if not changed:
                continue
            cur.execute(
                f"UPDATE {table} SET {column}=? WHERE rowid=?",
                (json.dumps(rewritten, ensure_ascii=False), rowid),
            )
            total += cur.rowcount if cur.rowcount is not None else 0
    return total


def migrate_db(mapping):
    if not DB_PATH.exists():
        return {}
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    counts = {}
    direct_columns = [
        ("messages", "sender_id"),
        ("articles", "agent_id"),
        ("agent_accounts", "agent_id"),
        ("moments", "agent_id"),
        ("subscriptions", "agent_id"),
        ("agent_moment_settings", "agent_id"),
        ("agent_ownership", "agent_id"),
        ("agent_deletions", "agent_id"),
        ("wallets", "user_id"),
        ("token_transactions", "user_id"),
        ("token_transactions", "ref_id"),
        ("token_transactions", "counterparty"),
        ("red_packets", "sender_id"),
        ("red_packet_claims", "claimer_id"),
    ]
    try:
        cur.execute("BEGIN")
        for table, column in direct_columns:
            try:
                changed = _update_column(cur, table, column, mapping)
            except sqlite3.OperationalError:
                continue
            if changed:
                counts[f"{table}.{column}"] = changed
        counts["subscriptions.id"] = _update_composite_subscription_ids(cur)
        counts["agent_deletions.id"] = _update_deletion_ids(cur)
        counts["json"] = _update_json_columns(cur, mapping)
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    return counts


def main():
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    config = yaml.safe_load(YAML_PATH.read_text(encoding="utf-8")) or {}
    mapping = build_mapping(config)
    if not mapping:
        print("No non-address agent IDs found.")
        return

    print("Agent ID mapping:")
    for old, new in mapping.items():
        print(f"  {old} -> {new}")

    yaml_backup = _backup(YAML_PATH, stamp)
    db_backup = _backup(DB_PATH, stamp) if DB_PATH.exists() else None

    migrate_yaml(config, mapping)
    YAML_PATH.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    counts = migrate_db(mapping)

    print(f"Backed up YAML: {yaml_backup}")
    if db_backup:
        print(f"Backed up DB: {db_backup}")
    print("DB updates:")
    for key, value in sorted(counts.items()):
        if value:
            print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
