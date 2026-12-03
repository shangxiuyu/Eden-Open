"""Answer OpenAI *Responses* requests from a Chat-Completions upstream.

Codex removed `wire_api = "chat"` (see `apply_codex`), so a vendor that only
serves `/chat/completions` cannot be written into its config directly. This
module is the other half of that fix: it accepts a Responses request, calls
whichever upstream Eden routed the model to, and answers in Responses SSE. With
it, a Codex agent can be driven by Eden's own tiers or by any OpenAI-compatible
vendor -- without any API key having to live in the CLI's config file.

Three separately testable surfaces: the request translation, the response
translation, and the model string -> credentials route.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Dict, List, Mapping, Optional, Set, Tuple

from ahub.providers.base import CompletionEvent, ProviderMessage

# A tool the CLI sends in its own "custom" shape (Codex's `apply_patch`) has no
# Chat-Completions equivalent: it takes one freeform string. Advertising it as a
# single-argument function is what keeps the round-trip exact.
_FREEFORM_ARG = "input"

_DROPPED_ITEM_TYPES = frozenset(
    {
        "web_search_call",
        "image_generation_call",
        "tool_search_output",
        "computer_call",
    }
)


@dataclass
class ResponsesRoute:
    """Where one Responses request should be sent, and who pays for it."""

    kind: str  # "eden" | "byok" | "invalid"
    model: str = ""
    provider: str = ""
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    reason: Optional[str] = None

    @property
    def bills_wallet(self) -> bool:
        """Eden's own tiers bill the wallet; a bring-your-own-key vendor does not.

        Metering a BYOK call into the Eden wallet would charge one call twice --
        the user already pays that vendor directly.
        """
        return self.kind == "eden"


@dataclass
class ChatRequest:
    """A Chat-Completions call, translated out of a Responses body."""

    model: str
    messages: List[ProviderMessage]
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Any = None
    max_tokens: Optional[int] = None
    parallel_tool_calls: Optional[bool] = None
    reasoning_effort: Optional[str] = None
    custom_tool_names: Set[str] = field(default_factory=set)
    prompt_chars: int = 0


@dataclass
class TurnAccounting:
    """What the caller needs to meter a turn once its stream has ended."""

    usage: Optional[Dict[str, Any]] = None
    prompt_chars: int = 0
    streamed_chars: int = 0


# ---------------------------------------------------------------------------
# route: model string -> credentials
# ---------------------------------------------------------------------------


def resolve_chat_credentials(
    provider_id: str,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Find a usable OpenAI-compatible endpoint + key for one vendor.

    Returns ``(base_url, api_key, reason)``; a reason means the vendor cannot be
    routed. Vendors whose only surface is the Anthropic protocol are refused --
    `ahub/providers/` has no Anthropic client to call them with.
    """
    from ahub.eden_gateway import _openai_chat_base
    from ahub.llm_local import PROVIDER_META, resolve_base_url

    wanted = (provider_id or "").strip().lower()
    if not wanted:
        return None, None, "请求里没有厂商标识"

    blocked: Optional[str] = None

    def take(provider: str, base: Optional[str], key: str) -> Optional[Tuple[str, str]]:
        """(base_url, key) when this endpoint can carry a Chat-Completions call.

        One vendor commonly has several configs (an OpenAI surface and an
        Anthropic one, plus auto-scan artifacts whose base_url is not a URL at
        all), so an unusable match must not end the search -- it only decides
        what to say if nothing usable turns up.
        """
        nonlocal blocked
        base = _openai_chat_base(provider, base) or base
        if not base or not str(base).startswith(("http://", "https://")):
            blocked = blocked or f"'{provider}' 的配置里没有可用的接口地址"
            return None
        if "anthropic" in base.lower():
            blocked = (
                f"'{provider}' 只提供 Anthropic 协议的端点，"
                "Eden 网关只能转发 OpenAI 兼容接口"
            )
            return None
        return str(base).rstrip("/"), key

    try:
        from ahub.llm_config import get_llm_config_manager

        for candidate in get_llm_config_manager().configs.values():
            if not (getattr(candidate, "enabled", True) and getattr(candidate, "api_key", None)):
                continue
            names = {
                (getattr(candidate, "provider", "") or "").lower(),
                (getattr(candidate, "name", "") or "").lower(),
            }
            if wanted not in names:
                continue
            provider = (getattr(candidate, "provider", "") or wanted).lower()
            base = resolve_base_url(provider, candidate.api_key, candidate.base_url)
            found = take(provider, base, str(candidate.api_key))
            if found:
                return found[0], found[1], None
    except Exception as exc:
        print(f"[LocalModelGateway] config scan failed for '{wanted}': {exc}", flush=True)

    meta = PROVIDER_META.get(wanted) or {}
    for env_var in meta.get("env") or []:
        key = (os.environ.get(env_var) or "").strip()
        if not key:
            continue
        found = take(wanted, resolve_base_url(wanted, key, None), key)
        if found:
            return found[0], found[1], None

    if blocked:
        return None, None, blocked
    return None, None, (
        f"没有找到 '{wanted}' 可用的 API Key —— "
        "请在「模型」页配置该厂商的密钥后再切换模型"
    )


