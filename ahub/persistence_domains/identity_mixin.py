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


class IdentityPersistenceMixin:
    @staticmethod
    def _user_to_dict(u: "UserRecord") -> Dict[str, Any]:
        """Public-safe user shape — never leaks password_hash."""
        import re
        from ahub.utils.eden_id import to_eden_id
        eden_id = to_eden_id(u.display_name or u.email)
        clean_email = u.email or eden_id
        if re.search(r"[\u4e00-\u9fa5]", clean_email) or clean_email.endswith("@eden.local"):
            clean_email = eden_id
        return {
            "id": u.id,
            "email": clean_email,
            "edenId": eden_id,
            "displayName": u.display_name,
            "avatar": u.avatar,
            "isOwner": u.is_owner,
            "emailVerified": u.email_verified,
            "status": u.status,
            "createdAt": u.created_at.isoformat() if u.created_at else None,
            "lastLoginAt": u.last_login_at.isoformat() if u.last_login_at else None,
        }

    async def count_users(self) -> int:
        from sqlalchemy import func
        async with self.async_session() as session:
            result = await session.execute(select(func.count()).select_from(UserRecord))
            return int(result.scalar() or 0)

    DEFAULT_USER_AVATARS = [
        "/icons/default-avatar-red.png",
        "/icons/default-avatar-orange.png",
        "/icons/default-avatar-strawberry.png",
        "/icons/default-avatar-peach.png",
        "/icons/default-avatar-watermelon.png",
        "/icons/default-avatar-lemon.png",
        "/icons/default-avatar-cherry.png",
        "/icons/default-avatar-grape.png",
        "/icons/default-avatar-avocado.png",
        "/icons/default-avatar-banana.png",
        "/icons/default-avatar-pineapple.png",
        "/icons/default-avatar-blueberry.png",
    ]

    async def create_user(self, *, user_id: str, email: str, email_normalized: str,
                          password_hash: str, display_name: Optional[str] = None,
                          avatar: Optional[str] = None,
                          device_id: Optional[str] = None,
                          is_owner: bool = False, email_verified: bool = False) -> Dict[str, Any]:
        if not avatar:
            avatar = random.choice(self.DEFAULT_USER_AVATARS)
        async with self.async_session() as session:
            async with session.begin():
                user = UserRecord(
                    id=user_id, email=email, email_normalized=email_normalized,
                    password_hash=password_hash, display_name=display_name,
                    avatar=avatar, device_id=device_id,
                    is_owner=is_owner, email_verified=email_verified,
                )
                session.add(user)
            await session.refresh(user)
            return self._user_to_dict(user)

    async def get_user_record_by_email(self, email_normalized: str) -> Optional["UserRecord"]:
        """Returns the full ORM row (incl. password_hash) — auth-internal only."""
        async with self.async_session() as session:
            stmt = select(UserRecord).where(UserRecord.email_normalized == email_normalized)
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

    async def get_user_record_by_device_id(self, device_id: str) -> Optional["UserRecord"]:
        """The account this device owns, if it has one. Auth-internal only."""
        async with self.async_session() as session:
            stmt = select(UserRecord).where(UserRecord.device_id == device_id)
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

    async def bind_device_id(self, user_id: str, device_id: str) -> bool:
        """Claim an account for a device. False when another device got there first.

        The `device_id IS NULL` condition is the whole point: two devices racing
        to claim the same pre-device-key account must not end up sharing it.
        """
        from sqlalchemy import update
        async with self.async_session() as session:
            async with session.begin():
                result = await session.execute(
                    update(UserRecord)
                    .where(UserRecord.id == user_id, UserRecord.device_id.is_(None))
                    .values(device_id=device_id)
                )
                return bool(result.rowcount)

    async def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            user = await session.get(UserRecord, user_id)
            return self._user_to_dict(user) if user else None

    async def update_user_profile(self, user_id: str, *, display_name: Optional[str],
                                  avatar: Optional[str]) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            async with session.begin():
                user = await session.get(UserRecord, user_id)
                if not user:
                    return None
                user.display_name = display_name
                user.avatar = avatar
            await session.refresh(user)
            return self._user_to_dict(user)

    async def touch_last_login(self, user_id: str):
        async with self.async_session() as session:
            async with session.begin():
                user = await session.get(UserRecord, user_id)
                if user:
                    user.last_login_at = datetime.now()

    async def set_email_verified(self, user_id: str, verified: bool = True):
        async with self.async_session() as session:
            async with session.begin():
                user = await session.get(UserRecord, user_id)
                if user:
                    user.email_verified = verified

    async def update_password(self, user_id: str, password_hash: str):
        async with self.async_session() as session:
            async with session.begin():
                user = await session.get(UserRecord, user_id)
                if user:
                    user.password_hash = password_hash

    # ---- Friendship & Friend Requests (WeChat Style) -----------------------

    async def ensure_friend_tables(self):
        """Idempotently ensure friendships and friend_requests tables and indexes exist."""
        from sqlalchemy import text
        async with self.async_session() as session:
            async with session.begin():
                await session.execute(text("""
                    CREATE TABLE IF NOT EXISTS friendships (
                        id VARCHAR PRIMARY KEY,
                        user_id VARCHAR NOT NULL,
                        friend_id VARCHAR NOT NULL,
                        alias VARCHAR,
                        created_at DATETIME
                    );
                """))
                await session.execute(text("""
                    CREATE INDEX IF NOT EXISTS ix_friendships_user_id ON friendships (user_id);
                """))
                await session.execute(text("""
                    CREATE INDEX IF NOT EXISTS ix_friendships_friend_id ON friendships (friend_id);
                """))
                await session.execute(text("""
                    CREATE TABLE IF NOT EXISTS friend_requests (
                        id VARCHAR PRIMARY KEY,
                        from_user_id VARCHAR NOT NULL,
                        to_user_id VARCHAR NOT NULL,
                        message TEXT,
                        status VARCHAR NOT NULL DEFAULT 'pending',
                        created_at DATETIME,
                        updated_at DATETIME
                    );
                """))
                await session.execute(text("""
                    CREATE INDEX IF NOT EXISTS ix_friend_requests_from_user_id ON friend_requests (from_user_id);
                """))
                await session.execute(text("""
                    CREATE INDEX IF NOT EXISTS ix_friend_requests_to_user_id ON friend_requests (to_user_id);
                """))
                await session.execute(text("""
                    CREATE INDEX IF NOT EXISTS ix_friend_requests_status ON friend_requests (status);
                """))

    async def search_users(self, keyword: str, current_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Search users by email prefix, full email, display name, or user id."""
        await self.ensure_friend_tables()
        norm_kw = (keyword or "").strip().lower()
        if not norm_kw:
            return []

        async with self.async_session() as session:
            stmt = select(UserRecord).where(UserRecord.status == "active")

            stmt = stmt.where(
                or_(
                    UserRecord.email_normalized.ilike(f"%{norm_kw}%"),
                    UserRecord.display_name.ilike(f"%{norm_kw}%"),
                    UserRecord.id == norm_kw
                )
            ).limit(20)

            users = (await session.execute(stmt)).scalars().all()
            if not users:
                return []

            user_ids = [u.id for u in users]
            friends_set = set()
            outgoing_requests = {}
            incoming_requests = {}

            if current_user_id:
                f_stmt = select(FriendshipRecord.friend_id).where(
                    FriendshipRecord.user_id == current_user_id,
                    FriendshipRecord.friend_id.in_(user_ids)
                )
                friends_set = set((await session.execute(f_stmt)).scalars().all())

                r_stmt = select(FriendRequestRecord).where(
                    FriendRequestRecord.status == "pending",
                    or_(
                        and_(FriendRequestRecord.from_user_id == current_user_id, FriendRequestRecord.to_user_id.in_(user_ids)),
                        and_(FriendRequestRecord.to_user_id == current_user_id, FriendRequestRecord.from_user_id.in_(user_ids))
                    )
                )
                requests = (await session.execute(r_stmt)).scalars().all()
                for r in requests:
                    if r.from_user_id == current_user_id:
                        outgoing_requests[r.to_user_id] = r.id
                    else:
                        incoming_requests[r.from_user_id] = r.id

            results = []
            for u in users:
                is_self = bool(current_user_id and u.id == current_user_id)
                is_friend = u.id in friends_set
                status = "self" if is_self else (
                    "friend" if is_friend else (
                        "request_sent" if u.id in outgoing_requests else (
                            "request_received" if u.id in incoming_requests else "none"
                        )
                    )
                )
                results.append({
                    "id": u.id,
                    "email": u.email,
                    "displayName": u.display_name or u.email.split("@")[0],
                    "avatar": u.avatar,
                    "isFriend": is_friend,
                    "isSelf": is_self,
                    "relationship": status,
                    "requestId": outgoing_requests.get(u.id) or incoming_requests.get(u.id),
                })
            return results

    async def get_friends(self, user_id: str) -> List[Dict[str, Any]]:
        """List all friends for a given user."""
        await self.ensure_friend_tables()
        async with self.async_session() as session:
            stmt = (
                select(FriendshipRecord, UserRecord)
                .join(UserRecord, UserRecord.id == FriendshipRecord.friend_id)
                .where(FriendshipRecord.user_id == user_id)
                .order_by(FriendshipRecord.created_at.desc())
            )
            rows = (await session.execute(stmt)).all()
            friends = []
            for friendship, user in rows:
                raw_name = user.display_name or user.email.split("@")[0]
                display_name = friendship.alias or raw_name
                friends.append({
                    "id": user.id,
                    "friend_id": user.id,
                    "email": user.email,
                    "displayName": display_name,
                    "rawDisplayName": raw_name,
                    "alias": friendship.alias or "",
                    "avatar": user.avatar,
                    "createdAt": friendship.created_at.isoformat() if friendship.created_at else None,
                    "friend_user": {
                        "id": user.id,
                        "email": user.email,
                        "display_name": raw_name,
                        "displayName": raw_name,
                        "avatar": user.avatar,
                    },
                })
            return friends

    async def send_friend_request(
        self, from_user_id: str, to_user_id: str, message: str = ""
    ) -> Dict[str, Any]:
        """Send a friend request. If reciprocal request exists, auto-accept."""
        await self.ensure_friend_tables()
        if from_user_id == to_user_id:
            raise ValueError("不能添加自己为好友")

        MAX_FRIENDS_LIMIT = 10

        async with self.async_session() as session:
            target_user = await session.get(UserRecord, to_user_id)
            if not target_user:
                raise ValueError("用户不存在")

            # 校验发起方好友数量上限
            from_count = (await session.execute(
                select(func.count()).select_from(FriendshipRecord).where(FriendshipRecord.user_id == from_user_id)
            )).scalar() or 0
            if from_count >= MAX_FRIENDS_LIMIT:
                raise ValueError("您当前好友数量已达上限（最多 10 个好友），无法继续添加新好友")

            existing_friendship = (await session.execute(
                select(FriendshipRecord).where(
                    FriendshipRecord.user_id == from_user_id,
                    FriendshipRecord.friend_id == to_user_id
                )
            )).scalar_one_or_none()
            if existing_friendship:
                return {"status": "already_friends", "message": "你们已经是好友了"}

            reciprocal = (await session.execute(
                select(FriendRequestRecord).where(
                    FriendRequestRecord.from_user_id == to_user_id,
                    FriendRequestRecord.to_user_id == from_user_id,
                    FriendRequestRecord.status == "pending"
                )
            )).scalar_one_or_none()

            if reciprocal:
                # 校验对方好友数量上限
                to_count = (await session.execute(
                    select(func.count()).select_from(FriendshipRecord).where(FriendshipRecord.user_id == to_user_id)
                )).scalar() or 0
                if to_count >= MAX_FRIENDS_LIMIT:
                    raise ValueError("对方好友数量已达到上限（最多 10 个好友），无法成为好友")

                reciprocal.status = "accepted"
                now = datetime.now()
                f1 = FriendshipRecord(id=str(uuid.uuid4()), user_id=from_user_id, friend_id=to_user_id, created_at=now)
                f2 = FriendshipRecord(id=str(uuid.uuid4()), user_id=to_user_id, friend_id=from_user_id, created_at=now)
                session.add_all([f1, f2])
                await session.commit()
                return {"status": "accepted", "message": "对方也向你发起了好友申请，已自动互为好友"}

            existing_request = (await session.execute(
                select(FriendRequestRecord).where(
                    FriendRequestRecord.from_user_id == from_user_id,
                    FriendRequestRecord.to_user_id == to_user_id,
                    FriendRequestRecord.status == "pending"
                )
            )).scalar_one_or_none()

            if existing_request:
                existing_request.message = message
                existing_request.updated_at = datetime.now()
                await session.commit()
                return {"status": "updated", "id": existing_request.id, "message": "申请已更新"}

            new_req = FriendRequestRecord(
                id=str(uuid.uuid4()),
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                message=message,
                status="pending",
                created_at=datetime.now(),
            )
            session.add(new_req)
            await session.commit()
            return {"status": "pending", "id": new_req.id, "message": "好友申请已发送"}

    async def get_friend_requests(self, user_id: str) -> List[Dict[str, Any]]:
        """Get list of friend requests for a user (both incoming and outgoing)."""
        await self.ensure_friend_tables()
        async with self.async_session() as session:
            stmt = (
                select(FriendRequestRecord)
                .where(
                    or_(
                        FriendRequestRecord.to_user_id == user_id,
                        FriendRequestRecord.from_user_id == user_id
                    )
                )
                .order_by(FriendRequestRecord.created_at.desc())
            )
            requests = (await session.execute(stmt)).scalars().all()
            if not requests:
                return []

            other_ids = set()
            for r in requests:
                other_ids.add(r.from_user_id if r.to_user_id == user_id else r.to_user_id)

            u_stmt = select(UserRecord).where(UserRecord.id.in_(list(other_ids)))
            users_map = {u.id: u for u in (await session.execute(u_stmt)).scalars().all()}

            results = []
            for r in requests:
                is_incoming = r.to_user_id == user_id
                other_id = r.from_user_id if is_incoming else r.to_user_id
                from_user = users_map.get(r.from_user_id)
                to_user = users_map.get(r.to_user_id)
                other_user = users_map.get(other_id)
                from_name = (from_user.display_name or from_user.email.split("@")[0]) if from_user else "未知用户"
                to_name = (to_user.display_name or to_user.email.split("@")[0]) if to_user else "未知用户"
                other_name = (other_user.display_name or other_user.email.split("@")[0]) if other_user else "未知用户"
                from_obj = {
                    "id": r.from_user_id,
                    "email": from_user.email if from_user else "",
                    "display_name": from_name,
                    "displayName": from_name,
                    "avatar": from_user.avatar if from_user else None,
                }
                to_obj = {
                    "id": r.to_user_id,
                    "email": to_user.email if to_user else "",
                    "display_name": to_name,
                    "displayName": to_name,
                    "avatar": to_user.avatar if to_user else None,
                }
                results.append({
                    "id": r.id,
                    "from_user_id": r.from_user_id,
                    "to_user_id": r.to_user_id,
                    "is_incoming": is_incoming,
                    "direction": "incoming" if is_incoming else "outgoing",
                    "status": r.status,
                    "message": r.message or "",
                    "createdAt": r.created_at.isoformat() if r.created_at else None,
                    "updatedAt": r.updated_at.isoformat() if r.updated_at else None,
                    "from_user": from_obj,
                    "to_user": to_obj,
                    "user": {
                        "id": other_id,
                        "email": other_user.email if other_user else "",
                        "displayName": other_name,
                        "display_name": other_name,
                        "avatar": other_user.avatar if other_user else None,
                    }
                })
            return results

    async def get_pending_requests_count(self, user_id: str) -> int:
        """Count unhandled incoming friend requests."""
        await self.ensure_friend_tables()
        from sqlalchemy import func
        async with self.async_session() as session:
            stmt = select(func.count()).select_from(FriendRequestRecord).where(
                FriendRequestRecord.to_user_id == user_id,
                FriendRequestRecord.status == "pending"
            )
            result = await session.execute(stmt)
            return int(result.scalar() or 0)

    async def accept_friend_request(self, request_id: str, current_user_id: str) -> Dict[str, Any]:
        """Accept a pending friend request."""
        await self.ensure_friend_tables()
        async with self.async_session() as session:
            req = await session.get(FriendRequestRecord, request_id)
            if not req:
                raise ValueError("申请记录不存在")
            if req.to_user_id != current_user_id:
                raise ValueError("无权操作该申请")
            if req.status != "pending":
                return {"status": req.status, "message": f"该申请已被处理（{req.status}）"}

            MAX_FRIENDS_LIMIT = 10

            my_count = (await session.execute(
                select(func.count()).select_from(FriendshipRecord).where(FriendshipRecord.user_id == current_user_id)
            )).scalar() or 0
            if my_count >= MAX_FRIENDS_LIMIT:
                raise ValueError("您的好友数量已达上限（最多 10 个好友），无法通过新的好友")

            from_count = (await session.execute(
                select(func.count()).select_from(FriendshipRecord).where(FriendshipRecord.user_id == req.from_user_id)
            )).scalar() or 0
            if from_count >= MAX_FRIENDS_LIMIT:
                raise ValueError("对方好友数量已达上限（最多 10 个好友），无法通过好友申请")

            req.status = "accepted"
            req.updated_at = datetime.now()

            f_stmt = select(FriendshipRecord).where(
                or_(
                    and_(FriendshipRecord.user_id == req.from_user_id, FriendshipRecord.friend_id == req.to_user_id),
                    and_(FriendshipRecord.user_id == req.to_user_id, FriendshipRecord.friend_id == req.from_user_id)
                )
            )
            existing_rows = (await session.execute(f_stmt)).scalars().all()
            existing_pairs = {(f.user_id, f.friend_id) for f in existing_rows}

            now = datetime.now()
            if (req.from_user_id, req.to_user_id) not in existing_pairs:
                session.add(FriendshipRecord(id=str(uuid.uuid4()), user_id=req.from_user_id, friend_id=req.to_user_id, created_at=now))
            if (req.to_user_id, req.from_user_id) not in existing_pairs:
                session.add(FriendshipRecord(id=str(uuid.uuid4()), user_id=req.to_user_id, friend_id=req.from_user_id, created_at=now))

            await session.commit()
            return {"status": "accepted", "fromUserId": req.from_user_id, "toUserId": req.to_user_id}

    async def reject_friend_request(self, request_id: str, current_user_id: str) -> Dict[str, Any]:
        """Reject a pending friend request."""
        await self.ensure_friend_tables()
        async with self.async_session() as session:
            req = await session.get(FriendRequestRecord, request_id)
            if not req:
                raise ValueError("申请记录不存在")
            if req.to_user_id != current_user_id:
                raise ValueError("无权操作该申请")
            if req.status != "pending":
                return {"status": req.status, "message": f"该申请已被处理（{req.status}）"}

            req.status = "rejected"
            req.updated_at = datetime.now()
            await session.commit()
            return {"status": "rejected"}

    async def set_friend_alias(self, user_id: str, friend_id: str, alias: str) -> bool:
        """Update friend alias."""
        await self.ensure_friend_tables()
        async with self.async_session() as session:
            stmt = select(FriendshipRecord).where(
                FriendshipRecord.user_id == user_id,
                FriendshipRecord.friend_id == friend_id
            )
            rec = (await session.execute(stmt)).scalar_one_or_none()
            if not rec:
                return False
            rec.alias = alias.strip() if alias else None
            await session.commit()
            return True

    async def delete_friend(self, user_id: str, friend_id: str) -> bool:
        """Delete friendship bi-directionally."""
        await self.ensure_friend_tables()
        from sqlalchemy import delete
        async with self.async_session() as session:
            await session.execute(
                delete(FriendshipRecord).where(
                    or_(
                        and_(FriendshipRecord.user_id == user_id, FriendshipRecord.friend_id == friend_id),
                        and_(FriendshipRecord.user_id == friend_id, FriendshipRecord.friend_id == user_id)
                    )
                )
            )
            await session.execute(
                delete(FriendRequestRecord).where(
                    FriendRequestRecord.status == "accepted",
                    or_(
                        and_(FriendRequestRecord.from_user_id == user_id, FriendRequestRecord.to_user_id == friend_id),
                        and_(FriendRequestRecord.from_user_id == friend_id, FriendRequestRecord.to_user_id == user_id),
                    ),
                )
            )
            await session.commit()
            return True

    async def get_or_create_friend_dm_room(self, user_a_id: str, user_b_id: str) -> Dict[str, Any]:
        """Get or initialize a 1-on-1 direct message room between two friends."""
        await self.ensure_friend_tables()
        p1, p2 = sorted([user_a_id, user_b_id])
        room_id = f"friend_dm_{p1}_{p2}"

        async with self.async_session() as session:
            room = await session.get(RoomRecord, room_id)
            user_a = await session.get(UserRecord, user_a_id)
            user_b = await session.get(UserRecord, user_b_id)
            name_a = (user_a.display_name or user_a.email.split("@")[0]) if user_a else "User"
            name_b = (user_b.display_name or user_b.email.split("@")[0]) if user_b else "User"

            if not room:
                room = RoomRecord(
                    id=room_id,
                    name=f"{name_a} & {name_b}",
                    tenant_id=user_a_id,
                    metadata_json={
                        "type": "direct_friend",
                        "kind": "friend_chat",
                        "participants": [p1, p2],
                        "participantNames": {user_a_id: name_a, user_b_id: name_b},
                        "participantAvatars": {
                            user_a_id: user_a.avatar if user_a else None,
                            user_b_id: user_b.avatar if user_b else None,
                        }
                    },
                    created_at=datetime.now(),
                )
                session.add(room)
                sys_msg = MessageRecord(
                    id=str(uuid.uuid4()),
                    room_id=room_id,
                    tenant_id=user_a_id,
                    sender_id="system",
                    sender_name="Eden",
                    content="你们已成为好友，现在可以开始聊天了",
                    type="system",
                    timestamp=datetime.now(),
                )
                session.add(sys_msg)
                await session.commit()
            return {
                "id": room.id,
                "name": room.name,
                "metadata": room.metadata_json or {},
            }

    # ---- Refresh tokens ------------------------------------------------------

    async def store_refresh_token(self, *, token_hash: str, user_id: str,
                                  expires_at: int, user_agent: Optional[str] = None):
        async with self.async_session() as session:
            async with session.begin():
                session.add(RefreshTokenRecord(
                    token_hash=token_hash, user_id=user_id,
                    expires_at=expires_at, user_agent=user_agent,
                ))

    async def get_refresh_token(self, token_hash: str) -> Optional["RefreshTokenRecord"]:
        async with self.async_session() as session:
            return await session.get(RefreshTokenRecord, token_hash)

    async def consume_refresh_token(
        self, token_hash: str, now: int
    ) -> Optional[dict[str, Any]]:
        """Atomically consume one unexpired refresh token.

        The conditional update is the synchronization point for rotation. Two
        concurrent refresh requests may both arrive before either response is
        sent, but only one can change ``revoked`` from false to true.
        """
        async with self.async_session() as session:
            async with session.begin():
                result = await session.execute(
                    update(RefreshTokenRecord)
                    .where(RefreshTokenRecord.token_hash == token_hash)
                    .where(RefreshTokenRecord.revoked.is_(False))
                    .where(RefreshTokenRecord.expires_at >= int(now))
                    .values(revoked=True)
                )
                if result.rowcount != 1:
                    return None
                record = await session.get(RefreshTokenRecord, token_hash)
                if record is None:
                    return None
                return {
                    "token_hash": record.token_hash,
                    "user_id": record.user_id,
                    "expires_at": record.expires_at,
                    "user_agent": record.user_agent,
                }

    async def revoke_refresh_token(self, token_hash: str):
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(RefreshTokenRecord, token_hash)
                if rec:
                    rec.revoked = True

    async def revoke_all_refresh_tokens(self, user_id: str):
        from sqlalchemy import update
        async with self.async_session() as session:
            async with session.begin():
                await session.execute(
                    update(RefreshTokenRecord)
                    .where(RefreshTokenRecord.user_id == user_id)
                    .values(revoked=True)
                )

