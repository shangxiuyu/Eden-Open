"""Chat, room, mini-program session state, and favorite ORM models."""

from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, JSON, String, Text
from sqlalchemy.orm import relationship, synonym
from .base import Base


class RoomRecord(Base):
    __tablename__ = "rooms"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    metadata_json = Column(JSON, default=dict)
    tenant_id = Column(String, nullable=False, index=True)
    # Compatibility for older application services. New code must use tenant_id.
    owner_user_id = synonym("tenant_id")

    messages = relationship("MessageRecord", back_populates="room", cascade="all, delete-orphan")


class MessageRecord(Base):
    __tablename__ = "messages"

    id = Column(String, primary_key=True)
    room_id = Column(String, ForeignKey("rooms.id"), nullable=False)
    tenant_id = Column(String, nullable=False, index=True)
    sender_id = Column(String, nullable=False)
    sender_name = Column(String, nullable=True)  # Optional: Display name
    content = Column(Text, nullable=False)
    reasoning = Column(Text, nullable=True)
    type = Column(String, default="chat")
    stream = Column(String, nullable=True)
    timestamp = Column(DateTime, default=datetime.now)
    metadata_json = Column(JSON, default=dict)

    room = relationship("RoomRecord", back_populates="messages")


class SessionMiniProgramStateRecord(Base):
    __tablename__ = "session_mini_program_states"

    id = Column(String, primary_key=True)  # "session_id:app_id"
    session_id = Column(String, nullable=False)
    app_id = Column(String, nullable=False)
    tenant_id = Column(String, nullable=False, index=True)
    state_json = Column(JSON, default=dict)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class FavoriteRecord(Base):
    """A user favorite, WeChat-style: a snapshot of one or more chat messages
    bundled into a single collectible item. Messages are snapshotted (not
    referenced) so the favorite survives room/message deletion."""

    __tablename__ = "favorites"

    id = Column(String, primary_key=True)
    session_id = Column(String, nullable=True)
    title = Column(String, nullable=False)
    kind = Column(String, nullable=False, default="chat")
    summary = Column(Text, nullable=True)
    source = Column(String, nullable=True)
    tags_json = Column(JSON, default=list)
    url = Column(String, nullable=True)
    files_json = Column(JSON, default=list)
    # [{"senderName", "avatar", "content", "timestamp", "isUser"}, ...]
    items_json = Column(JSON, default=list)
    created_at = Column(DateTime, default=datetime.now)
    tenant_id = Column(String, nullable=False, index=True)
    owner_user_id = synonym("tenant_id")


class FavoriteContactSettingRecord(Base):
    """Owner-scoped settings for the optional 收藏 chat contact."""

    __tablename__ = "favorite_contact_settings"

    tenant_id = Column(String, primary_key=True)
    owner_user_id = synonym("tenant_id")
    enabled = Column(Boolean, default=False, nullable=False)
    name = Column(String, default="收藏", nullable=False)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

