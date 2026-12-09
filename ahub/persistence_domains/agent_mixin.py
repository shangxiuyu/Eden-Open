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


class AgentPersistenceMixin:
    async def get_webagent_adapter(self, host: str) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            record = await session.get(WebAgentAdapterRecord, host)
            return record.config_json if record else None

    async def save_webagent_adapter(self, host: str, config: Dict[str, Any]):
        async with self.async_session() as session:
            async with session.begin():
                existing = await session.get(WebAgentAdapterRecord, host)
                if existing:
                    existing.config_json = config
                else:
                    session.add(WebAgentAdapterRecord(host=host, config_json=config))



    # ---- Agent ownership (SaaS stage 2) -------------------------------------

    async def set_agent_owner(self, agent_id: str, owner_user_id: str, overwrite: bool = False):
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentOwnershipRecord, agent_id)
                if rec is None:
                    session.add(AgentOwnershipRecord(agent_id=agent_id, owner_user_id=owner_user_id))
                elif overwrite:
                    rec.owner_user_id = owner_user_id

    async def get_all_agent_owners(self) -> Dict[str, str]:
        async with self.async_session() as session:
            result = await session.execute(select(AgentOwnershipRecord))
            return {r.agent_id: r.owner_user_id for r in result.scalars().all()}

    async def get_agent_owner(self, agent_id: str) -> Optional[str]:
        async with self.async_session() as session:
            rec = await session.get(AgentOwnershipRecord, agent_id)
            return rec.owner_user_id if rec else None

    async def delete_agent_owner(self, agent_id: str) -> bool:
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentOwnershipRecord, agent_id)
                if not rec:
                    return False
                await session.delete(rec)
                return True

    async def add_agent_deletion(self, agent_id: str, owner_user_id: str, agent_name: Optional[str] = None):
        key = f"{owner_user_id}:{agent_id}"
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentDeletionRecord, key)
                if rec is None:
                    session.add(AgentDeletionRecord(
                        id=key,
                        agent_id=agent_id,
                        owner_user_id=owner_user_id,
                        agent_name=agent_name,
                    ))
                else:
                    rec.agent_name = agent_name or rec.agent_name

    async def is_agent_deleted(self, agent_id: str, owner_user_id: str) -> bool:
        key = f"{owner_user_id}:{agent_id}"
        async with self.async_session() as session:
            rec = await session.get(AgentDeletionRecord, key)
            return rec is not None

    async def remove_agent_deletion(self, agent_id: str, owner_user_id: str) -> bool:
        key = f"{owner_user_id}:{agent_id}"
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentDeletionRecord, key)
                if not rec:
                    return False
                await session.delete(rec)
                return True

    async def get_agent_deletions(self, owner_user_id: str) -> set:
        async with self.async_session() as session:
            result = await session.execute(
                select(AgentDeletionRecord.agent_id)
                .where(AgentDeletionRecord.owner_user_id == owner_user_id)
            )
            return set(result.scalars().all())

    # ---- Mini-program ownership (SaaS stage 2) ------------------------------

    async def set_mp_owner(self, app_id: str, owner_user_id: str, overwrite: bool = False):
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(MiniProgramOwnershipRecord, app_id)
                if rec is None:
                    session.add(MiniProgramOwnershipRecord(app_id=app_id, owner_user_id=owner_user_id))
                elif overwrite:
                    rec.owner_user_id = owner_user_id

    async def get_all_mp_owners(self) -> Dict[str, str]:
        async with self.async_session() as session:
            result = await session.execute(select(MiniProgramOwnershipRecord))
            return {r.app_id: r.owner_user_id for r in result.scalars().all()}

