"""Parser-only stdout codecs for CLI agents.

Each codec translates one CLI's raw output into :class:`CliEvent` objects.
Turn accumulation and finalization live in ``CliTurnState``.
"""

import codecs as _codecs
import json
import os
import uuid
from typing import Any, Dict, Optional, Tuple

from ahub.cli_events import CliEvent
from ahub.line_stream import LineReader
from ahub.runtime.process_runtime import strip_ansi


def _json_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


class RawStreamCodec:
    """Incrementally decode raw UTF-8 stdout into text events."""

    def __init__(
        self,
        strip_ansi_output: bool = False,
        capture_session_first_line: bool = False,
        discard_line_prefixes: Tuple[str, ...] = (),
    ):
        self.strip_ansi_output = strip_ansi_output
        self.capture_session_first_line = capture_session_first_line
        self.discard_line_prefixes = discard_line_prefixes

    def _clean(self, text: str) -> str:
        return strip_ansi(text) if self.strip_ansi_output else text

    async def consume(self, stdout, emit_event):
        decoder = _codecs.getincrementaldecoder("utf-8")(errors="replace")
        reader = LineReader(stdout)

        async def emit_line(raw_line: str, capture_session_id: bool = False):
            visible_line = strip_ansi(raw_line).strip()
            if capture_session_id and visible_line.startswith("session_id:"):
                session_id = visible_line.split("session_id:", 1)[1].strip()
                if session_id:
                    await emit_event(CliEvent.session(session_id))
                return
            if visible_line.startswith(self.discard_line_prefixes):
                return
            if raw_line:
                await emit_event(CliEvent.text_delta(self._clean(raw_line)))

        if self.capture_session_first_line:
            first_line_bytes = await reader.readline()
            if first_line_bytes:
                await emit_line(decoder.decode(first_line_bytes), capture_session_id=True)

        if self.discard_line_prefixes:
            while True:
                line_bytes = await reader.readline()
                if not line_bytes:
                    break
                await emit_line(decoder.decode(line_bytes))
            final_text = decoder.decode(b"", final=True)
            if final_text:
                await emit_line(final_text)
            return

        # The raw path reads the stream itself, so it has to start with whatever
        # the line reader already pulled in for the session-id line.
        buffered = reader.take_buffered()
        if buffered:
            text = self._clean(decoder.decode(buffered))
            if text:
                await emit_event(CliEvent.text_delta(text))

        while True:
            data = await stdout.read(64)
            if not data:
                break
            text = self._clean(decoder.decode(data))
            if text:
                await emit_event(CliEvent.text_delta(text))

        final_text = self._clean(decoder.decode(b"", final=True))
        if final_text:
            await emit_event(CliEvent.text_delta(final_text))


class JsonContentCodec:
    """Parse ``{content, is_streaming}`` JSONL from bridge CLIs."""

    async def consume(self, stdout, emit_event):
        reader = LineReader(stdout)
        while True:
            line_bytes = await reader.readline()
            if not line_bytes:
                break
            line = line_bytes.decode(errors="replace").strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except Exception:
                await emit_event(CliEvent.text_delta(line + "\n"))
                continue

            if not isinstance(data, dict):
                continue

            event_type = data.get("type")
            if event_type == "tool_call" or "tool_call" in data:
                raw_call = data.get("tool_call") or data
                await emit_event(CliEvent.tool_call_event(raw_call))
                continue
            if event_type == "tool_result" or "tool_result" in data:
                raw_result = data.get("tool_result") or data
                await emit_event(CliEvent.tool_result_event(raw_result))
                continue
            if event_type == "reasoning" or "reasoning" in data:
                reasoning_text = data.get("reasoning") or data.get("text", "")
                await emit_event(CliEvent.reasoning_delta(str(reasoning_text)))
                continue

            content = data.get("content", "")
            if not content:
                continue
            if data.get("is_streaming", False):
                await emit_event(CliEvent.text_delta(str(content)))
            else:
                await emit_event(CliEvent.text_replace(str(content)))


