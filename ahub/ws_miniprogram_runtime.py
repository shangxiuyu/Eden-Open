"""Local-only mini-program runtime commands for the chat WebSocket."""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Optional

from ahub.security import CapabilityDenied, require_capability
from ahub.core import Message


Send = Callable[[Any, dict[str, Any]], Awaitable[None]]
Scope = Callable[[Optional[str]], str]
PublishTenant = Callable[[str, dict[str, Any]], Awaitable[int]]


class MiniProgramRuntimeCommandHandler:
    """Keep filesystem and backend runtime controls outside the WS loop."""

    command_names = frozenset({
        "delete_mini_program", "start_mini_program", "stop_mini_program",
        "get_mp_runtime_status", "get_mp_logs",
    })

    def __init__(
        self,
        *,
        hub: Any,
        repositories: Any,
        send: Send,
        scope_for_user: Scope,
        publish_tenant: PublishTenant,
        local_mode: Optional[Callable[[], bool]] = None,
    ):
        self._hub = hub
        self._repositories = repositories
        self._send = send
        self._scope_for_user = scope_for_user
        self._publish_tenant = publish_tenant
        self._local_mode = local_mode or (lambda: False)

    async def handle(self, websocket: Any, user_id: Optional[str], name: str, raw: dict[str, Any]) -> bool:
        if name not in self.command_names:
            return False
        payload = raw.get("data") or {}
        app_id = payload.get("appId")
        if name == "delete_mini_program":
            return await self._delete(websocket, user_id, app_id)
        if name == "get_mp_logs":
            return await self._logs(websocket, user_id, app_id)
        return await self._runtime(websocket, user_id, name, app_id)

    async def _owned(self, user_id: Optional[str], app_id: str) -> bool:
        if self._local_mode():
            return True
        scope = self._scope_for_user(user_id)
        return await self._repositories.mini_programs.get_owner(scope, app_id) is not None

    async def _delete(self, websocket: Any, user_id: Optional[str], app_id: Any) -> bool:
        try:
            require_capability("local_filesystem")
        except CapabilityDenied:
            await self._send(websocket, {
                "type": "error",
                "data": {
                    "code": "local_capability_disabled",
                    "message": "Mini-program deletion is disabled in hosted mode",
                },
            })
            return True
        manager = getattr(self._hub, "mini_program_manager", None)
        app = manager.get_app(app_id) if manager and app_id else None
        if app is None or not await self._owned(user_id, app_id):
            return True
        root = Path(manager.mp_dir).resolve()
        target = Path(app.path).resolve()
        if target == root or root not in target.parents:
            return True
        try:
            shutil.rmtree(target)
            await self._repositories.mini_programs.forget(
                self._scope_for_user(user_id), app_id
            )
            manager.discover_apps()
            remove_owner = getattr(manager, "remove_tenant_owner", None)
            if callable(remove_owner):
                remove_owner(self._scope_for_user(user_id), app_id)
            await self._send(websocket, {
                "type": "mini_programs_list",
                "data": {"apps": await self._list_apps(user_id)},
            })
        except Exception as exc:
            print(f"[WS] Error deleting mini program {app_id}: {exc}", flush=True)
        return True

    async def _list_apps(self, user_id: Optional[str]) -> list[dict[str, Any]]:
        manager = getattr(self._hub, "mini_program_manager", None)
        runtime = getattr(self._hub, "mini_program_runtime", None)
        if manager is None:
            return []
        apps = []
        for app in manager.get_all_apps():
            if not await self._owned(user_id, app.id):
                continue
            apps.append({
                "id": app.id,
                "name": app.name,
                "description": app.description,
                "version": app.version,
                "logo": app.logo,
                "icon": app.icon,
                "cover": app.cover,
                "author": app.author,
                "exposure": app.exposure,
                "githubUrl": app.github_url,
                "resetStateOnClose": app.reset_state_on_close,
                "stateSchema": app.state_schema,
                "actions": app.actions,
                "apiActions": app.api_actions,
                "path": app.path,
                "appMode": app.app_mode,
                "hasBackend": app.has_backend,
                "serveUi": bool(app.backend.get("serveUi")),
                "runtime": runtime.status(app.id) if runtime else None,
            })
        return apps

    async def _runtime(self, websocket: Any, user_id: Optional[str], name: str, app_id: Any) -> bool:
        try:
            require_capability("mini_program_backend")
        except CapabilityDenied:
            await self._send(websocket, {
                "type": "mp_runtime_status",
                "data": {
                    "appId": app_id,
                    "status": "disabled",
                    "port": None,
                    "error": "Mini-program runtime is disabled in hosted mode",
                },
            })
            return True
        runtime = getattr(self._hub, "mini_program_runtime", None)
        manager = getattr(self._hub, "mini_program_manager", None)
        if not app_id or runtime is None or manager is None or not await self._owned(user_id, app_id):
            return True
        app = manager.get_app(app_id)
        if app is None:
            status = {"appId": app_id, "status": "not_found", "port": None}
        elif name == "start_mini_program":
            status = await runtime.start(app)
        elif name == "stop_mini_program":
            status = await runtime.stop(app_id)
        else:
            status = runtime.status(app_id)
        await self._publish_tenant(self._scope_for_user(user_id), {
            "type": "mp_runtime_status", "data": status,
        })
        return True

    async def _logs(self, websocket: Any, user_id: Optional[str], app_id: Any) -> bool:
        try:
            require_capability("mini_program_backend")
        except CapabilityDenied:
            await self._send(websocket, {
                "type": "error",
                "data": {
                    "code": "local_capability_disabled",
                    "message": "Mini-program logs are disabled in hosted mode",
                },
            })
            return True
        runtime = getattr(self._hub, "mini_program_runtime", None)
        manager = getattr(self._hub, "mini_program_manager", None)
        if not app_id or runtime is None or manager is None or not await self._owned(user_id, app_id):
            return True
        if manager.get_app(app_id) is None:
            return True
        await self._send(websocket, {
            "type": "mp_logs",
            "data": {"appId": app_id, "logs": runtime.logs(app_id)},
        })
        return True


