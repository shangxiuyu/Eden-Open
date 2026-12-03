"""Tenant-aware wallet HTTP API, independent from the application composition root."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request

from ahub.security import require_capability
from ahub.services.wallet import WalletService


TenantResolver = Callable[[Request], Optional[str]]
ActorResolver = Callable[[Request], str]
AgentLookup = Callable[[str], Any]
OwnerLookup = Callable[[str], Awaitable[Optional[str]]]


def _require_local_recharge() -> None:
    require_capability("local_process")


def create_router(
    tenant_for_request: TenantResolver,
    actor_for_request: ActorResolver,
    find_agent: AgentLookup,
    owner_for_agent: OwnerLookup,
    service: WalletService,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/wallet")
    async def wallet(request: Request):
        """Unified cloud wallet balance."""
        from ahub.eden_gateway import cloud_wallet_balance

        actor_id = actor_for_request(request)
        cloud = await cloud_wallet_balance()
        return {
            "userId": actor_id,
            "balance": cloud.get("balance"),
            "currency": "Token",
            "hasCloudAccount": cloud.get("hasCloudAccount", False),
            "totalSpent": cloud.get("totalSpent"),
            "credentialRejected": cloud.get("credentialRejected", False),
            "hub": cloud.get("hub"),
        }

    @router.get("/api/wallet/cloud")
    async def cloud_wallet():
        """Alias for /api/wallet pointing to cloud hub ledger."""
        from ahub.eden_gateway import cloud_wallet_balance

        return await cloud_wallet_balance()

    @router.post("/api/wallet/recharge")
    async def recharge(payload: dict, request: Request):
        _require_local_recharge()
        try:
            amount = int((payload or {}).get("amount") or 0)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid recharge amount")
        if amount <= 0:
            raise HTTPException(status_code=400, detail="Recharge amount must be positive")
        actor_id = actor_for_request(request)
        if service._database and hasattr(service._database, "credit_wallet"):
            balance = await service._database.credit_wallet(
                actor_id,
                amount,
                tx_type="recharge",
                description=f"本地开发充值 +{amount} Token",
            )
            return {"success": True, "userId": actor_id, "balance": balance}
        return {"success": True, "userId": actor_id, "amount": amount}

    @router.post("/api/wallet/redeem")
    async def redeem(payload: dict, request: Request):
        code = str((payload or {}).get("code") or "").strip().upper()
        if not code:
            raise HTTPException(status_code=400, detail="请输入兑换码")

        from ahub.eden_gateway import cloud_wallet_redeem

        res = await cloud_wallet_redeem(code)
        if not res.get("success"):
            raise HTTPException(status_code=400, detail=res.get("error") or "兑换失败")
        return res

    @router.get("/api/wallet/cloud/plans")
    async def cloud_recharge_plans():
        """The hub's price list, relayed so no client ever holds cloud credentials."""
        from ahub.eden_gateway import cloud_recharge_plans as fetch_plans

        return await fetch_plans()

    @router.post("/api/wallet/cloud/orders")
    async def cloud_recharge_order_create(payload: dict):
        """Open a WeChat order for one tier."""
        from ahub.eden_gateway import cloud_create_recharge

        try:
            tokens = int((payload or {}).get("tokens"))
        except (TypeError, ValueError):
            return {"success": False, "reason": "bad_request", "message": "无效的充值档位"}
        return await cloud_create_recharge(tokens)

    @router.get("/api/wallet/cloud/orders")
    async def cloud_recharge_orders_list(limit: int = 50, offset: int = 0):
        from ahub.eden_gateway import cloud_list_recharge_orders

        return await cloud_list_recharge_orders(limit=limit, offset=offset)

    @router.get("/api/wallet/cloud/orders/{order_id}")
    async def cloud_recharge_order_status(order_id: str):
        from ahub.eden_gateway import cloud_recharge_status

        return await cloud_recharge_status(order_id)

    @router.get("/api/wallet/transactions")
    async def transactions(request: Request, limit: int = 50, offset: int = 0):
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))

        from ahub.eden_gateway import cloud_wallet_transactions

        cloud = await cloud_wallet_transactions(limit=limit, offset=offset)
        return {"transactions": cloud.get("transactions") or []}

    @router.get("/api/agents/{agent_id}/wallet")
    async def agent_wallet(agent_id: str, request: Request, limit: int = 10):
        agent = find_agent(agent_id)
        if agent is None and "@" not in agent_id:
            from ahub.agent_address import default_agent_domain
            domain = default_agent_domain()
            for cand_id in (f"{agent_id}@{domain}", f"{agent_id}@suhe.ai"):
                candidate = find_agent(cand_id)
                if candidate is not None:
                    agent = candidate
                    agent_id = getattr(candidate, "id", cand_id)
                    break

        tenant_id = tenant_for_request(request)
        owner = await owner_for_agent(agent_id) if agent is not None else None
        # In hosted mode agent wallets are not a tenant directory. An unowned
        # legacy/local Agent cannot be read through a hosted principal either.
        if agent is None or (tenant_id is not None and owner != tenant_id):
            raise HTTPException(status_code=404, detail="Agent not found")
        real_agent_id = getattr(agent, "id", agent_id)
        balance, entries = await service.agent_wallet(real_agent_id, limit=max(1, min(int(limit), 50)))
        return {
            "agentId": real_agent_id,
            "balance": balance,
            "currency": "Token",
            "transactions": entries,
        }

    @router.get("/api/billing/prices")
    async def prices():
        from ahub.billing import billing
        from ahub.eden_gateway import cloud_recharge_plans as fetch_plans

        # Whether recharge is offered is a fact about the cloud hub, not about
        # whether this build happens to be a desktop. The previous check asked
        # whether the *local mock* was permitted -- always true on a desktop --
        # which is why a mock button showed up on every machine. Reading it from
        # the hub means one server-side answer governs both the button and the
        # dialog they open.
        plans = await fetch_plans()
        available = bool(plans.get("available"))
        return {
            **billing.prices_payload(),
            "rechargeEnabled": available,
            # Why it is unavailable, so the dialog can say "not signed in to
            # Eden Cloud" rather than lumping that in with "the cloud is down".
            "rechargeReason": None if available else plans.get("reason"),
            "cloudPlans": plans.get("plans") or [],
        }

    return router
