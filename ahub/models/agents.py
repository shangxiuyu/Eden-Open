"""Agent ownership, remote agents, agent mail, mini-programs, and harness profile ORM models."""

from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import synonym
from .base import Base


class WebAgentAdapterRecord(Base):
    """Learned DOM-collection rule for a web AI site with no built-in adapter."""

    __tablename__ = "webagent_adapters"

    host = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    config_json = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.now)


class AgentOwnershipRecord(Base):
    """Which tenant owns an agent (SaaS stage 2)."""

    __tablename__ = "agent_ownership"

    agent_id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")
    created_at = Column(DateTime, default=datetime.now)


class RemoteAgentRecord(Base):
    """Hosted remote Agent identity and presentation data."""

    __tablename__ = "remote_agents"

    agent_id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    avatar = Column(String, nullable=True)
    description = Column(String, nullable=True)
    raw_fallback = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)


class AgentDeletionRecord(Base):
    """Per-user tombstone for agents the user removed from their roster."""

    __tablename__ = "agent_deletions"

    id = Column(String, primary_key=True)
    agent_id = Column(String, nullable=False, index=True)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")
    agent_name = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class AgentMailRecord(Base):
    """A local, addressable mailbox for each agent."""

    __tablename__ = "agent_mails"

    id = Column(String, primary_key=True)
    from_address = Column(String, nullable=False, index=True)
    from_name = Column(String, nullable=True)
    to_address = Column(String, nullable=False, index=True)
    to_agent_id = Column(String, nullable=True, index=True)
    subject = Column(String, nullable=True)
    body = Column(Text, nullable=False)
    status = Column(String, default="unread", nullable=False)
    delivery_status = Column(String, default="inbox", nullable=False)
    source = Column(String, default="same_user_agent", nullable=False)
    trust_level = Column(String, default="same_user", nullable=False)
    risk_flags_json = Column(JSON, default=list)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)
    read_at = Column(DateTime, nullable=True)
    human_read_at = Column(DateTime, nullable=True)


class AgentMailJobRecord(Base):
    """Durable delivery job for actionable agent mail."""

    __tablename__ = "agent_mail_jobs"

    id = Column(String, primary_key=True)
    mail_id = Column(String, ForeignKey("agent_mails.id"), nullable=False, unique=True, index=True)
    task_id = Column(String, nullable=False, index=True)
    thread_id = Column(String, nullable=False, index=True)
    kind = Column(String, nullable=False)
    sender_agent_id = Column(String, nullable=True, index=True)
    recipient_agent_id = Column(String, nullable=False, index=True)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")
    origin_session_id = Column(String, nullable=True, index=True)
    parent_task_id = Column(String, nullable=True, index=True)
    status = Column(String, default="pending", nullable=False, index=True)
    attempt_count = Column(Integer, default=0, nullable=False)
    max_attempts = Column(Integer, default=3, nullable=False)
    delegation_depth = Column(Integer, default=0, nullable=False)
    max_delegation_depth = Column(Integer, default=2, nullable=False)
    next_run_at = Column(DateTime, default=datetime.now, nullable=False, index=True)
    lease_until = Column(DateTime, nullable=True, index=True)
    timeout_at = Column(DateTime, nullable=True)
    result_mail_id = Column(String, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)
    completed_at = Column(DateTime, nullable=True)


class MiniProgramOwnershipRecord(Base):
    """Which tenant owns a mini-program (SaaS stage 2)."""

    __tablename__ = "miniprogram_ownership"

    app_id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")
    created_at = Column(DateTime, default=datetime.now)


class AgentConnectionCredentialRecord(Base):
    """Hashed bearer credentials for remote Agent Gateway connections."""

    __tablename__ = "agent_connection_credentials"

    id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    agent_id = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False, default="default")
    secret_hash = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    expires_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)


class HarnessProfileRecord(Base):
    """A tenant-owned Harness Profile with an immutable current revision."""

    __tablename__ = "harness_profiles"

    id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    is_default = Column(Boolean, nullable=False, default=False)
    current_revision = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, nullable=False, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_harness_profiles_tenant_name"),
    )


class HarnessProfileRevisionRecord(Base):
    """One resolved Harness composition. Revisions are never updated."""

    __tablename__ = "harness_profile_revisions"

    id = Column(String, primary_key=True)
    profile_id = Column(String, ForeignKey("harness_profiles.id"), nullable=False, index=True)
    tenant_id = Column(String, nullable=False, index=True)
    revision = Column(Integer, nullable=False)
    source_revision = Column(Integer, nullable=True)
    manifest_json = Column(JSON, nullable=False, default=dict)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)

    __table_args__ = (
        UniqueConstraint("profile_id", "revision", name="uq_harness_profile_revisions_profile_revision"),
    )


class HarnessCommunityCandidateRecord(Base):
    """Inert metadata imported from an allowlisted community source."""

    __tablename__ = "harness_community_candidates"

    id = Column(String, primary_key=True)
    source_id = Column(String, nullable=False, index=True)
    external_id = Column(String, nullable=False)
    name = Column(String, nullable=False)
    description = Column(String, nullable=False)
    repository_url = Column(String, nullable=False)
    candidate_json = Column(JSON, nullable=False, default=dict)
    review_status = Column(String, nullable=False, default="pending", index=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, nullable=False, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint(
            "source_id",
            "external_id",
            name="uq_harness_community_candidates_source_external",
        ),
    )

