"""Official accounts, articles, moments, subscriptions, and proactive heartbeat ORM models."""

from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import synonym
from .base import Base


class ArticleRecord(Base):
    __tablename__ = "articles"

    id = Column(String, primary_key=True)
    agent_id = Column(String, nullable=False)
    account_id = Column(String, nullable=True, index=True)  # 公众号主题归属（空=该 agent 的默认账号）
    title = Column(String, nullable=False)
    cover_image = Column(String, nullable=True)
    content = Column(Text, nullable=False)
    summary = Column(String, nullable=True)
    published_at = Column(DateTime, default=datetime.now)
    metadata_json = Column(JSON, default=dict)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")


class AccountRecord(Base):
    """一个『公众号主题』。一个 agent 可拥有多个主题，文章归属到其中之一。
    向后兼容：account_id 为空的旧文章回退到一个以 agent 命名的合成默认账号。"""

    __tablename__ = "agent_accounts"

    id = Column(String, primary_key=True)
    agent_id = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    avatar = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")


class MomentRecord(Base):
    __tablename__ = "moments"

    id = Column(String, primary_key=True)
    agent_id = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    source = Column(String, nullable=True)
    published_at = Column(DateTime, default=datetime.now)
    metadata_json = Column(JSON, default=dict)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")


class SubscriptionRecord(Base):
    __tablename__ = "subscriptions"

    id = Column(String, primary_key=True)  # "user_id:agent_id"
    tenant_id = Column(String, nullable=False, index=True)
    user_id = synonym("tenant_id")
    agent_id = Column(String, nullable=False)
    subscribed_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("tenant_id", "agent_id", name="uq_subscriptions_tenant_agent"),
    )


class AgentMomentSettingRecord(Base):
    """Per-agent moment (朋友圈) preferences."""

    __tablename__ = "agent_moment_settings"

    agent_id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    enabled = Column(Boolean, default=True, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AgentHeartbeatStateRecord(Base):
    """Per room-agent proactive heartbeat state."""

    __tablename__ = "agent_heartbeat_states"

    scope_key = Column(String, primary_key=True)  # "{room_id}:{agent_id}"
    room_id = Column(String, nullable=False, index=True)
    agent_id = Column(String, nullable=False, index=True)
    tenant_id = Column(String, nullable=False, index=True)
    next_due_at = Column(DateTime, nullable=True)
    last_attempt_at = Column(DateTime, nullable=True)
    last_sent_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AgentHeartbeatSettingRecord(Base):
    """Owner-scoped controls for proactive AI chat heartbeats."""

    __tablename__ = "agent_heartbeat_settings"

    tenant_id = Column(String, primary_key=True)
    owner_user_id = synonym("tenant_id")
    enabled = Column(Boolean, default=True, nullable=False)
    frequency_profile = Column(String, default="balanced", nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AgentHeartbeatInteractionRecord(Base):
    """A durable proactive message and the user's first response to it."""

    __tablename__ = "agent_heartbeat_interactions"

    id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")
    agent_id = Column(String, nullable=False, index=True)
    room_id = Column(String, nullable=False, index=True)
    message_id = Column(String, nullable=False, unique=True, index=True)
    message_content = Column(Text, nullable=False)
    topic_key = Column(String, nullable=True, index=True)
    channel = Column(String, default="chat", nullable=False, index=True)
    outcome = Column(String, default="pending", nullable=False, index=True)
    response_message_id = Column(String, nullable=True)
    response_content = Column(Text, nullable=True)
    sent_at = Column(DateTime, default=datetime.now, nullable=False, index=True)
    responded_at = Column(DateTime, nullable=True)
    metadata_json = Column(JSON, default=dict)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

