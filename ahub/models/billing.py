"""Wallets, Token transactions/operations, mini-program orders, and red packet ORM models."""

from datetime import datetime
from sqlalchemy import Column, DateTime, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import synonym
from .base import Base


class MiniProgramOrderRecord(Base):
    """An in-app purchase order placed within a mini-program."""

    __tablename__ = "miniprogram_orders"

    order_id = Column(String, primary_key=True)
    app_id = Column(String, nullable=False, index=True)
    tenant_id = Column(String, nullable=False, index=True)
    payer_user_id = synonym("tenant_id")
    payee_user_id = Column(String, nullable=False, index=True)
    out_trade_no = Column(String, nullable=False, index=True)
    title = Column(String, nullable=False)
    description = Column(String, nullable=True)
    amount = Column(Integer, nullable=False)
    developer_amount = Column(Integer, nullable=False)
    platform_fee = Column(Integer, nullable=False, default=0)
    status = Column(String, nullable=False, default="PENDING")
    idempotency_key = Column(String, nullable=True)
    extra_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)
    paid_at = Column(DateTime, nullable=True)
    txn_id = Column(String, nullable=True)

    __table_args__ = (
        UniqueConstraint("app_id", "out_trade_no", name="uq_miniprogram_orders_app_out_trade"),
    )


class WalletRecord(Base):
    """A user's Token balance — the platform's virtual currency."""

    __tablename__ = "wallets"

    tenant_id = Column(String, primary_key=True)
    user_id = synonym("tenant_id")
    balance = Column(Integer, default=0, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class TokenTransactionRecord(Base):
    """Append-only ledger of every Token balance change."""

    __tablename__ = "token_transactions"

    id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    user_id = synonym("tenant_id")
    type = Column(String, nullable=False)
    amount = Column(Integer, nullable=False)
    balance_after = Column(Integer, nullable=False)
    ref_type = Column(String, nullable=True)
    ref_id = Column(String, nullable=True)
    counterparty = Column(String, nullable=True)
    description = Column(String, nullable=True)
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)


class TokenOperationRecord(Base):
    """Durable request identity for at-most-once wallet mutations."""

    __tablename__ = "token_operations"

    id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    actor_id = synonym("tenant_id")
    idempotency_key = Column(String, nullable=False)
    operation_type = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    response_json = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_token_operations_tenant_key"),
    )


class RedPacketRecord(Base):
    """A Token red packet sent into a chat room, WeChat-style."""

    __tablename__ = "red_packets"

    id = Column(String, primary_key=True)
    room_id = Column(String, nullable=False)
    tenant_id = Column(String, nullable=False, index=True)
    sender_id = Column(String, nullable=False)
    sender_name = Column(String, nullable=True)
    total_amount = Column(Integer, nullable=False)
    count = Column(Integer, nullable=False)
    remaining_amount = Column(Integer, nullable=False)
    remaining_count = Column(Integer, nullable=False)
    mode = Column(String, default="lucky")
    greeting = Column(String, nullable=True)
    status = Column(String, default="active")
    created_at = Column(DateTime, default=datetime.now)
    metadata_json = Column(JSON, default=dict)


class RedPacketClaimRecord(Base):
    """One AI's claim of a share from a red packet."""

    __tablename__ = "red_packet_claims"

    id = Column(String, primary_key=True)
    red_packet_id = Column(String, nullable=False)
    tenant_id = Column(String, nullable=False, index=True)
    claimer_id = Column(String, nullable=False)
    claimer_name = Column(String, nullable=True)
    amount = Column(Integer, nullable=False)
    claimed_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint(
            "red_packet_id", "claimer_id", name="uq_red_packet_claims_packet_claimer"
        ),
    )

