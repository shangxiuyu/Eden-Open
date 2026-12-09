"""REST router exposing InteractionGate approvals (Needs You) and room policies."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .interaction_gate import InteractionGate, get_interaction_gate
from .spec import PermissionPolicyMode


class ResolveApprovalBody(BaseModel):
    option_id: Optional[str] = None
    approve: Optional[bool] = None
    allow_all_for_room: bool = False
    reason: Optional[str] = None


class RoomPolicyBody(BaseModel):
    mode: str


def create_local_runtime_approval_router(
    gate: Optional[InteractionGate] = None,
) -> APIRouter:
    active_gate = gate or get_interaction_gate()
    router = APIRouter(prefix="/api/local-runtime", tags=["local-runtime"])

    @router.get("/approvals")
    async def list_pending_approvals(room_id: Optional[str] = None):
        items = active_gate.list_pending(room_id=room_id)
        return {"approvals": items, "count": len(items)}

    @router.post("/approvals/{request_id}/resolve")
    async def resolve_approval(request_id: str, body: ResolveApprovalBody):
        ok = active_gate.resolve(
            request_id,
            option_id=body.option_id,
            approve=body.approve,
            allow_all_for_room=body.allow_all_for_room,
            reason=body.reason,
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Approval request not found or already resolved")
        return {"ok": True, "requestId": request_id}

    @router.get("/rooms/{room_id}/policy")
    async def get_room_policy(room_id: str):
        return {"roomId": room_id, "mode": active_gate.effective_mode(room_id).value}

    @router.put("/rooms/{room_id}/policy")
    async def set_room_policy(room_id: str, body: RoomPolicyBody):
        try:
            mode = PermissionPolicyMode(body.mode.strip().lower())
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid policy mode `{body.mode}`; expected safe_default, ask_all, or allow_all",
            ) from exc
        active_gate.set_room_mode(room_id, mode)
        return {"ok": True, "roomId": room_id, "mode": mode.value}

    return router
