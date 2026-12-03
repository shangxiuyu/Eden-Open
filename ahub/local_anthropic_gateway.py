"""Answer Anthropic *Messages* requests from a Chat-Completions upstream.

Claude Code and Hermes read ``ANTHROPIC_BASE_URL``, so pointing either at Eden
means answering ``POST /v1/messages`` in Anthropic's own wire format. Routing,
credential lookup, the upstream client and metering are all shared with the
Codex gateway (``ahub.local_model_gateway``); only the two translations are
Anthropic-shaped and live here.

Three separately testable surfaces: the request translation, the SSE
translation, and the non-streaming body.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, AsyncGenerator, Dict, List, Mapping, Optional, Tuple

from ahub.local_model_gateway import (
    ChatRequest,
    CompletionEvent,
    ProviderMessage,
    TurnAccounting,
    sse_frame,
    _tool_call_entry,
)

# Anthropic's `thinking` blocks carry a cryptographic `signature` that a
# translated upstream cannot produce. Emitting an unsigned one risks breaking
# Claude Code's parser or its replay path, which is the one thing this work must
# not do -- so the reasoning is metered but not shown. Flip for the live test.
INCLUDE_THINKING_BLOCKS = False

# Block types with no Chat-Completions counterpart. `tool_result` and `text` are
# handled; these are the ones that must be dropped rather than guessed at.
_DROPPED_BLOCK_TYPES = frozenset(
    {
        "thinking",
        "redacted_thinking",
        "server_tool_use",
        "web_search_tool_result",
        "mcp_tool_use",
        "mcp_tool_result",
        "code_execution_tool_result",
    }
)

# Placeholder substituted where a `role:"tool"` message would have to carry an
# image; the Chat protocol has no way to represent that.
_IMAGE_IN_TOOL_RESULT = "[图片]"

_NO_RESULT = "（无结果）"


# ---------------------------------------------------------------------------
# request: Anthropic Messages body -> Chat-Completions call
# ---------------------------------------------------------------------------


def _system_text(system: Any) -> str:
    """Anthropic's top-level `system` is a string or a list of text blocks."""
    if isinstance(system, str):
        return system.strip()
    if not isinstance(system, list):
        return ""
    texts: List[str] = []
    for block in system:
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        if isinstance(text, str) and text:
            texts.append(text)
    return "\n\n".join(texts)


