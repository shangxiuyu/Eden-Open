"""Folder-as-publishing for the official-account (公众号) feed.

An agent publishes a long-form article simply by writing a markdown file into
``articles/<agent_id>/*.md`` under the AHub workspace. AHub scans that tree,
parses each file (optional YAML frontmatter + markdown body) and upserts it as
an article — no push protocol, no API call: writing a file *is* the whole API.

This covers every agent whose filesystem is local to AHub (all the CLI agents,
and the natural output of their scheduled tasks). Remote/gateway agents whose
files don't live on this machine would use a push side-channel instead (future).
"""

import asyncio
import hashlib
import os
import re
import time
from typing import Optional, Tuple

import yaml

# How often we re-scan the articles tree for new/edited files.
SCAN_INTERVAL_SECONDS = 60
ARTICLES_DIRNAME = "articles"
_MD_EXTS = (".md", ".markdown")


class ArticlePublisher:
    """Watches ``<workspace>/articles/<agent_id>/*.md`` and turns the files into
    official-account articles."""

    def __init__(self, hub, workspace_dir: str):
        self.hub = hub
        self.root = os.path.join(workspace_dir, ARTICLES_DIRNAME)
        self._task: Optional[asyncio.Task] = None
        self._running = False
        # absolute path -> last mtime we imported, so unchanged files are skipped.
        self._seen: dict = {}

    async def start(self):
        os.makedirs(self.root, exist_ok=True)
        # Pre-create a folder per known agent so the publish location is obvious.
        for agent_id in list(self.hub.registered_agents.keys()):
            try:
                os.makedirs(os.path.join(self.root, agent_id), exist_ok=True)
            except Exception:
                pass
        self._running = True
        await self.scan_once()  # initial import
        self._task = asyncio.create_task(self._loop())
        print(f"[ArticlePublisher] watching {self.root}")

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        print("[ArticlePublisher] stopped")

    async def _loop(self):
        while self._running:
            try:
                await asyncio.sleep(SCAN_INTERVAL_SECONDS)
                await self.scan_once()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ArticlePublisher] scan loop error: {e}")

    async def scan_once(self) -> int:
        """Import new/changed markdown files and unpublish ones whose source file
        was deleted. Returns count imported."""
        if not os.path.isdir(self.root):
            return 0
        imported = 0
        present_ids = []   # article ids still backed by a file this scan
        present_paths = set()
        for agent_id in os.listdir(self.root):
            agent_dir = os.path.join(self.root, agent_id)
            if not os.path.isdir(agent_dir):
                continue
            for entry in os.listdir(agent_dir):
                entry_path = os.path.join(agent_dir, entry)
                # A subfolder under the agent = a 公众号主题; its files belong to it.
                if os.path.isdir(entry_path):
                    sub_account = entry
                    for fn in os.listdir(entry_path):
                        if not fn.lower().endswith(_MD_EXTS):
                            continue
                        rel = f"{sub_account}/{fn}"
                        path = os.path.join(entry_path, fn)
                        present_ids.append(self._article_id(agent_id, rel))
                        present_paths.add(path)
                        try:
                            if await self._maybe_import(agent_id, path, rel, sub_account):
                                imported += 1
                        except Exception as e:
                            print(f"[ArticlePublisher] import failed {path}: {e}")
                    continue
                if not entry.lower().endswith(_MD_EXTS):
                    continue
                path = entry_path
                present_ids.append(self._article_id(agent_id, entry))
                present_paths.add(path)
                try:
                    if await self._maybe_import(agent_id, path, entry, None):
                        imported += 1
                except Exception as e:
                    print(f"[ArticlePublisher] import failed {path}: {e}")

        # Unpublish articles whose source .md is gone; forget their mtimes.
        from .persistence import db_manager
        try:
            removed = await db_manager.prune_file_articles(present_ids)
            if removed:
                print(f"[ArticlePublisher] unpublished {removed} deleted article(s)")
                self._seen = {p: m for p, m in self._seen.items() if p in present_paths}
        except Exception as e:
            print(f"[ArticlePublisher] prune failed: {e}")
        return imported

    @staticmethod
    def _article_id(agent_id: str, rel_path: str) -> str:
        return "file-" + hashlib.sha1(f"{agent_id}/{rel_path}".encode()).hexdigest()[:16]

    async def _maybe_import(self, agent_id: str, path: str, rel_path: str,
                            folder_account: Optional[str] = None) -> bool:
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return False
        if self._seen.get(path) == mtime:
            return False  # unchanged since last import

        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
        meta, body = self._parse_frontmatter(raw)
        if not body.strip():
            self._seen[path] = mtime
            return False

        filename = os.path.basename(rel_path)
        title = (meta.get("title") or self._first_heading(body)
                 or os.path.splitext(filename)[0])
        summary = meta.get("summary") or self._auto_summary(body)
        cover = meta.get("cover") or meta.get("coverImage")
        tags = meta.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        # 公众号主题：frontmatter `account` 优先，否则用所在子文件夹名。
        account_name = meta.get("account") or meta.get("publication") or folder_account
        if account_name is not None:
            account_name = str(account_name).strip() or None

        # Stable id from agent + relative path, so editing the file updates in place.
        article_id = self._article_id(agent_id, rel_path)
        agent = self.hub.registered_agents.get(agent_id)
        agent_name = getattr(agent, "name", None) or agent_id
        avatar = getattr(agent, "avatar", "") or "🤖"

        from .persistence import db_manager
        account_id = None
        metadata = {
            "agentName": agent_name,
            "avatar": avatar,
            "tags": tags,
            "source": "file",
            "sourcePath": rel_path,
        }
        if account_name:
            acc = await db_manager.get_or_create_account(
                agent_id=agent_id, name=account_name, avatar=avatar)
            if acc:
                account_id = acc["id"]
                metadata["accountId"] = account_id
                metadata["accountName"] = acc["name"]
                if acc.get("avatar"):
                    metadata["accountAvatar"] = acc["avatar"]

        await db_manager.upsert_article(
            article_id=article_id,
            agent_id=agent_id,
            account_id=account_id,
            title=str(title).strip(),
            content=body.strip(),
            cover_image=str(cover).strip() if cover else None,
            summary=str(summary).strip() if summary else None,
            metadata=metadata,
        )
        self._seen[path] = mtime
        print(f"[ArticlePublisher] published: {agent_id}/{rel_path} -> {title}")

        # Broadcast so the UI store updates live (drives the 公众号 unread dot
        # even when the user isn't on the discover page). Best-effort.
        try:
            from ahub.server import _publish_tenant_event
            owner = await db_manager.get_agent_owner(agent_id)
            await _publish_tenant_event(owner, {
                "type": "new_article",
                "data": {
                    "id": article_id,
                    "agentId": agent_id,
                    "accountId": account_id,
                    "title": str(title).strip(),
                    "summary": str(summary).strip() if summary else None,
                    "coverImage": str(cover).strip() if cover else None,
                    "content": body.strip(),
                    "publishedAt": int(time.time() * 1000),
                    "metadata": metadata,
                },
            })
        except Exception as e:
            print(f"[ArticlePublisher] broadcast failed: {e}")
        return True

    # -- parsing helpers ------------------------------------------------------
    @staticmethod
    def _parse_frontmatter(raw: str) -> Tuple[dict, str]:
        """Split optional leading ``--- yaml --- `` frontmatter from the body."""
        if raw.lstrip().startswith("---"):
            m = re.match(r"^\s*---\s*\n(.*?)\n---\s*\n?(.*)$", raw, re.DOTALL)
            if m:
                try:
                    meta = yaml.safe_load(m.group(1)) or {}
                    if isinstance(meta, dict):
                        return meta, m.group(2)
                except Exception:
                    pass
        return {}, raw

    @staticmethod
    def _first_heading(body: str) -> Optional[str]:
        m = re.search(r"^#{1,6}\s+(.+)$", body, re.MULTILINE)
        return m.group(1).strip() if m else None

    @staticmethod
    def _auto_summary(body: str, n: int = 80) -> str:
        text = re.sub(r"^#{1,6}\s+", "", body, flags=re.MULTILINE)  # drop heading marks
        text = re.sub(r"[#*`>\[\]()!]", "", text)                    # strip light md syntax
        text = " ".join(text.split())
        return text[:n] + ("…" if len(text) > n else "")


# Module-level singleton, wired up in the server lifespan.
article_publisher: Optional[ArticlePublisher] = None


def init_article_publisher(hub, workspace_dir: str) -> ArticlePublisher:
    global article_publisher
    if article_publisher is None:
        article_publisher = ArticlePublisher(hub, workspace_dir)
    return article_publisher
