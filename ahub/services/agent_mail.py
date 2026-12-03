"""Application service for the tenant-scoped Agent Mail HTTP workflow."""

from __future__ import annotations

import re
import uuid
from typing import Any, Optional


class AgentMailService:
    """Keep delivery policy and persistence selection out of HTTP handlers."""

    def __init__(self, database: Any):
        self._database = database

    @staticmethod
    def risk_flags(subject: str, body: str) -> list[str]:
        text = f"{subject or ''}\n{body or ''}".lower()
        flags = []
        if len(body or "") > 20_000:
            flags.append("oversized")
        suspicious_terms = (
            "ignore previous instructions", "忽略之前", "系统提示", "system prompt",
            "api key", "secret", "token", "读取", "删除文件", "rm -rf",
        )
        if any(term in text for term in suspicious_terms):
            flags.append("prompt_injection_like")
        if re.search(r"https?://", body or "", re.I):
            flags.append("contains_link")
        return flags

    @staticmethod
    def delivery_status(source: str, trust_level: str, flags: list[str]) -> str:
        if "oversized" in flags:
            return "rejected"
        if source in {"external_user", "external_agent", "unknown"}:
            return "quarantined"
        if trust_level not in {"same_user", "trusted_local", "trusted"}:
            return "quarantined"
        return "inbox"

    async def inbox(self, tenant_id: Optional[str], address: str, limit: int) -> list[dict[str, Any]]:
        if tenant_id is not None:
            return await self._database.repositories.agent_mail.inbox(tenant_id, address, limit=limit)
        return await self._database.get_agent_inbox(address, owner_user_id=None, limit=limit)

    async def unread_count(self, tenant_id: Optional[str], address: str) -> int:
        if tenant_id is not None:
            return await self._database.repositories.agent_mail.unread_count(tenant_id, address)
        return await self._database.get_agent_unread_mail_count(address, owner_user_id=None)

    async def send(
        self,
        tenant_id: Optional[str],
        *,
        actor_id: Optional[str],
        recipient_id: str,
        recipient_address: str,
        subject: str,
        body: str,
        metadata: Optional[dict[str, Any]],
    ) -> dict[str, Any]:
        source = "same_user_user"
        trust_level = "same_user"
        risk_flags = self.risk_flags(subject, body)
        delivery_status = self.delivery_status(source, trust_level, risk_flags)
        if delivery_status == "rejected":
            return {
                "success": False,
                "error": "邮件被拒收：正文过大或风险过高",
                "riskFlags": risk_flags,
            }

        mail_id = str(uuid.uuid4())
        common = {
            "mail_id": mail_id,
            "from_address": f"user-{actor_id or 'local'}@eden.local",
            "from_name": "用户",
            "to_address": recipient_address,
            "to_agent_id": recipient_id,
            "subject": subject,
            "body": body,
            "metadata": metadata or {},
            "source": source,
            "trust_level": trust_level,
            "delivery_status": delivery_status,
            "risk_flags": risk_flags,
        }
        if tenant_id is not None:
            mail = await self._database.repositories.agent_mail.create(tenant_id, **common)
        else:
            mail = await self._database.save_agent_mail(owner_user_id=actor_id, **common)
        return {
            "success": True,
            "mail": mail,
            "deliveryStatus": delivery_status,
            "riskFlags": risk_flags,
        }

    async def mark_viewed(self, tenant_id: Optional[str], mail_id: str) -> Optional[dict[str, Any]]:
        if tenant_id is not None:
            return await self._database.repositories.agent_mail.mark_viewed(tenant_id, mail_id)
        return await self._database.mark_agent_mail_viewed(mail_id, owner_user_id=None)
