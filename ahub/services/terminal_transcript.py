"""Terminal transcript sanitization, filtering, and chat room persistence."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Set

from ahub.core import Message

_TERMINAL_REPLY_MAX_CHARS = 12000
_OSC_RE = re.compile(r"\x1b\].*?(?:\x07|\x1b\\)")
_OSC_COLOR_RESPONSE_RE = re.compile(r"(?:\x1b\])?\d{1,2};rgb:[0-9a-fA-F/]+(?:\x07|\x1b\\)?")
_CSI_RESPONSE_RE = re.compile(r"\x1b\[[?>=]?[0-9;]*[cRn]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BRAILLE_RE = re.compile(r"[\u2800-\u28ff]")  # Unicode 盲文点阵字符 (终端动态加载 Spinner 动画全部落在该区间)
_BLOCK_GEOMETRIC_RE = re.compile(r"[\u2580-\u259f\u25a0-\u25ff]")  # 终端反色块、几何框线块
_TERMINAL_INPUT_LINES: Dict[str, List[str]] = {}
_TERMINAL_INPUT_PARTIAL: Dict[str, str] = {}
_TERMINAL_TRANSCRIPT_PERSISTED: Set[str] = set()


def _terminal_transcript_text(raw: bytes) -> str:
    from ahub.runtime.process_runtime import strip_ansi

    text = raw.decode("utf-8", errors="replace")
    text = _OSC_RE.sub("", text)
    text = strip_ansi(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_RE.sub("", text)
    text = _BRAILLE_RE.sub("", text)
    text = _BLOCK_GEOMETRIC_RE.sub("", text)
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    return text


def _record_terminal_input(session_id: str, raw: bytes) -> None:
    if not session_id or not raw:
        return
    from ahub.runtime.process_runtime import strip_ansi

    text = raw.decode("utf-8", errors="ignore")
    # Strip OSC & terminal auto-responses (e.g. xterm OSC 10/11 rgb replies) BEFORE strip_ansi,
    # otherwise strip_ansi strips `\x1b]` and leaves `11;rgb:ffff/ffff/ffff` as fake user text.
    text = _OSC_RE.sub("", text)
    text = _OSC_COLOR_RESPONSE_RE.sub("", text)
    text = _CSI_RESPONSE_RE.sub("", text)
    text = strip_ansi(text)
    if not text:
        return
    partial = _TERMINAL_INPUT_PARTIAL.get(session_id, "")
    lines = _TERMINAL_INPUT_LINES.setdefault(session_id, [])
    for ch in text:
        if ch in ("\r", "\n"):
            line = partial.strip()
            if line:
                lines.append(line)
            partial = ""
        elif ch in ("\b", "\x7f"):
            partial = partial[:-1]
        elif ch == "\x03":
            partial = ""
        elif ch == "\t":
            partial += " "
        elif ord(ch) >= 32:
            partial += ch
    _TERMINAL_INPUT_PARTIAL[session_id] = partial


def _normalize_terminal_line(line: str) -> str:
    line = line.strip()
    line = re.sub(r"^[│┃|>\s]+", "", line).strip()
    line = re.sub(r"^[✦✧✨●◆◇▪▫•·*]+\s*", "", line).strip()
    return line


def _is_terminal_ui_line(line: str, user_lines: set) -> bool:
    if not line:
        return True
    normalized = _normalize_terminal_line(line)
    if not normalized:
        return True
    if normalized in user_lines:
        return True
    lower = normalized.lower()
    if lower in {"thinking", "context:", "plugin"}:
        return True
    if re.match(r"^context:\s*\d+%", lower):
        return True
    if re.match(r"^\[\+\d+\s+[-+]\d+\s+\^\d+\\?\]$", normalized):
        return True
    if re.search(r"\b(thinking|eden-clean|downloads/ahub-main)\b", lower):
        return True
    if normalized.startswith(("Welcome to ", "Directory:", "Session:", "Model:", "Version:", "Tip:", "Tips:")):
        return True
    if normalized.startswith(("Run /login", "Use /model", "Use /plugins")):
        return True
    if re.match(r"^[A-Za-z0-9_-]+\s+v\d+\.\d+", normalized):
        return True
    if any(k in lower for k in (
        "qwen code", "qwen-code", "initializing", "persistent project context",
        "/model to change", "api key", "bypasspermissions", "deepseek-",
        "escape interrupt", "ctrl+c", "ctrl+d", "ctrl+o", "! bash", "/ commands",
        "auto mode", "shift + tab", "read context files", "ctrl+q", "esc to cancel",
        "enter to steer", "compiling brilliance", "tasting the snozberries", "i'm feeling lucky",
        "tokens", "queued", "context files:"
    )):
        return True
    if "已就绪" in normalized and ("探索" in normalized or "研操" in normalized or "就绪：" in normalized):
        return True
    if re.search(r"(?:~/|/(?:Users|home|private|\.ahub|\.pi|\.eden|opt|usr|var))", normalized) and any(
        ch in "─━│┃┌┐└┘├┤┬┴┼╭╮╰╯═║╔╗╚╝╠╣╦╩╬‖[]+-_\\/ |" for ch in normalized
    ):
        return True
    if sum(1 for ch in normalized if ch in "─━│┃┌┐└┘├┤┬┴┼╭╮╰╯═║╔╗╚╝╠╣╦╩╬‖") >= 2:
        return True
    if normalized.startswith(("[Skills]", "[Extensions]", "[Skill conflicts]", "[Tools]", "[MCP]", "[Plugins]")):
        return True
    if re.match(r"^~?/[A-Za-z0-9_.-]+/.+\.(md|ts|js|json|py)$", normalized):
        return True
    if re.match(r"^[a-zA-Z0-9_-]+\.(ts|js|mjs|cjs|py)$", normalized):
        return True
    if any(k in lower for k in ("description is required", "nested mappings are not allowed", "is not a function")):
        return True
    if re.match(r"^\^+\s*$", normalized):
        return True
    if re.match(r"^(description|summary|name|version|author|url):\s+", normalized, re.IGNORECASE):
        return True
    if "," in normalized and len(normalized.split(",")) >= 3:
        items = [item.strip() for item in normalized.split(",") if item.strip()]
        if all(re.match(r"^[a-zA-Z0-9_.-]+$", item) for item in items):
            return True
    if re.match(r"^~?/(Users|home|\.ahub|\.pi)/[A-Za-z0-9_./-]+$", normalized):
        return True
    if all(ch in "─━│┃┌┐└┘├┤┬┴┼╭╮╰╯═║╔╗╚╝╠╣╦╩╬[]+-_\\/ |" for ch in normalized):
        return True
    return False


def _terminal_reply_text(raw: bytes, submitted_lines: List[str]) -> str:
    text = _terminal_transcript_text(raw)
    user_set = {line.strip() for line in submitted_lines if line.strip()}
    cleaned: List[str] = []
    for raw_line in text.splitlines():
        if re.match(r"^\s*[│┃|]*\s*>\s*", raw_line.strip()):
            continue
        line = _normalize_terminal_line(raw_line)
        if _is_terminal_ui_line(line, user_set):
            continue
        if cleaned and cleaned[-1] == line:
            continue
        cleaned.append(line)
    reply = "\n".join(cleaned).strip()
    if len(reply) < 3:
        return ""
    lower_reply = reply.lower()
    if any(k in lower_reply for k in (
        "esc to cancel", "ctrl+q to queue", "enter to steer", "auto mode (shift + tab",
        "compiling brilliance", "tasting the snozberries", "i'm feeling lucky"
    )):
        return ""
    natural_chars = sum(1 for ch in reply if "\u4e00" <= ch <= "\u9fff" or ch.isalnum())
    if natural_chars < 5 or (natural_chars / max(len(reply), 1)) < 0.25:
        return ""
    if len(reply) > _TERMINAL_REPLY_MAX_CHARS:
        return ""
    return reply


async def _broadcast_terminal_message(room: Any, sender_id: str, content: str, kind: str) -> None:
    msg = Message(
        sender_id=sender_id,
        content=content,
        type="chat",
        metadata={
            "terminalTranscript": True,
            "ahub_channel": {
                "kind": kind,
                "durable": True,
                "promptable": False,
            },
        },
    )
    await room.broadcast(msg)


def _room_has_native_terminal_sync(room: Any) -> bool:
    if not room:
        return False
    for ag in room.agents.values():
        if ag.id == "ws-bridge" or ag.name == "ws-bridge":
            continue
        if callable(getattr(ag, "start_terminal_sync", None)) or callable(getattr(ag, "stop_terminal_sync", None)):
            return True
        metadata = getattr(ag, "metadata", None)
        cli_runtime = metadata.get("cliRuntime") if isinstance(metadata, dict) else None
        if isinstance(cli_runtime, dict) and cli_runtime.get("transcriptSync"):
            return True
    return False


async def persist_terminal_transcript_for_hub(hub: Any, session_id: str, raw: bytes) -> None:
    if not raw or session_id in _TERMINAL_TRANSCRIPT_PERSISTED:
        return
    room = hub.get_room(session_id)
    if not room:
        return
    if _room_has_native_terminal_sync(room):
        return
    _TERMINAL_TRANSCRIPT_PERSISTED.add(session_id)
    agent = next(
        (
            ag for ag in room.agents.values()
            if ag.id != "ws-bridge" and ag.name != "ws-bridge"
        ),
        None,
    )
    if not agent:
        return
    submitted_lines = _TERMINAL_INPUT_LINES.pop(session_id, [])
    partial = (_TERMINAL_INPUT_PARTIAL.pop(session_id, "") or "").strip()
    if partial:
        submitted_lines.append(partial)
    if not submitted_lines:
        return
    for line in submitted_lines[:50]:
        await _broadcast_terminal_message(room, "WebUser", line, "terminal_user")
    reply = _terminal_reply_text(raw, submitted_lines)
    if reply:
        await _broadcast_terminal_message(room, agent.id, reply, "terminal_agent")


def _reset_terminal_command_state(session_id: str) -> None:
    _TERMINAL_INPUT_LINES.pop(session_id, None)
    _TERMINAL_INPUT_PARTIAL.pop(session_id, None)
    _TERMINAL_TRANSCRIPT_PERSISTED.discard(session_id)

