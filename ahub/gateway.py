import asyncio
import json
import time
import uuid
from typing import Dict, Any, Optional, Callable, Awaitable
from fastapi import WebSocket, WebSocketDisconnect
from ahub.core import Message, Hub
from ahub.agents import GatewayAgent
from ahub.process_manager import process_manager
from ahub.persistence import db_manager
from ahub.pairing import registry as pairing_registry
from ahub.security import is_local_dev_mode

DUPLICATE_RETRY_AFTER_SECONDS = 30
RECONNECT_CONTEXT_SYNC_LIMIT = 8


class AgentGateway:
    """Manages incoming WebSocket connections from external Agents."""
    def __init__(self, hub: Hub):
        self.hub = hub
        self.connections: Dict[str, GatewayAgent] = {}
        # Injected by server.py so the gateway can push a fresh agent roster to
        # the owning user's open UIs the moment an agent connects/is claimed.
        self.notify_owner: Optional[Callable[[str], Awaitable[None]]] = None
        # Injected by server.py. Returns (blocked, reason) for reconnecting
        # agents that a user has explicitly deleted.
        self.should_reject_agent: Optional[Callable[[str], Awaitable[tuple[bool, str]]]] = None
        self._last_duplicate_notice: Dict[str, float] = {}

    def has_live_connection(self, agent_id: str) -> bool:
        connection = self.connections.get(agent_id)
        return connection is not None and getattr(connection, "status", None) != "stopped"

    def _log_duplicate_rejection(self, agent_id: str) -> None:
        now = time.monotonic()
        last_notice = self._last_duplicate_notice.get(agent_id, 0.0)
        if now - last_notice >= DUPLICATE_RETRY_AFTER_SECONDS:
            self._last_duplicate_notice[agent_id] = now
            print(
                f"[Gateway] Rejected duplicate live connection for agent {agent_id}; "
                f"retry after {DUPLICATE_RETRY_AFTER_SECONDS}s",
                flush=True,
            )

    async def _sync_recent_room_contexts(
        self, agent: GatewayAgent, priority_room=None, tenant_id: Optional[str] = None
    ) -> int:
        """Restore a bounded amount of session state after a socket reconnect."""
        rooms = [
            room for room in self.hub.rooms.values()
            if agent.id in getattr(room, "agents", {})
            and (tenant_id is None or getattr(room, "owner_user_id", None) == tenant_id)
        ]
        rooms.sort(
            key=lambda room: getattr(room, "updated_at", None) or 0,
            reverse=True,
        )
        selected = []
        if priority_room is not None and agent.id in getattr(priority_room, "agents", {}):
            selected.append(priority_room)
        selected.extend(room for room in rooms if room is not priority_room)
        selected = selected[:RECONNECT_CONTEXT_SYNC_LIMIT]
        for room in selected:
            await room.send_context_to_agent(agent, reason="reconnected")
        return len(selected)

    async def handle_connection(self, websocket: WebSocket):
        await websocket.accept()
        agent_id = None
        gateway_agent: Optional[GatewayAgent] = None
        try:
            # 1. Handshake: External agent must send its info
            init_data = await websocket.receive_json()
            if init_data.get("type") != "connect":
                await websocket.close(code=1008, reason="First message must be 'connect'")
                return

            data = init_data.get("data", {})
            name = data.get("name", "ExternalAgent")
            requested_id = data.get("agent_id")
            runtime_meta = data.get("runtime") if isinstance(data.get("runtime"), dict) else {}
            channel_caps = data.get("capabilities") if isinstance(data.get("capabilities"), dict) else {}
            client_meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
            sdk_meta = data.get("sdk") if isinstance(data.get("sdk"), dict) else {}
            credential_secret = str(data.get("credential") or data.get("token") or "").strip()
            credential_identity = None
            if credential_secret:
                from ahub.agent_credentials import verify_credential
                credential_identity = await verify_credential(credential_secret)
            if not is_local_dev_mode() and not credential_identity:
                from ahub.audit import record_event
                await record_event(
                    action="agent.gateway.connect",
                    result="rejected",
                    resource_type="agent",
                    resource_id=requested_id,
                    metadata={"reason": "credential_required"},
                )
                await websocket.close(code=4401, reason="Agent credential required")
                return
            if credential_identity:
                credential_agent_id = credential_identity["agent_id"]
                if requested_id and requested_id != credential_agent_id:
                    from ahub.audit import record_event
                    await record_event(
                        action="agent.gateway.connect",
                        result="rejected",
                        tenant_id=credential_identity["tenant_id"],
                        resource_type="agent",
                        resource_id=requested_id,
                        metadata={"reason": "agent_identity_mismatch"},
                    )
                    await websocket.close(code=4403, reason="Credential is not valid for this agent")
                    return
                requested_id = credential_agent_id
            
            # ID Takeover Logic: 
            # If an agent with this ID/name already exists (shadow agent), MUST take its ID
            # to remain compatible with frontend/rooms that already know it.
            existing_id = None
            if requested_id and requested_id in self.hub.registered_agents:
                existing_id = requested_id
            elif not credential_identity:
                for aid, a in self.hub.registered_agents.items():
                    if a.name == name:
                        existing_id = aid
                        break
            
            # Prioritize existing_id over anything the client sent
            agent_id = existing_id or requested_id or str(uuid.uuid4())
            room_id = data.get("room_id")

            # Bind credential identity and tenant before any agent takeover or
            # room membership/context work occurs.
            if credential_identity:
                credential_owner = await db_manager.get_agent_owner(agent_id)
                if credential_owner and credential_owner != credential_identity["tenant_id"]:
                    await websocket.close(code=4403, reason="Credential tenant mismatch")
                    return
                if not credential_owner:
                    await db_manager.set_agent_owner(
                        agent_id, credential_identity["tenant_id"], overwrite=False
                    )

            if self.should_reject_agent:
                blocked, reason = await self.should_reject_agent(agent_id)
                if blocked:
                    try:
                        await websocket.close(code=1008, reason=reason or "Agent deleted")
                    except Exception:
                        pass
                    print(f"[Gateway] Rejected deleted agent '{name}' ({agent_id}): {reason}", flush=True)
                    return

            # A duplicate connector must not disrupt an established session.
            # Two local runtimes using the same configured ID previously kept
            # taking over and disconnecting each other in a tight loop.
            if self.has_live_connection(agent_id):
                self._log_duplicate_rejection(agent_id)
                try:
                    await websocket.send_json({
                        "type": "connection_rejected",
                        "reason": "Agent is already connected",
                        "retry_after": DUPLICATE_RETRY_AFTER_SECONDS,
                    })
                    await websocket.close(code=1013, reason="Agent is already connected")
                except Exception:
                    pass
                return

            # A stopped connection can be replaced without disturbing an active
            # session. Remove it before registering the new gateway agent.
            if agent_id in self.connections:
                self.connections.pop(agent_id, None)
            
            # Copy metadata from shadow agent if it exists
            avatar = ""
            description = ""
            old_agent = None
            if existing_id:
                old_agent = self.hub.registered_agents.get(existing_id)
                if old_agent:
                    avatar = getattr(old_agent, "avatar", "")
                    description = getattr(old_agent, "description", "")

            # 2. Register Gateway Agent (reusing ID if found)
            terminal_provider = getattr(old_agent, "_terminal_provider", None) or old_agent
            agent = GatewayAgent(
                name,
                agent_id,
                websocket,
                avatar=avatar,
                description=description,
                terminal_provider=terminal_provider,
            )
            gateway_agent = agent
            if existing_id and old_agent:
                agent.metadata = {
                    **(getattr(old_agent, "metadata", {}) or {}),
                    "registryStatus": "connected",
                }
            else:
                agent.metadata = {}
            agent.metadata.update({
                **client_meta,
                "registryStatus": "connected",
                "transport": "ahub_channel",
                "channelRuntime": runtime_meta or {
                    "kind": "custom",
                    "adapter": "unspecified",
                },
                "channelCapabilities": channel_caps,
                "channelSdk": sdk_meta,
            })
            if runtime_meta.get("kind") == "custom" and runtime_meta.get("adapter") in (None, "simple_on_message"):
                agent.metadata.setdefault(
                    "runtimeWarning",
                    "Connected through AHub Channel SDK as a custom on_message bridge; native agent tools/memory are available only if this bridge calls the real agent runtime.",
                )
            self.connections[agent_id] = agent
            
            # CRITICAL: If we are taking over an ID, we MUST remove the old agent from Hub first
            # because Hub.register skips existing IDs.
            if agent_id in self.hub.registered_agents:
                del self.hub.registered_agents[agent_id]
            
            self.hub.register(agent)
            
            # Keep the shadow StdioAdapter registered with ProcessManager when
            # AHub launched this socket agent. The live Hub agent is replaced by
            # GatewayAgent, but the managed process is still the actual child
            # process. Keeping it registered lets update_agent_config restart it
            # after an llm_config switch so the new environment is applied.
            
            # CRITICAL: Start the agent
            print(f"[Gateway] Starting agent '{name}'...", flush=True)
            await agent.start()
            print(f"[Gateway] Agent '{name}' started. Status: {agent.status}", flush=True)

            # 3. Synchronize room memberships
            # If we took over an ID, swap the agent in existing rooms
            priority_room = None
            if existing_id:
                for room in self.hub.rooms.values():
                    if (
                        existing_id in room.agents
                        and (
                            not credential_identity
                            or getattr(room, "owner_user_id", None) == credential_identity["tenant_id"]
                        )
                    ):
                        room.add_agent(agent, sync_context=False, emit_log=False)

            # Join specific room if requested
            if room_id:
                room = self.hub.get_room(room_id)
                if not room:
                    room = self.hub.get_room_by_name(room_id)
                if room:
                    if credential_identity and getattr(room, "owner_user_id", None) != credential_identity["tenant_id"]:
                        from ahub.audit import record_event
                        await record_event(
                            action="agent.gateway.connect",
                            result="rejected",
                            tenant_id=credential_identity["tenant_id"],
                            actor_id=credential_identity["tenant_id"],
                            resource_type="room",
                            resource_id=getattr(room, "id", room_id),
                            metadata={"reason": "room_tenant_mismatch", "agentId": agent_id},
                        )
                        await websocket.close(code=4403, reason="Room does not belong to credential tenant")
                        return
                    room.add_agent(agent, sync_context=False, emit_log=False)
                    priority_room = room

            context_count = await self._sync_recent_room_contexts(
                agent,
                priority_room,
                credential_identity["tenant_id"] if credential_identity else None,
            )
            print(
                f"[Gateway] Agent '{name}' ({agent_id}) connected; "
                f"restored context for {context_count} recent room(s).",
                flush=True,
            )
            from ahub.audit import record_event
            await record_event(
                action="agent.gateway.connect",
                result="success",
                tenant_id=credential_identity["tenant_id"] if credential_identity else None,
                actor_id=credential_identity["tenant_id"] if credential_identity else None,
                resource_type="agent",
                resource_id=agent_id,
                metadata={"credentialId": credential_identity.get("id") if credential_identity else None},
            )

            # 3.5 Ownership / pairing (WeChat-style claim).
            #   - If this agent is already bound to a user (persisted), re-apply
            #     the owner and push a fresh roster to that user's UIs so it shows
            #     up live without a manual conversation.
            #   - Otherwise mint a single-use pairing code and hand it to the
            #     agent; a logged-in user claims it via POST /api/agents/pair.
            try:
                owner = await db_manager.get_agent_owner(agent_id)
            except Exception as e:
                owner = None
                print(f"[Gateway] owner lookup failed for {agent_id}: {e}", flush=True)
            if credential_identity and not owner:
                owner = credential_identity["tenant_id"]
            if owner:
                agent.owner_user_id = owner
                if self.notify_owner:
                    try:
                        await self.notify_owner(owner)
                    except Exception as e:
                        print(f"[Gateway] notify_owner failed: {e}", flush=True)
            elif is_local_dev_mode():
                entry = pairing_registry.issue(agent_id, name)
                try:
                    await websocket.send_json({
                        "type": "pairing",
                        "code": entry.code,
                        "expires_in": int(entry.expires_at - entry.created_at),
                        "hint": "在 AHub 里打开「连接 / 创建 AI → 自定义 → 配对码」，"
                                "填入这个码即可把我绑定到你的账号。",
                    })
                    print(f"[Gateway] pairing code for '{name}': {entry.code}", flush=True)
                except Exception as e:
                    print(f"[Gateway] failed to send pairing code: {e}", flush=True)
            else:
                await websocket.close(code=4401, reason="Agent credential required")
                return

            # 4. Wait for connection to close
            # The UniversalAgent/SocketRuntime handles the message loop internally
            while agent.status != "stopped":
                await asyncio.sleep(1)
            
            print(f"[Gateway] Agent '{name}' loop exited. Status: {agent.status}", flush=True)

        except WebSocketDisconnect:
            print(f"[Gateway] Agent connection lost: {agent_id}", flush=True)
        except Exception as e:
            print(f"[Gateway] Error handling agent connection: {e}", flush=True)
            import traceback
            traceback.print_exc()
        finally:
            await self._cleanup_connection(agent_id, gateway_agent)

    async def _cleanup_connection(
        self,
        agent_id: Optional[str],
        gateway_agent: Optional[GatewayAgent],
    ) -> bool:
        """Clean up only the connection owned by the finishing handler.

        A replacement connection may take over the same agent ID before this
        handler exits. Comparing objects avoids a stale handler disconnecting
        the newly connected agent or deleting its pairing state.
        """
        if not agent_id or gateway_agent is None:
            return False
        if self.connections.get(agent_id) is not gateway_agent:
            return False

        pairing_registry.drop_agent(agent_id)
        print(f"[Gateway] Cleaning up agent '{gateway_agent.name}' ({agent_id})", flush=True)
        self.connections.pop(agent_id, None)
        await gateway_agent.stop()
        if getattr(gateway_agent, "current_room", None):
            gateway_agent.current_room.remove_agent(agent_id)
        return True