def resolve_route(model: str) -> ResponsesRoute:
    """Map the model Codex sends onto an upstream call.

    ``eden-*`` is a wallet-billed tier. Anything else carries its provider as a
    prefix (``deepseek/deepseek-v4-flash``) so the gateway can find that
    vendor's key itself, instead of one being written into the CLI's config.
    """
    from ahub.eden_gateway import is_eden_model, resolve_eden_model

    name = (model or "").strip()
    if not name:
        return ResponsesRoute(kind="invalid", reason="请求里没有 model")

    if is_eden_model(name):
        tier = name.lower()
        return ResponsesRoute(
            kind="eden", model=resolve_eden_model(tier), provider=tier
        )

    provider, _, vendor_model = name.partition("/")
    if not provider or not vendor_model:
        lower_name = name.lower()
        if lower_name.startswith("deepseek") or lower_name in {"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"}:
            provider = "deepseek"
            vendor_model = "deepseek-chat" if "flash" in lower_name or lower_name == "deepseek" else name
        elif lower_name.startswith(("gpt-", "o1", "o3", "o4", "text-embedding")):
            provider = "openai"
            vendor_model = name
        elif lower_name.startswith("claude"):
            provider = "claude"
            vendor_model = name
        elif lower_name.startswith("qwen"):
            provider = "qwen"
            vendor_model = name
        elif lower_name.startswith(("kimi", "moonshot")):
            provider = "moonshot"
            vendor_model = name
        elif lower_name.startswith("minimax"):
            provider = "minimax"
            vendor_model = name
        else:
            return ResponsesRoute(
                kind="invalid",
                reason=(
                    f"模型名 '{name}' 没有厂商前缀。Eden 网关只认 eden-* 档位，"
                    "或「厂商/型号」形式（例如 deepseek/deepseek-v4-flash）"
                ),
            )

    base_url, api_key, reason = resolve_chat_credentials(provider)
    if reason:
        return ResponsesRoute(kind="invalid", provider=provider.lower(), reason=reason)
    return ResponsesRoute(
        kind="byok",
        model=vendor_model,
        provider=provider.lower(),
        base_url=base_url,
        api_key=api_key,
    )


def build_upstream(route: ResponsesRoute):
    """The provider client for a resolved route."""
    if route.kind == "eden":
        from ahub.eden_gateway import get_eden_builtin_provider

        return get_eden_builtin_provider(route.provider)

    from ahub.providers.openai_provider import OpenAIProvider

    return OpenAIProvider(route.api_key or "", route.base_url or "")


# ---------------------------------------------------------------------------
# request: Responses body -> Chat-Completions call
# ---------------------------------------------------------------------------


def _part_text(part: Any) -> str:
    if isinstance(part, str):
        return part
    if not isinstance(part, dict):
        return ""
    text = part.get("text")
    return text if isinstance(text, str) else ""


def _message_parts(content: Any) -> Tuple[str, List[Dict[str, Any]]]:
    """(plain text, multimodal parts) for one Responses message's content."""
    if isinstance(content, str):
        return content, []
    if not isinstance(content, list):
        return "", []

    texts: List[str] = []
    parts: List[Dict[str, Any]] = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "input_image":
            url = part.get("image_url")
            if isinstance(url, str) and url:
                parts.append({"type": "image_url", "image_url": {"url": url}})
            continue
        text = _part_text(part)
        if text:
            texts.append(text)
    joined = "\n".join(texts)
    if parts:
        # Multimodal messages keep the parts-list form, which the OpenAI client
        # passes through unchanged (providers/openai_provider.py:_format_messages).
        return joined, [*parts, *([{"type": "text", "text": joined}] if joined else [])]
    return joined, []


