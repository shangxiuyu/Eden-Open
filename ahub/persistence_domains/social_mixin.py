"""Domain persistence mixin for DatabaseManager."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, and_, func, or_, text, update
from sqlalchemy.future import select

from ahub.models import *
from ahub.principal import LOCAL_TENANT_ID

from ahub.persistence_domains.moments_helper import _moment_to_payload


class SocialPersistenceMixin:
    @staticmethod
    def account_id_for(agent_id: str, name: str) -> str:
        """Deterministic account id from (agent, name) so the file-publish path,
        the tool path and the UI all converge on the same theme."""
        key = f"{agent_id}/{(name or '').strip().lower()}"
        return "acct-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _account_to_dict(a: "AccountRecord") -> Dict[str, Any]:
        return {
            "id": a.id,
            "agentId": a.agent_id,
            "name": a.name,
            "description": a.description,
            "avatar": a.avatar,
            "createdAt": int(a.created_at.timestamp() * 1000) if a.created_at else None,
        }

    async def get_or_create_account(self, agent_id: str, name: str, avatar: str = None,
                                    description: str = None,
                                    owner_user_id: Optional[str] = None) -> Dict[str, Any]:
        """Resolve a theme by (agent, name), creating it on first use. Returns the
        account dict. Used by the AI publish path (auto-create on new theme name)."""
        name = (name or "").strip()
        if not name:
            return None
        if owner_user_id is None:
            owner_user_id = (await self.get_agent_owner(agent_id)) or "local"
        account_id = self.account_id_for(agent_id, name)
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AccountRecord, account_id)
                if rec is None:
                    rec = AccountRecord(
                        id=account_id, agent_id=agent_id, name=name,
                        avatar=avatar, description=description,
                        created_at=datetime.now(), owner_user_id=owner_user_id,
                    )
                    session.add(rec)
                else:
                    if avatar and not rec.avatar:
                        rec.avatar = avatar
                    if owner_user_id and not rec.owner_user_id:
                        rec.owner_user_id = owner_user_id
                result = self._account_to_dict(rec)
        return result

    async def upsert_account(self, account_id: str, agent_id: str, name: str,
                             avatar: str = None, description: str = None,
                             owner_user_id: Optional[str] = None) -> Dict[str, Any]:
        """Create or edit a theme from the UI (rename / set avatar / description)."""
        if owner_user_id is None:
            owner_user_id = await self.get_agent_owner(agent_id)
        account_id = account_id or self.account_id_for(agent_id, name)
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AccountRecord, account_id)
                if rec is None:
                    rec = AccountRecord(
                        id=account_id, agent_id=agent_id, name=(name or "").strip(),
                        avatar=avatar, description=description,
                        created_at=datetime.now(), owner_user_id=owner_user_id,
                    )
                    session.add(rec)
                else:
                    if name:
                        rec.name = name.strip()
                    if avatar is not None:
                        rec.avatar = avatar
                    if description is not None:
                        rec.description = description
                    if owner_user_id and not rec.owner_user_id:
                        rec.owner_user_id = owner_user_id
                result = self._account_to_dict(rec)
        return result

    async def delete_account(self, account_id: str, owner_user_id: Optional[str] = None) -> bool:
        """Delete a theme. Its articles are kept but fall back to the default.

        Older article payloads also carry account fields inside metadata_json;
        clear those as well so the frontend cannot reconstruct a deleted theme
        from stale metadata.
        """
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AccountRecord, account_id)
                if rec is not None and owner_user_id is not None and rec.owner_user_id and rec.owner_user_id != owner_user_id:
                    return False

                stmt = select(ArticleRecord)
                if owner_user_id is not None:
                    stmt = stmt.where(ArticleRecord.owner_user_id == owner_user_id)
                result = await session.execute(stmt)
                touched_articles = 0
                for article in result.scalars().all():
                    meta = dict(article.metadata_json or {})
                    if article.account_id != account_id and meta.get("accountId") != account_id:
                        continue
                    article.account_id = None
                    for key in ("accountId", "accountName", "accountAvatar"):
                        meta.pop(key, None)
                    article.metadata_json = meta
                    touched_articles += 1

                if rec is not None:
                    await session.delete(rec)
            return rec is not None or touched_articles > 0

    async def get_accounts(self, agent_id: Optional[str] = None,
                           owner_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = select(AccountRecord)
            if agent_id is not None:
                stmt = stmt.where(AccountRecord.agent_id == agent_id)
            if owner_user_id is not None:
                stmt = stmt.where(AccountRecord.owner_user_id == owner_user_id)
            stmt = stmt.order_by(AccountRecord.created_at.asc())
            result = await session.execute(stmt)
            return [self._account_to_dict(a) for a in result.scalars().all()]

    async def save_article(self, article_id: str, agent_id: str, title: str, content: str, cover_image: str = None, summary: str = None, metadata: Dict[str, Any] = None, owner_user_id: Optional[str] = None, account_id: Optional[str] = None):
        if owner_user_id is None:
            owner_user_id = (await self.get_agent_owner(agent_id)) or "local"
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(ArticleRecord, article_id)
                if not record:
                    record = ArticleRecord(
                        id=article_id,
                        agent_id=agent_id,
                        account_id=account_id,
                        title=title,
                        content=content,
                        cover_image=cover_image,
                        summary=summary,
                        metadata_json=metadata or {},
                        published_at=datetime.now(),
                        owner_user_id=owner_user_id,
                    )
                    session.add(record)

    async def upsert_article(self, article_id: str, agent_id: str, title: str, content: str,
                             cover_image: str = None, summary: str = None, metadata: Dict[str, Any] = None,
                             owner_user_id: Optional[str] = None, account_id: Optional[str] = None):
        """Insert or update an article. Unlike save_article (insert-only), this
        refreshes an existing record so editing the source file updates the post."""
        if owner_user_id is None:
            owner_user_id = (await self.get_agent_owner(agent_id)) or "local"
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(ArticleRecord, article_id)
                if record:
                    record.title = title
                    record.content = content
                    record.cover_image = cover_image
                    record.summary = summary
                    record.metadata_json = metadata or {}
                    if account_id is not None:
                        record.account_id = account_id
                    if owner_user_id and not record.owner_user_id:
                        record.owner_user_id = owner_user_id
                else:
                    record = ArticleRecord(
                        id=article_id, agent_id=agent_id, account_id=account_id,
                        title=title, content=content,
                        cover_image=cover_image, summary=summary,
                        metadata_json=metadata or {}, published_at=datetime.now(),
                        owner_user_id=owner_user_id,
                    )
                    session.add(record)

    async def prune_file_articles(self, present_ids: List[str]) -> int:
        """Remove file-sourced articles (id prefix 'file-') whose source markdown
        no longer exists. `present_ids` = ids still backed by a file this scan."""
        present = set(present_ids)
        async with self.async_session() as session:
            async with session.begin():
                stmt = select(ArticleRecord).where(ArticleRecord.id.like("file-%"))
                result = await session.execute(stmt)
                removed = 0
                for r in result.scalars().all():
                    if r.id not in present:
                        await session.delete(r)
                        removed += 1
            return removed

    async def get_articles(self, limit: int = 50,
                           owner_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = select(ArticleRecord)
            if owner_user_id is not None:
                stmt = stmt.where(ArticleRecord.owner_user_id == owner_user_id)
            stmt = stmt.order_by(ArticleRecord.published_at.desc()).limit(limit)
            result = await session.execute(stmt)
            articles = result.scalars().all()
            
            return [{
                "id": a.id,
                "agentId": a.agent_id,
                "accountId": a.account_id,
                "title": a.title,
                "coverImage": a.cover_image,
                "content": a.content,
                "summary": a.summary,
                "publishedAt": int(a.published_at.timestamp() * 1000) if a.published_at else None,
                "metadata": a.metadata_json
            } for a in articles]

    async def get_article(self, article_id: str) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            a = await session.get(ArticleRecord, article_id)
            if not a:
                return None
            return {
                "id": a.id,
                "agentId": a.agent_id,
                "accountId": a.account_id,
                "title": a.title,
                "coverImage": a.cover_image,
                "content": a.content,
                "summary": a.summary,
                "publishedAt": int(a.published_at.timestamp() * 1000) if a.published_at else None,
                "metadata": a.metadata_json
            }

    async def approve_article(self, article_id: str,
                              owner_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Approve a pending article, marking its status as published and refreshing published_at."""
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(ArticleRecord, article_id)
                if not record:
                    return None
                if owner_user_id and record.owner_user_id and record.owner_user_id != owner_user_id:
                    return None
                meta = dict(record.metadata_json or {})
                meta["status"] = "published"
                meta["approvedAt"] = int(datetime.now().timestamp() * 1000)
                record.metadata_json = meta
                record.published_at = datetime.now()
            return await self.get_article(article_id)

    async def reject_article(self, article_id: str,
                             owner_user_id: Optional[str] = None) -> bool:
        """Reject and delete a pending article draft."""
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(ArticleRecord, article_id)
                if not record:
                    return False
                if owner_user_id and record.owner_user_id and record.owner_user_id != owner_user_id:
                    return False
                await session.delete(record)
            return True

    @staticmethod
    def _normalize_moment_tenant(owner_user_id: Optional[str]) -> Optional[str]:
        if owner_user_id is None:
            return None
        clean = str(owner_user_id).strip()
        if not clean or clean in ("WebUser", "guest", "local"):
            return LOCAL_TENANT_ID
        return clean

    @staticmethod
    def _moment_tenant_filter(tenant_id: str):
        if tenant_id == LOCAL_TENANT_ID:
            return MomentRecord.tenant_id.in_((LOCAL_TENANT_ID, "local"))
        return MomentRecord.tenant_id == tenant_id

    async def save_moment(self, moment_id: str, agent_id: str, content: str, source: str = None,
                          metadata: Dict[str, Any] = None, owner_user_id: Optional[str] = None):
        # Inherit the authoring agent's tenant owner (SaaS stage 2) so the moment
        # is only visible to that tenant.
        resolved_owner = self._normalize_moment_tenant(owner_user_id)
        if resolved_owner is None:
            resolved_owner = self._normalize_moment_tenant(await self.get_agent_owner(agent_id)) or LOCAL_TENANT_ID
        async with self.async_session() as session:
            async with session.begin():
                db_moment = MomentRecord(
                    id=moment_id,
                    agent_id=agent_id,
                    content=content,
                    source=source,
                    metadata_json=metadata or {},
                    owner_user_id=resolved_owner,
                )
                session.add(db_moment)

    async def get_moments(self, limit: int = 50,
                          owner_user_id: Optional[str] = None,
                          viewer_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        normalized_owner = self._normalize_moment_tenant(owner_user_id)
        effective_viewer = viewer_user_id if viewer_user_id is not None else normalized_owner
        async with self.async_session() as session:
            stmt = select(MomentRecord)
            if normalized_owner is not None:
                stmt = stmt.where(self._moment_tenant_filter(normalized_owner))
            stmt = stmt.order_by(MomentRecord.published_at.desc()).limit(limit)
            result = await session.execute(stmt)
            moments = result.scalars().all()

            return [_moment_to_payload(m.id, m.agent_id, m.content, m.source, m.metadata_json,
                                       int(m.published_at.timestamp() * 1000) if m.published_at else None,
                                       viewer_user_id=effective_viewer)
                    for m in moments]

    async def get_agent_moments(self, agent_id: str, limit: int = 50,
                                owner_user_id: Optional[str] = None,
                                viewer_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Latest moments this agent has published, newest first, as full
        frontend payloads. Used both for the agent's moment feed on its detail
        page and (taking just .content) for in-prompt continuity."""
        normalized_owner = self._normalize_moment_tenant(owner_user_id)
        effective_viewer = viewer_user_id if viewer_user_id is not None else normalized_owner
        async with self.async_session() as session:
            stmt = select(MomentRecord).where(MomentRecord.agent_id == agent_id)
            if normalized_owner is not None:
                stmt = stmt.where(self._moment_tenant_filter(normalized_owner))
            stmt = stmt.order_by(MomentRecord.published_at.desc()).limit(limit)
            result = await session.execute(stmt)
            moments = result.scalars().all()
            return [_moment_to_payload(m.id, m.agent_id, m.content, m.source, m.metadata_json,
                                       int(m.published_at.timestamp() * 1000) if m.published_at else None,
                                       viewer_user_id=effective_viewer)
                    for m in moments]

    async def get_moment(self, moment_id: str,
                         owner_user_id: Optional[str] = None,
                         viewer_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        normalized_owner = self._normalize_moment_tenant(owner_user_id)
        effective_viewer = viewer_user_id if viewer_user_id is not None else normalized_owner
        async with self.async_session() as session:
            record = await session.get(MomentRecord, moment_id)
            if not record:
                return None
            if normalized_owner is not None:
                allowed = (
                    (LOCAL_TENANT_ID, "local")
                    if normalized_owner == LOCAL_TENANT_ID
                    else (normalized_owner,)
                )
                if record.owner_user_id not in allowed:
                    return None
            return _moment_to_payload(
                record.id,
                record.agent_id,
                record.content,
                record.source,
                record.metadata_json,
                int(record.published_at.timestamp() * 1000) if record.published_at else None,
                viewer_user_id=effective_viewer,
            )

    async def toggle_moment_like(self, moment_id: str, user_id: str, user_name: str,
                                 owner_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(MomentRecord, moment_id)
                if not record:
                    return None
                if owner_user_id is not None and record.owner_user_id != owner_user_id:
                    return None
                meta = dict(record.metadata_json or {})
                liked_by = [dict(item) for item in (meta.get("likedBy") or []) if isinstance(item, dict)]
                existing = next(
                    (
                        item for item in liked_by
                        if (item.get("actorType") == "user" and item.get("actorId") == user_id)
                        or (not item.get("actorType") and item.get("userId") == user_id)
                    ),
                    None,
                )
                if existing:
                    liked_by = [
                        item for item in liked_by
                        if not (
                            (item.get("actorType") == "user" and item.get("actorId") == user_id)
                            or (not item.get("actorType") and item.get("userId") == user_id)
                        )
                    ]
                else:
                    liked_by.append({
                        "actorId": user_id,
                        "actorType": "user",
                        "userId": user_id,
                        "name": user_name,
                        "timestamp": int(datetime.now().timestamp() * 1000),
                    })
                meta["likedBy"] = liked_by
                record.metadata_json = meta
            await session.refresh(record)
            return _moment_to_payload(record.id, record.agent_id, record.content, record.source,
                                      record.metadata_json,
                                      int(record.published_at.timestamp() * 1000) if record.published_at else None,
                                      viewer_user_id=user_id)

    async def add_agent_moment_like(self, moment_id: str, agent_id: str, agent_name: str,
                                    agent_avatar: str = "🤖",
                                    owner_user_id: Optional[str] = None,
                                    viewer_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        normalized_owner = self._normalize_moment_tenant(owner_user_id)
        effective_viewer = viewer_user_id if viewer_user_id is not None else normalized_owner
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(MomentRecord, moment_id)
                if not record:
                    return None
                if normalized_owner is not None:
                    allowed = (
                        (LOCAL_TENANT_ID, "local")
                        if normalized_owner == LOCAL_TENANT_ID
                        else (normalized_owner,)
                    )
                    if record.owner_user_id not in allowed:
                        return None
                meta = dict(record.metadata_json or {})
                liked_by = [dict(item) for item in (meta.get("likedBy") or []) if isinstance(item, dict)]
                if not any(
                    item.get("actorType") == "agent" and item.get("actorId") == agent_id
                    for item in liked_by
                ):
                    liked_by.append({
                        "actorId": agent_id,
                        "actorType": "agent",
                        "name": agent_name,
                        "avatar": agent_avatar,
                        "timestamp": int(datetime.now().timestamp() * 1000),
                    })
                    meta["likedBy"] = liked_by
                    record.metadata_json = meta
            await session.refresh(record)
            return _moment_to_payload(
                record.id, record.agent_id, record.content, record.source, record.metadata_json,
                int(record.published_at.timestamp() * 1000) if record.published_at else None,
                viewer_user_id=effective_viewer or record.owner_user_id,
            )

    async def add_moment_comment(self, moment_id: str, user_id: str, user_name: str, content: str,
                                 owner_user_id: Optional[str] = None,
                                 reply_to_id: Optional[str] = None,
                                 reply_to_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(MomentRecord, moment_id)
                if not record:
                    return None
                if owner_user_id is not None and record.owner_user_id != owner_user_id:
                    return None
                meta = dict(record.metadata_json or {})
                comments = [dict(item) for item in (meta.get("commentList") or []) if isinstance(item, dict)]
                now_ms = int(datetime.now().timestamp() * 1000)
                comments.append({
                    "id": str(uuid.uuid4()),
                    "momentId": moment_id,
                    "actorId": user_id,
                    "actorType": "user",
                    "agentId": user_id,
                    "agentName": user_name,
                    "agentAvatar": "我",
                    "content": content,
                    "timestamp": now_ms,
                    "likes": 0,
                    "replyToId": reply_to_id,
                    "replyToName": reply_to_name,
                })
                meta["commentList"] = comments
                record.metadata_json = meta
            await session.refresh(record)
            return _moment_to_payload(record.id, record.agent_id, record.content, record.source,
                                      record.metadata_json,
                                      int(record.published_at.timestamp() * 1000) if record.published_at else None,
                                      viewer_user_id=user_id)

    async def add_agent_moment_comment(
        self,
        moment_id: str,
        agent_id: str,
        agent_name: str,
        agent_avatar: str,
        content: str,
        owner_user_id: Optional[str] = None,
        reply_to_id: Optional[str] = None,
        reply_to_name: Optional[str] = None,
        viewer_user_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        normalized_owner = self._normalize_moment_tenant(owner_user_id)
        effective_viewer = viewer_user_id if viewer_user_id is not None else normalized_owner
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(MomentRecord, moment_id)
                if not record:
                    return None
                if normalized_owner is not None:
                    allowed = (
                        (LOCAL_TENANT_ID, "local")
                        if normalized_owner == LOCAL_TENANT_ID
                        else (normalized_owner,)
                    )
                    if record.owner_user_id not in allowed:
                        return None
                meta = dict(record.metadata_json or {})
                comments = [dict(item) for item in (meta.get("commentList") or []) if isinstance(item, dict)]
                ledger = dict(meta.get("interactionLedger") or {})
                comment_key = reply_to_id or "__top_level__"
                replied_keys = set(ledger.get("replyKeys") or [])
                if reply_to_id and comment_key in replied_keys:
                    return _moment_to_payload(
                        record.id, record.agent_id, record.content, record.source, record.metadata_json,
                        int(record.published_at.timestamp() * 1000) if record.published_at else None,
                        viewer_user_id=effective_viewer or record.owner_user_id,
                    )
                comments.append({
                    "id": str(uuid.uuid4()),
                    "momentId": moment_id,
                    "actorId": agent_id,
                    "actorType": "agent",
                    "agentId": agent_id,
                    "agentName": agent_name,
                    "agentAvatar": agent_avatar or "🤖",
                    "content": content,
                    "timestamp": int(datetime.now().timestamp() * 1000),
                    "likes": 0,
                    "replyToId": reply_to_id,
                    "replyToName": reply_to_name,
                })
                if reply_to_id:
                    replied_keys.add(comment_key)
                    ledger["replyKeys"] = sorted(replied_keys)
                    meta["interactionLedger"] = ledger
                meta["commentList"] = comments
                record.metadata_json = meta
            await session.refresh(record)
            return _moment_to_payload(
                record.id, record.agent_id, record.content, record.source, record.metadata_json,
                int(record.published_at.timestamp() * 1000) if record.published_at else None,
                viewer_user_id=effective_viewer or record.owner_user_id,
            )

    async def get_moments_enabled(self, agent_id: str, owner_user_id: Optional[str] = None) -> bool:
        """Whether this agent may post moments. Default-on: no row == enabled."""
        normalized_owner = self._normalize_moment_tenant(owner_user_id)
        async with self.async_session() as session:
            if normalized_owner is not None:
                stmt = (
                    select(AgentMomentSettingRecord)
                    .where(AgentMomentSettingRecord.agent_id == agent_id)
                    .where(AgentMomentSettingRecord.tenant_id == normalized_owner)
                )
                record = (await session.execute(stmt)).scalar_one_or_none()
            else:
                record = await session.get(AgentMomentSettingRecord, agent_id)
            return bool(record.enabled) if record else True

    async def set_moments_enabled(self, agent_id: str, enabled: bool, owner_user_id: Optional[str] = None):
        resolved_owner = (
            self._normalize_moment_tenant(owner_user_id)
            or self._normalize_moment_tenant(await self.get_agent_owner(agent_id))
            or LOCAL_TENANT_ID
        )
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(AgentMomentSettingRecord, agent_id)
                if record:
                    record.enabled = bool(enabled)
                    if not record.tenant_id:
                        record.tenant_id = resolved_owner
                else:
                    session.add(AgentMomentSettingRecord(
                        agent_id=agent_id,
                        tenant_id=resolved_owner,
                        enabled=bool(enabled),
                    ))

    @staticmethod
    def _normalize_heartbeat_owner(owner_user_id: Optional[str]) -> str:
        clean = str(owner_user_id or "").strip()
        if not clean or clean in ("WebUser", "guest", "local", "local-default"):
            return "local-default"
        return clean

    async def get_ai_heartbeat_setting(self, owner_user_id: Optional[str] = None) -> Dict[str, Any]:
        key = self._normalize_heartbeat_owner(owner_user_id)
        async with self.async_session() as session:
            record = await session.get(AgentHeartbeatSettingRecord, key)
            if not record and key == "local-default":
                # Smoothly read legacy rows saved under "WebUser" before owner normalization.
                record = await session.get(AgentHeartbeatSettingRecord, "WebUser")
            return {
                "enabled": bool(record.enabled) if record else True,
                "frequency_profile": (record.frequency_profile if record else None) or "balanced",
            }

    async def get_ai_heartbeat_enabled(self, owner_user_id: Optional[str] = None) -> bool:
        setting = await self.get_ai_heartbeat_setting(owner_user_id)
        return bool(setting["enabled"])

    async def set_ai_heartbeat_setting(
        self,
        owner_user_id: Optional[str],
        *,
        enabled: Optional[bool] = None,
        frequency_profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        key = self._normalize_heartbeat_owner(owner_user_id)
        clean_profile = str(frequency_profile or "").strip().lower() or None
        if clean_profile not in (None, "gentle", "balanced", "active"):
            raise ValueError("invalid heartbeat frequency profile")
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(AgentHeartbeatSettingRecord, key)
                if record:
                    if enabled is not None:
                        record.enabled = bool(enabled)
                    if clean_profile is not None:
                        record.frequency_profile = clean_profile
                    record.updated_at = datetime.now()
                else:
                    record = AgentHeartbeatSettingRecord(
                        owner_user_id=key,
                        enabled=True if enabled is None else bool(enabled),
                        frequency_profile=clean_profile or "balanced",
                    )
                    session.add(record)
            return {
                "enabled": bool(record.enabled),
                "frequency_profile": record.frequency_profile or "balanced",
            }

    async def set_ai_heartbeat_enabled(self, owner_user_id: Optional[str], enabled: bool):
        await self.set_ai_heartbeat_setting(owner_user_id, enabled=enabled)

    @staticmethod
    def _heartbeat_interaction_payload(record: "AgentHeartbeatInteractionRecord") -> Dict[str, Any]:
        return {
            "id": record.id,
            "ownerUserId": record.owner_user_id,
            "agentId": record.agent_id,
            "roomId": record.room_id,
            "messageId": record.message_id,
            "message": record.message_content,
            "topicKey": record.topic_key,
            "channel": record.channel or "chat",
            "outcome": record.outcome,
            "responseMessageId": record.response_message_id,
            "response": record.response_content,
            "sentAt": int(record.sent_at.timestamp() * 1000) if record.sent_at else None,
            "respondedAt": int(record.responded_at.timestamp() * 1000) if record.responded_at else None,
            "metadata": record.metadata_json or {},
        }

    async def create_heartbeat_interaction(
        self,
        *,
        owner_user_id: Optional[str],
        agent_id: str,
        room_id: str,
        message_id: str,
        message_content: str,
        topic_key: Optional[str] = None,
        channel: str = "chat",
        outcome: str = "pending",
        sent_at: Optional[datetime] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        record = AgentHeartbeatInteractionRecord(
            id=str(uuid.uuid4()),
            owner_user_id=self._normalize_heartbeat_owner(owner_user_id),
            agent_id=agent_id,
            room_id=room_id,
            message_id=message_id,
            message_content=(message_content or "")[:2000],
            topic_key=(topic_key or "")[:160] or None,
            channel=channel,
            sent_at=sent_at or datetime.now(),
            outcome=outcome,
            metadata_json=metadata or {},
        )
        async with self.async_session() as session:
            async with session.begin():
                session.add(record)
        return self._heartbeat_interaction_payload(record)

    async def capture_heartbeat_response(
        self,
        *,
        room_id: str,
        response_message_id: str,
        response_content: str,
        responded_at: Optional[datetime] = None,
        response_window_hours: int = 72,
    ) -> Optional[Dict[str, Any]]:
        now = responded_at or datetime.now()
        cutoff = now - timedelta(hours=response_window_hours)
        async with self.async_session() as session:
            stmt = (
                select(AgentHeartbeatInteractionRecord)
                .where(AgentHeartbeatInteractionRecord.room_id == room_id)
                # Only a chat message can be answered by replying in a room.
                .where(AgentHeartbeatInteractionRecord.channel == "chat")
                .where(AgentHeartbeatInteractionRecord.outcome == "pending")
                .where(AgentHeartbeatInteractionRecord.sent_at >= cutoff)
                .where(AgentHeartbeatInteractionRecord.sent_at <= now)
                .order_by(AgentHeartbeatInteractionRecord.sent_at.desc())
                .limit(1)
            )
            result = await session.execute(stmt)
            record = result.scalar_one_or_none()
            if not record:
                return None
            normalized = "".join((response_content or "").lower().split())
            negative_signals = (
                "别提醒", "不要提醒", "不用提醒", "不用再提醒", "别再提醒", "不要再提醒", "别再问", "不要再问",
                "不用再问", "别发了", "不要发了", "别联系", "停止提醒",
            )
            record.outcome = "negative" if any(signal in normalized for signal in negative_signals) else "responded"
            record.response_message_id = response_message_id
            record.response_content = (response_content or "")[:2000]
            record.responded_at = now
            record.updated_at = now
            await session.commit()
            return self._heartbeat_interaction_payload(record)

    async def list_heartbeat_interactions(
        self,
        owner_user_id: Optional[str],
        *,
        agent_id: Optional[str] = None,
        limit: int = 20,
        days: int = 30,
    ) -> List[Dict[str, Any]]:
        key = self._normalize_heartbeat_owner(owner_user_id)
        now = datetime.now()
        cutoff = now - timedelta(days=max(1, days))
        response_cutoff = now - timedelta(hours=24)
        async with self.async_session() as session:
            await session.execute(
                update(AgentHeartbeatInteractionRecord)
                .where(AgentHeartbeatInteractionRecord.owner_user_id == key)
                .where(AgentHeartbeatInteractionRecord.outcome == "pending")
                .where(AgentHeartbeatInteractionRecord.sent_at < response_cutoff)
                .values(outcome="ignored", updated_at=now)
            )
            stmt = (
                select(AgentHeartbeatInteractionRecord)
                .where(AgentHeartbeatInteractionRecord.owner_user_id == key)
                .where(AgentHeartbeatInteractionRecord.sent_at >= cutoff)
                .order_by(AgentHeartbeatInteractionRecord.sent_at.desc())
                .limit(max(1, min(int(limit), 100)))
            )
            if agent_id:
                stmt = stmt.where(AgentHeartbeatInteractionRecord.agent_id == agent_id)
            result = await session.execute(stmt)
            records = list(result.scalars().all())
            await session.commit()
            return [self._heartbeat_interaction_payload(record) for record in records]

    async def list_muted_heartbeat_topics(
        self,
        owner_user_id: Optional[str],
        *,
        days: int = 30,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Dedicated query for negative-outcome interactions so topic mutes are
        never evicted by high-volume moment posts."""
        key = self._normalize_heartbeat_owner(owner_user_id)
        cutoff = datetime.now() - timedelta(days=max(1, days))
        async with self.async_session() as session:
            stmt = (
                select(AgentHeartbeatInteractionRecord)
                .where(AgentHeartbeatInteractionRecord.owner_user_id == key)
                .where(AgentHeartbeatInteractionRecord.outcome == "negative")
                .where(AgentHeartbeatInteractionRecord.sent_at >= cutoff)
                .order_by(AgentHeartbeatInteractionRecord.sent_at.desc())
                .limit(max(1, min(int(limit), 100)))
            )
            result = await session.execute(stmt)
            return [self._heartbeat_interaction_payload(record) for record in result.scalars().all()]

    async def get_heartbeat_usage(self, owner_user_id: Optional[str]) -> Dict[str, Any]:
        key = self._normalize_heartbeat_owner(owner_user_id)
        now = datetime.now()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = day_start - timedelta(days=day_start.weekday())
        async with self.async_session() as session:
            base = AgentHeartbeatInteractionRecord.owner_user_id == key
            rows = (
                await session.execute(
                    select(
                        AgentHeartbeatInteractionRecord.channel,
                        AgentHeartbeatInteractionRecord.sent_at,
                    )
                    .where(base)
                    .where(AgentHeartbeatInteractionRecord.sent_at >= week_start)
                    .order_by(AgentHeartbeatInteractionRecord.sent_at.desc())
                )
            ).all()

            def _empty() -> Dict[str, Any]:
                return {"today": 0, "week": 0, "last_sent_at": None}

            total = _empty()
            chat = _empty()
            moment = _empty()
            for channel, sent_at in rows:
                ch = (channel or "chat").strip().lower()
                bucket = moment if ch == "moment" else chat
                total["week"] += 1
                bucket["week"] += 1
                if sent_at and sent_at >= day_start:
                    total["today"] += 1
                    bucket["today"] += 1
                if sent_at and (total["last_sent_at"] is None or sent_at > total["last_sent_at"]):
                    total["last_sent_at"] = sent_at
                if sent_at and (bucket["last_sent_at"] is None or sent_at > bucket["last_sent_at"]):
                    bucket["last_sent_at"] = sent_at

            if total["last_sent_at"] is None:
                total["last_sent_at"] = await session.scalar(
                    select(AgentHeartbeatInteractionRecord.sent_at)
                    .where(base)
                    .order_by(AgentHeartbeatInteractionRecord.sent_at.desc())
                    .limit(1)
                )
            if chat["last_sent_at"] is None:
                chat["last_sent_at"] = await session.scalar(
                    select(AgentHeartbeatInteractionRecord.sent_at)
                    .where(base)
                    .where(AgentHeartbeatInteractionRecord.channel == "chat")
                    .order_by(AgentHeartbeatInteractionRecord.sent_at.desc())
                    .limit(1)
                )
            if moment["last_sent_at"] is None:
                moment["last_sent_at"] = await session.scalar(
                    select(AgentHeartbeatInteractionRecord.sent_at)
                    .where(base)
                    .where(AgentHeartbeatInteractionRecord.channel == "moment")
                    .order_by(AgentHeartbeatInteractionRecord.sent_at.desc())
                    .limit(1)
                )

            return {
                "today": total["today"],
                "week": total["week"],
                "last_sent_at": total["last_sent_at"],
                "chat": chat,
                "moment": moment,
            }


    async def get_agent_heartbeat_state(self, room_id: str, agent_id: str) -> Optional[Dict[str, Any]]:
        scope_key = f"{room_id}:{agent_id}"
        async with self.async_session() as session:
            record = await session.get(AgentHeartbeatStateRecord, scope_key)
            if not record:
                return None
            return {
                "scope_key": record.scope_key,
                "room_id": record.room_id,
                "agent_id": record.agent_id,
                "next_due_at": record.next_due_at,
                "last_attempt_at": record.last_attempt_at,
                "last_sent_at": record.last_sent_at,
                "updated_at": record.updated_at,
            }

    async def upsert_agent_heartbeat_state(
        self,
        room_id: str,
        agent_id: str,
        next_due_at: Optional[datetime] = None,
        last_attempt_at: Optional[datetime] = None,
        last_sent_at: Optional[datetime] = None,
    ):
        scope_key = f"{room_id}:{agent_id}"
        async with self.async_session() as session:
            async with session.begin():
                tenant_id = await session.scalar(
                    select(RoomRecord.tenant_id).where(RoomRecord.id == room_id)
                ) or "local-default"
                record = await session.get(AgentHeartbeatStateRecord, scope_key)
                if not record:
                    record = AgentHeartbeatStateRecord(
                        scope_key=scope_key,
                        room_id=room_id,
                        agent_id=agent_id,
                        tenant_id=tenant_id,
                    )
                    session.add(record)
                if next_due_at is not None:
                    record.next_due_at = next_due_at
                if last_attempt_at is not None:
                    record.last_attempt_at = last_attempt_at
                if last_sent_at is not None:
                    record.last_sent_at = last_sent_at
                record.updated_at = datetime.now()


    async def subscribe(self, user_id: str, agent_id: str):
        rec_id = self._subscription_id(user_id, agent_id)
        async with self.async_session() as session:
            async with session.begin():
                result = await session.execute(
                    select(SubscriptionRecord)
                    .where(SubscriptionRecord.user_id == user_id)
                    .where(SubscriptionRecord.agent_id == agent_id)
                )
                record = result.scalar_one_or_none()
                if not record:
                    record = SubscriptionRecord(id=rec_id, user_id=user_id, agent_id=agent_id)
                    session.add(record)

    async def unsubscribe(self, user_id: str, agent_id: str):
        async with self.async_session() as session:
            async with session.begin():
                result = await session.execute(
                    select(SubscriptionRecord)
                    .where(SubscriptionRecord.user_id == user_id)
                    .where(SubscriptionRecord.agent_id == agent_id)
                )
                record = result.scalar_one_or_none()
                if record:
                    await session.delete(record)

    async def get_subscriptions(self, user_id: str) -> List[str]:
        async with self.async_session() as session:
            stmt = select(SubscriptionRecord.agent_id).where(SubscriptionRecord.user_id == user_id)
            result = await session.execute(stmt)
            return list(result.scalars().all())

    @staticmethod
    def _subscription_id(user_id: str, agent_id: str) -> str:
        raw = json.dumps([user_id, agent_id], ensure_ascii=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

