import asyncio
import json
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional

import aiohttp

from .core import (
    Agent,
    Message,
    attachment_text_note,
    favorite_text_note,
    quote_text_note,
    share_text_note,
)


_PATH_TOKEN_RE = re.compile(r"{([a-zA-Z0-9_.-]+)}")
_PLACEHOLDER_API_KEYS = {
    "REPLACE_WITH_MANUS_API_KEY",
    "MANUS_API_KEY",
    "YOUR_MANUS_API_KEY",
    "YOUR_API_KEY",
}


def _normalize_api_key(value: Optional[str]) -> Optional[str]:
    key = str(value).strip() if value is not None else ""
    if not key or key.upper() in _PLACEHOLDER_API_KEYS:
        return None
    return key


class TaskApiHttpError(RuntimeError):
    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status}: {body[:1000]}")


def _deep_get(data: Any, path: Optional[str], default=None):
    if not path:
        return default
    cur = data
    for part in str(path).split("."):
        if cur is None:
            return default
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except Exception:
                return default
        else:
            return default
    return cur if cur is not None else default


def _deep_set(data: Dict[str, Any], path: str, value: Any):
    cur = data
    parts = str(path).split(".")
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _render_template(value: Any, context: Dict[str, Any]) -> Any:
    if isinstance(value, str):
        def repl(match):
            key = match.group(1)
            got = _deep_get(context, key, "")
            return "" if got is None else str(got)
        return _PATH_TOKEN_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: _render_template(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [_render_template(v, context) for v in value]
    return value


def _first_value(data: Any, paths: List[str], default=None):
    for path in paths:
        got = _deep_get(data, path)
        if got is not None:
            return got
    return default


def _coerce_messages(data: Any, paths: List[str]) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return [m for m in data if isinstance(m, dict)]
    for path in paths:
        got = _deep_get(data, path)
        if isinstance(got, list):
            return [m for m in got if isinstance(m, dict)]
    return []


def _message_text(item: Dict[str, Any], content_paths: List[str]) -> str:
    for path in content_paths:
        got = _deep_get(item, path)
        if got is None:
            continue
        if isinstance(got, str):
            return got
        if isinstance(got, dict):
            text = _first_value(got, ["text", "content", "markdown", "message"])
            if text is not None:
                return str(text)
        if isinstance(got, list):
            chunks = []
            for part in got:
                if isinstance(part, str):
                    chunks.append(part)
                elif isinstance(part, dict):
                    text = _first_value(part, ["text", "content", "markdown", "message"])
                    if text is not None:
                        chunks.append(str(text))
            if chunks:
                return "\n".join(chunks)
        return str(got)
    attachments = _first_value(
        item,
        [
            "assistant_message.attachments",
            "message.attachments",
            "attachments",
            "error_message.attachments",
        ],
        default=[],
    )
    if isinstance(attachments, list) and attachments:
        lines = []
        for att in attachments:
            if not isinstance(att, dict):
                continue
            label = att.get("filename") or att.get("name") or att.get("type") or "attachment"
            url = att.get("url")
            lines.append(f"- {label}: {url}" if url else f"- {label}")
        if lines:
            return "远端生成了附件：\n" + "\n".join(lines)
    return ""


def _event_timestamp_ms(item: Dict[str, Any]) -> Optional[int]:
    ts = _first_value(item, ["timestamp", "created_at", "createdAt"])
    if ts is None:
        return None
    try:
        value = int(float(ts))
    except Exception:
        return None
    # Manus documents timestamp as milliseconds. Accept seconds too for custom APIs.
    return value * 1000 if value < 10_000_000_000 else value


MANUS_API_TEMPLATE: Dict[str, Any] = {
    "provider": "manus",
    "base_url": "https://api.manus.ai",
    "headers": {
        "x-manus-api-key": "{api_key}",
        "Content-Type": "application/json",
    },
    "create": {
        "method": "POST",
        "path": "/v2/task.create",
        "body": {
            "message": {
                "content": "{message}",
            },
            "locale": "zh-CN",
            "agent_profile": "manus-1.6",
            "hide_in_task_list": True,
        },
        "task_id_paths": ["task_id", "id", "data.task_id", "data.id", "task.id"],
    },
    "send": {
        "method": "POST",
        "path": "/v2/task.sendMessage",
        "body": {
            "task_id": "{task_id}",
            "message": {
                "content": "{message}",
            },
        },
    },
    "messages": {
        "method": "GET",
        "path": "/v2/task.listMessages",
        "params": {
            "task_id": "{task_id}",
            "order": "asc",
            "limit": 100,
        },
        "list_paths": ["messages", "data.messages", "data", "items"],
        "id_paths": ["id", "message_id", "event_id", "created_at", "timestamp"],
        "role_paths": ["role", "type", "message.type", "sender"],
        "content_paths": [
            "content",
            "text",
            "message",
            "message.content",
            "message.text",
            "assistant_message.content",
            "error_message.content",
            "status_update.brief",
            "status_update.description",
            "structured_output_result.value",
            "data.content",
            "data.text",
        ],
        "done_statuses": ["completed", "complete", "finished", "succeeded", "success", "failed", "error", "cancelled", "stopped", "waiting"],
        "status_paths": ["status", "task.status", "data.status", "status_update.agent_status"],
    },
    "poll_interval": 2.0,
    "poll_timeout": 600.0,
}


class TaskApiAgent(Agent):
    """Adapter for async task-style AI APIs.

    Manus is the first template, but the mapping is intentionally data-driven:
    create a remote task, send follow-up messages to the task, then poll a
    messages endpoint and stream newly observed assistant/status text into AHUb.
    """

    def __init__(
        self,
        name: str,
        provider: str = "manus",
        api_key: Optional[str] = None,
        api_key_env: Optional[str] = None,
        api_config: Optional[Dict[str, Any]] = None,
        agent_id: Optional[str] = None,
        avatar: str = "",
        description: str = "",
    ):
        super().__init__(name, agent_id, avatar, description)
        self.type = "task_api"
        self.provider = provider or "custom"
        self.api_key = _normalize_api_key(api_key) or _normalize_api_key(os.environ.get(api_key_env) if api_key_env else None)
        self.api_key_env = api_key_env
        self.api_config = self._build_config(provider, api_config)
        self._session: Optional[aiohttp.ClientSession] = None
        self._task_by_session: Dict[str, str] = {}
        self._seen_by_session: Dict[str, set] = {}
        self._locks: Dict[str, asyncio.Lock] = {}
        self.metadata = {
            "provider": self.provider,
            "model": self.provider,
            "taskApi": True,
            "apiKeyConfigured": bool(self.api_key),
        }

    @staticmethod
    def _build_config(provider: str, api_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        base = json.loads(json.dumps(MANUS_API_TEMPLATE if provider == "manus" else MANUS_API_TEMPLATE))
        if api_config:
            TaskApiAgent._merge(base, api_config)
        return base

    @staticmethod
    def _merge(dst: Dict[str, Any], src: Dict[str, Any]):
        for key, value in src.items():
            if isinstance(value, dict) and isinstance(dst.get(key), dict):
                TaskApiAgent._merge(dst[key], value)
            else:
                dst[key] = value

    @property
    def status(self) -> str:
        return "idle" if self.api_key else "not_configured"

    async def start(self):
        if not self._session:
            self._session = aiohttp.ClientSession()

    async def stop(self):
        if self._session:
            await self._session.close()
            self._session = None

    def _compose_message(self, message: Message) -> str:
        note = (
            attachment_text_note(message.metadata)
            + favorite_text_note(message.metadata)
            + quote_text_note(message.metadata)
            + share_text_note(message.metadata)
        )
        return f"{message.content}{note}" if note else message.content

    async def _request(self, spec: Dict[str, Any], context: Dict[str, Any]) -> Any:
        if not self.api_key:
            raise RuntimeError("API key is not configured")
        await self.start()
        assert self._session is not None

        base_url = self.api_config.get("base_url", "").rstrip("/")
        path = _render_template(spec.get("path", ""), context)
        url = f"{base_url}{path}" if path.startswith("/") else f"{base_url}/{path}"
        headers = _render_template(self.api_config.get("headers", {}), context)
        method = (spec.get("method") or "GET").upper()
        kwargs: Dict[str, Any] = {"headers": headers}
        if spec.get("params"):
            kwargs["params"] = _render_template(spec["params"], context)
        if spec.get("body") is not None:
            body = _render_template(spec["body"], context)
            for bind in spec.get("body_bindings", []) or []:
                if bind.get("path"):
                    _deep_set(body, bind["path"], _deep_get(context, bind.get("value", ""), ""))
            kwargs["json"] = body

        timeout = aiohttp.ClientTimeout(total=float(spec.get("timeout", 120)))
        async with self._session.request(method, url, timeout=timeout, **kwargs) as resp:
            raw = await resp.text()
            if resp.status >= 400:
                raise TaskApiHttpError(resp.status, raw)
            try:
                return json.loads(raw) if raw else {}
            except Exception:
                return {"text": raw}

    async def _create_or_send(self, session_id: str, content: str) -> str:
        context = {"api_key": self.api_key, "message": content}
        existing = self._task_by_session.get(session_id)
        if existing:
            context["task_id"] = existing
            try:
                await self._request(self.api_config["send"], context)
                return existing
            except TaskApiHttpError as e:
                if e.status != 404 or "not_found" not in e.body:
                    raise
                # The remote task can disappear or be inaccessible later. Start a
                # fresh task for this AHUb session instead of surfacing a dead id.
                self._task_by_session.pop(session_id, None)
                self._seen_by_session.pop(session_id, None)

        created = await self._request(self.api_config["create"], context)
        task_id = _first_value(
            created,
            self.api_config.get("create", {}).get("task_id_paths", ["task_id", "id", "data.task_id", "data.id"]),
        )
        if not task_id:
            raise RuntimeError(f"Task API did not return a task id: {json.dumps(created, ensure_ascii=False)[:1000]}")
        task_id = str(task_id)
        self._task_by_session[session_id] = task_id
        self._seen_by_session.setdefault(session_id, set())
        return task_id

    def _should_emit(self, item: Dict[str, Any]) -> bool:
        roles = [str(_deep_get(item, p, "")).lower() for p in self.api_config["messages"].get("role_paths", [])]
        joined = " ".join(r for r in roles if r)
        if not joined:
            return True
        if "status_update" in joined or "user_stop" in joined or "tool_used" in joined:
            return False
        skip_markers = ("user", "human", "request")
        return not any(marker in joined for marker in skip_markers)

    async def _poll(self, session_id: str, task_id: str, response_id: str, turn_content: str):
        started = time.time()
        last_text = ""
        msg_cfg = self.api_config["messages"]
        interval = float(self.api_config.get("poll_interval", 2.0))
        timeout = float(self.api_config.get("poll_timeout", 600.0))
        seen = self._seen_by_session.setdefault(session_id, set())
        context = {"api_key": self.api_key, "task_id": task_id}
        not_found_retries = 0
        turn_anchor_ts: Optional[int] = None
        normalized_turn = turn_content.strip()

        while time.time() - started < timeout:
            try:
                payload = await self._request(msg_cfg, context)
            except TaskApiHttpError as e:
                if e.status == 404 and "not_found" in e.body and not_found_retries < 3:
                    not_found_retries += 1
                    await asyncio.sleep(interval)
                    continue
                if e.status == 404 and "not_found" in e.body:
                    self._task_by_session.pop(session_id, None)
                    self._seen_by_session.pop(session_id, None)
                raise
            messages = _coerce_messages(payload, msg_cfg.get("list_paths", []))
            emitted = False
            done_seen = False

            if turn_anchor_ts is None and normalized_turn:
                for item in messages:
                    role = " ".join(
                        str(_deep_get(item, p, "")).lower()
                        for p in msg_cfg.get("role_paths", [])
                        if _deep_get(item, p, "") is not None
                    )
                    if "user_message" not in role and "user" not in role:
                        continue
                    user_text = _message_text(item, ["user_message.content", "content", "message.content"])
                    if user_text.strip() == normalized_turn or normalized_turn in user_text.strip():
                        ts = _event_timestamp_ms(item)
                        if ts is not None:
                            turn_anchor_ts = max(turn_anchor_ts or ts, ts)

            for idx, item in enumerate(messages):
                item_id = _first_value(item, msg_cfg.get("id_paths", []), default=f"{idx}:{json.dumps(item, sort_keys=True, ensure_ascii=False)[:200]}")
                item_id = str(item_id)
                item_ts = _event_timestamp_ms(item)
                if turn_anchor_ts is not None and item_ts is not None and item_ts < turn_anchor_ts:
                    seen.add(item_id)
                    continue
                already_seen = item_id in seen
                seen.add(item_id)
                if already_seen:
                    continue
                item_status = str(_first_value(item, msg_cfg.get("status_paths", []), "") or "").lower()
                if item_status in set(s.lower() for s in msg_cfg.get("done_statuses", [])):
                    done_seen = True
                if not self._should_emit(item):
                    continue
                text = _message_text(item, msg_cfg.get("content_paths", []))
                if not text.strip():
                    continue
                last_text = text
                emitted = True
                await self.send(text, is_streaming=True, message_id=response_id, session_id=session_id)

            status = str(_first_value(payload, msg_cfg.get("status_paths", []), "") or "").lower()
            if done_seen or status in set(s.lower() for s in msg_cfg.get("done_statuses", [])):
                final_text = last_text or "任务已结束，但远端没有返回可展示的 assistant_message。"
                await self.send(final_text, is_streaming=False, message_id=response_id, session_id=session_id)
                return

            if emitted:
                await asyncio.sleep(max(0.5, interval))
            else:
                await asyncio.sleep(interval)

        await self.send(
            last_text or f"[{self.name}] 任务仍在运行，已达到本地等待上限。",
            is_streaming=False,
            message_id=response_id,
            session_id=session_id,
        )

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id or is_streaming:
            return
        session_id = message.session_id or "default"
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        response_id = str(uuid.uuid4())

        async with lock:
            try:
                content = self._compose_message(message)
                await self.send("思考中...", is_streaming=True, message_id=response_id, session_id=session_id)
                task_id = await self._create_or_send(session_id, content)
                await self._poll(session_id, task_id, response_id, content)
            except Exception as e:
                await self.send(f"(Error: Task API agent failed: {e})", is_streaming=False, message_id=response_id, session_id=session_id)