def _tool_call_entry(call_id: str, name: str, arguments: str) -> Dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def _custom_argument_string(payload: Any) -> str:
    """Codex's custom tools carry one freeform string; wrap it for the upstream."""
    return json.dumps({_FREEFORM_ARG: payload}, ensure_ascii=False)


def _input_items(payload: Mapping[str, Any]) -> List[Any]:
    raw = payload.get("input")
    if isinstance(raw, str):
        return [raw] if raw else []
    if isinstance(raw, list):
        return raw
    return []


def responses_request_to_chat(
    payload: Mapping[str, Any], upstream_model: str, *, provider: str = ""
) -> ChatRequest:
    """Translate a Responses request body into a Chat-Completions call.

    Codex re-sends the whole conversation in `input` every turn, so the message
    list is rebuilt from scratch each time; there is no state to reconcile.
    """
    messages: List[ProviderMessage] = []
    prompt_chars = 0
    # A `reasoning` item describes the assistant turn that follows it, not a
    # turn of its own -- held here until that turn's message/tool-call message
    # is built, then attached as `reasoning_content` (see _attach_reasoning).
    pending_reasoning: Optional[str] = None

    instructions = payload.get("instructions")
    if isinstance(instructions, str) and instructions.strip():
        messages.append(ProviderMessage(role="system", content=instructions))
        prompt_chars += len(instructions)

    custom_tool_names = _custom_tool_names(payload.get("tools"))

    for item in _input_items(payload):
        if isinstance(item, str):
            messages.append(ProviderMessage(role="user", content=item))
            prompt_chars += len(item)
            continue
        if not isinstance(item, dict):
            continue

        item_type = item.get("type") or "message"
        if item_type == "message":
            content, parts = _message_parts(item.get("content"))
            role = (item.get("role") or "user").lower()
            if role == "developer":
                role = "system"
            if role not in ("system", "user", "assistant", "tool"):
                role = "user"
            body: Any = parts or content
            if not parts and not content:
                continue
            msg = ProviderMessage(role=role, content=body)
            if role == "assistant" and pending_reasoning:
                msg.reasoning_content = pending_reasoning
                pending_reasoning = None
            messages.append(msg)
            prompt_chars += len(content)
        elif item_type == "reasoning":
            summary = item.get("summary")
            texts = [
                text
                for part in (summary if isinstance(summary, list) else [])
                for text in [_part_text(part)]
                if text
            ]
            if texts:
                pending_reasoning = "\n".join(texts)
        elif item_type in ("function_call", "custom_tool_call", "tool_search_call", "local_shell_call"):
            name = str(item.get("name") or item_type)
            call_id = str(item.get("call_id") or item.get("id") or f"call_{uuid.uuid4().hex}")
            if item_type == "custom_tool_call":
                arguments = _custom_argument_string(item.get("input"))
            elif item_type == "tool_search_call":
                arguments = json.dumps(item.get("arguments") or {}, ensure_ascii=False)
            else:
                arguments = item.get("arguments")
                arguments = arguments if isinstance(arguments, str) else json.dumps(arguments or {}, ensure_ascii=False)
            prompt_chars += len(arguments)
            entry = _tool_call_entry(call_id, name, arguments)
            if messages and messages[-1].role == "assistant" and messages[-1].tool_calls:
                messages[-1].tool_calls.append(entry)
                if pending_reasoning and not messages[-1].reasoning_content:
                    messages[-1].reasoning_content = pending_reasoning
                    pending_reasoning = None
            else:
                msg = ProviderMessage(role="assistant", content=None, tool_calls=[entry])
                if pending_reasoning:
                    msg.reasoning_content = pending_reasoning
                    pending_reasoning = None
                messages.append(msg)
        elif item_type in ("function_call_output", "custom_tool_call_output"):
            call_id = str(item.get("call_id") or "")
            output = item.get("output")
            if not isinstance(output, str):
                output = json.dumps(output, ensure_ascii=False)
            prompt_chars += len(output)
            messages.append(
                ProviderMessage(role="tool", content=output, tool_call_id=call_id)
            )
        elif item_type in _DROPPED_ITEM_TYPES:
            continue
        else:
            print(
                f"[LocalModelGateway] dropping unsupported input item '{item_type}'",
                flush=True,
            )

    chat = ChatRequest(model=upstream_model, messages=messages, prompt_chars=prompt_chars)
    chat.tools = _chat_tools(payload.get("tools"))
    chat.custom_tool_names = custom_tool_names

    tool_choice = payload.get("tool_choice")
    if tool_choice is not None:
        chat.tool_choice = tool_choice
    elif chat.tools:
        chat.tool_choice = "auto"

    max_tokens = payload.get("max_output_tokens")
    if isinstance(max_tokens, int) and max_tokens > 0:
        chat.max_tokens = max_tokens

    parallel = payload.get("parallel_tool_calls")
    if isinstance(parallel, bool):
        chat.parallel_tool_calls = parallel

    # Only OpenAI and its aggregator take this field; a vendor 400 on an unknown
    # parameter would fail the turn for no reason.
    reasoning = payload.get("reasoning")
    if provider in ("openai", "openrouter") and isinstance(reasoning, dict):
        effort = reasoning.get("effort")
        if isinstance(effort, str) and effort:
            chat.reasoning_effort = effort

    return chat