class KimiStreamCodec:
    """Parse both legacy role records and Kimi 0.28 wire events."""

    def __init__(self):
        self._text_counter = 0
        self._reasoning_counter = 0

    def _next_id(self, prefix: str) -> str:
        if prefix == "reasoning":
            self._reasoning_counter += 1
            return f"kimi_reasoning_{self._reasoning_counter}"
        self._text_counter += 1
        return f"kimi_text_{self._text_counter}"

    @staticmethod
    def _content_to_text(content: Any) -> str:
        if isinstance(content, list):
            return "".join(
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") in ("text", "output_text")
            )
        return _json_text(content)

    @staticmethod
    def _tool_call(raw_call: Dict[str, Any]) -> Dict[str, Any]:
        function = raw_call.get("function") if isinstance(raw_call.get("function"), dict) else {}
        return {
            "id": raw_call.get("id") or raw_call.get("tool_call_id"),
            "name": function.get("name") or raw_call.get("name") or "tool",
            "arguments": function.get("arguments", raw_call.get("arguments")),
        }

    @staticmethod
    def _wire_tool_call(event: Dict[str, Any]) -> Dict[str, Any]:
        arguments = event.get("args")
        if arguments is None:
            arguments = event.get("input")
        return {
            "id": event.get("toolCallId") or event.get("tool_call_id") or event.get("id") or event.get("uuid"),
            "name": event.get("name") or "tool",
            "arguments": arguments,
        }

    @classmethod
    def _tool_result(cls, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "toolCallId": data.get("tool_call_id") or data.get("toolCallId") or data.get("id"),
            "content": cls._content_to_text(data.get("content")),
            "isError": bool(data.get("is_error") or data.get("isError")),
        }

    @classmethod
    def _wire_tool_result(cls, event: Dict[str, Any]) -> Dict[str, Any]:
        result = event.get("result")
        if isinstance(result, dict):
            content = result.get("output")
            if content is None:
                content = result.get("content")
            if content is None:
                content = result.get("message")
            is_error = bool(result.get("isError") or result.get("is_error"))
        else:
            content = result
            is_error = False
        return {
            "toolCallId": event.get("toolCallId") or event.get("tool_call_id") or event.get("parentUuid"),
            "content": cls._content_to_text(content),
            "isError": is_error,
        }

    async def _consume_wire_record(self, data: Dict[str, Any], emit_event) -> bool:
        if data.get("type") != "context.append_loop_event":
            return False
        event = data.get("event")
        if not isinstance(event, dict):
            return True

        event_type = event.get("type")
        if event_type == "content.part":
            part = event.get("part")
            if not isinstance(part, dict):
                return True
            if part.get("type") == "think" and part.get("think"):
                item_id = str(part.get("id") or part.get("uuid") or self._next_id("reasoning"))
                await emit_event(CliEvent.reasoning_block(item_id, str(part["think"])))
            elif part.get("type") == "text" and part.get("text"):
                item_id = str(part.get("id") or part.get("uuid") or self._next_id("text"))
                await emit_event(CliEvent.text_block(item_id, str(part["text"])))
            return True
        if event_type == "tool.call":
            await emit_event(CliEvent.tool_call_event(self._wire_tool_call(event)))
            return True
        if event_type == "tool.result":
            await emit_event(CliEvent.tool_result_event(self._wire_tool_result(event)))
            return True
        return True

    async def _consume_role_record(self, data: Dict[str, Any], emit_event):
        role = data.get("role")
        if role == "tool":
            await emit_event(CliEvent.tool_result_event(self._tool_result(data)))
            return
        if role != "assistant":
            return

        content = self._content_to_text(data.get("content"))
        if content:
            item_id = str(data.get("id") or self._next_id("text"))
            await emit_event(CliEvent.text_block(item_id, content))
        for raw_call in data.get("tool_calls", []) or []:
            if isinstance(raw_call, dict):
                await emit_event(CliEvent.tool_call_event(self._tool_call(raw_call)))

    async def consume(self, stdout, emit_event):
        reader = LineReader(stdout)
        while True:
            line_bytes = await reader.readline()
            if not line_bytes:
                break
            line = line_bytes.decode(errors="replace").strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except Exception:
                await emit_event(CliEvent.text_block(self._next_id("text"), line))
                continue
            if not isinstance(data, dict):
                continue
            if await self._consume_wire_record(data, emit_event):
                continue
            await self._consume_role_record(data, emit_event)