def _content_blocks(content: Any) -> List[Dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [block for block in content if isinstance(block, dict)]
    return []


def _image_part(block: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """An Anthropic image block as an OpenAI multimodal part."""
    source = block.get("source")
    if not isinstance(source, dict):
        return None
    kind = source.get("type")
    if kind == "base64":
        data = source.get("data")
        if not isinstance(data, str) or not data:
            return None
        media = source.get("media_type") or "image/png"
        return {"type": "image_url", "image_url": {"url": f"data:{media};base64,{data}"}}
    if kind == "url":
        url = source.get("url")
        if isinstance(url, str) and url:
            return {"type": "image_url", "image_url": {"url": url}}
    return None


def _tool_result_text(content: Any) -> str:
    """`tool_result.content` is a string or a list of blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return "" if content is None else json.dumps(content, ensure_ascii=False)
    texts: List[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "image" or block.get("type") == "image_url":
            texts.append(_IMAGE_IN_TOOL_RESULT)
            continue
        text = block.get("text")
        if isinstance(text, str) and text:
            texts.append(text)
    return "\n".join(texts)


def _assistant_blocks(
    blocks: List[Dict[str, Any]],
) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """(text, tool_calls) for one assistant turn.

    One Anthropic message may hold several `tool_use` blocks; they become
    several entries on a single assistant message, which is how the Chat
    protocol represents parallel calls.
    """
    texts: List[str] = []
    calls: List[Dict[str, Any]] = []
    for block in blocks:
        kind = block.get("type")
        if kind == "text":
            text = block.get("text")
            if isinstance(text, str) and text:
                texts.append(text)
        elif kind == "tool_use":
            name = block.get("name")
            if not name:
                continue
            call_id = str(block.get("id") or f"toolu_{uuid.uuid4().hex}")
            payload = block.get("input")
            if isinstance(payload, str):
                arguments = payload
            else:
                arguments = json.dumps(payload if payload is not None else {}, ensure_ascii=False)
            calls.append(_tool_call_entry(call_id, str(name), arguments))
        elif kind in _DROPPED_BLOCK_TYPES:
            continue
        else:
            print(f"[AnthropicGateway] dropping assistant block '{kind}'", flush=True)
    return ("\n".join(texts) or None), calls


def _user_blocks(
    blocks: List[Dict[str, Any]],
) -> Tuple[List[Tuple[str, str]], str, List[Dict[str, Any]], int]:
    """(tool_results, text, multimodal_parts, chars) for one user turn."""
    results: List[Tuple[str, str]] = []
    texts: List[str] = []
    parts: List[Dict[str, Any]] = []
    chars = 0
    for block in blocks:
        kind = block.get("type")
        if kind == "text":
            text = block.get("text")
            if isinstance(text, str) and text:
                texts.append(text)
                chars += len(text)
        elif kind == "image":
            part = _image_part(block)
            if part:
                parts.append(part)
        elif kind == "tool_result":
            call_id = str(block.get("tool_use_id") or "")
            output = _tool_result_text(block.get("content"))
            if block.get("is_error"):
                output = f"Error: {output}"
            results.append((call_id, output))
            chars += len(output)
        elif kind in _DROPPED_BLOCK_TYPES:
            continue
        else:
            print(f"[AnthropicGateway] dropping user block '{kind}'", flush=True)
    text = "\n".join(texts)
    if parts and text:
        parts = [*parts, {"type": "text", "text": text}]
    return results, text, parts, chars


def anthropic_tools(tools: Any) -> Optional[List[Dict[str, Any]]]:
    """Anthropic tool schemas as Chat-Completions tools.

    A tool with no `input_schema` is one the CLI never executes itself (the
    server-side families: `web_search_*`, `bash_*`, `memory_*`, `computer_*`,
    `code_execution_*`). Advertising it as a function would invite the model to
    call something nobody can run, so it is dropped.
    """
    if not isinstance(tools, list):
        return None
    translated: List[Dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        name = tool.get("name")
        schema = tool.get("input_schema")
        if not name:
            continue
        if not isinstance(schema, dict):
            print(f"[AnthropicGateway] dropping schema-less tool '{name}'", flush=True)
            continue
        function: Dict[str, Any] = {
            "name": str(name),
            "description": tool.get("description") or "",
            "parameters": schema,
        }
        if "strict" in tool:
            function["strict"] = tool["strict"]
        translated.append({"type": "function", "function": function})
    return translated or None


def anthropic_tool_choice(choice: Any) -> Any:
    """Anthropic's `tool_choice` in the Chat-Completions vocabulary."""
    if not isinstance(choice, dict):
        return None
    kind = choice.get("type")
    if kind == "auto":
        return "auto"
    if kind == "any":
        return "required"
    if kind == "none":
        return "none"
    if kind == "tool":
        name = choice.get("name")
        if name:
            return {"type": "function", "function": {"name": str(name)}}
    return None


def anthropic_sampling_kwargs(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Sampling knobs that live outside `ChatRequest`.

    They are merged onto `chat_kwargs` by the handler rather than widening the
    dataclass, which the Responses translator shares.
    """
    kwargs: Dict[str, Any] = {}
    for source, target in (("temperature", "temperature"), ("top_p", "top_p"),
                           ("stop_sequences", "stop")):
        value = payload.get(source)
        if value is not None:
            kwargs[target] = value
    return kwargs


def anthropic_request_to_chat(
    payload: Mapping[str, Any], upstream_model: str
) -> ChatRequest:
    """Translate an Anthropic Messages body into a Chat-Completions call.

    Claude Code re-sends the whole conversation each turn, so the message list is
    rebuilt from scratch; there is no state to reconcile.
    """
    messages: List[ProviderMessage] = []
    prompt_chars = 0

    system_text = _system_text(payload.get("system"))
    if system_text:
        messages.append(ProviderMessage(role="system", content=system_text))
        prompt_chars += len(system_text)

    # Tool ids the last assistant turn asked for. OpenAI rejects a conversation
    # whose `tool_calls` are never answered, so every one of these is either
    # matched by a `tool_result` or synthesised.
    pending: List[str] = []

    raw = payload.get("messages")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "user").lower()
        blocks = _content_blocks(item.get("content"))

        if role == "assistant":
            text, calls = _assistant_blocks(blocks)
            if text is None and not calls:
                continue
            messages.append(
                ProviderMessage(role="assistant", content=text, tool_calls=calls or None)
            )
            for call in calls:
                prompt_chars += len(((call.get("function") or {}).get("arguments") or ""))
            prompt_chars += len(text or "")
            pending = [str(call["id"]) for call in calls]
            continue

        results, text, parts, chars = _user_blocks(blocks)
        # Tool results answer the assistant turn, so they come first and in
        # order: a `tool` message must directly follow its `tool_calls`.
        for call_id, output in results:
            messages.append(
                ProviderMessage(role="tool", content=output, tool_call_id=call_id)
            )
            if call_id in pending:
                pending.remove(call_id)
        for call_id in pending:
            messages.append(
                ProviderMessage(role="tool", content=_NO_RESULT, tool_call_id=call_id)
            )
        pending = []
        if text or parts:
            messages.append(ProviderMessage(role="user", content=parts or text))
        prompt_chars += chars

    # A conversation that ends on an unanswered tool call still has to be
    # answerable, or the upstream refuses the whole request.
    for call_id in pending:
        messages.append(ProviderMessage(role="tool", content=_NO_RESULT, tool_call_id=call_id))

    chat = ChatRequest(model=upstream_model, messages=messages, prompt_chars=prompt_chars)
    chat.tools = anthropic_tools(payload.get("tools"))
    if chat.tools:
        # Claude Code's own tool set dominates the prompt, and this estimate is
        # what `message_start.usage.input_tokens` reports -- a count that omitted
        # the schemas would be wrong by an order of magnitude.
        prompt_chars += len(json.dumps(chat.tools, ensure_ascii=False))
        chat.prompt_chars = prompt_chars

    choice = anthropic_tool_choice(payload.get("tool_choice"))
    if choice is not None:
        chat.tool_choice = choice
    elif chat.tools:
        chat.tool_choice = "auto"

    max_tokens = payload.get("max_tokens")
    if isinstance(max_tokens, int) and max_tokens > 0:
        chat.max_tokens = max_tokens

    # This flag rides inside `tool_choice`, not beside it.
    raw_choice = payload.get("tool_choice")
    if isinstance(raw_choice, dict) and isinstance(
        raw_choice.get("disable_parallel_tool_use"), bool
    ):
        chat.parallel_tool_calls = not raw_choice["disable_parallel_tool_use"]

    return chat


# ---------------------------------------------------------------------------
# response: Chat-Completions stream -> Anthropic SSE
# ---------------------------------------------------------------------------


def _anthropic_usage(usage: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    usage = usage or {}
    return {
        "input_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
    }


def _message_start(message_id: str, model: str, input_tokens: int) -> str:
    return sse_frame(
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": message_id,
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": input_tokens,
                    "output_tokens": 0,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 0,
                },
            },
        },
    )


def _block_start(index: int, block: Dict[str, Any]) -> str:
    return sse_frame(
        "content_block_start",
        {"type": "content_block_start", "index": index, "content_block": block},
    )


def _block_delta(index: int, delta: Dict[str, Any]) -> str:
    return sse_frame(
        "content_block_delta",
        {"type": "content_block_delta", "index": index, "delta": delta},
    )


def _block_stop(index: int) -> str:
    return sse_frame("content_block_stop", {"type": "content_block_stop", "index": index})


def anthropic_error(message: str, *, kind: str = "invalid_request_error") -> Dict[str, Any]:
    """An Anthropic error body.

    Unlike the Responses surface, this one is delivered with a real status code:
    Claude Code is an Anthropic SDK client, which raises a typed error carrying
    this message and renders it, so Eden's wording survives either way.
    """
    return {"type": "error", "error": {"type": kind, "message": message}}


def anthropic_stream_error(message: str, *, kind: str = "api_error") -> str:
    """A mid-stream failure. Anthropic has no terminal failed event, so the
    stream ends on `error` -- never on a `message_stop`."""
    return sse_frame("error", anthropic_error(message, kind=kind))


async def chat_stream_to_anthropic_sse(
    events: AsyncGenerator[CompletionEvent, None],
    *,
    model: str,
    message_id: str,
    prompt_chars: int = 0,
    accounting: Optional[TurnAccounting] = None,
    include_thinking: bool = INCLUDE_THINKING_BLOCKS,
) -> AsyncGenerator[str, None]:
    """Translate a provider's chat deltas into an Anthropic event stream.

    The upstream reports usage only on its last chunk, but `message_start` has to
    carry `input_tokens` immediately -- so that number is an estimate of the
    prompt, and the real one arrives on `message_delta`.
    """
    from ahub.billing import estimate_tokens_from_text

    accounting = accounting if accounting is not None else TurnAccounting()
    accounting.prompt_chars = accounting.prompt_chars or prompt_chars

    text: List[str] = []
    tool_calls: List[Dict[str, Any]] = []
    block_index = 0
    text_open = False
    failure: Optional[str] = None
    finish_reason: Optional[str] = None

    yield _message_start(message_id, model, estimate_tokens_from_text(prompt_chars))

    try:
        async for event in events:
            if event.type == "text_delta":
                accounting.streamed_chars += len(event.content)
                if not text_open:
                    text_open = True
                    yield _block_start(block_index, {"type": "text", "text": ""})
                text.append(event.content)
                yield _block_delta(block_index, {"type": "text_delta", "text": event.content})
            elif event.type == "thinking_delta":
                accounting.streamed_chars += len(event.content)
                if include_thinking:
                    yield _block_start(block_index, {"type": "thinking", "thinking": ""})
                    yield _block_delta(
                        block_index, {"type": "thinking_delta", "thinking": event.content}
                    )
                    yield _block_stop(block_index)
                    block_index += 1
            elif event.type == "tool_call" and event.tool_call:
                tool_calls.append(event.tool_call)
                accounting.streamed_chars += len(
                    ((event.tool_call.get("function") or {}).get("arguments") or "")
                )
            elif event.type == "done":
                accounting.usage = event.usage
                finish_reason = event.finish_reason
            elif event.type == "error":
                failure = event.error or "上游返回了错误"
    except Exception as exc:  # upstream died mid-stream
        failure = str(exc)

    if failure:
        # Whatever was produced stays produced; the stream then ends on `error`
        # rather than a `message_stop`, which is how Anthropic signals an abort.
        for chunk in ([_block_stop(block_index)] if text_open else []):
            yield chunk
        yield anthropic_stream_error(str(failure)[:600])
        return

    if text_open:
        yield _block_stop(block_index)
        block_index += 1

    for call in tool_calls:
        function = call.get("function") or {}
        name = str(function.get("name") or "")
        # The client accumulates `partial_json` and parses it when the block
        # closes, so an argument-less call still has to be valid JSON.
        arguments = function.get("arguments") or "{}"
        call_id = str(call.get("id") or f"toolu_{uuid.uuid4().hex}")
        yield _block_start(
            block_index, {"type": "tool_use", "id": call_id, "name": name, "input": {}}
        )
        yield _block_delta(block_index, {"type": "input_json_delta", "partial_json": arguments})
        yield _block_stop(block_index)
        block_index += 1

    if tool_calls:
        stop_reason = "tool_use"
    elif finish_reason == "length":
        stop_reason = "max_tokens"
    else:
        stop_reason = "end_turn"

    usage = _anthropic_usage(accounting.usage)
    if not usage["input_tokens"]:
        usage["input_tokens"] = estimate_tokens_from_text(prompt_chars)
    if not usage["output_tokens"]:
        usage["output_tokens"] = estimate_tokens_from_text(accounting.streamed_chars)

    yield sse_frame(
        "message_delta",
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": usage,
        },
    )
    yield sse_frame("message_stop", {"type": "message_stop"})


def anthropic_message_json(
    content: Optional[str],
    *,
    model: str,
    message_id: str,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
    stop_reason: str = "end_turn",
    usage: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """A non-streaming Anthropic message body."""
    blocks: List[Dict[str, Any]] = []
    if content:
        blocks.append({"type": "text", "text": content})
    for call in tool_calls or []:
        function = call.get("function") or {}
        arguments = function.get("arguments") or "{}"
        try:
            parsed = json.loads(arguments)
        except Exception:
            parsed = {"input": arguments}
        if not isinstance(parsed, dict):
            parsed = {"value": parsed}
        blocks.append(
            {
                "type": "tool_use",
                "id": str(call.get("id") or f"toolu_{uuid.uuid4().hex}"),
                "name": str(function.get("name") or ""),
                "input": parsed,
            }
        )
    if not blocks:
        blocks.append({"type": "text", "text": ""})

    return {
        "id": message_id,
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": _anthropic_usage(usage),
    }
