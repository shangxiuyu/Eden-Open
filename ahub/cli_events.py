"""Semantic events emitted by CLI stdout parsers.

CLI-specific codecs translate raw output into these events. They deliberately
do not own turn accumulation, tool state, or finalization.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Optional


class CliEventKind(str, Enum):
    TEXT = "text"
    REASONING = "reasoning"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    SESSION_ID = "session_id"
    TURN_END = "turn_end"
    ERROR = "error"


class CliTextMode(str, Enum):
    APPEND = "append"
    REPLACE = "replace"
    UPSERT_BLOCK = "upsert_block"


@dataclass(frozen=True)
class CliEvent:
    kind: CliEventKind
    text: str = ""
    mode: CliTextMode = CliTextMode.APPEND
    item_id: Optional[str] = None
    tool_call: Optional[Dict[str, Any]] = None
    tool_result: Optional[Dict[str, Any]] = None
    session_id: Optional[str] = None

    @classmethod
    def text_delta(cls, text: str) -> "CliEvent":
        return cls(kind=CliEventKind.TEXT, text=text)

    @classmethod
    def text_replace(cls, text: str) -> "CliEvent":
        return cls(kind=CliEventKind.TEXT, text=text, mode=CliTextMode.REPLACE)

    @classmethod
    def text_block(cls, item_id: str, text: str) -> "CliEvent":
        return cls(
            kind=CliEventKind.TEXT,
            text=text,
            mode=CliTextMode.UPSERT_BLOCK,
            item_id=item_id,
        )

    @classmethod
    def reasoning_block(cls, item_id: str, text: str) -> "CliEvent":
        return cls(
            kind=CliEventKind.REASONING,
            text=text,
            mode=CliTextMode.UPSERT_BLOCK,
            item_id=item_id,
        )

    @classmethod
    def reasoning_delta(cls, text: str) -> "CliEvent":
        return cls(kind=CliEventKind.REASONING, text=text)

    @classmethod
    def reasoning_replace(cls, text: str) -> "CliEvent":
        return cls(kind=CliEventKind.REASONING, text=text, mode=CliTextMode.REPLACE)

    @classmethod
    def tool_call_event(cls, tool_call: Dict[str, Any]) -> "CliEvent":
        return cls(kind=CliEventKind.TOOL_CALL, tool_call=tool_call)

    @classmethod
    def tool_result_event(cls, tool_result: Dict[str, Any]) -> "CliEvent":
        return cls(kind=CliEventKind.TOOL_RESULT, tool_result=tool_result)

    @classmethod
    def session(cls, session_id: str) -> "CliEvent":
        return cls(kind=CliEventKind.SESSION_ID, session_id=session_id)

    @classmethod
    def turn_end(cls) -> "CliEvent":
        """The CLI itself declared that this turn is over.

        Only codecs with an unambiguous end-of-turn record emit this. Most
        one-shot CLIs print nothing of the kind, so the runtime also finalizes
        a turn that has gone quiet with no tool call outstanding.
        """
        return cls(kind=CliEventKind.TURN_END)

    @classmethod
    def error(cls, text: str) -> "CliEvent":
        return cls(kind=CliEventKind.ERROR, text=text)
