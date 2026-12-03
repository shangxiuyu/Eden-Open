"""Users, friendships, friend requests, auth tokens, uploads, and audit ORM models."""

from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text
from .base import Base


class UserRecord(Base):
    """A registered account (SaaS auth, stage 1)."""

    __tablename__ = "users"

    id = Column(String, primary_key=True)
    email = Column(String, nullable=False)
    email_normalized = Column(String, nullable=False, unique=True, index=True)
    password_hash = Column(String, nullable=False)
    device_id = Column(String, nullable=True, unique=True, index=True)
    display_name = Column(String, nullable=True)
    avatar = Column(String, nullable=True)
    is_owner = Column(Boolean, default=False, nullable=False)
    email_verified = Column(Boolean, default=False, nullable=False)
    status = Column(String, default="active", nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    last_login_at = Column(DateTime, nullable=True)


class FriendshipRecord(Base):
    """User-to-user friendship relationship (WeChat style)."""

    __tablename__ = "friendships"

    id = Column(String, primary_key=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    friend_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    alias = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class FriendRequestRecord(Base):
    """WeChat-style friend application / request with greeting/verification message."""

    __tablename__ = "friend_requests"

    id = Column(String, primary_key=True)
    from_user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    to_user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    message = Column(Text, nullable=True)
    status = Column(String, default="pending", nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class RefreshTokenRecord(Base):
    """A revocable refresh token."""

    __tablename__ = "refresh_tokens"

    token_hash = Column(String, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    expires_at = Column(Integer, nullable=False)
    revoked = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    user_agent = Column(String, nullable=True)


class UploadObjectRecord(Base):
    __tablename__ = "upload_objects"

    id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=False, index=True)
    room_id = Column(String, nullable=True, index=True)
    object_key = Column(String, nullable=False, unique=True)
    original_name = Column(String, nullable=False)
    mime_type = Column(String, nullable=False)
    content_hash = Column(String, nullable=False)
    size_bytes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)


class AuditEventRecord(Base):
    """Append-only security and operations audit event."""

    __tablename__ = "audit_events"

    id = Column(String, primary_key=True)
    tenant_id = Column(String, nullable=True, index=True)
    actor_id = Column(String, nullable=True, index=True)
    action = Column(String, nullable=False, index=True)
    resource_type = Column(String, nullable=True)
    resource_id = Column(String, nullable=True)
    result = Column(String, nullable=False)
    request_id = Column(String, nullable=True, index=True)
    metadata_json = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False, index=True)

