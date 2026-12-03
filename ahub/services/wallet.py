"""Application service for tenant wallet reads, unified against the cloud hub."""

from __future__ import annotations

from typing import Any, Optional


class WalletService:
    def __init__(self, database: Any = None):
        self._database = database

    async def balance(self, tenant_id: Optional[str] = None, actor_id: str = "") -> Optional[int]:
        from ahub.eden_gateway import cloud_wallet_balance

        cloud = await cloud_wallet_balance()
        return cloud.get("balance")

    async def transactions(
        self, tenant_id: Optional[str] = None, actor_id: str = "", *, limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        from ahub.eden_gateway import cloud_wallet_transactions

        cloud = await cloud_wallet_transactions(limit=limit, offset=offset)
        return cloud.get("transactions") or []

    async def agent_wallet(self, agent_id: str, *, limit: int = 10) -> tuple[Optional[int], list[dict[str, Any]]]:
        if self._database and hasattr(self._database, "get_agent_wallet_info"):
            balance, txns = await self._database.get_agent_wallet_info(agent_id, limit=limit)
            return balance, txns
        return 0, []

