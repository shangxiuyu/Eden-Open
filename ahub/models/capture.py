"""Captured conversations, aliases, messages, and distillation cursor ORM models."""

from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from .base import Base


class CapturedConversationRecord(Base):
    """One conversation captured from a third-party web AI (ChatGPT/Claude/...)."""

    __tablename__ = "captured_conversations"

    id = Column(String, primary_key=True)
    capture_key = Column(String, nullable=False)
    source_host = Column(String, nullable=False)
    conversation_id = Column(String, nullable=False)
    id_kind = Column(String, nullable=False, default="unknown")
    url = Column(Text, nullable=False, default="")
    title = Column(Text, nullable=False, default="")
    source_kind = Column(String, nullable=False, default="unknown")
    message_count = Column(Integer, nullable=False, default=0)
    content_revision = Column(Integer, nullable=False, default=0)
    source_updated_at = Column(DateTime, nullable=False)
    ingested_at = Column(DateTime, nullable=False, default=datetime.now)
    metadata_json = Column(JSON, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint(
            "capture_key",
            "source_host",
            "conversation_id",
            name="uq_captured_conversations_key_host_conv",
        ),
        Index("ix_captured_conversations_host_updated", "source_host", "source_updated_at"),
        Index("ix_captured_conversations_updated", "source_updated_at"),
    )


class CapturedConversationAliasRecord(Base):
    """An alternate id the desktop has used for the same conversation."""

    __tablename__ = "captured_conversation_aliases"

    id = Column(String, primary_key=True)
    conversation_pk = Column(
        String, ForeignKey("captured_conversations.id"), nullable=False, index=True
    )
    capture_key = Column(String, nullable=False)
    source_host = Column(String, nullable=False)
    alias = Column(String, nullable=False)
    alias_kind = Column(String, nullable=False, default="url")
    created_at = Column(DateTime, nullable=False, default=datetime.now)

    __table_args__ = (
        UniqueConstraint(
            "capture_key",
            "source_host",
            "alias",
            name="uq_captured_conversation_aliases_key_host_alias",
        ),
    )


class CapturedMessageRecord(Base):
    """One message inside a captured conversation."""

    __tablename__ = "captured_messages"

    seq = Column(Integer, primary_key=True, autoincrement=True)
    conversation_pk = Column(
        String, ForeignKey("captured_conversations.id"), nullable=False, index=True
    )
    message_key = Column(String, nullable=False)
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False, default="")
    content_hash = Column(String, nullable=False)
    ordinal = Column(Integer, nullable=False, default=0)
    first_seen_at = Column(DateTime, nullable=False, default=datetime.now)
    last_seen_at = Column(DateTime, nullable=False, default=datetime.now)
    ingest_revision = Column(Integer, nullable=False, default=0)
    superseded_at = Column(DateTime, nullable=True)
    is_canary = Column(Boolean, nullable=False, default=False)
    quality_flags_json = Column(JSON, nullable=False, default=list)
    metadata_json = Column(JSON, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint(
            "conversation_pk", "message_key", name="uq_captured_messages_conv_key"
        ),
        Index("ix_captured_messages_conv_seq", "conversation_pk", "seq"),
        Index("ix_captured_messages_conv_ordinal", "conversation_pk", "ordinal"),
        {"sqlite_autoincrement": True},
    )


class CapturedDistillCursorRecord(Base):
    """How far distillation has consumed one captured conversation."""

    __tablename__ = "captured_distill_cursors"

    conversation_pk = Column(
        String, ForeignKey("captured_conversations.id"), primary_key=True
    )
    last_distilled_seq = Column(Integer, nullable=False, default=0)
    last_distilled_message_key = Column(String, nullable=True)
    last_run_id = Column(String, nullable=True)
    last_distilled_at = Column(DateTime, nullable=True)
    last_summary = Column(Text, nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    next_attempt_at = Column(DateTime, nullable=True)
    lease_until = Column(DateTime, nullable=True)

