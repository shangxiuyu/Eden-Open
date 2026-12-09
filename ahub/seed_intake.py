"""Seed intake: store captured web-AI conversations the backend can actually read.

Distillation could previously only see live in-memory chat rooms, so conversations
the desktop captured from third-party web AIs were invisible to it.  This module
is the durable intake for them.

Two things here are deliberate and load-bearing:

* `message_key` is a pure content hash, never an ordinal.  The capture layer
  re-reads the rendered conversation and replaces the whole message array, so
  scrolling up to load older turns must not re-key messages that already exist.
* a push is a *replace set*, not an append.  Identity comes from content, so the
  payload is the authority for what the conversation currently contains; rows it
  no longer lists are superseded rather than left live.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import parse_qs, urlparse

from sqlalchemy import func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.future import select

from ahub.persistence import (
    CapturedConversationAliasRecord,
    CapturedConversationRecord,
    CapturedDistillCursorRecord,
    CapturedMessageRecord,
    MessageRecord,
    RoomRecord,
)


NATIVE = "native"
URL_ONLY = "url"
UNKNOWN = "unknown"

EDEN_ROOM_CAPTURE_KEY = "eden-room"
EDEN_ROOM_SOURCE_HOST = "eden.local"
EDEN_ROOM_SOURCE_KIND = "eden_room"
EXTERNAL_CLI_SOURCE_KIND = "external_cli"

_INTERNAL_ARTIFACT_PREFIXES = (
    "[树状知识库",
    "[TreeDistill",
    "[AutoDistill",
)

# Mirrors `genericConvId` in ahub-desktop/capture_adapters.js.  A URL is only
# trusted as a conversation identity when it carries a per-conversation token;
# `domConvId`'s last resort is the bare URL, and `https://chatgpt.com/` is the
# same value for every new chat on that host.
_TOKEN_PATTERNS = (
    re.compile(r"chat_conversations/([\w-]{6,})", re.I),
    re.compile(r"conversations?/([\w-]{6,})", re.I),
    re.compile(r"threads?/([\w-]{6,})", re.I),
    re.compile(r"sessions?/([\w-]{6,})", re.I),
    re.compile(r"/chat/([\w-]{6,})", re.I),
    re.compile(r"/c/([\w-]{6,})", re.I),
)
_TOKEN_QUERY_KEYS = (
    "conversation_id",
    "conversationId",
    "chatId",
    "chat_id",
    "session_id",
    "sessionId",
    "thread_id",
)

MAX_TITLE_CHARS = 200
MAX_ALIAS_CHARS = 512


def normalise_content(text: Any) -> str:
    """Line endings unified and outer whitespace trimmed. Nothing more.

    Case-folding or collapsing inner whitespace would merge messages that are
    genuinely different, so the normalisation stays as narrow as possible.
    """
    return str(text if text is not None else "").replace("\r\n", "\n").replace("\r", "\n").strip()


def message_key(role: Any, content: Any) -> str:
    """Stable, order-independent identity for one message inside a conversation."""
    material = f"{str(role or '').strip().lower()}\x1f{normalise_content(content)}"
    return hashlib.sha1(material.encode("utf-8")).hexdigest()


def eden_message_key(source_message_id: Any, role: Any, content: Any) -> str:
    """Stable identity for one Eden chat-room message without colliding repeated text."""
    sid = str(source_message_id or "").strip()
    if sid:
        if len(sid) <= 128 and not any(ch.isspace() or ch == "#" for ch in sid):
            return sid
        return f"eden-{hashlib.sha1(sid.encode('utf-8')).hexdigest()}"
    return message_key(role, content)


def content_hash(content: Any) -> str:
    return hashlib.sha256(normalise_content(content).encode("utf-8")).hexdigest()


def _carries_conversation_token(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    for pattern in _TOKEN_PATTERNS:
        if pattern.search(text):
            return True
    try:
        query = parse_qs(urlparse(text).query)
    except ValueError:
        return False
    return any(query.get(key) for key in _TOKEN_QUERY_KEYS)


def classify_id_kind(*, source_kind: Any, conversation_id: Any, url: Any = "") -> str:
    """How trustworthy is this conversation identity?

    Only `native` may be stored and distilled.  Everything else is parked: a
    host-only fallback id is shared by every new chat on that site, so minting a
    conversation from it would fold unrelated chats into one transcript.
    """
    cid = str(conversation_id or "").strip()
    if not cid or cid.lower() == "unknown":
        return UNKNOWN

    kind = str(source_kind or "").strip().lower()
    # The network path reads the id out of the request body, so it is the site's
    # own conversation id; internal Eden rooms and local external CLI/IDE histories
    # always carry their native conversation/session id.
    if kind in ("network", "mixed", EDEN_ROOM_SOURCE_KIND, EXTERNAL_CLI_SOURCE_KIND):
        return NATIVE
    if kind == "dom":
        # `domConvId` has exactly two outcomes: a token lifted by `genericConvId`
        # (never URL-shaped), or the page URL with query and fragment stripped
        # (always URL-shaped). Only the second one needs re-checking.
        if not cid.startswith(("http://", "https://")):
            return NATIVE
        return NATIVE if _carries_conversation_token(cid) or _carries_conversation_token(url) else URL_ONLY
    # Unknown provenance: only trust an explicit per-conversation token.
    return NATIVE if _carries_conversation_token(url) else UNKNOWN


def _to_datetime(value: Any) -> Optional[datetime]:
    """Desktop timestamps arrive as `Date.now()` ms; room messages may use datetime or ISO."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.astimezone().replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, str):
        stripped = value.strip()
        try:
            number = float(stripped)
        except ValueError:
            try:
                parsed = datetime.fromisoformat(stripped.replace("Z", "+00:00"))
                return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed
            except ValueError:
                return None
    else:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
    # Heuristic: anything this large is milliseconds since the epoch.
    if number > 1e11:
        number /= 1000.0
    try:
        return datetime.fromtimestamp(number)
    except (OverflowError, OSError, ValueError):
        return None