def _custom_tool_names(tools: Any) -> Set[str]:
    names: Set[str] = set()
    if not isinstance(tools, list):
        return names
    for tool in tools:
        if isinstance(tool, dict) and tool.get("type") == "custom" and tool.get("name"):
            names.add(str(tool["name"]))
    return names


def _chat_tools(tools: Any) -> Optional[List[Dict[str, Any]]]:
    """Responses tools (flat) -> Chat-Completions tools (nested under `function`)."""
    if not isinstance(tools, list):
        return None
    translated: List[Dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        kind = tool.get("type")
        name = tool.get("name")
        if kind == "function" and name:
            function: Dict[str, Any] = {
                "name": str(name),
                "description": tool.get("description") or "",
                "parameters": tool.get("parameters") or {"type": "object", "properties": {}},
            }
            if "strict" in tool:
                function["strict"] = tool["strict"]
            translated.append({"type": "function", "function": function})
        elif kind == "custom" and name:
            translated.append({"type": "function", "function": _custom_tool_function(tool)})
        else:
            print(
                f"[LocalModelGateway] dropping unsupported tool '{kind}' ({name})",
                flush=True,
            )
    return translated or None


def _custom_tool_function(tool: Mapping[str, Any]) -> Dict[str, Any]:
    """A custom tool advertised to the upstream as one freeform-string argument.

    Codex's custom tools (e.g. `apply_patch`) take a raw string, which is what
    the grammar/format field describes. Chat Completions has no such shape, so
    the closest faithful equivalent is a function taking that string -- the
    result then round-trips as a plain tool message.
    """
    fmt = tool.get("format")
    schema: Any = None
    if isinstance(fmt, dict):
        if fmt.get("type") == "json_schema":
            schema = fmt.get("schema")
        elif isinstance(fmt.get("schema"), dict):
            schema = fmt["schema"]
    if not isinstance(schema, dict):
        schema = {
            "type": "object",
            "properties": {
                _FREEFORM_ARG: {
                    "type": "string",
                    "description": (tool.get("description") or "Freeform tool input"),
                }
            },
            "required": [_FREEFORM_ARG],
            "additionalProperties": False,
        }
    return {
        "name": str(tool.get("name")),
        "description": tool.get("description") or "",
        "parameters": schema,
    }


def chat_kwargs(chat: ChatRequest) -> Dict[str, Any]:
    """The extra keyword arguments for `OpenAIProvider.stream`."""
    kwargs: Dict[str, Any] = {}
    if chat.tools:
        kwargs["tools"] = chat.tools
    if chat.tool_choice is not None:
        kwargs["tool_choice"] = chat.tool_choice
    if chat.max_tokens is not None:
        kwargs["max_tokens"] = chat.max_tokens
    if chat.parallel_tool_calls is not None:
        kwargs["parallel_tool_calls"] = chat.parallel_tool_calls
    if chat.reasoning_effort:
        kwargs["reasoning_effort"] = chat.reasoning_effort
    return kwargs


def route_extra_body(route: ResponsesRoute) -> Dict[str, Any]:
    """Eden pins DeepSeek's thinking mode per tier; a BYOK vendor is left alone.

    A BYOK route is not scoped to one vendor's `extra_body` shape, so this only
    ever touches Eden's own backend. DeepSeek's requirement that a thinking
    turn's `reasoning_content` be echoed back on the next request is satisfied
    by the Responses->Chat translation itself (see the `reasoning` item handling
    in `responses_request_to_chat`), which carries that text forward instead of
    dropping it -- so a BYOK DeepSeek route needs no special-casing here.
    """
    if route.kind == "eden":
        from ahub.eden_gateway import eden_thinking_extra_body

        return eden_thinking_extra_body(route.provider)
    return {}


# ---------------------------------------------------------------------------
# response: Chat-Completions stream -> Responses SSE
# ---------------------------------------------------------------------------


def sse_frame(event: str, payload: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


# The Responses translator below predates the Anthropic one and reads better with
# the short name; both name the same frame.
_sse = sse_frame


def _responses_usage(usage: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    usage = usage or {}
    prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    completion = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    cached = int(((usage.get("prompt_tokens_details") or {}) or {}).get("cached_tokens") or 0)
    reasoning = int(((usage.get("completion_tokens_details") or {}) or {}).get("reasoning_tokens") or 0)
    return {
        "input_tokens": prompt,
        "input_tokens_details": {"cached_tokens": cached},
        "output_tokens": completion,
        "output_tokens_details": {"reasoning_tokens": reasoning},
        "total_tokens": int(usage.get("total_tokens") or (prompt + completion)),
    }


def _custom_tool_input(arguments: str) -> str:
    try:
        parsed = json.loads(arguments)
    except Exception:
        return arguments
    if isinstance(parsed, dict) and _FREEFORM_ARG in parsed:
        value = parsed[_FREEFORM_ARG]
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return arguments


async def chat_stream_to_responses_sse(
    events: AsyncGenerator[CompletionEvent, None],
    *,
    model: str,
    response_id: str,
    custom_tool_names: Optional[Set[str]] = None,
    accounting: Optional[TurnAccounting] = None,
) -> AsyncGenerator[str, None]:
    """Translate a provider's chat deltas into a Responses event stream.

    Complete items ride on `response.output_item.added`/`.done`, not on the
    delta events: those are the two shapes the Codex parser is known to accept,
    so an unrecognised delta name degrades to non-incremental delivery instead
    of losing the answer.
    """
    custom_tool_names = custom_tool_names or set()
    accounting = accounting if accounting is not None else TurnAccounting()

    created = False
    output_index = 0
    text: List[str] = []
    reasoning: List[str] = []
    tool_calls: List[Dict[str, Any]] = []
    output_items: List[Dict[str, Any]] = []

    text_item_id: Optional[str] = None
    reasoning_item_id: Optional[str] = None
    text_open = False
    reasoning_open = False
    failure: Optional[str] = None

    def created_event() -> str:
        return _sse(
            "response.created",
            {
                "type": "response.created",
                "response": {
                    "id": response_id,
                    "object": "response",
                    "created_at": int(time.time()),
                    "status": "in_progress",
                    "model": model,
                    "output": [],
                },
            },
        )

    def close_reasoning() -> List[str]:
        nonlocal reasoning_open, output_index
        full = "".join(reasoning)
        item = {
            "id": reasoning_item_id,
            "type": "reasoning",
            "summary": [{"type": "summary_text", "text": full}],
        }
        output_items.append(item)
        chunks = [
            _sse(
                "response.reasoning_summary_text.done",
                {"type": "response.reasoning_summary_text.done", "item_id": reasoning_item_id,
                 "summary_index": 0, "text": full},
            ),
            _sse(
                "response.reasoning_summary_part.done",
                {"type": "response.reasoning_summary_part.done", "item_id": reasoning_item_id,
                 "summary_index": 0, "part": {"type": "summary_text", "text": full}},
            ),
            _sse(
                "response.output_item.done",
                {"type": "response.output_item.done", "output_index": output_index, "item": item},
            ),
        ]
        output_index += 1
        reasoning_open = False
        return chunks

    def close_text(status: str) -> List[str]:
        nonlocal text_open, output_index
        full = "".join(text)
        item = {
            "id": text_item_id,
            "type": "message",
            "role": "assistant",
            "status": status,
            "content": [{"type": "output_text", "text": full, "annotations": []}],
        }
        output_items.append(item)
        chunks = [
            _sse(
                "response.output_text.done",
                {"type": "response.output_text.done", "item_id": text_item_id,
                 "output_index": output_index, "content_index": 0, "text": full},
            ),
            _sse(
                "response.content_part.done",
                {"type": "response.content_part.done", "item_id": text_item_id,
                 "output_index": output_index,
                 "part": {"type": "output_text", "text": full, "annotations": []}},
            ),
            _sse(
                "response.output_item.done",
                {"type": "response.output_item.done", "output_index": output_index, "item": item},
            ),
        ]
        output_index += 1
        text_open = False
        return chunks

    try:
        async for event in events:
            if event.type == "thinking_delta":
                accounting.streamed_chars += len(event.content)
                if not created:
                    yield created_event()
                    created = True
                if not reasoning_open:
                    reasoning_item_id = f"rs_{uuid.uuid4().hex}"
                    reasoning_open = True
                    yield _sse(
                        "response.output_item.added",
                        {"type": "response.output_item.added", "output_index": output_index,
                         "item": {"id": reasoning_item_id, "type": "reasoning", "summary": []}},
                    )
                    yield _sse(
                        "response.reasoning_summary_part.added",
                        {"type": "response.reasoning_summary_part.added", "item_id": reasoning_item_id,
                         "summary_index": 0, "part": {"type": "summary_text", "text": ""}},
                    )
                reasoning.append(event.content)
                yield _sse(
                    "response.reasoning_summary_text.delta",
                    {"type": "response.reasoning_summary_text.delta", "item_id": reasoning_item_id,
                     "summary_index": 0, "delta": event.content},
                )
            elif event.type == "text_delta":
                accounting.streamed_chars += len(event.content)
                if not created:
                    yield created_event()
                    created = True
                for chunk in close_reasoning() if reasoning_open else []:
                    yield chunk
                if not text_open:
                    text_item_id = f"msg_{uuid.uuid4().hex}"
                    text_open = True
                    yield _sse(
                        "response.output_item.added",
                        {"type": "response.output_item.added", "output_index": output_index,
                         "item": {"id": text_item_id, "type": "message", "role": "assistant",
                                  "status": "in_progress", "content": []}},
                    )
                    yield _sse(
                        "response.content_part.added",
                        {"type": "response.content_part.added", "item_id": text_item_id,
                         "output_index": output_index, "content_index": 0,
                         "part": {"type": "output_text", "text": ""}},
                    )
                text.append(event.content)
                yield _sse(
                    "response.output_text.delta",
                    {"type": "response.output_text.delta", "item_id": text_item_id,
                     "output_index": output_index, "content_index": 0, "delta": event.content},
                )
            elif event.type == "tool_call" and event.tool_call:
                tool_calls.append(event.tool_call)
                accounting.streamed_chars += len(
                    ((event.tool_call.get("function") or {}).get("arguments") or "")
                )
            elif event.type == "done":
                accounting.usage = event.usage
            elif event.type == "error":
                failure = event.error or "上游返回了错误"
    except Exception as exc:  # upstream died mid-stream
        failure = str(exc)

    status = "incomplete" if failure else "completed"
    for chunk in close_reasoning() if reasoning_open else []:
        yield chunk
    for chunk in close_text(status) if text_open else []:
        yield chunk

    for call in tool_calls:
        function = call.get("function") or {}
        name = str(function.get("name") or "")
        arguments = function.get("arguments") or ""
        call_id = str(call.get("id") or f"call_{uuid.uuid4().hex}")
        is_custom = name in custom_tool_names
        if is_custom:
            item = {
                "id": f"ctc_{uuid.uuid4().hex}",
                "type": "custom_tool_call",
                "status": status,
                "call_id": call_id,
                "name": name,
                "input": _custom_tool_input(arguments),
            }
            delta_event, done_event, field_name = (
                "response.custom_tool_call_input.delta",
                "response.custom_tool_call_input.done",
                "input",
            )
        else:
            item = {
                "id": f"fc_{uuid.uuid4().hex}",
                "type": "function_call",
                "status": status,
                "call_id": call_id,
                "name": name,
                "arguments": arguments,
            }
            delta_event, done_event, field_name = (
                "response.function_call_arguments.delta",
                "response.function_call_arguments.done",
                "arguments",
            )
        opened = dict(item)
        opened["status"] = "in_progress"
        opened[field_name] = ""
        yield _sse(
            "response.output_item.added",
            {"type": "response.output_item.added", "output_index": output_index, "item": opened},
        )
        payload = {"item_id": item["id"], "output_index": output_index}
        yield _sse(delta_event, {**payload, "delta": item[field_name]})
        yield _sse(done_event, {**payload, field_name: item[field_name]})
        yield _sse(
            "response.output_item.done",
            {"type": "response.output_item.done", "output_index": output_index, "item": item},
        )
        output_items.append(item)
        output_index += 1

    if failure:
        # Never a `completed` after a `failed`: Codex reads the terminal event
        # to decide whether the turn produced anything.
        yield _sse(
            "response.failed",
            {
                "type": "response.failed",
                "response": {
                    "id": response_id,
                    "object": "response",
                    "status": "failed",
                    "model": model,
                    "output": output_items,
                    "error": {"code": "upstream_error", "message": str(failure)[:600]},
                },
            },
        )
        return

    if not created:
        yield created_event()
    yield _sse(
        "response.completed",
        {
            "type": "response.completed",
            "response": {
                "id": response_id,
                "object": "response",
                "created_at": int(time.time()),
                "status": "completed",
                "model": model,
                "output": output_items,
                "usage": _responses_usage(accounting.usage),
            },
        },
    )


async def failed_sse(message: str, *, model: str, response_id: str) -> AsyncGenerator[str, None]:
    """A refusal that never reached upstream, said in the protocol Codex reads.

    Delivered as a stream (HTTP 200) rather than a status code: a non-200 is
    reported by Codex as a transport error, which would swallow Eden's own
    wording -- the recharge prompt being the one that matters most.
    """
    yield _sse(
        "response.failed",
        {
            "type": "response.failed",
            "response": {
                "id": response_id,
                "object": "response",
                "status": "failed",
                "model": model,
                "output": [],
                "error": {"code": "eden_gateway_refused", "message": message},
            },
        },
    )


# ---------------------------------------------------------------------------
# billing
# ---------------------------------------------------------------------------


def idempotency_key(payer: str, request_id: str, body: Mapping[str, Any]) -> str:
    """A key that survives transport retries without merging distinct turns.

    Shared by every protocol this gateway answers, so the prefix names the
    gateway rather than one of its callers.
    """
    blob = json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
    return f"gateway:{payer}:{request_id}:{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:16]}"


def eden_billing_enabled() -> bool:
    """Whether this install meters Eden-tier spend at all."""
    from ahub.billing import billing

    return bool(getattr(billing, "enabled", False))


async def check_eden_balance(payer: str, tier: str) -> Optional[str]:
    """A refusal message when the wallet cannot start this call, else None.

    A hub that cannot be read is not a wallet that is empty: ``None`` means the
    balance is unknown, so the call proceeds rather than reporting an outage as
    a shortfall.
    """
    from ahub.eden_gateway import (
        eden_balance_for,
        eden_credential_refused,
        eden_min_tokens_for,
        eden_model_call_refused_notice,
        eden_token_exhausted_notice,
    )

    balance = await eden_balance_for(payer)
    if balance is None and eden_credential_refused():
        return await eden_model_call_refused_notice()

    min_needed = eden_min_tokens_for(tier)
    if balance is not None and balance < min_needed:
        return eden_token_exhausted_notice(balance=balance, min_needed=min_needed)
    return None


async def meter_codex_turn(
    *,
    payer: str,
    tier: str,
    accounting: TurnAccounting,
    agent_name: Optional[str],
    idempotency: str,
) -> None:
    """Charge the wallet for one Eden-tier turn. Never raises, never blocks a reply."""
    from ahub.billing import billing, estimate_tokens_from_text

    if not billing.enabled:
        return
    try:
        usage = dict(accounting.usage or {})
        if not usage.get("prompt_tokens") and not usage.get("completion_tokens"):
            usage["prompt_tokens"] = estimate_tokens_from_text(accounting.prompt_chars)
            usage["completion_tokens"] = estimate_tokens_from_text(accounting.streamed_chars)
            print(
                f"[LocalModelGateway] upstream reported no usage; estimated "
                f"prompt={usage['prompt_tokens']} completion={usage['completion_tokens']} "
                f"from {accounting.prompt_chars}/{accounting.streamed_chars} chars",
                flush=True,
            )
        await billing.meter_llm(
            user_id=payer,
            model=tier,
            usage=usage,
            agent_name=agent_name,
            idempotency_key=idempotency,
        )
    except Exception as exc:
        print(f"[LocalModelGateway] Token metering skipped: {exc}", flush=True)


# ---------------------------------------------------------------------------
# chat completions (the CLI-side surface for agents that speak OpenAI natively)
# ---------------------------------------------------------------------------


def chat_request_messages(payload: Mapping[str, Any]) -> Tuple[List[ProviderMessage], int]:
    """A Chat-Completions request's messages, plus their character count.

    Pass-through by design: this surface exists for CLIs (Qwen Code) that already
    speak Chat Completions, so there is no shape to translate -- only the route
    (which vendor, whose key) is Eden's business.
    """
    messages: List[ProviderMessage] = []
    chars = 0
    raw = payload.get("messages")
    if not isinstance(raw, list):
        return messages, chars
    for item in raw:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if isinstance(content, str):
            chars += len(content)
        elif isinstance(content, list):
            chars += sum(len(_part_text(part)) for part in content)
        messages.append(ProviderMessage(
            role=str(item.get("role") or "user"),
            content=content,
            name=item.get("name"),
            tool_calls=item.get("tool_calls"),
            tool_call_id=item.get("tool_call_id"),
        ))
    return messages, chars


def _chat_data(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def chat_stream_chunks(
    events: AsyncGenerator[CompletionEvent, None],
    *,
    model: str,
    completion_id: str,
    accounting: Optional[TurnAccounting] = None,
) -> AsyncGenerator[str, None]:
    """Provider deltas as Chat-Completions SSE chunks, ending with [DONE]."""
    accounting = accounting if accounting is not None else TurnAccounting()
    base = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
    }

    def chunk(delta: Dict[str, Any], finish: Optional[str] = None) -> str:
        return _chat_data({**base, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

    yield chunk({"role": "assistant"})
    tool_calls: List[Dict[str, Any]] = []
    try:
        async for event in events:
            if event.type == "text_delta":
                accounting.streamed_chars += len(event.content)
                yield chunk({"content": event.content})
            elif event.type == "thinking_delta":
                accounting.streamed_chars += len(event.content)
                yield chunk({"reasoning_content": event.content})
            elif event.type == "tool_call" and event.tool_call:
                tool_calls.append(event.tool_call)
            elif event.type == "done":
                accounting.usage = event.usage
            elif event.type == "error":
                yield _chat_data({"error": {"message": event.error or "上游返回了错误"}})
                return
    except Exception as exc:
        yield _chat_data({"error": {"message": str(exc)[:600]}})
        return

    if tool_calls:
        # The provider accumulates calls and emits them whole at the end; one
        # chunk carrying all of them is the faithful rendering of that.
        deltas = []
        for index, call in enumerate(tool_calls):
            function = call.get("function") or {}
            deltas.append({
                "index": index,
                "id": call.get("id") or f"call_{uuid.uuid4().hex}",
                "type": "function",
                "function": {
                    "name": function.get("name"),
                    "arguments": function.get("arguments") or "",
                },
            })
        yield chunk({"tool_calls": deltas})

    final = {**base, "choices": [{
        "index": 0,
        "delta": {},
        "finish_reason": "tool_calls" if tool_calls else "stop",
    }]}
    if accounting.usage:
        final["usage"] = accounting.usage
    yield _chat_data(final)
    yield "data: [DONE]\n\n"


def chat_completion_json(
    content: str,
    *,
    model: str,
    completion_id: str,
    usage: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """A non-streaming Chat-Completions body."""
    return {
        "id": completion_id,
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": content},
            "finish_reason": "stop",
        }],
        "usage": dict(usage or {}),
    }
