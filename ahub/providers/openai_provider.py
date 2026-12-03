from typing import List, Dict, Any, Optional, AsyncGenerator
from openai import AsyncOpenAI
import json
import os
import re
import time
import httpx
from .base import BaseProvider, ProviderMessage, CompletionEvent
from ahub.local_log import log_model_call
from ahub.network_policy import trust_environment_proxy

# OpenAI requires the message `name` field to match ^[a-zA-Z0-9_-]+$.
# Non-ASCII speaker names (e.g. Chinese agent names) otherwise trigger a 400.
_NAME_INVALID_RE = re.compile(r'[^a-zA-Z0-9_-]')


def _sanitize_name(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    cleaned = _NAME_INVALID_RE.sub('_', name).strip('_')
    return cleaned or None

class OpenAIProvider(BaseProvider):
    """
    Provider for OpenAI-compatible APIs.
    """
    def __init__(self, api_key: str, base_url: str):
        # Domestic and local endpoints should bypass environment proxies (HTTP_PROXY/HTTPS_PROXY)
        # to prevent connection errors when a user turns off their VPN proxy client.
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=120.0,
            http_client=httpx.AsyncClient(
                trust_env=trust_environment_proxy(base_url)
            )
        )

    def _format_messages(self, messages: List[ProviderMessage]) -> List[Dict[str, Any]]:
        formatted = []
        for m in messages:
            msg = {"role": m.role, "content": m.content}
            if m.tool_calls:
                msg["tool_calls"] = m.tool_calls
            if m.tool_call_id:
                msg["tool_call_id"] = m.tool_call_id
            if m.reasoning_content:
                msg["reasoning_content"] = m.reasoning_content
            if m.name:
                safe_name = _sanitize_name(m.name)
                if safe_name:
                    msg["name"] = safe_name
            formatted.append(msg)
        return formatted

    async def chat_with_usage(
        self,
        model: str,
        messages: List[ProviderMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        **kwargs,
    ) -> tuple[Any, Optional[Dict[str, Any]]]:
        """Same call as `chat`, but also hands back the usage record.

        `chat` drops it on the floor, so any caller that has to meter Token spend
        (background jobs like Tree distillation) would otherwise bill zero.
        """
        formatted_messages = self._format_messages(messages)

        params = {
            "model": model,
            "messages": formatted_messages,
            **kwargs
        }
        # This method always reads `response.choices[0].message` below, never a
        # stream — but when a caller omits `stream`, the SDK drops the key from
        # the outgoing body entirely rather than sending `false`. Eden's own
        # cloud gateway then defaults a stream-less body to streaming mode, so
        # the response we get back doesn't match what we're about to parse.
        # Explicit beats implicit here.
        params.setdefault("stream", False)
        if tools:
            params["tools"] = tools

        started = time.monotonic()
        try:
            response = await self.client.chat.completions.create(**params)
        except Exception as exc:
            log_model_call(
                model,
                messages,
                tools=tools,
                outcome=f"error:{type(exc).__name__}",
                elapsed=time.monotonic() - started,
            )
            raise
        elapsed = time.monotonic() - started

        if not getattr(response, "choices", None):
            # openai SDK's default (non-strict) response parsing: a 2xx with a
            # non-JSON Content-Type (a gateway's plain-text/HTML error page
            # during a rate limit or timeout, still served as 200) comes back
            # as a bare string instead of a ChatCompletion. Flag it with
            # status_code so callers treat it as "upstream rejected this
            # call", not "model answered badly" — the latter gets retried
            # with the same prompt, paying for the same rejection twice.
            log_model_call(
                model,
                messages,
                tools=tools,
                outcome="error:invalid_response",
                elapsed=elapsed,
            )
            err = RuntimeError(
                f"上游没有返回合法的 ChatCompletion（实际类型 {type(response).__name__}）: "
                f"{str(response)[:200]!r}"
            )
            err.status_code = 502
            raise err

        usage = getattr(response, "usage", None)
        if usage is not None and hasattr(usage, "model_dump"):
            usage = usage.model_dump()
        elif usage is not None and not isinstance(usage, dict):
            usage = dict(usage)
        log_model_call(
            model, messages, tools=tools, outcome="ok", elapsed=elapsed, usage=usage
        )
        return response.choices[0].message, usage

    async def chat(self,
                   model: str,
                   messages: List[ProviderMessage],
                   tools: Optional[List[Dict[str, Any]]] = None,
                   **kwargs) -> Dict[str, Any]:
        message, _usage = await self.chat_with_usage(
            model, messages, tools=tools, **kwargs
        )
        return message

    async def stream(self, 
                     model: str, 
                     messages: List[ProviderMessage], 
                     tools: Optional[List[Dict[str, Any]]] = None,
                     **kwargs) -> AsyncGenerator[CompletionEvent, None]:
        formatted_messages = self._format_messages(messages)
        
        params = {
            "model": model,
            "messages": formatted_messages,
            "stream": True,
            **kwargs
        }
        if tools:
            params["tools"] = tools
        # Ask OpenAI-compatible backends to emit a final usage chunk so we can
        # meter Token spend. Some proxies ignore this and never send usage —
        # billing handles a missing usage gracefully. Don't override a caller's
        # own stream_options.
        params.setdefault("stream_options", {"include_usage": True})

        started = time.monotonic()
        try:
            stream = await self.client.chat.completions.create(**params)
        except Exception as exc:
            log_model_call(
                model,
                messages,
                tools=tools,
                outcome=f"error:{type(exc).__name__}",
                elapsed=time.monotonic() - started,
            )
            raise
        # Logged once, on acceptance, not on completion: the call is paid for the
        # moment the upstream takes it, a caller may abandon the stream halfway,
        # and a loop shows up in the request rate rather than in the reply. The
        # token counts for Eden models come from the gateway's own side.
        log_model_call(
            model, messages, tools=tools, outcome="ok", elapsed=time.monotonic() - started
        )

        tool_calls_dict = {}
        usage = None
        finish_reason = None

        async for chunk in stream:
            # The usage chunk (when include_usage is honored) arrives last and
            # often carries an empty choices list, so read usage before skipping.
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = chunk_usage.model_dump() if hasattr(chunk_usage, "model_dump") else dict(chunk_usage)

            if not chunk.choices:
                continue

            if chunk.choices[0].finish_reason:
                finish_reason = chunk.choices[0].finish_reason

            delta = chunk.choices[0].delta
            
            # Handle text
            if hasattr(delta, "content") and delta.content:
                yield CompletionEvent(type="text_delta", content=delta.content)
            
            # Handle reasoning/thinking
            if hasattr(delta, "reasoning_content") and delta.reasoning_content:
                yield CompletionEvent(type="thinking_delta", content=delta.reasoning_content)
                
            # Handle tool calls deltas
            if hasattr(delta, "tool_calls") and delta.tool_calls:
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in tool_calls_dict:
                        tool_calls_dict[idx] = {
                            "id": tc_delta.id,
                            "type": "function",
                            "function": {
                                "name": tc_delta.function.name if tc_delta.function and tc_delta.function.name else None,
                                "arguments": ""
                            }
                        }
                    
                    if tc_delta.function and tc_delta.function.arguments:
                        tool_calls_dict[idx]["function"]["arguments"] += tc_delta.function.arguments
                    
                    if tc_delta.id:
                        tool_calls_dict[idx]["id"] = tc_delta.id
                    if tc_delta.function and tc_delta.function.name:
                        tool_calls_dict[idx]["function"]["name"] = tc_delta.function.name

        # Yield accumulated tool calls
        for tc in tool_calls_dict.values():
            yield CompletionEvent(type="tool_call", tool_call=tc)

        yield CompletionEvent(type="done", usage=usage, finish_reason=finish_reason)