class MiniProgramDataCommandHandler:
    """Tenant-scoped mini-program catalog, state, and room action commands."""

    command_names = frozenset({
        "get_mini_programs", "get_mp_state", "sync_mp_state", "emit_mp_action",
    })

    def __init__(
        self,
        *,
        hub: Any,
        repositories: Any,
        send: Send,
        owns_room: Callable[[Any, Optional[str]], bool],
        scope_for_user: Scope,
        publish_room: Callable[[str, dict[str, Any]], Awaitable[int]],
        local_mode: Callable[[], bool],
    ):
        self._hub = hub
        self._repositories = repositories
        self._send = send
        self._owns_room = owns_room
        self._scope = scope_for_user
        self._publish_room = publish_room
        self._local_mode = local_mode

    async def handle(
        self, websocket: Any, user_id: Optional[str], name: str, raw: dict[str, Any]
    ) -> bool:
        if name not in self.command_names:
            return False
        payload = raw.get("data") or {}
        if name == "get_mini_programs":
            await self._list(websocket, user_id)
        elif name == "get_mp_state":
            await self._get_state(websocket, user_id, payload)
        elif name == "sync_mp_state":
            await self._sync_state(user_id, payload)
        else:
            await self._emit_action(user_id, payload)
        return True

    async def _owned_app(self, tenant_id: str, app_id: str) -> bool:
        if self._local_mode():
            return True
        return await self._repositories.mini_programs.get_owner(tenant_id, app_id) is not None

    async def _list(self, websocket: Any, user_id: Optional[str]) -> None:
        manager = getattr(self._hub, "mini_program_manager", None)
        if manager is None:
            await self._send(websocket, {"type": "mini_programs_list", "data": {"apps": []}})
            return
        tenant_id = self._scope(user_id)
        local_mode = self._local_mode()
        if local_mode:
            manager.discover_apps()
            allowed_ids = None
        else:
            allowed_ids = set(await self._repositories.mini_programs.list(tenant_id))
        runtime = getattr(self._hub, "mini_program_runtime", None)
        apps = []
        for app in manager.get_all_apps():
            if allowed_ids is not None and app.id not in allowed_ids:
                continue
            apps.append({
                "id": app.id,
                "name": app.name,
                "description": app.description,
                "version": app.version,
                "logo": app.logo,
                "icon": app.icon,
                "cover": app.cover,
                "author": app.author,
                "exposure": app.exposure,
                "githubUrl": app.github_url,
                "resetStateOnClose": app.reset_state_on_close,
                "stateSchema": app.state_schema,
                "actions": app.actions,
                "apiActions": app.api_actions,
                "url": getattr(app, "url", ""),
                "remoteUrl": getattr(app, "url", ""),
                "isRemote": getattr(app, "is_remote", False),
                "path": app.path if local_mode else None,
                "appMode": app.app_mode,
                "hasBackend": app.has_backend,
                "serveUi": bool(app.backend.get("serveUi")),
                "runtime": (
                    runtime.status(app.id)
                    if local_mode and runtime
                    else {"appId": app.id, "status": "disabled", "port": None}
                ),
            })
        await self._send(websocket, {"type": "mini_programs_list", "data": {"apps": apps}})

    def _owned_room(self, user_id: Optional[str], room_id: Optional[str]) -> Any:
        room = self._hub.get_room(room_id) if room_id else None
        return room if room and self._owns_room(room, user_id) else None

    async def _get_state(
        self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]
    ) -> None:
        room_id = payload.get("sessionId")
        app_id = payload.get("appId")
        if not room_id or not app_id or not self._owned_room(user_id, room_id):
            return
        tenant_id = self._scope(user_id)
        state = await self._repositories.mini_programs.get_state(
            tenant_id, room_id, app_id
        )
        await self._send(websocket, {
            "type": "mp_state",
            "data": {"sessionId": room_id, "appId": app_id, "state": state or {}},
        })

    async def _sync_state(self, user_id: Optional[str], payload: dict[str, Any]) -> None:
        room_id = payload.get("sessionId")
        app_id = payload.get("appId")
        state = payload.get("state") if isinstance(payload.get("state"), dict) else {}
        if not room_id or not app_id or not self._owned_room(user_id, room_id):
            return
        tenant_id = self._scope(user_id)
        if not await self._repositories.mini_programs.save_state(
            tenant_id, room_id, app_id, state
        ):
            return
        await self._publish_room(room_id, {
            "type": "mp_state_updated",
            "data": {"sessionId": room_id, "appId": app_id, "state": state},
        })

    async def _emit_action(self, user_id: Optional[str], payload: dict[str, Any]) -> None:
        source_id = payload.get("sessionId")
        target_id = payload.get("targetSessionId")
        app_id = payload.get("appId")
        action = payload.get("action")
        params = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        if not source_id or not app_id or not action or action == "xiangqi_move":
            return
        room = self._owned_room(user_id, target_id or source_id)
        tenant_id = self._scope(user_id)
        if not room or not await self._owned_app(tenant_id, app_id):
            return
        import json
        content = f"*[小程序操作]* 执行了动作 '{action}'，参数: {json.dumps(params, ensure_ascii=False)}"
        if action == "xiangqi_agent_turn_request":
            target_name = params.get("targetAgentName") or "Agent"
            last_move = params.get("lastMove") if isinstance(params.get("lastMove"), dict) else {}
            notation = last_move.get("notation")
            content = (
                f"*[小程序操作]* 用户走了 {notation}，等待 {target_name} 落子"
                if notation else f"*[小程序操作]* 等待 {target_name} 落子"
            )
        await room.broadcast(Message(
            sender_id=f"mp:{app_id}",
            content=content,
            type="mp_action",
            metadata={
                "type": "mp_action",
                "appId": app_id,
                "action": action,
                "params": params,
                "source_session_id": source_id,
                "target_session_id": target_id,
            },
            session_id=room.id,
        ))