class GrokStreamCodec:
    """Parse Grok Build ``--output-format streaming-json`` records.

    Verified against grok 1.0.5: a turn is line-delimited JSON with record
    types ``available_commands`` / ``usage`` (noise), ``text`` (assistant delta
    in ``data``), ``tool_call`` / ``tool_call_update`` (ACP-shaped tool
    lifecycle; only the terminal ``completed``/``failed`` update is a result),
    and ``end`` (the turn boundary: carries the authoritative ``sessionId``).
    """

    _IGNORED_TYPES = frozenset({"available_commands", "usage"})

    @staticmethod
    def _tool_update_text(data: Dict[str, Any]) -> str:
        parts: list = []
        content = data.get("content")
        if isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "content":
                    inner = item.get("content")
                    if isinstance(inner, dict) and inner.get("text"):
                        parts.append(str(inner["text"]))
                elif item.get("type") == "diff" and item.get("path"):
                    parts.append(f"[diff] {item['path']}")
        if not parts:
            raw_output = data.get("rawOutput")
            if raw_output:
                parts.append(_json_text(raw_output)[:2000])
        return "\n".join(parts).strip()

    async def consume(self, stdout, emit_event):
        reader = LineReader(stdout)
        while True:
            line_bytes = await reader.readline()
            if not line_bytes:
                break
            line = line_bytes.decode(errors="replace").strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except Exception:
                await emit_event(CliEvent.text_delta(line + "\n"))
                continue
            if not isinstance(data, dict):
                continue
            record_type = data.get("type")
            if record_type in self._IGNORED_TYPES:
                continue
            if record_type == "text":
                text = data.get("data")
                if isinstance(text, str) and text:
                    await emit_event(CliEvent.text_delta(text))
                continue
            if record_type == "tool_call":
                await emit_event(CliEvent.tool_call_event({
                    "id": data.get("toolCallId"),
                    "name": data.get("toolName") or data.get("title") or "tool",
                    "arguments": data.get("rawInput"),
                }))
                continue
            if record_type == "tool_call_update":
                status = str(data.get("status") or "").lower()
                if status not in ("completed", "failed", "error"):
                    continue
                await emit_event(CliEvent.tool_result_event({
                    "toolCallId": data.get("toolCallId"),
                    "content": self._tool_update_text(data),
                    "isError": status != "completed",
                }))
                continue
            if record_type == "end":
                session_id = data.get("sessionId")
                if session_id:
                    await emit_event(CliEvent.session(str(session_id)))
                # ``end`` is emitted before the process goes idle, and grok is
                # known to finish a turn without ever exiting. Treat the record
                # itself as the turn boundary rather than waiting on the exit.
                await emit_event(CliEvent.turn_end())
                continue
            if record_type == "error":
                await emit_event(CliEvent.error(
                    _json_text(data.get("data") or data.get("message") or data)
                ))