def _clean_message(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    # The raw role is kept verbatim; mapping it onto the distiller's sender
    # convention happens at distillation time, not here.
    role = str(raw.get("role") or "").strip().lower() or "unknown"
    content = normalise_content(raw.get("content"))
    if not content:
        return None
    flags = raw.get("qualityFlags") or raw.get("quality_flags") or []
    if not isinstance(flags, list):
        flags = []
    meta = dict(raw.get("metadata")) if isinstance(raw.get("metadata"), dict) else {}
    for src_key, dst_key in (
        ("sender_id", "sender_id"),
        ("senderId", "sender_id"),
        ("sender_name", "sender_name"),
        ("senderName", "sender_name"),
        ("sender", "sender_name"),
        ("id", "source_message_id"),
        ("timestamp", "timestamp"),
    ):
        val = raw.get(src_key)
        if val is not None and val != "" and dst_key not in meta:
            meta[dst_key] = val.isoformat() if isinstance(val, datetime) else val
    return {
        "role": role,
        "content": content,
        "is_canary": bool(raw.get("isCanary") or raw.get("is_canary")),
        "quality_flags": [str(flag) for flag in flags],
        "metadata": meta,
    }


def _normalise_messages(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, (list, tuple)):
        return []
    cleaned = [_clean_message(item) for item in raw]
    return [item for item in cleaned if item is not None]


async def _record_aliases(
    session,
    conversation: CapturedConversationRecord,
    aliases: Any,
    *,
    capture_key: str,
    source_host: str,
    now: datetime,
) -> int:
    if not isinstance(aliases, (list, tuple)):
        return 0
    added = 0
    for raw in aliases:
        alias = str(raw or "").strip()[:MAX_ALIAS_CHARS]
        if not alias:
            continue
        existing = (
            await session.execute(
                select(CapturedConversationAliasRecord).where(
                    CapturedConversationAliasRecord.capture_key == capture_key,
                    CapturedConversationAliasRecord.source_host == source_host,
                    CapturedConversationAliasRecord.alias == alias,
                )
            )
        ).scalar_one_or_none()
        # An alias already claimed elsewhere is left alone rather than moved:
        # silently reassigning would rewrite provenance for the other row.
        if existing is not None:
            continue
        session.add(
            CapturedConversationAliasRecord(
                id=f"capalias-{uuid.uuid4().hex}",
                conversation_pk=conversation.id,
                capture_key=capture_key,
                source_host=source_host,
                alias=alias,
                alias_kind="url" if alias.startswith(("http://", "https://")) else "id",
                created_at=now,
            )
        )
        added += 1
    return added


async def ingest_conversation(db_manager, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Idempotently store one conversation snapshot from the desktop.

    Safe to call with the whole conversation whenever it changes: messages are
    matched by content key, so a re-push inserts nothing and a scroll-up that
    prepends older turns renumbers `ordinal` without touching identity.
    """
    capture_key = str(payload.get("captureKey") or "").strip()
    source_host = str(payload.get("sourceHost") or "").strip()
    conversation_id = str(payload.get("conversationId") or "").strip()
    if not (capture_key and source_host and conversation_id):
        raise ValueError("captureKey / sourceHost / conversationId 均为必填")

    source_kind = str(payload.get("sourceKind") or "unknown").strip().lower()
    url = str(payload.get("url") or "")
    id_kind = classify_id_kind(
        source_kind=source_kind, conversation_id=conversation_id, url=url
    )
    if id_kind != NATIVE:
        return {
            "accepted": False,
            "reason": "id_kind_not_native",
            "idKind": id_kind,
            "conversationId": conversation_id,
            "message": "会话 id 不足以唯一标识一场对话，已暂存不入库（避免把同站不同对话折成一条）。",
        }

    messages = _normalise_messages(payload.get("messages"))
    now = datetime.now()
    source_updated_at = _to_datetime(payload.get("sourceUpdatedAt")) or now
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}

    async with db_manager.async_session() as session:
        conversation = (
            await session.execute(
                select(CapturedConversationRecord).where(
                    CapturedConversationRecord.capture_key == capture_key,
                    CapturedConversationRecord.source_host == source_host,
                    CapturedConversationRecord.conversation_id == conversation_id,
                )
            )
        ).scalar_one_or_none()

        created = conversation is None
        if created:
            conversation = CapturedConversationRecord(
                id=f"capconv-{uuid.uuid4().hex}",
                capture_key=capture_key,
                source_host=source_host,
                conversation_id=conversation_id,
                content_revision=0,
                # NOT NULL 且无 Python 默认值的列必须在 flush 前给全
                source_updated_at=source_updated_at,
                ingested_at=now,
            )
            session.add(conversation)

        revision = int(conversation.content_revision or 0) + 1
        conversation.content_revision = revision
        conversation.id_kind = id_kind
        conversation.url = url
        conversation.title = str(payload.get("title") or "")[:MAX_TITLE_CHARS]
        conversation.source_kind = source_kind
        conversation.source_updated_at = source_updated_at
        conversation.ingested_at = now
        conversation.metadata_json = metadata
        if created:
            await session.flush()

        existing = {
            row.message_key: row
            for row in (
                await session.execute(
                    select(CapturedMessageRecord).where(
                        CapturedMessageRecord.conversation_pk == conversation.id
                    )
                )
            ).scalars()
        }

        seen: set[str] = set()
        inserted = 0
        updated = 0
        for ordinal, message in enumerate(messages):
            key = message_key(message["role"], message["content"])
            # Two identical turns in one conversation collapse to one row. The
            # capture store cannot represent them either, and the distiller
            # de-duplicates by id before the model ever sees them.
            if key in seen:
                continue
            seen.add(key)
            row = existing.get(key)
            if row is None:
                session.add(
                    CapturedMessageRecord(
                        conversation_pk=conversation.id,
                        message_key=key,
                        role=message["role"],
                        content=message["content"],
                        content_hash=content_hash(message["content"]),
                        ordinal=ordinal,
                        first_seen_at=now,
                        last_seen_at=now,
                        ingest_revision=revision,
                        is_canary=message["is_canary"],
                        quality_flags_json=message["quality_flags"],
                        metadata_json=message.get("metadata") or {},
                    )
                )
                inserted += 1
                continue
            row.ordinal = ordinal
            row.content = message["content"]
            row.content_hash = content_hash(message["content"])
            row.last_seen_at = now
            row.ingest_revision = revision
            if message.get("metadata"):
                row.metadata_json = message["metadata"]
            # It came back, so it is live again.
            row.superseded_at = None
            updated += 1

        superseded = 0
        for key, row in existing.items():
            if key not in seen and row.superseded_at is None:
                row.superseded_at = now
                superseded += 1

        aliases_added = await _record_aliases(
            session,
            conversation,
            payload.get("aliases"),
            capture_key=capture_key,
            source_host=source_host,
            now=now,
        )

        conversation.message_count = len(seen)
        await session.commit()

        return {
            "accepted": True,
            "conversationPk": conversation.id,
            "contentRevision": revision,
            "messageCount": len(seen),
            "inserted": inserted,
            "updated": updated,
            "superseded": superseded,
            "aliasesAdded": aliases_added,
        }


async def get_cursor(db_manager, conversation_pk: str) -> Optional[Dict[str, Any]]:
    async with db_manager.async_session() as session:
        row = (
            await session.execute(
                select(CapturedDistillCursorRecord).where(
                    CapturedDistillCursorRecord.conversation_pk == conversation_pk
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return {
            "conversationPk": row.conversation_pk,
            "lastDistilledSeq": row.last_distilled_seq,
            "lastDistilledMessageKey": row.last_distilled_message_key,
            "lastRunId": row.last_run_id,
            "lastDistilledAt": row.last_distilled_at.isoformat()
            if row.last_distilled_at
            else None,
            "lastSummary": row.last_summary,
            "attemptCount": row.attempt_count,
            "lastError": row.last_error,
        }


async def advance_cursor(
    db_manager,
    conversation_pk: str,
    *,
    last_seq: int,
    last_message_key: Optional[str] = None,
    run_id: Optional[str] = None,
    summary: Optional[str] = None,
) -> Dict[str, Any]:
    """Move the watermark after a run has actually been applied.

    Only ever called once the Tree write succeeded, and never with a falsy
    sequence: advancing on a failed or empty run is what turns a transient error
    into a silently skipped conversation.
    """
    sequence = int(last_seq or 0)
    if sequence < 1:
        raise ValueError("拒绝推进水位线：last_seq 必须为正整数")

    now = datetime.now()
    async with db_manager.async_session() as session:
        row = (
            await session.execute(
                select(CapturedDistillCursorRecord).where(
                    CapturedDistillCursorRecord.conversation_pk == conversation_pk
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = CapturedDistillCursorRecord(
                conversation_pk=conversation_pk, last_distilled_seq=0
            )
            session.add(row)

        if sequence > int(row.last_distilled_seq or 0):
            row.last_distilled_seq = sequence
            row.last_distilled_message_key = last_message_key
        row.last_run_id = run_id
        row.last_distilled_at = now
        row.last_summary = (summary or "")[:2000] or None
        # 一次成功就清掉退避状态
        row.attempt_count = 0
        row.last_error = None
        row.next_attempt_at = None
        await session.commit()
        return {
            "conversationPk": conversation_pk,
            "lastDistilledSeq": row.last_distilled_seq,
            "lastRunId": row.last_run_id,
            "lastDistilledAt": now.isoformat(),
        }


async def reset_cursor(db_manager, conversation_pk: str) -> Dict[str, Any]:
    """Forget how far this conversation was distilled, so it can be distilled again.

    Only ever user-initiated: it is the one operation that knowingly lets the
    same content into the Tree twice.
    """
    async with db_manager.async_session() as session:
        row = (
            await session.execute(
                select(CapturedDistillCursorRecord).where(
                    CapturedDistillCursorRecord.conversation_pk == conversation_pk
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return {"conversationPk": conversation_pk, "reset": False}
        await session.delete(row)
        await session.commit()
        return {"conversationPk": conversation_pk, "reset": True}


async def claim_lease(db_manager, conversation_pk: str, *, seconds: int = 300) -> bool:
    """租下这场对话的蒸馏权，避免两次调度或两个进程同时蒸同一场。

    房间版用的是内存里的 set，扛不住重启；这里落在库上。
    """
    now = datetime.now()
    until = now + timedelta(seconds=max(30, int(seconds)))

    async with db_manager.async_session() as session:
        existing = (
            await session.execute(
                select(CapturedDistillCursorRecord.conversation_pk).where(
                    CapturedDistillCursorRecord.conversation_pk == conversation_pk
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                CapturedDistillCursorRecord(
                    conversation_pk=conversation_pk, last_distilled_seq=0, lease_until=until
                )
            )
            try:
                await session.commit()
                return True
            except IntegrityError:
                # 另一个进程刚插进去，改走下面的条件更新
                await session.rollback()

        result = await session.execute(
            update(CapturedDistillCursorRecord)
            .where(
                CapturedDistillCursorRecord.conversation_pk == conversation_pk,
                or_(
                    CapturedDistillCursorRecord.lease_until.is_(None),
                    CapturedDistillCursorRecord.lease_until <= now,
                ),
            )
            .values(lease_until=until)
        )
        await session.commit()
        return bool(result.rowcount)


async def release_lease(db_manager, conversation_pk: str) -> None:
    async with db_manager.async_session() as session:
        await session.execute(
            update(CapturedDistillCursorRecord)
            .where(CapturedDistillCursorRecord.conversation_pk == conversation_pk)
            .values(lease_until=None)
        )
        await session.commit()


async def resolve_room_conversation_pk(db_manager, room_id: str) -> Optional[str]:
    rid = str(room_id or "").strip()
    if not rid:
        return None
    async with db_manager.async_session() as session:
        return (
            await session.execute(
                select(CapturedConversationRecord.id).where(
                    CapturedConversationRecord.capture_key == EDEN_ROOM_CAPTURE_KEY,
                    CapturedConversationRecord.source_host == EDEN_ROOM_SOURCE_HOST,
                    CapturedConversationRecord.conversation_id == rid,
                )
            )
        ).scalar_one_or_none()


def _extract_raw_room_message(raw: Any) -> Optional[Dict[str, Any]]:
    if isinstance(raw, dict):
        msg = raw
    elif hasattr(raw, "model_dump"):
        msg = raw.model_dump()
    elif hasattr(raw, "dict"):
        msg = raw.dict()
    else:
        msg = {
            "id": getattr(raw, "id", ""),
            "sender_id": getattr(raw, "sender_id", "") or getattr(raw, "sender", ""),
            "sender_name": getattr(raw, "sender_name", None),
            "sender": getattr(raw, "sender", "") or getattr(raw, "sender_id", ""),
            "content": getattr(raw, "content", ""),
            "type": getattr(raw, "type", "chat") or "chat",
            "timestamp": getattr(raw, "timestamp", None),
        }

    msg_type = str(msg.get("type") or "chat").strip().lower()
    if msg_type != "chat":
        return None

    content = normalise_content(msg.get("content"))
    if not content:
        return None
    if any(content.lstrip().startswith(prefix) for prefix in _INTERNAL_ARTIFACT_PREFIXES):
        return None

    sender_id = str(msg.get("sender_id") or msg.get("senderId") or msg.get("sender") or "").strip()
    sender_name = str(
        msg.get("sender_name") or msg.get("senderName") or msg.get("sender") or sender_id or ""
    ).strip()
    explicit_role = str(msg.get("role") or "").strip().lower()
    is_user = (
        explicit_role == "user"
        or bool(msg.get("isUser"))
        or str(msg.get("sender") or "").strip().lower() == "user"
        or sender_id in {"WebUser", "guest"}
        or sender_id.startswith("human:")
        or sender_name.lower() == "user"
    )
    role = "user" if is_user else "assistant"
    source_message_id = str(msg.get("id") or msg.get("source_message_id") or "").strip()
    ts = msg.get("timestamp")
    ts_value = ts.isoformat() if isinstance(ts, datetime) else ts

    meta: Dict[str, Any] = {
        "sender_id": sender_id or ("WebUser" if is_user else "assistant"),
        "sender_name": sender_name or ("我" if is_user else (sender_id or "AI")),
    }
    if source_message_id:
        meta["source_message_id"] = source_message_id
    if ts_value is not None and ts_value != "":
        meta["timestamp"] = ts_value

    return {
        "key": eden_message_key(source_message_id, role, content),
        "role": role,
        "content": content,
        "timestamp": _to_datetime(ts),
        "metadata": meta,
    }


async def ingest_room_messages(
    db_manager,
    *,
    room_id: str,
    room_name: str = "",
    messages: Sequence[Any] = (),
    room_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Incrementally mirror Eden chat-room messages into Seed.

    Unlike Web AI DOM snapshots (replace-set), Eden rooms may append one message
    at a time or pass bounded in-memory history (`Room.MAX_HISTORY`), so this
    intake is strictly append-only for new `message_key`s and never resets
    `source_updated_at` when zero new messages are inserted.
    """
    rid = str(room_id or "").strip()
    if not rid:
        raise ValueError("room_id 不能为空")

    cleaned: List[Dict[str, Any]] = []
    seen_batch: set[str] = set()
    for raw in messages:
        item = _extract_raw_room_message(raw)
        if item is None or item["key"] in seen_batch:
            continue
        seen_batch.add(item["key"])
        cleaned.append(item)

    now = datetime.now()
    clean_title = str(room_name or rid)[:MAX_TITLE_CHARS]
    clean_meta = dict(room_metadata or {})
    clean_meta.setdefault("roomId", rid)

    async with db_manager.async_session() as session:
        conversation = (
            await session.execute(
                select(CapturedConversationRecord).where(
                    CapturedConversationRecord.capture_key == EDEN_ROOM_CAPTURE_KEY,
                    CapturedConversationRecord.source_host == EDEN_ROOM_SOURCE_HOST,
                    CapturedConversationRecord.conversation_id == rid,
                )
            )
        ).scalar_one_or_none()

        created = conversation is None
        if created and not cleaned:
            return {"accepted": True, "conversationPk": None, "inserted": 0}

        if created:
            latest_ts = max(
                (item["timestamp"] for item in cleaned if item["timestamp"] is not None),
                default=now,
            )
            conversation = CapturedConversationRecord(
                id=f"capconv-{uuid.uuid4().hex}",
                capture_key=EDEN_ROOM_CAPTURE_KEY,
                source_host=EDEN_ROOM_SOURCE_HOST,
                conversation_id=rid,
                id_kind=NATIVE,
                url=f"/chatroom?room={rid}",
                title=clean_title,
                source_kind=EDEN_ROOM_SOURCE_KIND,
                message_count=0,
                content_revision=0,
                source_updated_at=latest_ts,
                ingested_at=now,
                metadata_json=clean_meta,
            )
            session.add(conversation)
            await session.flush()

        existing_keys = {
            row[0]: row[1]
            for row in (
                await session.execute(
                    select(CapturedMessageRecord.message_key, CapturedMessageRecord.ordinal).where(
                        CapturedMessageRecord.conversation_pk == conversation.id
                    )
                )
            ).all()
        }
        next_ordinal = (max(existing_keys.values()) + 1) if existing_keys else 0
        new_items = [item for item in cleaned if item["key"] not in existing_keys]

        merged_candidate = {**(conversation.metadata_json or {}), **clean_meta}
        meta_changed = bool(clean_meta) and merged_candidate != (conversation.metadata_json or {})
        title_changed = bool(clean_title) and clean_title != (conversation.title or "")

        if not new_items and not created and not meta_changed and not title_changed:
            return {
                "accepted": True,
                "conversationPk": conversation.id,
                "inserted": 0,
                "messageCount": int(conversation.message_count or len(existing_keys)),
            }

        if title_changed:
            conversation.title = clean_title
        if meta_changed:
            conversation.metadata_json = merged_candidate

        inserted = 0
        new_timestamps: List[datetime] = []
        revision = int(conversation.content_revision or 0) + (1 if new_items or created else 0)
        for offset, item in enumerate(new_items):
            session.add(
                CapturedMessageRecord(
                    conversation_pk=conversation.id,
                    message_key=item["key"],
                    role=item["role"],
                    content=item["content"],
                    content_hash=content_hash(item["content"]),
                    ordinal=next_ordinal + offset,
                    first_seen_at=item["timestamp"] or now,
                    last_seen_at=now,
                    ingest_revision=revision,
                    is_canary=False,
                    quality_flags_json=[],
                    metadata_json=item["metadata"],
                )
            )
            inserted += 1
            if item["timestamp"] is not None:
                new_timestamps.append(item["timestamp"])

        if inserted > 0:
            conversation.content_revision = revision
            conversation.message_count = len(existing_keys) + inserted
            conversation.ingested_at = now
            conversation.source_updated_at = max(new_timestamps, default=now)

        await session.commit()
        return {
            "accepted": True,
            "conversationPk": conversation.id,
            "inserted": inserted,
            "messageCount": int(conversation.message_count or 0),
        }


def _build_room_metadata_from_live(room: Any) -> Dict[str, Any]:
    raw_meta = {}
    for attr in ("metadata", "metadata_json"):
        val = getattr(room, attr, None)
        if isinstance(val, dict) and val:
            raw_meta.update(val)
    agents_map = getattr(room, "agents", None) or {}
    agent_ids = [
        aid for aid in agents_map.keys() if aid and aid != "ws-bridge"
    ]
    room_type = raw_meta.get("type") or raw_meta.get("roomType")
    if not room_type:
        room_type = "group" if len(agent_ids) > 1 else ("direct" if len(agent_ids) == 1 else "group")
    meta: Dict[str, Any] = {
        "roomId": getattr(room, "id", ""),
        "roomType": room_type,
        "participants": agent_ids,
    }
    agent_id = raw_meta.get("agentId") or (agent_ids[0] if room_type == "direct" and agent_ids else "")
    if agent_id:
        meta["agentId"] = agent_id
    return meta


async def _build_db_room_payload(session, room_row: RoomRecord) -> Optional[Dict[str, Any]]:
    meta = dict(room_row.metadata_json or {})
    if meta.get("ephemeral"):
        return None
    msgs = (
        await session.execute(
            select(MessageRecord)
            .where(MessageRecord.room_id == room_row.id)
            .order_by(MessageRecord.timestamp.asc(), MessageRecord.id.asc())
        )
    ).scalars().all()
    if not msgs:
        return None
    senders = list(
        dict.fromkeys(
            m.sender_id
            for m in msgs
            if m.sender_id and m.sender_id not in {"WebUser", "guest", "system"}
        )
    )
    declared_agents = [
        aid for aid in (meta.get("participants") or meta.get("agent_ids") or []) if aid
    ]
    participants = declared_agents or senders
    room_type = meta.get("type") or meta.get("roomType") or meta.get("session_type")
    if not room_type:
        room_type = "group" if len(participants) > 1 else ("direct" if len(participants) == 1 else "group")
    seed_meta: Dict[str, Any] = {
        "roomId": room_row.id,
        "roomType": room_type,
        "participants": participants,
    }
    agent_id = meta.get("agentId") or (participants[0] if room_type == "direct" and participants else "")
    if agent_id:
        seed_meta["agentId"] = agent_id
    return {
        "room_id": room_row.id,
        "room_name": room_row.name or room_row.id,
        "room_metadata": seed_meta,
        "messages": [
            {
                "id": m.id,
                "sender_id": m.sender_id,
                "sender_name": m.sender_name or m.sender_id,
                "content": m.content,
                "type": m.type or "chat",
                "timestamp": m.timestamp,
            }
            for m in msgs
        ],
    }


async def sync_db_room_to_seed(db_manager, room_id: str) -> Optional[str]:
    """Sync a single persisted RoomRecord + MessageRecord history into Seed."""
    if db_manager is None or not room_id:
        return None
    async with db_manager.async_session() as session:
        room_row = (
            await session.execute(select(RoomRecord).where(RoomRecord.id == room_id))
        ).scalar_one_or_none()
        if room_row is None:
            return None
        payload = await _build_db_room_payload(session, room_row)
    if payload is None:
        return None
    res = await ingest_room_messages(db_manager, **payload)
    return str(res["conversationPk"]) if res.get("conversationPk") else None


async def backfill_eden_rooms_to_seed(
    db_manager, *, hub: Any = None, limit_rooms: int = 200
) -> Dict[str, int]:
    """Ensure existing Eden chat rooms (DB + live hub) are mirrored into Seed."""
    if db_manager is None:
        return {"roomsSynced": 0, "messagesInserted": 0}

    rooms_synced = 0
    messages_inserted = 0

    # 1. Historical persisted rooms from RoomRecord + MessageRecord first (chronological full history)
    async with db_manager.async_session() as session:
        db_rooms = (
            await session.execute(
                select(RoomRecord)
                .order_by(RoomRecord.updated_at.desc())
                .limit(max(1, min(int(limit_rooms), 500)))
            )
        ).scalars().all()

        room_payloads: List[Dict[str, Any]] = []
        for room_row in db_rooms:
            payload = await _build_db_room_payload(session, room_row)
            if payload is not None:
                room_payloads.append(payload)

    for payload in room_payloads:
        res = await ingest_room_messages(db_manager, **payload)
        if res.get("inserted"):
            rooms_synced += 1
            messages_inserted += int(res["inserted"])

    # 2. Live hub rooms second (captures any in-flight messages not yet flushed to DB)
    hub_rooms = getattr(hub, "rooms", None) if hub else None
    if isinstance(hub_rooms, dict):
        for rid, room in list(hub_rooms.items()):
            if not rid or getattr(room, "ephemeral", False):
                continue
            history = list(getattr(room, "history", []) or [])
            if not history:
                continue
            res = await ingest_room_messages(
                db_manager,
                room_id=str(rid),
                room_name=str(getattr(room, "name", "") or rid),
                messages=history,
                room_metadata=_build_room_metadata_from_live(room),
            )
            if res.get("inserted"):
                rooms_synced += 1
                messages_inserted += int(res["inserted"])

    return {"roomsSynced": rooms_synced, "messagesInserted": messages_inserted}


async def pending_conversations(
    db_manager, *, idle_seconds: float, min_new_messages: int = 1, limit: int = 20
) -> List[Dict[str, Any]]:
    """挑出「有新内容且已经安静下来」的 Seed 会话（含网页采集与站内对话）。"""
    cutoff = datetime.now() - timedelta(seconds=max(0.0, float(idle_seconds)))
    async with db_manager.async_session() as session:
        rows = (
            await session.execute(
                select(CapturedConversationRecord)
                .join(
                    CapturedDistillCursorRecord,
                    CapturedDistillCursorRecord.conversation_pk
                    == CapturedConversationRecord.id,
                    isouter=True,
                )
                .where(
                    CapturedConversationRecord.source_updated_at <= cutoff,
                    or_(
                        CapturedDistillCursorRecord.lease_until.is_(None),
                        CapturedDistillCursorRecord.lease_until <= datetime.now(),
                    ),
                )
                .order_by(CapturedConversationRecord.source_updated_at)
                .limit(max(1, min(int(limit), 100)))
            )
        ).scalars().all()
        if not rows:
            return []

        pks = [row.id for row in rows]
        pending = dict(
            (
                await session.execute(
                    select(CapturedMessageRecord.conversation_pk, func.count())
                    .outerjoin(
                        CapturedDistillCursorRecord,
                        CapturedDistillCursorRecord.conversation_pk
                        == CapturedMessageRecord.conversation_pk,
                    )
                    .where(
                        CapturedMessageRecord.conversation_pk.in_(pks),
                        CapturedMessageRecord.superseded_at.is_(None),
                        CapturedMessageRecord.is_canary.is_(False),
                        CapturedMessageRecord.seq
                        > func.coalesce(CapturedDistillCursorRecord.last_distilled_seq, 0),
                    )
                    .group_by(CapturedMessageRecord.conversation_pk)
                )
            ).all()
        )

    return [
        {
            "id": row.id,
            "title": row.title,
            "sourceHost": row.source_host,
            "sourceKind": row.source_kind,
            "captureKey": row.capture_key,
            "conversationId": row.conversation_id,
            "sourceUpdatedAt": row.source_updated_at.isoformat()
            if row.source_updated_at
            else None,
            "pendingCount": pending.get(row.id, 0),
        }
        for row in rows
        if pending.get(row.id, 0) >= max(1, int(min_new_messages))
    ]


async def list_conversations(db_manager, *, limit: int = 100) -> List[Dict[str, Any]]:
    """Newest-capture-first listing, each with how much of it is still un-distilled.

    `pendingCount` is what the Seed page needs to show "已沉淀至 …": messages
    that are live, not canary, and sit above this conversation's cursor.
    """
    async with db_manager.async_session() as session:
        conversations = (
            await session.execute(
                select(CapturedConversationRecord)
                .order_by(CapturedConversationRecord.source_updated_at.desc())
                .limit(max(1, min(int(limit or 100), 500)))
            )
        ).scalars().all()
        if not conversations:
            return []

        pks = [conversation.id for conversation in conversations]
        cursors = {
            row.conversation_pk: row
            for row in (
                await session.execute(
                    select(CapturedDistillCursorRecord).where(
                        CapturedDistillCursorRecord.conversation_pk.in_(pks)
                    )
                )
            ).scalars()
        }
        pending = dict(
            (
                await session.execute(
                    select(CapturedMessageRecord.conversation_pk, func.count())
                    .outerjoin(
                        CapturedDistillCursorRecord,
                        CapturedDistillCursorRecord.conversation_pk
                        == CapturedMessageRecord.conversation_pk,
                    )
                    .where(
                        CapturedMessageRecord.conversation_pk.in_(pks),
                        CapturedMessageRecord.superseded_at.is_(None),
                        CapturedMessageRecord.is_canary.is_(False),
                        CapturedMessageRecord.seq
                        > func.coalesce(CapturedDistillCursorRecord.last_distilled_seq, 0),
                    )
                    .group_by(CapturedMessageRecord.conversation_pk)
                )
            ).all()
        )

        return [
            {
                "id": conversation.id,
                "captureKey": conversation.capture_key,
                "sourceHost": conversation.source_host,
                "conversationId": conversation.conversation_id,
                "url": conversation.url,
                "title": conversation.title,
                "idKind": conversation.id_kind,
                "sourceKind": conversation.source_kind,
                "metadata": conversation.metadata_json or {},
                "messageCount": conversation.message_count,
                "pendingCount": pending.get(conversation.id, 0),
                "sourceUpdatedAt": conversation.source_updated_at.isoformat()
                if conversation.source_updated_at
                else None,
                "lastDistilledSeq": (
                    cursors[conversation.id].last_distilled_seq
                    if conversation.id in cursors
                    else 0
                ),
                "lastDistilledAt": (
                    cursors[conversation.id].last_distilled_at.isoformat()
                    if conversation.id in cursors
                    and cursors[conversation.id].last_distilled_at
                    else None
                ),
                "lastRunId": cursors[conversation.id].last_run_id
                if conversation.id in cursors
                else None,
                "lastError": cursors[conversation.id].last_error
                if conversation.id in cursors
                else None,
            }
            for conversation in conversations
        ]


async def conversation_for_distillation(
    db_manager,
    conversation_pk: str,
    *,
    since_seq: int = 0,
    include_superseded: bool = False,
) -> Dict[str, Any]:
    """Read one conversation for distillation.

    Selected by `seq` (the monotonic cursor) but ordered by `ordinal` — after an
    edit the corrected message's true position is in the middle while its seq is
    at the end, and ordering by seq would append it to the end of the
    transcript.

    Superseded rows are excluded: they are turns the conversation no longer
    contains, and distilling a deleted turn would put it back in the Tree. A
    cursor cannot see behind itself, so `include_superseded` exists for the
    reader that has to reconcile a citation against a message that went away.
    """
    async with db_manager.async_session() as session:
        conversation = (
            await session.execute(
                select(CapturedConversationRecord).where(
                    CapturedConversationRecord.id == conversation_pk
                )
            )
        ).scalar_one_or_none()
        if conversation is None:
            raise ValueError(f"未找到采集会话：{conversation_pk}")

        statement = (
            select(CapturedMessageRecord)
            .where(
                CapturedMessageRecord.conversation_pk == conversation_pk,
                CapturedMessageRecord.seq > since_seq,
                CapturedMessageRecord.is_canary.is_(False),
            )
            .order_by(CapturedMessageRecord.ordinal, CapturedMessageRecord.seq)
        )
        if not include_superseded:
            statement = statement.where(CapturedMessageRecord.superseded_at.is_(None))
        rows = (await session.execute(statement)).scalars().all()

        return {
            "conversation": {
                "id": conversation.id,
                "captureKey": conversation.capture_key,
                "sourceHost": conversation.source_host,
                "conversationId": conversation.conversation_id,
                "url": conversation.url,
                "title": conversation.title,
                "idKind": conversation.id_kind,
                "sourceKind": conversation.source_kind,
                "sourceUpdatedAt": conversation.source_updated_at.isoformat()
                if conversation.source_updated_at
                else None,
                "metadata": conversation.metadata_json or {},
                "contentRevision": conversation.content_revision,
            },
            "messages": [
                {
                    "seq": row.seq,
                    "messageKey": row.message_key,
                    "role": row.role,
                    "content": row.content,
                    "ordinal": row.ordinal,
                    "metadata": row.metadata_json or {},
                    "createdAt": row.first_seen_at.isoformat() if row.first_seen_at else None,
                    "supersededAt": row.superseded_at.isoformat() if row.superseded_at else None,
                }
                for row in rows
            ],
            "maxSeq": max((row.seq for row in rows), default=since_seq),
        }
