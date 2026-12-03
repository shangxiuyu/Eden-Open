"""HTTP surface for the local model gateway (`ahub.local_model_gateway`).

Codex reads its provider from ``~/.codex/config.toml``, so the only way to drive
it from a vendor that serves Chat Completions is to answer it in its own
protocol *somewhere*. That somewhere is this backend: ``apply_codex`` points
Codex at ``/api/local-model-gateway/v1``.

Local-only by construction. These routes relay the user's own vendor keys (and
Eden's official ones), so they are refused in hosted mode and, when this process
is bound to a routable address, to non-loopback peers.
"""

from __future__ import annotations

import json
import os
from typing import Any, AsyncGenerator, Dict, Optional, Tuple
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ahub.local_anthropic_gateway import (
    anthropic_error,
    anthropic_message_json,
    anthropic_request_to_chat,
    anthropic_sampling_kwargs,
    chat_stream_to_anthropic_sse,
)
from ahub.local_model_gateway import (
    TurnAccounting,
    build_upstream,
    chat_completion_json,
    chat_kwargs,
    chat_request_messages,
    chat_stream_chunks,
    chat_stream_to_responses_sse,
    check_eden_balance,
    eden_billing_enabled,
    failed_sse,
    idempotency_key,
    meter_codex_turn,
    resolve_route,
    responses_request_to_chat,
    route_extra_body,
    sse_frame,
)
from ahub.security import CapabilityDenied, require_capability

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


def _client_is_local(request: Request) -> bool:
    """Whether this request could have come from another machine.

    A loopback bind already guarantees it, and the ASGI test client has no peer
    address at all -- so only a routable bind has anything to check.
    """
    bind_host = (os.environ.get("AHUB_BIND_HOST") or "").strip().lower()
    if bind_host in _LOOPBACK_HOSTS or not bind_host:
        return True
    peer = request.client.host if request.client else None
    if not peer:
        return True
    peer = peer.lower()
    return peer in _LOOPBACK_HOSTS or peer.startswith("127.")


def _require_local_gateway(request: Request) -> None:
    try:
        require_capability("local_process")
    except CapabilityDenied as exc:
        raise HTTPException(
            status_code=403,
            detail="This endpoint is available only in local mode",
        ) from exc
    if not _client_is_local(request):
        raise HTTPException(
            status_code=403,
            detail="This endpoint is available only to local clients",
        )


async def _payer_for(request: Request) -> Tuple[str, Optional[str]]:
    """(wallet owner, agent label) for this request.

    Resolved in the handler, never inside the stream: the auth middleware resets
    the principal context before a ``StreamingResponse`` body is iterated, so
    anything read from the request there would come back empty.
    """
    from ahub.persistence import db_manager
    from ahub.principal import LOCAL_TENANT_ID

    agent_id = (request.headers.get("x-eden-agent-id") or "").strip() or None
    if agent_id:
        try:
            owner = await db_manager.get_agent_owner(agent_id)
            if owner:
                return owner, agent_id
        except Exception as exc:
            print(f"[LocalModelGateway] agent owner lookup failed: {exc}", flush=True)
    try:
        owner = await db_manager.get_platform_owner_id()
        if owner:
            return owner, agent_id
    except Exception as exc:
        print(f"[LocalModelGateway] platform owner lookup failed: {exc}", flush=True)
    return LOCAL_TENANT_ID, agent_id


