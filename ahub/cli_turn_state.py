"""Shared reducer for one CLI agent turn."""

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ahub.cli_events import CliEvent, CliEventKind, CliTextMode


@dataclass(frozen=True)
class CliTurnSnapshot:
    content: str
    reasoning: Optional[str]
    metadata: Optional[Dict[str, Any]]
    runtime_error: bool = False


class CliTurnState:
    """Accumulates semantic CLI events into frontend-ready message state."""

    def __init__(self):
        self._content_blocks: Dict[str, str] = {}
        self._reasoning_blocks: Dict[str, str] = {}
        self._error_blocks: Dict[str, str] = {}
        self._content_counter = 0
        self._reasoning_counter = 0
        self._tool_counter = 0
        self._tool_result_counter = 0
        self._tool_calls: Dict[str, Dict[str, Any]] = {}
        self._tool_results: Dict[str, Dict[str, Any]] = {}
        self.session_id: Optional[str] = None
        self.errors: List[str] = []
        self.turn_ended = False

    @staticmethod
    def _render(blocks: Dict[str, str]) -> str:
        return "\n\n".join(text for text in blocks.values() if text)

    @property
    def content(self) -> str:
        return self._render({
            **self._content_blocks,
            **self._error_blocks,
        })

    @property
    def has_agent_content(self) -> bool:
        return bool(self._render(self._content_blocks))

    @property
    def runtime_error(self) -> bool:
        """A turn consisting only of adapter/parser error events."""
        return bool(self._error_blocks) and not self.has_agent_content

    @property
    def reasoning(self) -> str:
        return self._render(self._reasoning_blocks)

    @property
    def tool_calls(self) -> List[Dict[str, Any]]:
        return [dict(call) for call in self._tool_calls.values()]

    @property
    def tool_results(self) -> List[Dict[str, Any]]:
        return [dict(result) for result in self._tool_results.values()]

    @property
    def is_using_tool(self) -> bool:
        return any(call_id not in self._tool_results for call_id in self._tool_calls)

    @property
    def has_output(self) -> bool:
        return bool(self.content or self.reasoning or self._tool_calls or self._tool_results)

    def _apply_text(self, event: CliEvent, blocks: Dict[str, str], reasoning: bool = False) -> bool:
        if not event.text:
            return False

        if event.mode == CliTextMode.REPLACE:
            changed = list(blocks.values()) != [event.text]
            blocks.clear()
            blocks["__replacement__"] = event.text
            return changed

        if event.mode == CliTextMode.UPSERT_BLOCK:
            if event.item_id:
                key = event.item_id
            elif reasoning:
                self._reasoning_counter += 1
                key = f"reasoning_{self._reasoning_counter}"
            else:
                self._content_counter += 1
                key = f"content_{self._content_counter}"
            changed = blocks.get(key) != event.text
            blocks[key] = event.text
            return changed

        key = "__reasoning_stream__" if reasoning else "__content_stream__"
        blocks[key] = blocks.get(key, "") + event.text
        return True

    @staticmethod
    def _arguments_to_text(arguments: Any) -> str:
        if arguments is None:
            return ""
        if isinstance(arguments, str):
            return arguments
        try:
            return json.dumps(arguments, ensure_ascii=False)
        except Exception:
            return str(arguments)

    def _apply_tool_call(self, raw_call: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(raw_call, dict):
            return False
        function = raw_call.get("function") if isinstance(raw_call.get("function"), dict) else {}
        call_id = raw_call.get("id") or raw_call.get("toolCallId") or raw_call.get("tool_call_id")
        if not call_id:
            self._tool_counter += 1
            call_id = f"cli_tool_{self._tool_counter}"
        call_id = str(call_id)
        existing = self._tool_calls.get(call_id)
        name = raw_call.get("name") or function.get("name")
        arguments = raw_call.get("arguments")
        if arguments is None:
            arguments = function.get("arguments")
        normalized = {"id": call_id}
        if name is not None or existing is None:
            normalized["name"] = str(name or "tool")
        if arguments is not None or existing is None:
            normalized["arguments"] = self._arguments_to_text(arguments)
        merged = {**existing, **normalized} if existing else normalized
        changed = existing != merged
        self._tool_calls[call_id] = merged
        return changed

    def _apply_tool_result(self, raw_result: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(raw_result, dict):
            return False
        call_id = raw_result.get("toolCallId") or raw_result.get("tool_call_id") or raw_result.get("id")
        if not call_id:
            pending = [call_id for call_id in self._tool_calls if call_id not in self._tool_results]
            if pending:
                call_id = pending[-1]
            else:
                self._tool_result_counter += 1
                call_id = f"cli_tool_result_{self._tool_result_counter}"
        call_id = str(call_id)
        content = raw_result.get("content")
        if content is None:
            content = raw_result.get("output")
        if not isinstance(content, str):
            content = self._arguments_to_text(content)
        normalized = {
            "toolCallId": call_id,
            "content": content,
            "isError": bool(raw_result.get("isError") or raw_result.get("is_error")),
        }
        existing = self._tool_results.get(call_id)
        merged = {**existing, **normalized} if existing else normalized
        changed = existing != merged
        self._tool_results[call_id] = merged
        return changed

    def apply(self, event: CliEvent) -> bool:
        if event.kind == CliEventKind.TEXT:
            return self._apply_text(event, self._content_blocks)
        if event.kind == CliEventKind.REASONING:
            return self._apply_text(event, self._reasoning_blocks, reasoning=True)
        if event.kind == CliEventKind.TOOL_CALL:
            return self._apply_tool_call(event.tool_call)
        if event.kind == CliEventKind.TOOL_RESULT:
            return self._apply_tool_result(event.tool_result)
        if event.kind == CliEventKind.SESSION_ID:
            changed = bool(event.session_id and event.session_id != self.session_id)
            if event.session_id:
                self.session_id = event.session_id
            return changed
        if event.kind == CliEventKind.TURN_END:
            # Nothing renderable changed: the runtime reads this to close the
            # turn, the UI has no new state to show.
            self.turn_ended = True
            return False
        if event.kind == CliEventKind.ERROR:
            if not event.text:
                return False
            self.errors.append(event.text)
            return self._apply_text(
                CliEvent.text_block(f"error_{len(self.errors)}", event.text),
                self._error_blocks,
            )
        return False

    def metadata(self, final: bool = False) -> Optional[Dict[str, Any]]:
        if not self._tool_calls and not self._tool_results:
            return None
        return {
            "toolCalls": self.tool_calls,
            "toolResults": self.tool_results,
            "isUsingTool": False if final else self.is_using_tool,
        }

    def snapshot(self, final: bool = False) -> CliTurnSnapshot:
        return CliTurnSnapshot(
            content=self.content,
            reasoning=self.reasoning or None,
            metadata=self.metadata(final=final),
            runtime_error=self.runtime_error,
        )
