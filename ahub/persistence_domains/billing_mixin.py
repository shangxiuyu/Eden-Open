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


class BillingPersistenceMixin:
    # --- Token wallet / ledger -------------------------------------------------

    async def get_or_create_wallet(self, user_id: str, *, initial_grant: int = 0) -> int:
        """Return the account's Token balance, creating the wallet on first access.

        `initial_grant` defaults to **0** on purpose. It used to default to the
        100,000 onboarding gift, which meant *any* first read of a wallet handed
        it out — including agents, whose wallets are only ever created through
        this path (`services/wallet.py`). Agents are supposed to receive Token
        only from a user's red packet, and several had been sitting on 100,000
        phantom Token because of that default.

        The onboarding gift is a property of *user registration*, so the one
        caller that means it (`auth.py`) passes the amount explicitly.
        """
        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    wallet = await session.get(WalletRecord, user_id)
                    if not wallet:
                        grant_amount = initial_grant if user_id != PLATFORM_ACCOUNT else 0
                        wallet = WalletRecord(user_id=user_id, balance=0)
                        session.add(wallet)
                        if grant_amount > 0:
                            await self._apply_in_session(
                                session,
                                user_id,
                                grant_amount,
                                "grant",
                                ref_type="onboarding",
                                ref_id="welcome_gift",
                                description="新手成长礼包 (10万 Token 开箱即用)",
                                metadata={"type": "welcome_grant", "amount": grant_amount},
                            )
                        return grant_amount
                    return wallet.balance

    async def get_balance(self, user_id: str) -> int:
        async with self.async_session() as session:
            wallet = await session.get(WalletRecord, user_id)
            return wallet.balance if wallet else 0

    @staticmethod
    def _txn_to_dict(txn: "TokenTransactionRecord") -> Dict[str, Any]:
        return {
            "id": txn.id,
            "userId": txn.user_id,
            "type": txn.type,
            "amount": txn.amount,
            "balanceAfter": txn.balance_after,
            "refType": txn.ref_type,
            "refId": txn.ref_id,
            "counterparty": txn.counterparty,
            "description": txn.description,
            "metadata": txn.metadata_json or {},
            "createdAt": int(txn.created_at.timestamp() * 1000) if txn.created_at else None,
        }

    async def _apply_in_session(self, session, user_id: str, amount_signed: int, type: str,
                                *, ref_type=None, ref_id=None, counterparty=None,
                                description="", metadata=None, allow_negative=False):
        """Core balance mutation, run inside an existing transaction. Updates the
        wallet and appends one ledger row. Returns (new_balance, txn_record)."""
        wallet = (
            await session.execute(
                select(WalletRecord)
                .where(WalletRecord.user_id == user_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not wallet:
            wallet = WalletRecord(user_id=user_id, balance=0)
            session.add(wallet)
        new_balance = wallet.balance + amount_signed
        if new_balance < 0 and not allow_negative:
            raise InsufficientBalanceError(user_id, wallet.balance, -amount_signed)
        wallet.balance = new_balance
        txn = TokenTransactionRecord(
            id=str(uuid.uuid4()),
            user_id=user_id,
            type=type,
            amount=amount_signed,
            balance_after=new_balance,
            ref_type=ref_type,
            ref_id=ref_id,
            counterparty=counterparty,
            description=description,
            metadata_json=metadata or {},
        )
        session.add(txn)
        await session.flush()
        return new_balance, txn

    @staticmethod
    def _canonical_request_hash(payload: Dict[str, Any]) -> str:
        raw = json.dumps(
            payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _operation_id(actor_id: str, idempotency_key: str) -> str:
        raw = json.dumps([actor_id, idempotency_key], ensure_ascii=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    async def _idempotent_replay(
        self,
        session,
        actor_id: str,
        idempotency_key: Optional[str],
        operation_type: str,
        request_hash: str,
    ) -> Optional[Dict[str, Any]]:
        if not idempotency_key:
            return None
        record = await session.get(
            TokenOperationRecord, self._operation_id(actor_id, idempotency_key)
        )
        if not record:
            return None
        if (
            record.actor_id != actor_id
            or record.operation_type != operation_type
            or record.request_hash != request_hash
        ):
            raise IdempotencyConflictError(actor_id, idempotency_key)
        payload = json.loads(json.dumps(record.response_json or {}))
        payload["idempotentReplay"] = True
        return payload

    async def _store_idempotent_result(
        self,
        session,
        actor_id: str,
        idempotency_key: Optional[str],
        operation_type: str,
        request_hash: str,
        payload: Dict[str, Any],
    ) -> None:
        if not idempotency_key:
            return
        session.add(
            TokenOperationRecord(
                id=self._operation_id(actor_id, idempotency_key),
                actor_id=actor_id,
                idempotency_key=idempotency_key,
                operation_type=operation_type,
                request_hash=request_hash,
                response_json=json.loads(json.dumps(payload)),
            )
        )
        await session.flush()

    async def apply_transaction(self, user_id: str, amount_signed: int, type: str,
                                *, ref_type=None, ref_id=None, counterparty=None,
                                description="", metadata=None,
                                allow_negative=False,
                                idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """Atomically move `amount_signed` Token on a wallet and append a ledger
        row. Negative amounts are debits; a debit past zero raises
        InsufficientBalanceError unless allow_negative=True."""
        request_hash = self._canonical_request_hash({
            "amount": amount_signed,
            "type": type,
            "ref_type": ref_type,
            "ref_id": ref_id,
            "counterparty": counterparty,
            "description": description,
            "metadata": metadata or {},
            "allow_negative": allow_negative,
        })
        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    replay = await self._idempotent_replay(
                        session, user_id, idempotency_key, "apply_transaction", request_hash
                    )
                    if replay is not None:
                        return replay
                    balance, txn = await self._apply_in_session(
                        session, user_id, amount_signed, type,
                        ref_type=ref_type, ref_id=ref_id, counterparty=counterparty,
                        description=description, metadata=metadata,
                        allow_negative=allow_negative,
                    )
                    payload = {"balance": balance, "txn": self._txn_to_dict(txn)}
                    await self._store_idempotent_result(
                        session, user_id, idempotency_key, "apply_transaction", request_hash, payload
                    )
                return payload

    async def transfer(self, payer: str, payee: str, amount: int, *,
                       ref_type=None, ref_id=None, description="",
                       idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """Atomically move `amount` Token from payer to payee (service payment).
        Both ledger rows share a transfer_group. If the payer can't afford it the
        whole thing rolls back. A falsy payee routes the credit to the house
        account so earnings are never lost."""
        result = await self.transfer_many(
            payer,
            [{
                "payee": payee or PLATFORM_ACCOUNT,
                "amount": amount,
                "ref_type": ref_type,
                "ref_id": ref_id,
                "description": description,
            }],
            idempotency_key=idempotency_key,
        )
        first = (result.get("payments") or [{}])[0]
        return {
            "payerBalance": result.get("payerBalance", await self.get_balance(payer)),
            "payeeBalance": first.get("payeeBalance"),
            "amount": result.get("amount", 0),
            **({"idempotentReplay": True} if result.get("idempotentReplay") else {}),
        }

    async def transfer_many(
        self,
        payer: str,
        payments: List[Dict[str, Any]],
        *,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Apply multiple service transfers atomically with optional replay safety."""
        normalized = []
        for payment in payments or []:
            amount = int(payment.get("amount") or 0)
            if amount <= 0:
                continue
            normalized.append({
                "payee": payment.get("payee") or PLATFORM_ACCOUNT,
                "amount": amount,
                "ref_type": payment.get("ref_type"),
                "ref_id": payment.get("ref_id"),
                "description": payment.get("description") or "",
            })
        request_hash = self._canonical_request_hash({"payments": normalized})
        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    replay = await self._idempotent_replay(
                        session, payer, idempotency_key, "transfer_many", request_hash
                    )
                    if replay is not None:
                        return replay
                    payer_wallet = await session.get(WalletRecord, payer)
                    available = payer_wallet.balance if payer_wallet else 0
                    total = sum(payment["amount"] for payment in normalized)
                    if available < total:
                        raise InsufficientBalanceError(payer, available, total)
                    payer_balance = available
                    results = []
                    for payment in normalized:
                        group = str(uuid.uuid4())
                        metadata = {"transferGroup": group}
                        payer_balance, _ = await self._apply_in_session(
                            session, payer, -payment["amount"], "service_spend",
                            ref_type=payment["ref_type"], ref_id=payment["ref_id"],
                            counterparty=payment["payee"], description=payment["description"],
                            metadata=metadata, allow_negative=False,
                        )
                        payee_balance, _ = await self._apply_in_session(
                            session, payment["payee"], payment["amount"], "service_earn",
                            ref_type=payment["ref_type"], ref_id=payment["ref_id"],
                            counterparty=payer, description=payment["description"],
                            metadata=metadata, allow_negative=True,
                        )
                        results.append({
                            "payee": payment["payee"],
                            "amount": payment["amount"],
                            "payeeBalance": payee_balance,
                        })
                    payload = {
                        "payerBalance": payer_balance,
                        "amount": total,
                        "payments": results,
                    }
                    await self._store_idempotent_result(
                        session, payer, idempotency_key, "transfer_many", request_hash, payload
                    )
                return payload

    async def accept_room_message(
        self,
        *,
        tenant_id: str,
        payer: str,
        message_id: str,
        room_id: str,
        sender_id: str,
        content: str,
        sender_name: Optional[str] = None,
        message_type: str = "chat",
        stream: Optional[str] = None,
        reasoning: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        timestamp: Optional[datetime] = None,
        payments: Optional[List[Dict[str, Any]]] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically accept a hosted chat message and its service charges.

        A successful return guarantees both the durable transcript row and all
        wallet movements committed in the same database transaction. Replaying
        the same request is safe; changing either its message or payment shape
        under the same key is rejected.
        """
        tenant_id = str(tenant_id or "").strip()
        payer = str(payer or "").strip()
        if not tenant_id or not payer or payer != tenant_id:
            raise ValueError("hosted message payer must match the room tenant")
        if not idempotency_key:
            raise ValueError("hosted message acceptance requires an idempotency key")

        normalized = []
        for payment in payments or []:
            amount = int(payment.get("amount") or 0)
            if amount <= 0:
                continue
            normalized.append({
                "payee": payment.get("payee") or PLATFORM_ACCOUNT,
                "amount": amount,
                "ref_type": payment.get("ref_type"),
                "ref_id": payment.get("ref_id"),
                "description": payment.get("description") or "",
            })
        message_payload = {
            "tenant_id": tenant_id,
            "message_id": message_id,
            "room_id": room_id,
            "sender_id": sender_id,
            "content": content,
            "sender_name": sender_name,
            "message_type": message_type,
            "stream": stream,
            "reasoning": reasoning,
            "metadata": metadata or {},
        }
        request_hash = self._canonical_request_hash({
            "message": message_payload,
            "payments": normalized,
        })

        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    # Lock the payer first so concurrent workers serialize
                    # before checking the idempotency record.
                    payer_wallet = (
                        await session.execute(
                            select(WalletRecord)
                            .where(WalletRecord.user_id == payer)
                            .with_for_update()
                        )
                    ).scalar_one_or_none()
                    operation = await session.get(
                        TokenOperationRecord,
                        self._operation_id(payer, idempotency_key),
                    )
                    if operation is not None:
                        if (
                            operation.operation_type != "accept_room_message"
                            or operation.request_hash != request_hash
                        ):
                            raise IdempotencyConflictError(payer, idempotency_key)
                        existing = await session.get(MessageRecord, message_id)
                        if existing is None:
                            raise RuntimeError("accepted message is missing from durable storage")
                        payload = json.loads(json.dumps(operation.response_json or {}))
                        payload["idempotentReplay"] = True
                        return payload

                    room = (
                        await session.execute(
                            select(RoomRecord)
                            .where(RoomRecord.id == room_id)
                            .where(RoomRecord.tenant_id == tenant_id)
                        )
                    ).scalar_one_or_none()
                    if room is None:
                        raise ValueError("room does not belong to the authenticated tenant")
                    existing = await session.get(MessageRecord, message_id)
                    if existing is not None:
                        same_message = (
                            existing.tenant_id == tenant_id
                            and existing.room_id == room_id
                            and existing.sender_id == sender_id
                            and existing.content == content
                            and existing.type == message_type
                        )
                        if not same_message:
                            raise IdempotencyConflictError(payer, idempotency_key)
                        return {
                            "messageId": message_id,
                            "amount": 0,
                            "payments": [],
                            "alreadyAccepted": True,
                        }

                    available = payer_wallet.balance if payer_wallet else 0
                    total = sum(payment["amount"] for payment in normalized)
                    if available < total:
                        raise InsufficientBalanceError(payer, available, total)
                    payer_balance = available
                    payment_results = []
                    for payment in normalized:
                        group = str(uuid.uuid4())
                        ledger_meta = {
                            "transferGroup": group,
                            "messageId": message_id,
                            "roomId": room_id,
                        }
                        payer_balance, _ = await self._apply_in_session(
                            session, payer, -payment["amount"], "service_spend",
                            ref_type=payment["ref_type"], ref_id=payment["ref_id"],
                            counterparty=payment["payee"], description=payment["description"],
                            metadata=ledger_meta, allow_negative=False,
                        )
                        payee_balance, _ = await self._apply_in_session(
                            session, payment["payee"], payment["amount"], "service_earn",
                            ref_type=payment["ref_type"], ref_id=payment["ref_id"],
                            counterparty=payer, description=payment["description"],
                            metadata=ledger_meta, allow_negative=True,
                        )
                        payment_results.append({
                            "payee": payment["payee"],
                            "amount": payment["amount"],
                            "payeeBalance": payee_balance,
                        })

                    session.add(MessageRecord(
                        id=message_id,
                        room_id=room_id,
                        tenant_id=tenant_id,
                        sender_id=sender_id,
                        sender_name=sender_name,
                        content=content,
                        type=message_type,
                        stream=stream,
                        reasoning=reasoning,
                        metadata_json=dict(metadata or {}),
                        timestamp=timestamp or datetime.now(),
                    ))
                    payload = {
                        "messageId": message_id,
                        "payerBalance": payer_balance,
                        "amount": total,
                        "payments": payment_results,
                    }
                    await self._store_idempotent_result(
                        session, payer, idempotency_key,
                        "accept_room_message", request_hash, payload,
                    )
                return payload

    # --- Red packets -----------------------------------------------------------

    @staticmethod
    def _red_packet_to_dict(rp: "RedPacketRecord") -> Dict[str, Any]:
        return {
            "id": rp.id,
            "roomId": rp.room_id,
            "senderId": rp.sender_id,
            "senderName": rp.sender_name,
            "totalAmount": rp.total_amount,
            "count": rp.count,
            "remainingAmount": rp.remaining_amount,
            "remainingCount": rp.remaining_count,
            "mode": rp.mode,
            "greeting": rp.greeting or "",
            "status": rp.status,
            # Exclusive (专属) packets target one group member; the recipient is
            # stored in metadata_json (no table migration) and surfaced here.
            "recipientId": (rp.metadata_json or {}).get("recipientId"),
            "recipientName": (rp.metadata_json or {}).get("recipientName"),
            "createdAt": int(rp.created_at.timestamp() * 1000) if rp.created_at else None,
            "metadata": rp.metadata_json or {},
        }

    async def create_red_packet(self, room_id: str, sender_id: str,
                                sender_name: Optional[str], total_amount: int,
                                count: int, mode: str = "lucky",
                                greeting: str = "",
                                recipient_id: Optional[str] = None,
                                recipient_name: Optional[str] = None,
                                idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """Send a red packet: atomically debit the sender and credit the escrow
        account, then persist the packet record. Mirrors `transfer` (same wallet
        lock + double-entry ledger) so balances and the ledger stay consistent.

        mode "lucky" (拼手气) splits among `count` shares; mode "exclusive" (专属)
        targets one group member (`recipient_id`) with a single share — the
        recipient is kept in metadata_json so no table migration is needed.

        Raises ValueError for bad amounts and InsufficientBalanceError if the
        sender can't afford it (the whole thing rolls back). Returns
        {"redPacket": {...}, "senderBalance": int}."""
        total_amount = int(total_amount)
        count = int(count)
        rp_meta: Dict[str, Any] = {}
        if mode == "exclusive":
            if not recipient_id:
                raise ValueError("专属红包需要指定一位领取成员")
            count = 1  # an exclusive packet is a single share for one member
            rp_meta = {"recipientId": recipient_id,
                       "recipientName": recipient_name or recipient_id}
        if total_amount <= 0 or count <= 0:
            raise ValueError("红包金额和个数必须大于 0")
        if total_amount < count:
            raise ValueError("红包总额不能小于个数（每个红包至少 1 Token）")
        request_hash = self._canonical_request_hash({
            "room_id": room_id,
            "sender_name": sender_name,
            "total_amount": total_amount,
            "count": count,
            "mode": mode,
            "greeting": greeting,
            "recipient_id": recipient_id,
            "recipient_name": recipient_name,
        })
        # 1. 优先从云端真实账本扣费
        cloud_balance = None
        rp_id = str(uuid.uuid4())
        from ahub.eden_gateway import cloud_wallet_spend, cloud_wallet_earn, has_cloud_account
        if has_cloud_account():
            c_res = await cloud_wallet_spend(
                total_amount,
                kind="service_spend",
                ref=f"redpacket:{rp_id}",
                description=f"发红包 {total_amount} Token",
            )
            if not c_res.get("success"):
                err_msg = str(c_res.get("error") or "")
                if c_res.get("status") == 402 or "余额不足" in err_msg:
                    raise InsufficientBalanceError(
                        sender_id,
                        c_res.get("balance", 0) or 0,
                        total_amount,
                    )
                raise RuntimeError(err_msg or "无法连接云端网关，发红包失败")
            cloud_balance = c_res.get("balance")

        # 2. 本地持久化红包业务状态与消息记录（彻底剥离本地 wallets 双扣）
        try:
            async with self._wallet_lock:
                async with self.async_session() as session:
                    async with session.begin():
                        replay = await self._idempotent_replay(
                            session, sender_id, idempotency_key, "create_red_packet", request_hash
                        )
                        if replay is not None:
                            return replay
                        rec = RedPacketRecord(
                            id=rp_id, room_id=room_id, sender_id=sender_id,
                            tenant_id=(await session.scalar(
                                select(RoomRecord.tenant_id).where(RoomRecord.id == room_id)
                            ) or "local-default"),
                            sender_name=sender_name, total_amount=total_amount,
                            count=count, remaining_amount=total_amount,
                            remaining_count=count, mode=mode,
                            greeting=greeting or "", status="active",
                            metadata_json=rp_meta,
                        )
                        session.add(rec)
                        await session.flush()
                        sender_bal = cloud_balance
                        if not has_cloud_account():
                            local_bal, _ = await self._apply_in_session(
                                session,
                                sender_id,
                                -total_amount,
                                "red_packet_send",
                                ref_type="red_packet",
                                ref_id=rp_id,
                                description=f"发红包 {total_amount} Token",
                            )
                            sender_bal = local_bal
                        payload = {
                            "redPacket": self._red_packet_to_dict(rec),
                            "senderBalance": sender_bal,
                        }
                        await self._store_idempotent_result(
                            session, sender_id, idempotency_key, "create_red_packet", request_hash, payload
                        )
                    return payload
        except Exception:
            # 3. 分布式补偿回滚：如果云端扣费成功但本地写库失败，退还代币保障资金安全
            if has_cloud_account():
                try:
                    await cloud_wallet_earn(
                        total_amount,
                        kind="service_earn",
                        ref=f"compensation:{rp_id}",
                        description="发红包失败云端补偿退款",
                    )
                except Exception as comp_err:
                    print(f"[persistence] 发红包云端补偿退款失败: {comp_err}", flush=True)
            raise

    RED_PACKET_EXPIRE_HOURS = 24

    async def get_red_packet(self, rp_id: str) -> Optional[Dict[str, Any]]:
        """Fetch one red packet by id. Auto-refunds if expired (>24h)."""
        async with self.async_session() as session:
            rec = await session.get(RedPacketRecord, rp_id)
            if not rec:
                return None
            need_refund = bool(
                rec.status == "active"
                and rec.created_at
                and datetime.now() - rec.created_at >= timedelta(hours=self.RED_PACKET_EXPIRE_HOURS)
            )
        if need_refund:
            await self.refund_red_packet(rp_id)
            async with self.async_session() as session:
                rec = await session.get(RedPacketRecord, rp_id)
        return self._red_packet_to_dict(rec) if rec else None

    async def get_red_packet_claims(self, rp_id: str) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            result = await session.execute(
                select(RedPacketClaimRecord)
                .where(RedPacketClaimRecord.red_packet_id == rp_id)
                .order_by(RedPacketClaimRecord.claimed_at.asc())
            )
            return [{
                "claimerId": c.claimer_id,
                "claimerName": c.claimer_name,
                "amount": c.amount,
                "claimedAt": int(c.claimed_at.timestamp() * 1000) if c.claimed_at else None,
            } for c in result.scalars().all()]

    async def get_red_packet_full(self, rp_id: str) -> Optional[Dict[str, Any]]:
        """Red packet dict enriched with its claims and the luckiest claimer id
        (largest share). Used for live card updates and history-correct reload."""
        rp = await self.get_red_packet(rp_id)
        if not rp:
            return None
        claims = await self.get_red_packet_claims(rp_id)
        rp["claims"] = claims
        rp["luckiestId"] = (max(claims, key=lambda c: c["amount"])["claimerId"]
                            if claims else None)
        return rp

    async def claim_red_packet(self, rp_id: str, claimer_id: str,
                               claimer_name: Optional[str] = None,
                               is_user: bool = False) -> Optional[Dict[str, Any]]:
        """One user or AI claims a share. Atomic under the wallet lock (read → split →
        escrow→claimer transfer → write claim → decrement remaining), mirroring
        create_red_packet so balances/ledger stay consistent and shares can't be
        oversubscribed under concurrency.

        Returns the claim dict, or None / dict with error when there's nothing to claim."""
        is_expired = False
        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    rec = await session.get(RedPacketRecord, rp_id)
                    if not rec or rec.status != "active" or rec.remaining_count <= 0 or rec.remaining_amount <= 0:
                        return None
                    if rec.created_at and datetime.now() - rec.created_at >= timedelta(hours=self.RED_PACKET_EXPIRE_HOURS):
                        is_expired = True
                    else:
                        meta = rec.metadata_json or {}
                        if rec.mode == "exclusive" and meta.get("recipientId") and meta.get("recipientId") != claimer_id:
                            return {"error": "exclusive", "message": f"专属红包仅限 @{meta.get('recipientName') or '指定成员'} 领取"}
                        # Already claimed by this agent/user?
                        dup = await session.execute(
                            select(RedPacketClaimRecord)
                            .where(RedPacketClaimRecord.red_packet_id == rp_id)
                            .where(RedPacketClaimRecord.claimer_id == claimer_id)
                        )
                        if dup.scalar_one_or_none():
                            return {"error": "already_claimed", "message": "您已经领取过该红包了"}

                        # --- split ---
                        if rec.mode == "exclusive" or rec.remaining_count == 1:
                            share = rec.remaining_amount
                        else:
                            # WeChat "double-mean" random split, leaving ≥1 per
                            # remaining share so nobody gets shut out.
                            max_share = rec.remaining_amount - (rec.remaining_count - 1)
                            mean_cap = max(1, int(rec.remaining_amount / rec.remaining_count * 2))
                            share = random.randint(1, min(mean_cap, max_share))

                        session.add(RedPacketClaimRecord(
                            id=str(uuid.uuid4()), red_packet_id=rp_id,
                            tenant_id=rec.tenant_id,
                            claimer_id=claimer_id, claimer_name=claimer_name or claimer_id,
                            amount=share,
                        ))
                        rec.remaining_amount -= share
                        rec.remaining_count -= 1
                        if rec.remaining_count <= 0 or rec.remaining_amount <= 0:
                            rec.status = "finished"

                        # 记录至本地独立的 Token 钱包与流水
                        local_bal, _ = await self._apply_in_session(
                            session,
                            claimer_id,
                            share,
                            "red_packet_claim",
                            ref_type="red_packet",
                            ref_id=rp_id,
                            counterparty=rec.sender_name or rec.sender_id,
                            description=f"收到来自 {rec.sender_name or '用户'} 的红包",
                            metadata={"redPacketId": rp_id, "room_id": rec.room_id},
                        )
                        result = {
                            "amount": share,
                            "claimerId": claimer_id,
                            "claimerName": claimer_name or claimer_id,
                            "claimerBalance": local_bal,
                            "remainingAmount": rec.remaining_amount,
                            "remainingCount": rec.remaining_count,
                            "status": rec.status,
                            "senderId": rec.sender_id,
                            "senderName": rec.sender_name,
                        }

        if is_expired:
            await self.refund_red_packet(rp_id)
            return {"error": "expired", "message": "该红包已超过24小时，未领取的Token已退还发起人"}

        if is_user and result:
            from ahub.eden_gateway import cloud_wallet_earn, has_cloud_account
            if has_cloud_account() and result["amount"] > 0:
                earn_res = await cloud_wallet_earn(
                    result["amount"],
                    kind="service_earn",
                    ref=f"claim:{rp_id}:{claimer_id}",
                    description=f"收到来自 {result.get('senderName') or '用户'} 的红包",
                )
                if earn_res.get("success") and earn_res.get("balance") is not None:
                    result["claimerBalance"] = earn_res.get("balance")

        return result

    async def refund_red_packet(self, rp_id: str) -> int:
        """Return any unclaimed Token to the sender and mark the packet refunded."""
        refund = 0
        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    rec = await session.get(RedPacketRecord, rp_id)
                    if not rec or rec.status != "active" or rec.remaining_amount <= 0:
                        return 0
                    refund = rec.remaining_amount
                    rec.remaining_amount = 0
                    rec.status = "refunded"

                    from ahub.eden_gateway import has_cloud_account
                    if not has_cloud_account() and refund > 0:
                        await self._apply_in_session(
                            session,
                            rec.sender_id,
                            refund,
                            "red_packet_refund",
                            ref_type="red_packet",
                            ref_id=rp_id,
                            description=f"未领完红包退回 {refund} Token",
                        )

        from ahub.eden_gateway import cloud_wallet_earn, has_cloud_account
        if has_cloud_account() and refund > 0:
            res = await cloud_wallet_earn(
                refund,
                kind="service_earn",
                ref=f"refund:{rp_id}",
                description=f"未领完红包退回 {refund} Token",
            )
            if not res.get("success"):
                print(f"[persistence] 红包退款云端入账异常: {res.get('error')}", flush=True)

        return refund

    async def check_and_refund_expired_red_packets(self) -> List[Dict[str, Any]]:
        """Find all active red packets created >24h ago, refund remaining amounts,
        and return the list of refunded packets for notification broadcasting."""
        expired_list = []
        cutoff = datetime.now() - timedelta(hours=self.RED_PACKET_EXPIRE_HOURS)
        async with self.async_session() as session:
            result = await session.execute(
                select(RedPacketRecord)
                .where(RedPacketRecord.status == "active")
                .where(RedPacketRecord.created_at <= cutoff)
            )
            records = result.scalars().all()
            for rec in records:
                expired_list.append({
                    "id": rec.id,
                    "room_id": rec.room_id,
                    "sender_id": rec.sender_id,
                    "sender_name": rec.sender_name,
                    "total_amount": rec.total_amount,
                    "remaining_amount": rec.remaining_amount,
                })

        refunded_results = []
        for item in expired_list:
            refunded = await self.refund_red_packet(item["id"])
            if refunded > 0:
                item["refunded_amount"] = refunded
                refunded_results.append(item)
        return refunded_results

    async def find_red_packet_message_id(self, room_id: str, rp_id: str) -> Optional[str]:
        """Locate the persisted chat message ID carrying a red packet snapshot."""
        if not room_id or not rp_id:
            return None
        async with self.async_session() as session:
            stmt = (
                select(MessageRecord.id, MessageRecord.metadata_json)
                .where(MessageRecord.room_id == room_id)
                .order_by(MessageRecord.created_at.desc())
                .limit(200)
            )
            rows = (await session.execute(stmt)).all()
            for msg_id, meta in rows:
                if isinstance(meta, dict) and meta.get("redPacket", {}).get("id") == rp_id:
                    return msg_id
        return None

    async def update_message_metadata(self, msg_id: str, metadata: Dict[str, Any]) -> bool:
        """Merge `metadata` into a stored message's metadata_json (e.g. refresh
        the embedded redPacket snapshot so history reload shows current state)."""
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(MessageRecord, msg_id)
                if not rec:
                    return False
                rec.metadata_json = {**(rec.metadata_json or {}), **metadata}
                return True

    async def list_transactions(self, user_id: str, limit: int = 50,
                                offset: int = 0) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = (
                select(TokenTransactionRecord)
                .where(TokenTransactionRecord.user_id == user_id)
                .order_by(TokenTransactionRecord.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            result = await session.execute(stmt)
            return [self._txn_to_dict(t) for t in result.scalars().all()]

    async def get_agent_wallet_info(self, agent_id: str, limit: int = 10) -> tuple[int, List[Dict[str, Any]]]:
        """Query an agent's local token wallet and transaction ledger."""
        ids_to_check = [agent_id]
        if "@" in agent_id:
            ids_to_check.append(agent_id.split("@")[0])
        else:
            from ahub.agent_address import default_agent_domain
            domain = default_agent_domain()
            ids_to_check.append(f"{agent_id}@{domain}")
            if domain != "suhe.ai":
                ids_to_check.append(f"{agent_id}@suhe.ai")

        async with self.async_session() as session:
            # 1. 查询 WalletRecord
            wallet_stmt = select(WalletRecord).where(WalletRecord.user_id.in_(ids_to_check))
            res = await session.execute(wallet_stmt)
            wallets = res.scalars().all()
            balance = sum(w.balance for w in wallets) if wallets else 0

            # 2. 查询 TokenTransactionRecord
            txn_stmt = (
                select(TokenTransactionRecord)
                .where(TokenTransactionRecord.user_id.in_(ids_to_check))
                .order_by(TokenTransactionRecord.created_at.desc())
                .limit(limit)
            )
            txn_res = await session.execute(txn_stmt)
            txns = [self._txn_to_dict(t) for t in txn_res.scalars().all()]

            # 3. 若无 TokenTransactionRecord 历史（例如此前直接写入了 RedPacketClaimRecord），从红包领取记录中回退汇总
            if not txns:
                claim_stmt = (
                    select(RedPacketClaimRecord)
                    .where(RedPacketClaimRecord.claimer_id.in_(ids_to_check))
                    .order_by(RedPacketClaimRecord.claimed_at.desc())
                )
                claim_res = await session.execute(claim_stmt)
                claims = claim_res.scalars().all()
                if claims:
                    if balance == 0:
                        balance = sum(c.amount for c in claims)
                    txns = [
                        {
                            "id": c.id,
                            "userId": c.claimer_id,
                            "type": "red_packet_claim",
                            "amount": c.amount,
                            "balanceAfter": None,
                            "refType": "red_packet",
                            "refId": c.red_packet_id,
                            "counterparty": "用户",
                            "description": "收到红包",
                            "createdAt": int(c.claimed_at.timestamp() * 1000) if c.claimed_at else None,
                        }
                        for c in claims[:limit]
                    ]

            return balance, txns

    # ---- Mini-program In-App Orders & Payment -------------------------------

    def _mp_order_to_dict(self, order: MiniProgramOrderRecord) -> Dict[str, Any]:
        return {
            "orderId": order.order_id,
            "appId": order.app_id,
            "payerUserId": order.payer_user_id,
            "payeeUserId": order.payee_user_id,
            "outTradeNo": order.out_trade_no,
            "title": order.title,
            "description": order.description,
            "amount": order.amount,
            "developerAmount": order.developer_amount,
            "platformFee": order.platform_fee,
            "status": order.status,
            "idempotencyKey": order.idempotency_key,
            "extra": order.extra_json or {},
            "createdAt": int(order.created_at.timestamp() * 1000) if order.created_at else None,
            "paidAt": int(order.paid_at.timestamp() * 1000) if order.paid_at else None,
            "txnId": order.txn_id,
        }

    async def create_mp_order(
        self,
        app_id: str,
        payer_user_id: str,
        payee_user_id: str,
        out_trade_no: str,
        title: str,
        description: str,
        amount: int,
        developer_amount: Optional[int] = None,
        platform_fee: int = 0,
        extra: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        amount = int(amount)
        if amount <= 0:
            raise ValueError("支付金额必须大于 0 Token")
        platform_fee = max(0, int(platform_fee or 0))
        if developer_amount is None:
            developer_amount = max(0, amount - platform_fee)
        else:
            developer_amount = int(developer_amount)

        async with self.async_session() as session:
            async with session.begin():
                stmt = select(MiniProgramOrderRecord).where(
                    MiniProgramOrderRecord.app_id == app_id,
                    MiniProgramOrderRecord.out_trade_no == out_trade_no,
                )
                existing = (await session.execute(stmt)).scalar_one_or_none()
                if existing:
                    return self._mp_order_to_dict(existing)

                order_id = f"ORD_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
                order = MiniProgramOrderRecord(
                    order_id=order_id,
                    app_id=app_id,
                    tenant_id=payer_user_id,
                    payee_user_id=payee_user_id or PLATFORM_ACCOUNT,
                    out_trade_no=out_trade_no,
                    title=title,
                    description=description or "",
                    amount=amount,
                    developer_amount=developer_amount,
                    platform_fee=platform_fee,
                    status="PENDING",
                    idempotency_key=idempotency_key or order_id,
                    extra_json=extra or {},
                )
                session.add(order)
                await session.flush()
                return self._mp_order_to_dict(order)

    async def confirm_mp_order(self, order_id: str, payer_user_id: str) -> Dict[str, Any]:
        """Atomically charge payer and credit payee for the order, updating order status."""
        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    order = await session.get(MiniProgramOrderRecord, order_id)
                    if not order:
                        raise ValueError("订单不存在")
                    if order.payer_user_id != payer_user_id:
                        raise ValueError("无权操作此订单")
                    if order.status == "SUCCESS":
                        payer_balance = await self.get_balance(payer_user_id)
                        return {
                            "success": True,
                            "order": self._mp_order_to_dict(order),
                            "payerBalance": payer_balance,
                            "alreadyPaid": True,
                        }
                    if order.status != "PENDING":
                        raise ValueError(f"订单状态异常: {order.status}")

        # 1. 优先直接从云端真实账本扣费
        cloud_balance = None
        from ahub.eden_gateway import cloud_wallet_spend, has_cloud_account
        if has_cloud_account():
            c_res = await cloud_wallet_spend(
                order.amount,
                payee=order.payee_user_id,
                kind="service_spend",
                ref=f"miniprogram_pay:{order.order_id}",
                description=f"购买小程序「{order.title}」",
            )
            if not c_res.get("success"):
                err_msg = str(c_res.get("error") or "")
                if c_res.get("status") == 402 or "余额不足" in err_msg:
                    raise InsufficientBalanceError(
                        payer_user_id,
                        c_res.get("balance", 0) or 0,
                        order.amount,
                    )
                raise RuntimeError(err_msg or "无法连接云端网关，支付扣费失败")
            cloud_balance = c_res.get("balance")

        # 2. 本地记录订单状态与流水账单
        async with self._wallet_lock:
            async with self.async_session() as session:
                async with session.begin():
                    order = await session.get(MiniProgramOrderRecord, order_id)
                    if not order or order.status != "PENDING":
                        raise ValueError("订单状态已变更或不存在")

                    group = str(uuid.uuid4())
                    meta = {
                        "transferGroup": group,
                        "orderId": order.order_id,
                        "appId": order.app_id,
                        "outTradeNo": order.out_trade_no,
                        "title": order.title,
                        "extra": order.extra_json or {},
                        "isCloudDebited": bool(has_cloud_account()),
                    }

                    # 扣除买家（若已走云端扣费则本地作为账单凭证写入）
                    payer_balance, txn_spend = await self._apply_in_session(
                        session,
                        payer_user_id,
                        -order.amount,
                        "service_spend",
                        ref_type="miniprogram_pay",
                        ref_id=order.app_id,
                        counterparty=order.payee_user_id,
                        description=f"购买小程序「{order.title}」",
                        metadata=meta,
                        allow_negative=bool(has_cloud_account()),
                    )

                    # 收益给开发者
                    if order.developer_amount > 0:
                        await self._apply_in_session(
                            session,
                            order.payee_user_id,
                            order.developer_amount,
                            "service_earn",
                            ref_type="miniprogram_pay",
                            ref_id=order.app_id,
                            counterparty=payer_user_id,
                            description=f"小程序收入「{order.title}」",
                            metadata=meta,
                            allow_negative=True,
                        )

                    # 平台费入账
                    if order.platform_fee > 0:
                        await self._apply_in_session(
                            session,
                            PLATFORM_ACCOUNT,
                            order.platform_fee,
                            "service_earn",
                            ref_type="miniprogram_platform_fee",
                            ref_id=order.app_id,
                            counterparty=payer_user_id,
                            description=f"小程序平台费「{order.title}」",
                            metadata=meta,
                            allow_negative=True,
                        )

                    order.status = "SUCCESS"
                    order.paid_at = datetime.now()
                    order.txn_id = txn_spend.id
                    await session.flush()

                    return {
                        "success": True,
                        "order": self._mp_order_to_dict(order),
                        "payerBalance": cloud_balance if cloud_balance is not None else payer_balance,
                        "txnId": txn_spend.id,
                    }

    async def cancel_mp_order(self, order_id: str, payer_user_id: str) -> Dict[str, Any]:
        async with self.async_session() as session:
            async with session.begin():
                order = await session.get(MiniProgramOrderRecord, order_id)
                if not order:
                    raise ValueError("订单不存在")
                if order.payer_user_id != payer_user_id:
                    raise ValueError("无权操作此订单")
                if order.status == "PENDING":
                    order.status = "CANCELLED"
                    await session.flush()
                return self._mp_order_to_dict(order)

    async def get_mp_order(self, order_id: str) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            order = await session.get(MiniProgramOrderRecord, order_id)
            return self._mp_order_to_dict(order) if order else None

    async def get_mp_order_by_trade_no(self, app_id: str, out_trade_no: str) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = select(MiniProgramOrderRecord).where(
                MiniProgramOrderRecord.app_id == app_id,
                MiniProgramOrderRecord.out_trade_no == out_trade_no,
            )
            order = (await session.execute(stmt)).scalar_one_or_none()
            return self._mp_order_to_dict(order) if order else None

    async def list_mp_orders(
        self,
        app_id: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = select(MiniProgramOrderRecord)
            if app_id:
                stmt = stmt.where(MiniProgramOrderRecord.app_id == app_id)
            if user_id:
                stmt = stmt.where(
                    (MiniProgramOrderRecord.payer_user_id == user_id)
                    | (MiniProgramOrderRecord.payee_user_id == user_id)
                )
            stmt = stmt.order_by(MiniProgramOrderRecord.created_at.desc()).limit(limit)
            results = (await session.execute(stmt)).scalars().all()
            return [self._mp_order_to_dict(r) for r in results]