async def _json_body(request: Request) -> Dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sse(stream: AsyncGenerator[str, None]) -> StreamingResponse:
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={
            "cache-control": "no-cache",
            "x-accel-buffering": "no",
            "connection": "keep-alive",
        },
    )


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/local-model-gateway/v1/models")
    async def models(request: Request):
        """Codex probes this on startup; the gateway owns no catalog of its own."""
        _require_local_gateway(request)
        return JSONResponse({"object": "list", "data": []})

    @router.post("/api/local-model-gateway/v1/responses")
    async def responses(request: Request):
        _require_local_gateway(request)
        payload = await _json_body(request)
        model = str(payload.get("model") or "")
        response_id = f"resp_{uuid4().hex}"

        route = resolve_route(model)
        if route.kind == "invalid":
            # Answered as a stream so Codex shows Eden's own wording instead of
            # a transport error -- the recharge prompt is the one that matters.
            return _sse(failed_sse(route.reason or "无法路由该模型", model=model, response_id=response_id))

        payer, agent_name = None, None
        # The hub balance gates every wallet-billed turn regardless of the
        # local ledger's own metering switch; a bring-your-own-key turn
        # touches no ledger and needs no owner.
        should_check = route.bills_wallet
        should_meter = route.bills_wallet and eden_billing_enabled()
        if should_check:
            payer, agent_name = await _payer_for(request)
            refusal = await check_eden_balance(payer, route.provider)
            if refusal:
                return _sse(failed_sse(refusal, model=model, response_id=response_id))

        chat = responses_request_to_chat(payload, route.model, provider=route.provider)
        accounting = TurnAccounting(prompt_chars=chat.prompt_chars)
        kwargs = chat_kwargs(chat)
        extra_body = route_extra_body(route)
        if extra_body:
            kwargs["extra_body"] = extra_body
        request_id = (request.headers.get("x-client-request-id") or "").strip() or response_id
        metering_key = idempotency_key(payer, request_id, payload)

        async def body() -> AsyncGenerator[str, None]:
            try:
                try:
                    events = build_upstream(route).stream(
                        model=chat.model, messages=chat.messages, **kwargs
                    )
                except Exception as exc:
                    # Building the client or starting the call can fail before a
                    # single event exists; the caller still deserves an answer.
                    async for chunk in failed_sse(
                        f"无法连接上游厂商：{exc}", model=chat.model, response_id=response_id
                    ):
                        yield chunk
                    return
                async for chunk in chat_stream_to_responses_sse(
                    events,
                    model=chat.model,
                    response_id=response_id,
                    custom_tool_names=chat.custom_tool_names,
                    accounting=accounting,
                ):
                    yield chunk
            finally:
                # Also runs when the client hangs up mid-reply: what was produced
                # is what gets charged.
                if should_meter:
                    await meter_codex_turn(
                        payer=payer,
                        tier=route.provider,
                        accounting=accounting,
                        agent_name=agent_name,
                        idempotency=metering_key,
                    )

        return _sse(body())

    @router.post("/api/local-model-gateway/v1/responses/compact")
    async def compact(request: Request):
        """Codex asks the provider to summarise a long thread.

        The item shape here is inferred from Codex's own vocabulary, not
        observed. If it does not satisfy the CLI, the honest fallback is to 404
        and let Codex use its in-process compactor -- the live test decides.
        """
        _require_local_gateway(request)
        payload = await _json_body(request)
        model = str(payload.get("model") or "")
        route = resolve_route(model)
        if route.kind == "invalid":
            raise HTTPException(status_code=404, detail=route.reason or "无法路由该模型")

        should_check = route.bills_wallet
        should_meter = route.bills_wallet and eden_billing_enabled()
        payer = None
        if should_check:
            payer, _agent_name = await _payer_for(request)
            refusal = await check_eden_balance(payer, route.provider)
            if refusal:
                raise HTTPException(status_code=402, detail=refusal)

        chat = responses_request_to_chat(payload, route.model, provider=route.provider)
        kwargs = chat_kwargs(chat)
        extra_body = route_extra_body(route)
        if extra_body:
            kwargs["extra_body"] = extra_body

        try:
            message, usage = await build_upstream(route).chat_with_usage(
                model=chat.model, messages=chat.messages, **kwargs
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"压缩请求失败：{exc}") from exc

        summary = getattr(message, "content", None) or ""
        if should_meter:
            await meter_codex_turn(
                payer=payer,
                tier=route.provider,
                accounting=TurnAccounting(usage=usage, prompt_chars=chat.prompt_chars,
                                          streamed_chars=len(str(summary))),
                agent_name=None,
                idempotency=idempotency_key(payer, f"compact-{uuid4().hex}", payload),
            )
        return JSONResponse({
            "id": f"resp_{uuid4().hex}",
            "object": "response",
            "status": "completed",
            "model": chat.model,
            "output": [{
                "type": "compaction",
                "id": f"cmp_{uuid4().hex}",
                "encrypted_content": summary,
            }],
            "usage": usage or {},
        })

    @router.post("/api/local-model-gateway/v1/chat/completions")
    async def chat_completions(request: Request):
        """The same routing, for a CLI that already speaks Chat Completions.

        Qwen Code reads `auth.baseUrl` from ~/.qwen/settings.json, which pointed
        at an address this backend never served. Eden's tiers are written to it
        as a tier name, so the route resolution is identical to Codex's.
        """
        _require_local_gateway(request)
        payload = await _json_body(request)
        model = str(payload.get("model") or "")
        completion_id = f"chatcmpl_{uuid4().hex}"

        route = resolve_route(model)
        if route.kind == "invalid":
            return JSONResponse(
                {"error": {"message": route.reason or "无法路由该模型", "type": "eden_gateway_refused"}},
                status_code=400,
            )

        should_check = route.bills_wallet
        should_meter = route.bills_wallet and eden_billing_enabled()
        payer = agent_name = None
        if should_check:
            payer, agent_name = await _payer_for(request)
            refusal = await check_eden_balance(payer, route.provider)
            if refusal:
                return JSONResponse(
                    {"error": {"message": refusal, "type": "eden_token_exhausted"}},
                    status_code=402,
                )

        messages, prompt_chars = chat_request_messages(payload)
        accounting = TurnAccounting(prompt_chars=prompt_chars)
        kwargs: Dict[str, Any] = {}
        if payload.get("tools"):
            kwargs["tools"] = payload["tools"]
        if payload.get("tool_choice") is not None:
            kwargs["tool_choice"] = payload["tool_choice"]
        if isinstance(payload.get("max_tokens"), int):
            kwargs["max_tokens"] = payload["max_tokens"]
        extra_body = route_extra_body(route)
        if extra_body:
            kwargs["extra_body"] = extra_body
        request_id = (request.headers.get("x-client-request-id") or "").strip() or completion_id
        metering_key = idempotency_key(payer or "local", request_id, payload)
        streaming = payload.get("stream") is not False

        async def meter() -> None:
            if should_meter:
                await meter_codex_turn(
                    payer=payer,
                    tier=route.provider,
                    accounting=accounting,
                    agent_name=agent_name,
                    idempotency=metering_key,
                )

        if not streaming:
            async def once():
                try:
                    message, usage = await build_upstream(route).chat_with_usage(
                        model=route.model, messages=messages, **kwargs
                    )
                except Exception as exc:
                    await meter()
                    return JSONResponse(
                        {"error": {"message": f"上游调用失败：{exc}"}}, status_code=502
                    )
                accounting.usage = usage
                accounting.streamed_chars = len(str(getattr(message, "content", "") or ""))
                await meter()
                return JSONResponse(chat_completion_json(
                    str(getattr(message, "content", "") or ""),
                    model=route.model,
                    completion_id=completion_id,
                    usage=usage,
                ))

            return await once()

        async def body() -> AsyncGenerator[str, None]:
            try:
                try:
                    events = build_upstream(route).stream(
                        model=route.model, messages=messages, **kwargs
                    )
                except Exception as exc:
                    yield f'data: {json.dumps({"error": {"message": str(exc)}})}\n\n'
                    return
                async for chunk in chat_stream_chunks(
                    events, model=route.model, completion_id=completion_id,
                    accounting=accounting,
                ):
                    yield chunk
            finally:
                await meter()

        return _sse(body())

    @router.post("/api/local-model-gateway/v1/messages")
    async def messages(request: Request):
        """The Anthropic Messages surface, for Claude Code and Hermes.

        Unlike the Responses surface, refusals here are real status codes: Claude
        Code is an Anthropic SDK client, which raises a typed error carrying
        `error.message` and renders it. So Eden's wording reaches the user either
        way, and a status code is the shape the CLI expects.
        """
        _require_local_gateway(request)
        payload = await _json_body(request)
        model = str(payload.get("model") or "")
        message_id = f"msg_{uuid4().hex}"

        route = resolve_route(model)
        if route.kind == "invalid":
            return JSONResponse(
                anthropic_error(route.reason or "无法路由该模型"), status_code=400
            )

        should_check = route.bills_wallet
        should_meter = route.bills_wallet and eden_billing_enabled()
        payer = agent_name = None
        if should_check:
            payer, agent_name = await _payer_for(request)
            refusal = await check_eden_balance(payer, route.provider)
            if refusal:
                # 402 is deliberate: it is Anthropic's own billing error and is
                # absent from the SDK's retry set, so the recharge wording lands
                # in front of the user instead of starting a retry storm.
                return JSONResponse(
                    anthropic_error(refusal, kind="billing_error"), status_code=402
                )

        chat = anthropic_request_to_chat(payload, route.model)
        accounting = TurnAccounting(prompt_chars=chat.prompt_chars)
        kwargs = chat_kwargs(chat)
        kwargs.update(anthropic_sampling_kwargs(payload))
        extra_body = route_extra_body(route)
        if extra_body:
            kwargs["extra_body"] = extra_body
        request_id = (request.headers.get("x-client-request-id") or "").strip() or message_id
        metering_key = idempotency_key(payer, request_id, payload)

        async def meter() -> None:
            if should_meter:
                await meter_codex_turn(
                    payer=payer,
                    tier=route.provider,
                    accounting=accounting,
                    agent_name=agent_name,
                    idempotency=metering_key,
                )

        if payload.get("stream") is False:
            try:
                message, usage = await build_upstream(route).chat_with_usage(
                    model=chat.model, messages=chat.messages, **kwargs
                )
            except Exception as exc:
                await meter()
                return JSONResponse(
                    anthropic_error(f"无法连接上游厂商：{exc}", kind="api_error"),
                    status_code=502,
                )
            content = str(getattr(message, "content", "") or "")
            accounting.usage = usage
            accounting.streamed_chars = len(content)
            await meter()
            return JSONResponse(anthropic_message_json(
                content,
                model=model,
                message_id=message_id,
                tool_calls=list(getattr(message, "tool_calls", None) or []),
                stop_reason="tool_use" if getattr(message, "tool_calls", None) else "end_turn",
                usage=usage,
            ))

        async def body() -> AsyncGenerator[str, None]:
            try:
                try:
                    events = build_upstream(route).stream(
                        model=chat.model, messages=chat.messages, **kwargs
                    )
                except Exception as exc:
                    # Nothing has been sent yet, so the failure is still a frame.
                    yield sse_frame("error", anthropic_error(
                        f"无法连接上游厂商：{exc}", kind="api_error"
                    ))
                    return
                async for chunk in chat_stream_to_anthropic_sse(
                    events,
                    model=model,
                    message_id=message_id,
                    prompt_chars=chat.prompt_chars,
                    accounting=accounting,
                ):
                    yield chunk
            finally:
                # Also runs when the client hangs up mid-reply: what was produced
                # is what gets charged.
                await meter()

        return _sse(body())

    @router.post("/api/local-model-gateway/v1/messages/count_tokens")
    async def count_tokens(request: Request):
        """Claude Code may probe this before a turn.

        There is no upstream tokenizer to ask, so this answers from the same
        estimate the stream reports in `message_start`. A 404 here would be
        worse than an estimate: the CLI would treat the model as unusable.
        """
        _require_local_gateway(request)
        payload = await _json_body(request)
        model = str(payload.get("model") or "")
        route = resolve_route(model)
        if route.kind == "invalid":
            return JSONResponse(
                anthropic_error(route.reason or "无法路由该模型"), status_code=400
            )

        from ahub.billing import estimate_tokens_from_text

        chat = anthropic_request_to_chat(payload, route.model)
        return JSONResponse({"input_tokens": estimate_tokens_from_text(chat.prompt_chars)})

    return router
