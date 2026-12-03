"""Unified data migration and deep merge engine for Eden/AHub mini-programs.

Ensures that user assets (Word documents, Excalidraw whiteboards, Slide decks,
Excel sheets, iPage boards, Calendar tasks, Vault keys) are never isolated or
lost when switching workspaces, Git branches, or running in dev vs prod modes.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger("ahub.mp_migrator")


class MiniProgramDataMigrator:
    """Discovers, aggregates, and safely deep-merges mini-program data across workspaces."""

    DEFAULT_KNOWN_ANCESTORS = [
        "~/eden工作台/.ahub/mini_program_data",
        "~/Desktop/eden 优化版/.ahub/mini_program_data",
        "~/Desktop/eden/.ahub/mini_program_data",
        "~/Desktop/Eden-AI-main/.ahub/mini_program_data",
        "~/Library/Application Support/ahub-desktop/.ahub/mini_program_data",
        "~/Downloads/Ahub-main/.ahub/mini_program_data",
        "~/.ahub/mini_program_data",
        "~/.eden/user-data/mini_program_data",
    ]

    @classmethod
    def discover_candidate_roots(
        cls,
        target_root: Path | str,
        extra_roots: Optional[Iterable[str]] = None,
        include_defaults: bool = True,
    ) -> list[Path]:
        """Collect all valid legacy data root paths, excluding the target itself."""
        target = Path(target_root).expanduser().resolve()
        candidates: list[Path] = []
        seen = {target}

        # 1. Environment variable overrides
        env_raw = os.environ.get("EDEN_MP_LEGACY_DATA_ROOTS", "")
        if env_raw:
            for piece in env_raw.replace(";", ":").replace(",", ":").split(":"):
                piece = piece.strip()
                if piece:
                    p = Path(piece).expanduser().resolve()
                    if p.is_dir() and p not in seen:
                        seen.add(p)
                        candidates.append(p)

        # 2. Extra explicit roots passed in
        if extra_roots:
            for extra in extra_roots:
                if extra:
                    p = Path(extra).expanduser().resolve()
                    if p.is_dir() and p not in seen:
                        seen.add(p)
                        candidates.append(p)

        if not include_defaults:
            return candidates

        # 3. Default known ancestors on user machine
        for raw in cls.DEFAULT_KNOWN_ANCESTORS:
            try:
                p = Path(raw).expanduser().resolve()
                if p.is_dir() and p not in seen:
                    seen.add(p)
                    candidates.append(p)
            except OSError:
                continue

        # 4. Also scan user's Desktop for any active workspace .ahub/mini_program_data
        try:
            desktop = Path("~/Desktop").expanduser().resolve()
            if desktop.is_dir():
                for entry in desktop.iterdir():
                    if entry.is_dir() and not entry.name.startswith("."):
                        cand = entry / ".ahub" / "mini_program_data"
                        if cand.is_dir() and cand not in seen:
                            seen.add(cand)
                            candidates.append(cand)
        except Exception:
            pass

        return candidates

    @classmethod
    def _read_json(cls, path: Path) -> Any:
        if not path.is_file():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read JSON from {path}: {e}")
            return None

    @classmethod
    def _write_json(cls, path: Path, data: Any):
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(f".tmp_{os.getpid()}")
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        temp_path.replace(path)

    @classmethod
    def merge_json_list_by_id(
        cls,
        source_path: Path,
        target_path: Path,
        id_key: str = "id",
        updated_key: str = "updated_at",
        sort_desc: bool = True,
    ) -> int:
        """Merge two JSON lists of dicts by an ID key, preferring the newer updated timestamp."""
        source_items = cls._read_json(source_path) or []
        if not isinstance(source_items, list):
            return 0

        target_items = cls._read_json(target_path) or []
        if not isinstance(target_items, list):
            target_items = []

        combined: dict[str, dict] = {}
        for item in target_items:
            if isinstance(item, dict) and item.get(id_key):
                combined[str(item[id_key])] = item

        added = 0
        for item in source_items:
            if not isinstance(item, dict) or not item.get(id_key):
                continue
            item_id = str(item[id_key])
            if item_id not in combined:
                combined[item_id] = item
                added += 1
            else:
                existing = combined[item_id]
                src_time = item.get(updated_key) or 0
                tgt_time = existing.get(updated_key) or 0
                if src_time > tgt_time:
                    combined[item_id] = item

        result_list = list(combined.values())
        if sort_desc:
            result_list.sort(key=lambda x: x.get(updated_key) or 0, reverse=True)

        cls._write_json(target_path, result_list)
        return added

    @classmethod
    def merge_doc_style_app(
        cls, app_id: str, source_dir: Path, target_dir: Path
    ) -> dict[str, int]:
        """Merge doc, slide, sheet style apps (docs/*.json + index.json + ui_state.json)."""
        stats = {"files_copied": 0, "indices_merged": 0}
        src_docs = source_dir / "docs"
        tgt_docs = target_dir / "docs"

        if src_docs.is_dir():
            tgt_docs.mkdir(parents=True, exist_ok=True)
            for src_file in src_docs.glob("*.json"):
                tgt_file = tgt_docs / src_file.name
                if not tgt_file.exists():
                    shutil.copy2(src_file, tgt_file)
                    stats["files_copied"] += 1
                else:
                    # Compare content updated_at
                    src_data = cls._read_json(src_file) or {}
                    tgt_data = cls._read_json(tgt_file) or {}
                    src_time = src_data.get("updated_at") or 0
                    tgt_time = tgt_data.get("updated_at") or 0
                    if src_time > tgt_time:
                        shutil.copy2(src_file, tgt_file)
                        stats["files_copied"] += 1

        # Copy any images or assets
        for sub_dir in ("images", "assets"):
            src_sub = source_dir / sub_dir
            tgt_sub = target_dir / sub_dir
            if src_sub.is_dir():
                for sf in src_sub.rglob("*"):
                    if sf.is_file():
                        rel = sf.relative_to(src_sub)
                        tf = tgt_sub / rel
                        if not tf.exists():
                            tf.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(sf, tf)
                            stats["files_copied"] += 1

        # Merge index.json
        src_index = source_dir / "index.json"
        tgt_index = target_dir / "index.json"
        if src_index.is_file():
            stats["indices_merged"] += cls.merge_json_list_by_id(
                src_index, tgt_index, id_key="id", updated_key="updated_at"
            )

        # UI state: if target has no active_doc_id, adopt source's
        src_state = source_dir / "ui_state.json"
        tgt_state = target_dir / "ui_state.json"
        if src_state.is_file() and not tgt_state.is_file():
            shutil.copy2(src_state, tgt_state)

        return stats

    @classmethod
    def merge_excalidraw_app(cls, source_dir: Path, target_dir: Path) -> dict[str, int]:
        """Merge Excalidraw whiteboards (boards/*.json, exports/*, widgets/*, index.json)."""
        stats = {"files_copied": 0, "indices_merged": 0}

        # 1. Boards
        src_boards = source_dir / "boards"
        tgt_boards = target_dir / "boards"
        if src_boards.is_dir():
            tgt_boards.mkdir(parents=True, exist_ok=True)
            for src_file in src_boards.glob("*.json"):
                tgt_file = tgt_boards / src_file.name
                if not tgt_file.exists():
                    shutil.copy2(src_file, tgt_file)
                    stats["files_copied"] += 1
                else:
                    src_data = cls._read_json(src_file) or {}
                    tgt_data = cls._read_json(tgt_file) or {}
                    src_time = src_data.get("updated_at") or 0
                    tgt_time = tgt_data.get("updated_at") or 0
                    if src_time > tgt_time:
                        shutil.copy2(src_file, tgt_file)
                        stats["files_copied"] += 1

        # 2. Exports and Widgets
        for sub_dir in ("exports", "widgets"):
            src_sub = source_dir / sub_dir
            tgt_sub = target_dir / sub_dir
            if src_sub.is_dir():
                tgt_sub.mkdir(parents=True, exist_ok=True)
                for sf in src_sub.rglob("*"):
                    if sf.is_file():
                        rel = sf.relative_to(src_sub)
                        tf = tgt_sub / rel
                        if not tf.exists():
                            tf.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(sf, tf)
                            stats["files_copied"] += 1

        # 3. Index (Excalidraw index is a dict: {board_id: metadata})
        src_index = source_dir / "index.json"
        tgt_index = target_dir / "index.json"
        if src_index.is_file():
            src_data = cls._read_json(src_index)
            if isinstance(src_data, dict):
                tgt_data = cls._read_json(tgt_index) or {}
                if not isinstance(tgt_data, dict):
                    tgt_data = {}
                added = 0
                for bid, meta in src_data.items():
                    if bid not in tgt_data:
                        tgt_data[bid] = meta
                        added += 1
                    else:
                        src_time = (meta.get("updatedAt") if isinstance(meta, dict) else 0) or 0
                        tgt_time = (tgt_data[bid].get("updatedAt") if isinstance(tgt_data[bid], dict) else 0) or 0
                        if src_time > tgt_time:
                            tgt_data[bid] = meta
                cls._write_json(tgt_index, tgt_data)
                stats["indices_merged"] += added
            elif isinstance(src_data, list):
                stats["indices_merged"] += cls.merge_json_list_by_id(
                    src_index, tgt_index, id_key="id", updated_key="updated_at"
                )

        # 4. UI state
        src_state = source_dir / "ui_state.json"
        tgt_state = target_dir / "ui_state.json"
        if src_state.is_file() and not tgt_state.is_file():
            shutil.copy2(src_state, tgt_state)

        return stats

    @classmethod
    def merge_ipage_app(cls, source_dir: Path, target_dir: Path) -> dict[str, int]:
        """Merge iPage boards (store.json, boards)."""
        stats = {"files_copied": 0, "indices_merged": 0}
        src_store = source_dir / "store.json"
        tgt_store = target_dir / "store.json"

        if src_store.is_file():
            if not tgt_store.is_file():
                tgt_store.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_store, tgt_store)
                stats["files_copied"] += 1
            else:
                # Merge boards inside store.json
                src_data = cls._read_json(src_store) or {}
                tgt_data = cls._read_json(tgt_store) or {}
                if isinstance(src_data, dict) and isinstance(tgt_data, dict):
                    src_boards = src_data.get("boards") or []
                    tgt_boards = tgt_data.get("boards") or []
                    if isinstance(src_boards, list) and isinstance(tgt_boards, list):
                        known = {b.get("id"): b for b in tgt_boards if isinstance(b, dict) and b.get("id")}
                        merged_any = False
                        for b in src_boards:
                            if isinstance(b, dict) and b.get("id") and b["id"] not in known:
                                tgt_boards.append(b)
                                merged_any = True
                                stats["indices_merged"] += 1
                        if merged_any:
                            tgt_data["boards"] = tgt_boards
                            cls._write_json(tgt_store, tgt_data)

        # Any extra directories (e.g. boards, images)
        for sf in source_dir.rglob("*"):
            if sf.is_file() and sf.name != "store.json":
                rel = sf.relative_to(source_dir)
                tf = target_dir / rel
                if not tf.exists():
                    tf.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(sf, tf)
                    stats["files_copied"] += 1

        return stats

    @classmethod
    def merge_calendar_app(cls, source_dir: Path, target_dir: Path) -> dict[str, int]:
        """Merge calendar events, tasks, automations, and tags."""
        stats = {"files_copied": 0, "indices_merged": 0}
        for filename, id_col in (
            ("events.json", "id"),
            ("tasks.json", "id"),
            ("automations.json", "id"),
            ("tags.json", "id"),
        ):
            src_f = source_dir / filename
            tgt_f = target_dir / filename
            if src_f.is_file():
                if not tgt_f.is_file():
                    tgt_f.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_f, tgt_f)
                    stats["files_copied"] += 1
                else:
                    stats["indices_merged"] += cls.merge_json_list_by_id(
                        src_f, tgt_f, id_key=id_col, updated_key="updated_at", sort_desc=False
                    )
        return stats

    @classmethod
    def merge_vault_app(cls, source_dir: Path, target_dir: Path) -> dict[str, int]:
        """Merge vault credentials and environment keys safely."""
        stats = {"files_copied": 0, "indices_merged": 0}
        src_secrets = source_dir / "secrets.json"
        tgt_secrets = target_dir / "secrets.json"

        if src_secrets.is_file():
            if not tgt_secrets.is_file():
                tgt_secrets.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_secrets, tgt_secrets)
                stats["files_copied"] += 1
            else:
                src_data = cls._read_json(src_secrets) or {}
                tgt_data = cls._read_json(tgt_secrets) or {}
                if isinstance(src_data, dict) and isinstance(tgt_data, dict):
                    changed = False
                    for k, v in src_data.items():
                        if k not in tgt_data:
                            tgt_data[k] = v
                            changed = True
                            stats["indices_merged"] += 1
                    if changed:
                        cls._write_json(tgt_secrets, tgt_data)
        return stats

    @classmethod
    def merge_generic_app(cls, app_id: str, source_dir: Path, target_dir: Path) -> dict[str, int]:
        """Safe fallback for any other mini-programs."""
        stats = {"files_copied": 0, "indices_merged": 0}
        for sf in source_dir.rglob("*"):
            if sf.is_file():
                rel = sf.relative_to(source_dir)
                tf = target_dir / rel
                if not tf.exists():
                    tf.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(sf, tf)
                    stats["files_copied"] += 1
        return stats

    @classmethod
    def merge_app_data(cls, app_id: str, source_dir: Path, target_dir: Path) -> dict[str, int]:
        """Dispatch to app-specific merge handlers."""
        target_dir.mkdir(parents=True, exist_ok=True)
        if app_id in ("doc", "slide", "sheet"):
            return cls.merge_doc_style_app(app_id, source_dir, target_dir)
        elif app_id == "excalidraw":
            return cls.merge_excalidraw_app(source_dir, target_dir)
        elif app_id == "ipage":
            return cls.merge_ipage_app(source_dir, target_dir)
        elif app_id == "calendar":
            return cls.merge_calendar_app(source_dir, target_dir)
        elif app_id == "vault":
            return cls.merge_vault_app(source_dir, target_dir)
        else:
            return cls.merge_generic_app(app_id, source_dir, target_dir)

    @classmethod
    def auto_merge_all(
        cls,
        target_data_root: Path | str,
        extra_roots: Optional[Iterable[str]] = None,
        include_defaults: bool = True,
    ) -> dict[str, Any]:
        """Scan all candidate roots and deep-merge everything into the target root."""
        target_root = Path(target_data_root).expanduser().resolve()
        target_root.mkdir(parents=True, exist_ok=True)

        sources = cls.discover_candidate_roots(
            target_root, extra_roots=extra_roots, include_defaults=include_defaults
        )
        report: dict[str, Any] = {
            "target": str(target_root),
            "sources_scanned": [str(s) for s in sources],
            "total_files_copied": 0,
            "total_indices_merged": 0,
            "apps": {},
        }

        for source_root in sources:
            if not source_root.is_dir():
                continue
            for entry in source_root.iterdir():
                if entry.is_dir() and not entry.name.startswith("."):
                    app_id = entry.name
                    tgt_app_dir = target_root / app_id
                    app_stats = cls.merge_app_data(app_id, entry, tgt_app_dir)
                    report["total_files_copied"] += app_stats["files_copied"]
                    report["total_indices_merged"] += app_stats["indices_merged"]

                    if app_id not in report["apps"]:
                        report["apps"][app_id] = {"files_copied": 0, "indices_merged": 0}
                    report["apps"][app_id]["files_copied"] += app_stats["files_copied"]
                    report["apps"][app_id]["indices_merged"] += app_stats["indices_merged"]

        return report
