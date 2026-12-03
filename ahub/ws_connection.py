"""Authenticated chat WebSocket connection lifecycle and command dispatch."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Optional

from fastapi import WebSocketDisconnect

from ahub.principal import active_principal, local_principal, request_id
from ahub.ws.protocol import ProtocolError, parse_command


Dispatcher = Callable[[Any, Optional[str], str, str, dict[str, Any]], Awaitable[bool]]


def command_dispatcher(handler: Any, *, include_client_addr: bool = False) -> Dispatcher:
    """Adapt command handlers with the two supported ``handle`` signatures."""

    async def dispatch(
        websocket: Any,
        user_id: Optional[str],
        client_addr: str,
        name: str,
        raw: dict[str, Any],
    ) -> bool:
        if include_client_addr:
            return await handler.handle(websocket, user_id, client_addr, name, raw)
        return await handler.handle(websocket, user_id, name, raw)

    return dispatch


class ChatConnectionHandler:
    def __init__(
        self,
        *,
        connections: Any,
        auth_required: Callable[[], bool],
        authenticate: Callable[..., Awaitable[Any]],
        is_local_mode: Callable[[], bool],
        is_allowed_origin: Callable[[Optional[str]], bool],
        redact: Callable[[Any], Any],
        send_sessions: Callable[[Any, str], Awaitable[None]],
        list_agents: Callable[[Optional[str]], Awaitable[list[dict[str, Any]]]],
        dispatchers: Iterable[Dispatcher],
    ):
        self._connections = connections
        self._auth_required = auth_required
        self._authenticate = authenticate
        self._is_local_mode = is_local_mode
        self._is_allowed_origin = is_allowed_origin
        self._redact = redact
        self._send_sessions = send_sessions
        self._list_agents = list_agents
        self._dispatchers = tuple(dispatchers)

    async def handle(self, websocket: Any) -> None:
        if not self._is_local_mode() and not self._is_allowed_origin(
            websocket.headers.get("origin")
        ):
            await websocket.close(code=1008, reason="WebSocket origin is not allowed")
            return

        client_addr = self._client_addr(websocket)
        print(f"[WS] [DEBUG] New request from {client_addr}", flush=True)
        await self._connections.connect(websocket)
        print(f"[WS] [DEBUG] Accepted {client_addr}", flush=True)
        connection_request_id = request_id(websocket.headers.get("x-request-id"))

        if self._auth_required():
            principal = await self._authenticate_handshake(
                websocket, connection_request_id
            )
            if principal is None:
                return
            print(
                f"[WS] [auth] {client_addr} authenticated as {principal.subject_id}",
                flush=True,
            )
        else:
            self._connections.set_principal(
                websocket,
                local_principal(request_id_value=connection_request_id),
            )

        principal_token = active_principal.set(
            self._connections.principal_of(websocket)
        )
        try:
            if self._auth_required():
                await self._send_sessions(websocket, client_addr)
            while True:
                principal_token = await self._receive_and_dispatch(
                    websocket,
                    client_addr,
                    connection_request_id,
                    principal_token,
                )
        except WebSocketDisconnect:
            pass
        finally:
            active_principal.reset(principal_token)
            self._connections.disconnect(websocket)

    async def _authenticate_handshake(
        self, websocket: Any, connection_request_id: str
    ) -> Any:
        try:
            first = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        except Exception:
            await self._reject_auth(websocket, "authentication required")
            return None
        try:
            command = parse_command(first)
        except ProtocolError:
            await self._reject_auth(websocket, "authentication required")
            return None
        token = command.data.get("token") or (first or {}).get("token")
        principal = (
            await self._authenticate(token, request_id_value=connection_request_id)
            if token and command.name in {"auth", "authenticate"}
            else None
        )
        if principal is None:
            await self._reject_auth(websocket, "invalid or expired token")
            return None
        self._connections.set_principal(websocket, principal)
        await self._connections.send_to(websocket, {
            "type": "auth_ok",
            "data": {
                "userId": principal.subject_id,
                "tenantId": principal.tenant_id,
                "requestId": principal.request_id,
            },
        })
        return principal

    async def _reject_auth(self, websocket: Any, error: str) -> None:
        await self._connections.send_to(websocket, {
            "type": "auth_error", "data": {"error": error},
        })
        await asyncio.sleep(0.05)
        await websocket.close(code=4401)
        self._connections.disconnect(websocket)

    async def _receive_and_dispatch(
        self,
        websocket: Any,
        client_addr: str,
        connection_request_id: str,
        principal_token: Any,
    ) -> Any:
        raw_data = await websocket.receive_json()
        try:
            command = parse_command(raw_data)
        except ProtocolError as exc:
            await self._connections.send_to(websocket, {
                "type": "error",
                "data": {"code": exc.code, "message": str(exc)},
            })
            return principal_token

        principal = self._connections.principal_of(websocket)
        if command.policy.requires_auth and self._auth_required() and principal is None:
            await self._connections.send_to(websocket, {
                "type": "auth_error", "data": {"error": "authentication required"},
            })
            return principal_token

        raw = command.raw
        name = command.name
        if name != "ping":
            print(
                f"[WS] [DEBUG] Received '{name}' from {client_addr}. "
                f"Data keys: {list(raw.keys())}",
                flush=True,
            )
            print(f"[WS] [DEBUG] Data: {self._redact(raw)}", flush=True)

        user_id = self._connections.user_id_of(websocket)
        for dispatch in self._dispatchers:
            if await dispatch(websocket, user_id, client_addr, name, raw):
                return principal_token

        if name in {"session_list", "get_sessions"}:
            await self._send_sessions(websocket, client_addr)
        elif name in {"auth", "authenticate"}:
            principal_token = await self._reauthenticate(
                websocket, raw, connection_request_id, principal_token
            )
        elif name == "get_agents":
            agents = await self._list_agents(user_id)
            await self._connections.send_to(websocket, {
                "type": "agents_list", "data": {"agents": agents},
            })
        return principal_token

    async def _reauthenticate(
        self,
        websocket: Any,
        raw: dict[str, Any],
        connection_request_id: str,
        principal_token: Any,
    ) -> Any:
        if self._auth_required():
            await self._connections.send_to(websocket, {
                "type": "auth_error",
                "data": {"error": "connection is already authenticated"},
            })
            return principal_token
        token = raw.get("data", {}).get("token") or raw.get("token")
        principal = (
            await self._authenticate(token, request_id_value=connection_request_id)
            if token
            else None
        )
        if principal is None:
            if token:
                await self._connections.send_to(websocket, {
                    "type": "auth_error",
                    "data": {"error": "invalid or expired token"},
                })
            return principal_token
        self._connections.set_principal(websocket, principal)
        active_principal.reset(principal_token)
        principal_token = active_principal.set(principal)
        await self._connections.send_to(websocket, {
            "type": "auth_ok",
            "data": {
                "userId": principal.subject_id,
                "tenantId": principal.tenant_id,
                "requestId": principal.request_id,
            },
        })
        await self._send_sessions(websocket, self._client_addr(websocket))
        return principal_token

    @staticmethod
    def _client_addr(websocket: Any) -> str:
        return (
            f"{websocket.client.host}:{websocket.client.port}"
            if websocket.client
            else "unknown"
        )