class CodexEventCodec:
    """Parse Codex ``exec --json`` records into shared CLI events."""

    def __init__(self):
        self._pending_message: Optional[Tuple[str, str]] = None

    @staticmethod
    def _response_message(payload: Dict[str, Any]) -> str:
        if payload.get("role") != "assistant":
            return ""
        return "".join(
            block.get("text", "")
            for block in payload.get("content", []) or []
            if isinstance(block, dict) and block.get("type") in ("output_text", "text")
        )

    @staticmethod
    def _file_change_summary(item: Dict[str, Any]) -> str:
        lines = []
        for change in item.get("changes", []) or []:
            kind = change.get("kind", "edit")
            path = change.get("path", "") or ""
            lines.append(f"{kind} `{os.path.basename(path) or path}`")
        return "\n".join(lines)

    @staticmethod
    def _item_tool_call(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        item_type = item.get("type")
        item_id = item.get("call_id") or item.get("id") or str(uuid.uuid4())
        if item_type == "command_execution":
            command = item.get("command")
            arguments = {"command": command} if command is not None else None
            return {"id": item_id, "name": "Shell", "arguments": arguments}
        if item_type == "file_change":
            changes = item.get("changes")
            arguments = {"changes": changes} if changes is not None else None
            return {"id": item_id, "name": "FileChange", "arguments": arguments}
        if item_type == "mcp_tool_call":
            server = item.get("server")
            tool = item.get("tool") or item.get("name") or "tool"
            name = f"{server}.{tool}" if server else str(tool)
            return {"id": item_id, "name": name, "arguments": item.get("arguments")}
        if item_type == "web_search":
            query = item.get("query")
            arguments = {"query": query} if query is not None else None
            return {"id": item_id, "name": "WebSearch", "arguments": arguments}
        if item_type in ("function_call", "custom_tool_call", "tool_call"):
            name = item.get("name") or "tool"
            arguments = item.get("arguments")
            return {"id": item_id, "name": name, "arguments": arguments}
        return None

    @classmethod
    def _item_tool_result(cls, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        item_type = item.get("type")
        item_id = item.get("call_id") or item.get("id")
        if item_type == "command_execution":
            output = item.get("aggregated_output") or item.get("output") or ""
            exit_code = item.get("exit_code")
            return {"toolCallId": item_id, "content": _json_text(output), "isError": exit_code not in (None, 0)}
        if item_type == "file_change":
            return {"toolCallId": item_id, "content": cls._file_change_summary(item), "isError": item.get("status") == "failed"}
        if item_type == "mcp_tool_call":
            error = item.get("error")
            return {"toolCallId": item_id, "content": _json_text(error or item.get("result")), "isError": bool(error)}
        if item_type == "web_search":
            return {"toolCallId": item_id, "content": _json_text(item.get("result") or item.get("query")), "isError": False}
        if item_type in ("function_call_output", "tool_call_output", "custom_tool_call_output"):
            output = item.get("output") or ""
            is_error = bool(item.get("is_error") or item.get("isError"))
            return {"toolCallId": item_id, "content": _json_text(output), "isError": is_error}
        return None

    async def _flush_pending_message(self, emit_event, as_reasoning: bool = False):
        if not self._pending_message:
            return
        item_id, text = self._pending_message
        self._pending_message = None
        if as_reasoning:
            await emit_event(CliEvent.reasoning_block(item_id, text))
        else:
            await emit_event(CliEvent.text_block(item_id, text))

    async def _emit_item(self, item: Dict[str, Any], completed: bool, emit_event):
        item_type = item.get("type")
        item_id = str(item.get("call_id") or item.get("id") or uuid.uuid4())

        if item_type == "agent_message":
            text = item.get("text", "") or ""
            if text:
                await self._flush_pending_message(emit_event, as_reasoning=False)
                self._pending_message = (item_id, text)
            return

        if item_type == "message":
            text = self._response_message(item)
            if text:
                await self._flush_pending_message(emit_event, as_reasoning=False)
                self._pending_message = (item_id, text)
            return

        if item_type == "reasoning":
            text = item.get("text") or item.get("summary") or ""
            if text:
                await emit_event(CliEvent.reasoning_block(item_id, _json_text(text)))
            return

        tool_call = self._item_tool_call({**item, "id": item_id})
        if tool_call:
            # Pre-action text prior to a tool call is step explanation / reasoning
            await self._flush_pending_message(emit_event, as_reasoning=True)
            await emit_event(CliEvent.tool_call_event(tool_call))
            if completed:
                result = self._item_tool_result({**item, "id": item_id})
                if result:
                    await emit_event(CliEvent.tool_result_event(result))
            return

        tool_result = self._item_tool_result({**item, "id": item_id})
        if tool_result:
            await emit_event(CliEvent.tool_result_event(tool_result))
            return

    async def consume(self, stdout, emit_event):
        reader = LineReader(stdout)
        emitted_token_error = False
        while True:
            line_bytes = await reader.readline()
            if not line_bytes:
                break
            line = line_bytes.decode(errors="replace").strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except Exception:
                low = line.lower()
                if "reconnecting..." in low:
                    continue
                if (
                    "token 额度不足" in low
                    or "stream disconnected" in low
                    or "eden 平台提醒" in low
                    or "token_exhausted" in low
                ):
                    if not emitted_token_error:
                        emitted_token_error = True
                        await emit_event(CliEvent.text_block(str(uuid.uuid4()), line))
                continue
            if not isinstance(data, dict):
                continue

            event_type = data.get("type")
            if event_type == "error" or data.get("error"):
                err = data.get("error") or data
                err_msg = err.get("message") if isinstance(err, dict) else str(err)
                if err_msg:
                    await emit_event(CliEvent.text_block(str(uuid.uuid4()), str(err_msg)))
                continue
            if event_type in ("thread.started", "thread_started"):
                payload = data.get("payload", {}) or {}
                thread_id = data.get("thread_id") or payload.get("thread_id") or payload.get("id")
                if thread_id:
                    await emit_event(CliEvent.session(str(thread_id)))
                continue

            if event_type == "response_item":
                payload = data.get("payload", {}) or {}
                if isinstance(payload, dict):
                    await self._emit_item(payload, completed=True, emit_event=emit_event)
                continue
            if event_type in ("item.started", "item.updated", "item.completed"):
                item = data.get("item", {}) or {}
                if isinstance(item, dict):
                    await self._emit_item(item, completed=event_type == "item.completed", emit_event=emit_event)
                continue

            delta_text = ""
            if event_type in ("content_block_delta", "content_block.delta", "turn.delta"):
                delta = data.get("delta", {})
                delta_text = delta.get("text", "") if isinstance(delta, dict) else ""
            elif isinstance(data.get("delta"), dict):
                delta_text = data["delta"].get("text", "")
            elif isinstance(data.get("text"), str):
                delta_text = data["text"]
            if delta_text:
                await emit_event(CliEvent.text_delta(delta_text))

        # Turn finished: flush pending message as main text
        await self._flush_pending_message(emit_event, as_reasoning=False)
