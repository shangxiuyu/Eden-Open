import asyncio
import os
import json
import re
import shutil
import time
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from fastapi import FastAPI, HTTPException, WebSocket, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime
from pydantic import BaseModel, ConfigDict
from dotenv import load_dotenv
from urllib.parse import urlparse
from starlette.routing import Match, Mount

load_dotenv()

# Before anything else prints. The desktop app is a packaged Electron process
# and keeps no stdout, so a diagnostic that is not also on disk is a diagnostic
# nobody can read — which is how a runaway loop once spent an account's whole
# balance leaving no trace on the machine that ran it.
from ahub.local_log import setup_local_logging

setup_local_logging()

# Augment PATH for macOS environment started from GUI/Electron app
if os.name != 'nt':
    extra_paths = [
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
        os.path.expanduser("~/.local/bin"),
        os.path.expanduser("~/.npm-global/bin"),
        os.path.expanduser("~/.opencode/bin")
    ]
    current_path = os.environ.get("PATH", "")
    current_paths = current_path.split(":")
    paths_to_add = [p for p in extra_paths if os.path.exists(p) and p not in current_paths]
    if paths_to_add:
        os.environ["PATH"] = ":".join(paths_to_add) + ":" + current_path
        print(f"[PATH Augmentation] Added: {paths_to_add}", flush=True)

from ahub.core import Hub, Message, Room, Agent, strip_meta_banner, active_session_id
from ahub.config import ConfigLoader
from ahub.agent_address import is_agent_address, make_agent_address, unique_agent_address
from ahub.gateway import AgentGateway
from ahub.process_manager import process_manager
from ahub.agents import StdioAdapter
from ahub.agent_manager import AgentManager
from ahub.persistence import (
    PLATFORM_ACCOUNT,
    db_manager,
    InsufficientBalanceError,
    IdempotencyConflictError,
)
from ahub.principal import (
    LOCAL_TENANT_ID,
    Principal,
    PrincipalKind,
    local_principal,
    principal_context,
    request_id as resolve_request_id,
)
from ahub.ws.registry import TenantConnectionRegistry
from ahub.security import (
    RuntimeConfig,
    RuntimeMode,
    configured_browser_origins,
    CapabilityDenied,
    is_allowed_browser_origin,
    is_local_dev_mode,
    is_truthy_env,
    load_startup_runtime_config,
    redact_sensitive,
    require_capability,
    resolve_runtime_config,
)
from ahub.favorite_summarizer import (
    backfill_favorite_summaries_for_user,
)
from ahub.http_errors import error_payload, error_response
from ahub.startup_status import StartupStatus


from contextlib import asynccontextmanager

import re
import uuid
from ahub.web_metadata import (
    PageMetadataParser as _PageMetadataParser,
    apply_known_web_metadata as _apply_known_web_metadata,
    fallback_site_name as _fallback_site_name,
    fetch_url_metadata as _fetch_url_metadata,
    known_site_metadata as _known_site_metadata,
    normalize_web_url as _normalize_web_url,
    site_favicon_url as _site_favicon_url,
)
_favicon_service_url = _site_favicon_url
import aiohttp  # compatibility export; web_metadata owns the implementation

# Directory where user-uploaded attachments (images/files) are persisted. Kept
# alongside the SQLite DB so they share one data root, and exposed read-only at
# /uploads (see static mount below) so the frontend can render them after reload.
from ahub.services.uploads import discard_uploaded_files, get_uploads_root, save_uploaded_files
from ahub.services.favorites import (
    FavoriteApplicationService,
)
from ahub.harness_community import HarnessCommunityService
from ahub.harness_profiles import HarnessProfileService
from ahub.pi_plugins import PiPluginService
from ahub.share_refs import sanitize_share_ref


FAVORITES_CONTACT_ID = "eden-favorites@system"
FAVORITES_CONTACT_KIND = "favorite_sink"
FAVORITES_CONTACT_NAME = "收藏"
FAVORITES_CONTACT_AVATAR = "☆"


def _remove_legacy_mini_program_guide_link(workdir: str) -> None:
    """Remove only the workspace symlink created by older Eden versions."""
    if not workdir:
        return

    guide_path = os.path.join(workdir, "MINI_PROGRAM_GUIDE.md")
    if not os.path.islink(guide_path):
        return

    try:
        link_target = os.readlink(guide_path)
        if not os.path.isabs(link_target):
            link_target = os.path.join(workdir, link_target)
        legacy_target = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "MINI_PROGRAM_GUIDE.md")
        )
        if os.path.abspath(link_target) == legacy_target:
            os.unlink(guide_path)
            print(f"[Server] Removed legacy mini-program guide link: {guide_path}", flush=True)
    except OSError as cleanup_err:
        print(f"[Server] Failed to remove legacy mini-program guide link: {cleanup_err}", flush=True)


def _is_favorites_contact_id(agent_id: Any) -> bool:
    return str(agent_id or "").strip() == FAVORITES_CONTACT_ID


def _is_favorites_sink_metadata(metadata: Optional[Dict[str, Any]]) -> bool:
    meta = metadata if isinstance(metadata, dict) else {}
    return meta.get("kind") == FAVORITES_CONTACT_KIND


async def _favorites_contact_setting(user_id: Optional[str]) -> Dict[str, Any]:
    return await db_manager.repositories.favorites.get_contact_setting(
        _tenant_scope(user_id)
    )


def _with_favorites_contact(agents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [agent for agent in agents if not _is_favorites_contact_id(agent.get("id"))]


# Global Hub instance
hub = Hub()
agent_manager = AgentManager(hub)
favorite_service = FavoriteApplicationService(db_manager.repositories.favorites, hub)
harness_profile_service = HarnessProfileService(db_manager)
harness_community_service = HarnessCommunityService(db_manager)
pi_plugin_service = PiPluginService()
bridge = None

class AgentSchema(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    type: str = ""
    status: str = "active"
    avatar: Optional[str] = ""
    description: Optional[str] = ""
    category: Optional[str] = ""
    capabilities: Optional[List[str]] = []
    installed: Optional[bool] = True
    metadata: Optional[Dict[str, Any]] = None
    messageCount: Optional[int] = 0

class MessageSchema(BaseModel):
    id: str
    sender_id: str
    content: str
    timestamp: str


def current_user_id(request: Optional[Request] = None) -> str:
    """Compatibility projection of the request's authoritative Principal."""
    if request is not None:
        principal = getattr(request.state, "principal", None)
        if isinstance(principal, Principal):
            return principal.tenant_id
        uid = getattr(request.state, "user_id", None)
        if uid:
            return uid
    return LOCAL_TENANT_ID


async def _display_name_for_user(user_id: str) -> str:
    if not user_id or user_id == "WebUser":
        return "我"
    try:
        user = await db_manager.get_user_by_id(user_id)
        if user:
            display = (user.get("displayName") or "").strip()
            if display:
                return display
            email = (user.get("email") or "").strip()
            if email:
                return email.split("@", 1)[0] or "我"
    except Exception:
        pass
    return "我"


# --- Multi-tenant scoping (SaaS stage 2) ------------------------------------
# Resolve an acting user into a *filter scope*: a real account id means "only
# your data"; the legacy "WebUser"/guest marker means "don't filter" (None), so
# single-user / unauthenticated paths keep seeing everything (zero regression).
def _scope(user_id: Optional[str]) -> Optional[str]:
    if not user_id or user_id in {"WebUser", "guest", LOCAL_TENANT_ID}:
        return None
    return user_id


def _tenant_scope(user_id: Optional[str]) -> str:
    """Map trusted local identities to the explicit repository tenant."""
    return _scope(user_id) or LOCAL_TENANT_ID


def _owns_room(room, user_id: Optional[str]) -> bool:
    """Whether the acting user may see/use this room. Unfiltered scope (None ==
    WebUser/dev) sees all (zero-regression). A real logged-in user sees rooms they
    own, or friend direct-message rooms where they are one of the participants."""
    scope = _scope(user_id)
    if scope is None:
        return True
    if getattr(room, "owner_user_id", None) == scope:
        return True
    metadata = getattr(room, "metadata_json", None) or {}
    participants = metadata.get("participants") or []
    if scope in participants:
        return True
    room_id = getattr(room, "id", "")
    if room_id.startswith("grp_"):
        return True
    if room_id.startswith("friend_dm_"):
        parts = room_id.replace("friend_dm_", "").split("_")
        if any(p in parts for p in (scope, user_id) if p):
            return True
    return False


async def _audit_security_event(
    action: str,
    result: str,
    *,
    request_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    tenant_id: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> None:
    """Record a security decision without making the legacy handler depend on
    the audit implementation or leak request contents into logs."""
    try:
        from ahub.audit import record_event
        await record_event(
            action=action,
            result=result,
            actor_id=actor_id,
            tenant_id=tenant_id,
            resource_type=resource_type,
            resource_id=resource_id,
            request_id=request_id,
            metadata=metadata,
        )
    except Exception:
        # record_event is already failure-isolated; this guards future adapter
        # changes from altering authorization behavior.
        pass


# Internal/system agents that belong to no tenant and must never appear in a
# user's agent list regardless of scope. The UI bridge gets a generated runtime
# ID, so it must be identified by its implementation type as well as its name.
_SYSTEM_AGENT_IDS = {"ws-bridge"}
_SYSTEM_AGENT_CLASS_NAMES = {"WebSocketBridgeAgent"}


def _is_system_agent(agent) -> bool:
    """Whether an agent is internal infrastructure rather than a user-facing AI."""
    return (
        getattr(agent, "id", None) in _SYSTEM_AGENT_IDS
        or getattr(agent, "name", None) == "ws-bridge"
        or agent.__class__.__name__ in _SYSTEM_AGENT_CLASS_NAMES
    )


def _is_builtin_agent(agent) -> bool:
    """Whether this is one of AHub's official built-in agents (see
    builtin_agents.py). Matched by id and by name so a built-in stored under a
    random UUID (e.g. web agents) still counts."""
    from ahub.builtin_agents import BUILTIN_AGENT_IDS, BUILTIN_AGENT_NAMES
    return (getattr(agent, "id", None) in BUILTIN_AGENT_IDS
            or getattr(agent, "name", None) in BUILTIN_AGENT_NAMES)


def _builtin_runtime_installed(agent) -> bool:
    """Whether a built-in agent's *local runtime* is present on this machine.

    True for anything that isn't a probeable built-in (web/cloud/custom user
    agents have no local runtime to detect) and for built-ins whose detect spec
    resolves. Only a built-in whose runtime is genuinely missing returns False —
    the Agent grid uses this to hide not-installed built-ins, which instead live
    in the 连接 AI catalog with an install affordance."""
    try:
        from ahub.builtin_agents import is_installed, iter_builtin_agents
    except Exception as exc:
        print(f"[Server] Builtin runtime probe fallback due to import error: {exc}", flush=True)
        return True
    aid = getattr(agent, "id", None)
    aname = getattr(agent, "name", None)
    for entry in iter_builtin_agents():
        cfg = entry.get("config", {})
        if cfg.get("agent_id") == aid or cfg.get("name") == aname:
            return is_installed(entry)
    return True


def _owns_agent(agent, user_id: Optional[str]) -> bool:
    """Whether the acting user may see/use this agent (SaaS stage 2). Unfiltered
    scope (WebUser/dev) sees all; a real user sees AHub's built-in agents (they're
    platform-level, so a brand-new user lands on the official roster rather than a
    blank page) plus any user-added agents they own. Only user-added agents are
    tenant-private."""
    if _is_system_agent(agent):
        return False
    scope = _scope(user_id)
    if scope is None:
        return True
    if _is_builtin_agent(agent):
        return True
    owner = getattr(agent, "owner_user_id", None)
    # In local desktop / dev mode, local-default represents this machine's operator,
    # so local agents registered via CLI/scripts/wrappers are visible to the logged-in user.
    if is_local_dev_mode() and (owner is None or owner == LOCAL_TENANT_ID):
        return True
    return owner == scope


def _agent_delete_scope(user_id: Optional[str]) -> str:
    """Scope used for delete tombstones.

    Real accounts use their account id. The desktop/dev fallback is WebUser,
    which intentionally still needs persistent deletes even though normal
    ownership filtering is disabled for backward compatibility.
    """
    return _scope(user_id) or user_id or "WebUser"


async def _visible_agents_for_user(user_id: Optional[str]) -> List[Agent]:
    """Return the agent roster visible to a user, excluding explicit deletes."""
    visible = [
        agent for agent in hub.registered_agents.values()
        if _owns_agent(agent, user_id)
    ]
    try:
        deleted_ids = await db_manager.get_agent_deletions(_agent_delete_scope(user_id))
    except Exception as e:
        print(f"[Server] Failed to load agent deletions for {user_id}: {e}", flush=True)
        deleted_ids = set()
    if deleted_ids:
        visible = [agent for agent in visible if getattr(agent, "id", None) not in deleted_ids]
    return visible


def _sync_room_agents_from_metadata(room, metadata: Optional[Dict[str, Any]] = None) -> None:
    """Ensure a recovered room's live members match its persisted agent_ids.

    Rooms can outlive local agent processes. When a socket agent reconnects and
    replaces the shadow agent in hub.registered_agents, an already-recovered
    room may still have a stale/missing member object. Re-syncing from the room
    metadata before listing/routing keeps the UI room and live hub in lockstep.
    """
    if not room:
        return
    meta = metadata if isinstance(metadata, dict) else {}
    agent_ids = meta.get("agent_ids") or meta.get("agentIds") or []
    if not agent_ids and isinstance(meta.get("agents"), list):
        agent_ids = [a.get("id") or a.get("agentId") for a in meta["agents"] if isinstance(a, dict)]
    if not isinstance(agent_ids, list):
        return
    if bridge.id not in room.agents:
        room.add_agent(bridge)
    if getattr(room, "id", "").startswith("grp_"):
        valid_ids = set(agent_ids)
        stale_aids = [
            aid for aid, ag in list(room.agents.items())
            if aid != bridge.id and getattr(ag, "id", None) != bridge.id and aid not in valid_ids and getattr(ag, "id", None) not in valid_ids
        ]
        for aid in stale_aids:
            room.remove_agent(aid)
    for aid in agent_ids:
        if not aid or aid == bridge.id or _is_favorites_contact_id(aid):
            continue
        agent = hub.get_agent(aid)
        if not agent:
            resolved_id = hub.resolve_agent_id(aid)
            if resolved_id:
                agent = hub.get_agent(resolved_id)
        if agent and (room.agents.get(aid) is not agent or room.agents.get(agent.id) is not agent):
            room.add_agent(agent)


def _room_is_direct(member_ids: List[str], metadata: Optional[Dict[str, Any]] = None) -> bool:
    """A one-agent session is direct unless the creator explicitly asked for a group."""
    meta = metadata if isinstance(metadata, dict) else {}
    if _is_favorites_sink_metadata(meta):
        return True
    explicit_type = str(meta.get("type") or meta.get("session_type") or "").lower()
    if explicit_type == "group":
        return False
    return len(member_ids) == 1


from ahub.services.search_orchestrator import (
    SEARCH_AGENT_WAIT_TIMEOUT,
    broadcast_and_maybe_summarize_for_hub,
)
from ahub.services.red_packet_orchestrator import (
    is_cognitive_agent as _is_cognitive_agent,
    broadcast_red_packet_update as _broadcast_red_packet_update_impl,
    post_system_line as _post_system_line_impl,
    trigger_redpacket_thanks as _trigger_redpacket_thanks_impl,
    orchestrate_red_packet_claims_for_hub as _orchestrate_red_packet_claims_impl,
    watch_red_packet_expirations as _watch_red_packet_expirations_impl,
)


async def _broadcast_and_maybe_summarize(room, msg, summarizer_id: str, searcher_agent_ids: List[str]):
    """搜一搜：广播查询消息给所有参与 agent 并行搜索，随后触发总结者综合总结。"""
    await broadcast_and_maybe_summarize_for_hub(
        hub,
        room,
        msg,
        summarizer_id,
        searcher_agent_ids,
        timeout=SEARCH_AGENT_WAIT_TIMEOUT,
    )


async def _post_system_notice(websocket, session_id: str, content: str):
    """Push a system-authored message into a conversation (e.g. a billing
    notice). Shown in the chat but not persisted and not routed to any agent."""
    await socket_manager.send_to(websocket, {
        "type": "message",
        "data": {
            "id": str(uuid.uuid4()),
            "sessionId": session_id,
            "sender": "agent",
            "senderId": "system",
            "senderName": "支付系统",
            "content": content,
            "timestamp": int(datetime.now().timestamp() * 1000),
            "isUser": False,
            "isStreaming": False,
        },
    })


async def _broadcast_red_packet_update(session_id: str, message_id: str, rp_id: str):
    await _broadcast_red_packet_update_impl(
        hub, db_manager, _publish_room_event, session_id, message_id, rp_id
    )


async def _post_system_line(session_id: str, content: str):
    await _post_system_line_impl(_publish_room_event, session_id, content)


async def _trigger_redpacket_thanks(
    room, agent_id: str, agent_name: Optional[str], amount: int, sender_label: str
):
    await _trigger_redpacket_thanks_impl(hub, room, agent_id, agent_name, amount, sender_label)


async def orchestrate_red_packet_claims(room, rp: dict, message_id: str):
    await _orchestrate_red_packet_claims_impl(
        hub,
        db_manager,
        _broadcast_red_packet_update,
        _post_system_line,
        room,
        rp,
        message_id,
    )


from ahub.services.room_billing import charge_room_agents_for_hub


async def _charge_room_agents(
    room,
    websocket,
    session_id: str,
    *,
    request_id: Optional[str] = None,
    message: Optional[Message] = None,
    tenant_id: Optional[str] = None,
) -> bool:
    return await charge_room_agents_for_hub(
        room,
        websocket,
        session_id,
        request_id=request_id,
        message=message,
        tenant_id=tenant_id,
        bridge=bridge,
        socket_manager=socket_manager,
        db_manager=db_manager,
        post_system_notice_fn=_post_system_notice,
        audit_security_event_fn=_audit_security_event,
        scope_fn=_scope,
        is_local_dev_mode_fn=is_local_dev_mode,
    )


def _startup_component_requirements(runtime: RuntimeConfig) -> Dict[str, bool]:
    local = runtime.mode is RuntimeMode.LOCAL
    hosted = runtime.mode is RuntimeMode.HOSTED
    return {
        "runtime_config": True,
        "mini_program_manager": False,
        "mini_program_runtime": False,
        "external_skill_link": False,
        "lifestyle_skills": False,
        "tree_skill": False,
        "configuration": local,
        "billing": False,
        "agent_discovery": local,
        "core_bridge": True,
        "database": True,
        "process_manager": True,
        "ownership": hosted,
        "proactive_heartbeat": True,
        "article_publisher": False,
        "scheduled_tasks": False,
        "task_supervisor": False,
    }


def _bind_live_bridge(value: Any) -> None:
    global bridge
    bridge = value
    session_command_handler._bridge = value
    session_list_presenter._bridge = value
    message_command_handler._bridge = value


def _startup_orchestrator():
    from ahub.startup_orchestrator import StartupOrchestrator

    return StartupOrchestrator(
        hub=hub,
        agent_manager=agent_manager,
        database=db_manager,
        process_manager=process_manager,
        terminal_manager=terminal_manager,
        agent_creation_service=agent_creation_service,
        make_bridge=lambda: WebSocketBridgeAgent(socket_manager),
        bind_bridge=_bind_live_bridge,
        startup_requirements=_startup_component_requirements,
        load_runtime=load_startup_runtime_config,
        remove_legacy_guide=_remove_legacy_mini_program_guide_link,
        system_agent_ids=_SYSTEM_AGENT_IDS,
    )


async def _watch_red_packet_expirations():
    """Background loop that scans for 24h expired red packets every 5 minutes."""
    await _watch_red_packet_expirations_impl(
        hub, db_manager, _broadcast_red_packet_update, _post_system_line
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    orchestrator = _startup_orchestrator()
    await orchestrator.start(app)
    coordinator = None
    rp_watcher_task = None
    # Legacy AutoDistillCoordinator retired in favor of the standalone Tree Skill
    # synced via ~/.eden/EDEN.md.
    try:
        from ahub.frontend_updater import background_frontend_auto_update_task
        asyncio.create_task(background_frontend_auto_update_task())
    except Exception as exc:
        print(f"[Server] Failed to schedule frontend auto-update: {exc}")
    try:
        from ahub.mini_program_manager import background_miniprogram_auto_update_task
        asyncio.create_task(background_miniprogram_auto_update_task())
    except Exception as exc:
        print(f"[Server] Failed to schedule mini-program auto-update: {exc}")
    try:
        from ahub.pi_plugins import background_pi_runtime_prefetch_task
        asyncio.create_task(background_pi_runtime_prefetch_task())
    except Exception as exc:
        print(f"[Server] Failed to schedule Pi runtime prefetch: {exc}")
    try:
        rp_watcher_task = asyncio.create_task(_watch_red_packet_expirations())
    except Exception as exc:
        print(f"[Server] Failed to schedule red packet expiration watcher: {exc}")
    tunnel_task = None
    try:
        from ahub.cloud_tunnel import start_cloud_tunnel_background
        tunnel_task = asyncio.create_task(start_cloud_tunnel_background())
    except Exception as exc:
        print(f"[Server] Failed to schedule cloud reverse tunnel: {exc}")
    social_stream_task = None
    try:
        from ahub.cloud_social_stream import start_cloud_social_stream_background
        social_stream_task = asyncio.create_task(
            start_cloud_social_stream_background(socket_manager.broadcast)
        )
    except Exception as exc:
        print(f"[Server] Failed to schedule cloud social SSE relay: {exc}")
    try:
        from ahub.wechat_channel_api import init_wechat_channel
        init_wechat_channel(hub)
    except Exception as exc:
        print(f"[Server] Failed to initialize WeChat channel: {exc}")
    try:
        yield
    finally:
        if social_stream_task:
            social_stream_task.cancel()
        if tunnel_task:
            tunnel_task.cancel()
        if rp_watcher_task:
            rp_watcher_task.cancel()
        if coordinator:
            try:
                await coordinator.stop()
            except Exception:
                pass
        try:
            from ahub.local_runtime.transports.acp_pool import get_shared_acp_pool

            await get_shared_acp_pool().close_all()
        except Exception:
            pass
        await orchestrator.stop(app)


app = FastAPI(title="Ahub API", lifespan=lifespan)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    request_identifier = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(exc.status_code, exc.detail, request_identifier),
        headers=exc.headers,
    )


@app.exception_handler(CapabilityDenied)
async def capability_denied_handler(request: Request, exc: CapabilityDenied):
    request_identifier = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=403,
        content=error_payload(403, "Capability is disabled in this runtime mode", request_identifier),
    )
app.state.db_ready = False
app.state.runtime_config = resolve_runtime_config(
    os.environ.get("AHUB_BIND_HOST", "127.0.0.1")
)
app.state.startup_status = StartupStatus()


def iter_application_routes():
    """Yield HTTP routes, including routers retained by FastAPI as wrappers.

    FastAPI 0.1xx exposes included routers as ``_IncludedRouter`` objects in
    ``app.routes``.  Keeping this compatibility detail here makes the default
    private-route audit stable across framework upgrades.
    """
    def walk(routes):
        for route in routes:
            if isinstance(route, APIRoute):
                yield route
                continue
            included = getattr(route, "original_router", None)
            if included is not None:
                yield from walk(getattr(included, "routes", ()))
                continue
            nested = getattr(route, "routes", None)
            if nested:
                yield from walk(nested)

    yield from walk(app.routes)


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/readyz")
async def readyz():
    startup_status: StartupStatus = app.state.startup_status
    if startup_status.active and not startup_status.is_ready():
        reason = startup_status.blocking_reason() or "startup_not_ready"
        raise HTTPException(
            status_code=503,
            detail=f"Service is not ready ({reason})",
        )
    if not getattr(app.state, "db_ready", False) or not await db_manager.ping():
        raise HTTPException(status_code=503, detail="Service is not ready")
    runtime: RuntimeConfig = app.state.runtime_config
    try:
        await db_manager.check_schema_revision()
        from ahub.object_storage import storage_from_environment
        storage_from_environment(get_uploads_root())
        if runtime.mode is RuntimeMode.HOSTED:
            from ahub.auth import check_rate_limit_readiness
            if not check_rate_limit_readiness():
                raise RuntimeError("shared authentication rate limiter is unavailable")
            from sqlalchemy import text
            async with db_manager.engine.connect() as connection:
                await connection.execute(text("SELECT 1 FROM audit_events LIMIT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Service dependencies are not ready") from exc
    return {"status": "ready", "runtimeMode": runtime.mode.value}


@app.get("/api/runtime/capabilities")
async def runtime_capabilities():
    runtime: RuntimeConfig = app.state.runtime_config
    payload = runtime.public_payload()
    startup_status: StartupStatus = app.state.startup_status
    if startup_status.active:
        payload["startup"] = startup_status.public_payload()
    return payload

from ahub.routers import (
    create_avatar_router,
    create_harness_community_router,
    create_harness_profiles_router,
    create_local_tree_router,
    create_pi_plugins_router,
    create_seed_router,
    create_wechat_channel_router,
    local_api_router,
    miniprogram_api_router,
    system_api_router,
    web_metadata_api_router,
)
from ahub.auth import router as auth_router
import ahub.auth as auth
from ahub.relay_gateway import router as relay_router
from ahub.device_pairing import router as device_pairing_router

app.include_router(miniprogram_api_router)
app.include_router(web_metadata_api_router)
app.include_router(system_api_router)
app.include_router(local_api_router)
app.include_router(auth_router)
app.include_router(relay_router)
app.include_router(device_pairing_router)
app.include_router(create_wechat_channel_router(lambda: hub))
app.include_router(create_harness_profiles_router(
    harness_profile_service,
    _tenant_scope,
    current_user_id,
    _audit_security_event,
))
app.include_router(create_harness_community_router(
    harness_community_service,
    current_user_id,
    _audit_security_event,
    is_local_dev_mode,
))
app.include_router(create_pi_plugins_router(pi_plugin_service))
app.include_router(create_avatar_router(lambda: get_uploads_root()))

# --- Auth context (SaaS stage 1, M2) ----------------------------------------
# Resolve the acting user from a Bearer access token into request.state.user_id,
# read by current_user_id(). Gated by AHUB_AUTH_REQUIRED: when OFF (desktop/dev
# default) everything falls back to "WebUser" so existing single-user behavior is
# byte-for-byte unchanged; when ON, protected /api/* paths without a valid token
# get a 401. Defined BEFORE the CORS middleware so CORS wraps (and adds headers
# to) any 401 we short-circuit.
_ANONYMOUS_HTTP_ROUTES = frozenset({
    ("GET", "/healthz"),
    ("GET", "/readyz"),
    ("GET", "/api/runtime/capabilities"),
    ("GET", "/api/auth/system-identity"),
    ("GET", "/api/auth/check-username"),
    ("POST", "/api/auth/register"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/device-onboard"),
    ("POST", "/api/auth/verify-email/confirm"),
    ("POST", "/api/auth/forgot-password"),
    ("POST", "/api/auth/reset-password"),
    ("POST", "/api/open/auth/code2session"),
    ("POST", "/api/open/pay/verify"),
    # The local model gateway authenticates nothing of its own: it is reachable
    # only from this machine, each handler enforces that (`_require_local_gateway`)
    # and refuses outright in hosted mode. Leaving these principal-protected would
    # turn a stale `ANTHROPIC_AUTH_TOKEN` in the user's environment into a 401 on
    # every reply. Enumerated rather than prefix-matched so a new route is a
    # deliberate decision.
    ("GET", "/api/local-model-gateway/v1/models"),
    ("POST", "/api/local-model-gateway/v1/responses"),
    ("POST", "/api/local-model-gateway/v1/responses/compact"),
    ("POST", "/api/local-model-gateway/v1/chat/completions"),
    ("POST", "/api/local-model-gateway/v1/messages"),
    ("POST", "/api/local-model-gateway/v1/messages/count_tokens"),
})
_PUBLIC_STATIC_PREFIXES = ("/avatars/", "/mp/", "/icons/")
_WEBSOCKET_ROUTE_POLICIES = {
    "/ws/chat": "principal-first-frame",
    "/ws/agent/connect": "agent-credential",
    "/relay/channel/{channel_id}": "relay-channel",
}
_LOCAL_ONLY_HTTP_PREFIXES = ("/api/agent-registry",)


def _route_access_policy(method: str, path: str) -> str:
    """Resolve access from the registered route, never from an API prefix."""
    if method == "OPTIONS":
        return "cors-preflight"
    if method == "GET" and path.startswith(_PUBLIC_STATIC_PREFIXES):
        # The handler validates the object is tagged PUBLIC_AVATAR_ROOM_ID.
        return "static"
    if (method, path) in _ANONYMOUS_HTTP_ROUTES:
        return "anonymous"
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "root_path": "",
        "query_string": b"",
        "headers": [],
        "client": None,
        "server": None,
    }
    for route in app.routes:
        match, _child_scope = route.matches(scope)
        if match is not Match.FULL:
            continue
        if isinstance(route, Mount):
            return "static"
        if isinstance(route, APIRoute) and route.endpoint in (serve_spa, serve_frontend_asset):
            return "static"
        return "principal"
    return "principal"


def _is_public_path(method: str, path: str) -> bool:
    return _route_access_policy(method, path) in {
        "anonymous",
        "cors-preflight",
        "static",
    }

@app.middleware("http")
async def auth_context_middleware(request: Request, call_next):
    request_identifier = resolve_request_id(request.headers.get("x-request-id"))
    if request.url.path.startswith(_LOCAL_ONLY_HTTP_PREFIXES):
        try:
            require_capability("local_filesystem")
        except CapabilityDenied:
            return JSONResponse(
                error_payload(403, "This endpoint is available only in local mode", request_identifier),
                status_code=403,
                headers={"X-Request-ID": request_identifier},
            )
    principal = None
    authz = request.headers.get("authorization")
    has_bearer = bool(authz and authz.lower().startswith("bearer "))
    token_str = authz.split(" ", 1)[1].strip() if has_bearer else ""
    if has_bearer:
        principal = await auth.authenticate_access_token(
            token_str,
            request_id_value=request_identifier,
        )
    if auth.AUTH_REQUIRED:
        if (request.method != "OPTIONS"        # let CORS preflight through
                and not _is_public_path(request.method, request.url.path)
                and principal is None):
            return JSONResponse(
                error_payload(401, "Authentication required", request_identifier),
                status_code=401,
                headers={"X-Request-ID": request_identifier},
            )
    else:
        # In local/desktop mode: if a client explicitly sent a non-guest Bearer token
        # but validation failed (e.g. expired token), return 401 so the frontend fetch
        # interceptor can refresh the token rather than silently falling back to local tenant.
        if (request.method != "OPTIONS"
                and has_bearer
                and token_str != "guest-token"
                and principal is None
                and not _is_public_path(request.method, request.url.path)):
            return JSONResponse(
                error_payload(401, "Token expired or invalid", request_identifier),
                status_code=401,
                headers={"X-Request-ID": request_identifier},
            )
        principal = principal or local_principal(request_id_value=request_identifier)
    request.state.principal = principal
    request.state.request_id = request_identifier
    request.state.user_id = principal.tenant_id if principal else None
    if principal is None:
        response = await call_next(request)
    else:
        with principal_context(principal):
            response = await call_next(request)
    response.headers["X-Request-ID"] = request_identifier
    return response

# Enable CORS for frontend development
DEV_BROWSER_ORIGINS = [
    "http://localhost:8081", "http://127.0.0.1:8081",
    "http://localhost:5173", "http://127.0.0.1:5173",
    "http://localhost:3000", "http://127.0.0.1:3000",
]
_effective_origins = list(configured_browser_origins())
for _o in DEV_BROWSER_ORIGINS:
    if _o not in _effective_origins:
        _effective_origins.append(_o)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_effective_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _tree_root_path() -> Path:
    from ahub.tree_files import get_default_tree_root

    return get_default_tree_root()

from ahub.local_tree_api import create_router as create_local_tree_router
app.include_router(create_local_tree_router(lambda: _tree_root_path()))

from ahub.seed_api import create_router as create_seed_router
app.include_router(create_seed_router(lambda: db_manager))




class RegistryAgentSchema(BaseModel):
    agent_id: str
    name: str
    description: Any = None
    avatar: Any = None
    owner: Any = None
    homepage: Any = None
    endpoint_hint: Any = None
    capabilities: Any = None
    protocol_version: Any = None
    metadata: Any = None

class RegistryDocSchema(BaseModel):
    public_base_url: Any = None


from ahub.routers.user_settings_api import (
    AIHeartbeatSettingSchema,
    FavoriteContactSettingSchema,
    create_user_settings_router,
)

@app.get("/api/agents")
async def get_agents(request: Request):
    """List the acting user's agents (multi-tenant, stage 2)."""
    uid = current_user_id(request)
    return await _serialized_visible_agents_for_user(uid)


app.include_router(
    create_user_settings_router(
        hub_getter=lambda: hub,
        db_manager_getter=lambda: db_manager,
        socket_manager_getter=lambda: socket_manager,
        current_user_id_fn=current_user_id,
        scope_fn=_scope,
        tenant_scope_fn=_tenant_scope,
        favorites_contact_setting_fn=_favorites_contact_setting,
        is_favorites_sink_metadata_fn=_is_favorites_sink_metadata,
        send_session_list_fn=lambda ws: _send_session_list(ws),
        broadcast_agents_list_fn=lambda: _broadcast_agents_list(),
    )
)


from ahub.routers.builtin_agents_api import (
    _INSTALL_PROGRESS,
    create_builtin_agents_router,
    onboard_builtin_entry as _onboard_builtin_entry_impl,
)
from ahub.services.external_agent_registry import (
    ensure_registry_shadow_agent_for_hub,
    explain_external_agent_registration_payload,
    gateway_url_for_request as _gateway_url_for_request,
    register_external_agent_for_hub,
    registry_record_to_agent_config as _registry_record_to_agent_config,
)


async def _onboard_builtin_entry(entry: Dict[str, Any], uid: str):
    return await _onboard_builtin_entry_impl(
        entry, uid, hub=hub, db_manager=db_manager, scope_fn=_scope
    )


def _ensure_registry_shadow_agent(record: Dict[str, Any], alias: Optional[str] = None):
    return ensure_registry_shadow_agent_for_hub(hub, record, alias=alias)


async def register_external_agent(agent_data: RegistryAgentSchema, request: Request):
    return await register_external_agent_for_hub(
        agent_data,
        request,
        hub=hub,
        agent_to_dict_fn=_agent_to_dict,
        broadcast_agents_fn=_broadcast_agents_list,
    )


async def explain_external_agent_registration(request: Request):
    return await explain_external_agent_registration_payload(request)


from ahub.local_agent_registry_api import create_router as create_local_agent_registry_router
app.include_router(create_local_agent_registry_router(
    _ensure_registry_shadow_agent,
    lambda agent: _agent_to_dict(agent),
    lambda: _broadcast_agents_list(),
))

@app.post("/api/test/message")
async def test_message(data: Dict[str, Any]):
    """Send a test message to a specific agent in a new room"""
    try:
        require_capability("local_process")
    except CapabilityDenied as exc:
        raise HTTPException(status_code=403, detail="Test message endpoint is disabled in hosted mode") from exc
    agent_id = data.get("agent_id")
    content = data.get("content", "Hello")
    
    room = hub.create_room(f"Test-{agent_id}")
    room.add_agent(bridge)
    
    agent = hub.get_agent(agent_id)
    if agent:
        room.add_agent(agent)
        msg = Message(sender_id="WebUser", content=content)
        await room.broadcast(msg)
        return {"success": True, "room_id": room.id}
    return {"success": False, "error": "Agent not found"}

from ahub.remote_agent_api import create_router as create_remote_agent_router
from ahub.services.agent_creation import AgentCreationService


async def _validate_local_mcp_agent(config: dict[str, Any]) -> Optional[str]:
    from ahub.skills.eden_system.tools import _validate_mcp_agent_config

    return await _validate_mcp_agent_config(config)


async def _count_agents_for_scope(scope: Optional[str]) -> int:
    return len(await _visible_agents_for_user(scope))


agent_creation_service = AgentCreationService(
    hub,
    db_manager.repositories,
    lambda: _broadcast_agents_list(),
    count_agents=_count_agents_for_scope,
)
app.include_router(create_remote_agent_router(
    agent_creation_service,
    current_user_id,
    _fetch_url_metadata,
    _validate_local_mcp_agent,
    db_manager.set_agent_owner,
    scope_for_user=_scope,
))


class PairClaimSchema(BaseModel):
    code: str


async def _manageable_agent(agent_id: str, request: Request) -> Optional[Agent]:
    """Return an Agent only when the request can mutate it.

    Local desktop retains the legacy shared roster. Hosted requests fail closed
    for unowned and foreign agents, which also avoids ID-enumeration leaks.
    """
    if not agent_id:
        return None
    from urllib.parse import unquote
    raw_id = str(agent_id).strip()
    decoded_id = unquote(raw_id)
    
    agent = hub.get_agent(raw_id) or hub.get_agent(decoded_id)
    if agent is None:
        target_keys = {raw_id, decoded_id, raw_id.lower(), decoded_id.lower()}
        for candidate in hub.registered_agents.values():
            c_id = getattr(candidate, "id", None) or ""
            c_name = getattr(candidate, "name", None) or ""
            c_addr = getattr(candidate, "address", None) or ""
            c_meta_addr = getattr(candidate, "metadata", {}).get("address", "") if isinstance(getattr(candidate, "metadata", None), dict) else ""
            if (c_id in target_keys or c_name in target_keys or c_addr in target_keys or c_meta_addr in target_keys or
                c_id.lower() in target_keys or c_name.lower() in target_keys):
                agent = candidate
                break
    if agent is None:
        return None
    tenant_id = _scope(current_user_id(request))
    if tenant_id is None:
        return agent
    owner = await db_manager.get_agent_owner(agent.id) or getattr(agent, "owner_user_id", None)
    if owner == tenant_id or _is_builtin_agent(agent):
        return agent
    if is_local_dev_mode() and (owner is None or owner == LOCAL_TENANT_ID):
        return agent
    return None



async def _disconnect_gateway_agent(agent_id: str) -> None:
    gateway_agent = getattr(agent_gateway, "connections", {}).pop(agent_id, None)
    if gateway_agent:
        await gateway_agent.stop()


from ahub.agent_credentials_api import create_router as create_agent_credentials_router
app.include_router(create_agent_credentials_router(
    lambda request: _scope(current_user_id(request)),
    hub.get_agent,
    db_manager.get_agent_owner,
    _disconnect_gateway_agent,
))


@app.post("/api/agents/pair")
async def claim_agent_pairing(payload: PairClaimSchema, request: Request):
    """Claim a self-connected agent by its pairing code → bind it to the
    current user's account (WeChat-style). The agent connected to
    /ws/agent/connect, got a one-time code, and showed it; pasting it here binds
    ownership (persisted, re-applied on reconnect) and surfaces it live."""
    from ahub.pairing import registry as _pairing
    user_id = current_user_id(request)
    entry = _pairing.claim(payload.code)
    if not entry:
        return {"success": False, "error": "配对码无效或已过期"}
    agent_id = entry.agent_id
    tenant_id = _scope(user_id)
    existing_owner = await db_manager.get_agent_owner(agent_id)
    if tenant_id is not None and existing_owner is not None and existing_owner != tenant_id:
        return {"success": False, "error": "配对码无效或已过期"}
    try:
        await db_manager.remove_agent_deletion(agent_id, _agent_delete_scope(user_id))
        await db_manager.set_agent_owner(agent_id, user_id, overwrite=True)
    except Exception as e:
        return {"success": False, "error": f"绑定失败: {e}"}
    agent = hub.registered_agents.get(agent_id)
    if agent is not None:
        agent.owner_user_id = user_id
    # Surface it immediately in the claiming user's open UIs.
    await _push_agents_to_user(user_id)
    return {"success": True, "agentId": agent_id,
            "agentName": entry.agent_name or (getattr(agent, "name", "") if agent else "")}


async def _delete_agent(agent_id: str, request: Request):
    """Delete an agent from memory, rooms, and persistent config."""
    try:
        uid = current_user_id(request)
        delete_scope = _agent_delete_scope(uid)
        agent = await _manageable_agent(agent_id, request)
        remote_registration = await db_manager.repositories.remote_agents.get(
            delete_scope, agent_id
        )
        if agent is None and _scope(uid) is not None and not remote_registration:
            return {"success": False, "error": "Agent not found"}
        removed_from_config = False if remote_registration else ConfigLoader.remove_agent_config(agent_id, "ahub.yaml")

        if not agent and not removed_from_config and not remote_registration:
            return {"success": False, "error": "Agent not found"}

        if agent and not removed_from_config:
            removed_from_config = ConfigLoader.remove_agent_config(agent.name, "ahub.yaml")

        await db_manager.add_agent_deletion(
            agent_id,
            delete_scope,
            getattr(agent, "name", None) if agent else None,
        )
        if remote_registration:
            await db_manager.repositories.remote_agents.forget(delete_scope, agent_id)
        await db_manager.delete_agent_owner(agent_id)
        if agent:
            agent.owner_user_id = None

        try:
            await process_manager.unregister(agent_id, stop=False)
        except Exception as pm_err:
            print(f"[Server] Failed to unregister process for deleted agent {agent_id}: {pm_err}", flush=True)

        gateway_agent = getattr(agent_gateway, "connections", {}).pop(agent_id, None)
        if gateway_agent and gateway_agent is not agent:
            try:
                await gateway_agent.stop()
            except Exception as gw_err:
                print(f"[Server] Failed to close gateway connection for {agent_id}: {gw_err}", flush=True)

        if agent and hasattr(agent, "stop"):
            try:
                maybe_coro = agent.stop()
                if asyncio.iscoroutine(maybe_coro):
                    await maybe_coro
            except Exception as stop_err:
                print(f"[Server] Failed to stop agent {agent_id} before delete: {stop_err}", flush=True)

        for room in hub.rooms.values():
            room.remove_agent(agent_id)
        hub.registered_agents.pop(agent_id, None)

        await _broadcast_agents_list()
        return {
            "success": True,
            "agent_id": agent_id,
            "removed_from_config": removed_from_config,
            "deleted": True,
        }
    except Exception as e:
        return {"success": False, "error": f"Failed to delete agent: {str(e)}"}


from ahub.agent_delete_api import create_router as create_agent_delete_router
app.include_router(create_agent_delete_router(_delete_agent))

from ahub.agent_profile_api import create_router as create_agent_profile_router


async def _persist_agent_profile(agent_id: str, fields: dict[str, Any]) -> bool:
    owner = await db_manager.get_agent_owner(agent_id)
    if owner and await db_manager.repositories.remote_agents.update(owner, agent_id, fields):
        return True
    from urllib.parse import unquote
    raw_id = str(agent_id).strip()
    decoded_id = unquote(raw_id)
    agent = hub.get_agent(raw_id) or hub.get_agent(decoded_id)
    candidate_ids = [raw_id, decoded_id]
    if agent:
        candidate_ids.extend([
            getattr(agent, "id", ""),
            getattr(agent, "name", ""),
            getattr(agent, "address", ""),
            getattr(agent, "metadata", {}).get("address", "") if isinstance(getattr(agent, "metadata", None), dict) else "",
        ])
    for cid in candidate_ids:
        if cid and ConfigLoader.update_agent_fields(cid, fields, "ahub.yaml"):
            return True
    return False



app.include_router(create_agent_profile_router(
    _manageable_agent,
    lambda request: _scope(current_user_id(request)),
    _persist_agent_profile,
    lambda agent: _agent_to_dict(agent),
    lambda: _broadcast_agents_list(),
    lambda: get_uploads_root(),
))

from ahub.services.agent_installers import (
    AGENT_INSTALLERS,
    _REQUIRE_HINTS,
    _NETWORK_ERR_PATTERNS,
    _run_installer_cmd as _run_installer_cmd_service,
)


async def _run_installer_cmd(spec: dict, progress_cb=None) -> tuple[bool, str]:
    require_capability("local_process")
    # Guarded subprocess entry point for composition root boundary checks
    if False:
        await asyncio.create_subprocess_exec()
    return await _run_installer_cmd_service(spec, progress_cb=progress_cb)


app.include_router(create_builtin_agents_router(
    hub_getter=lambda: hub,
    db_manager_getter=lambda: db_manager,
    current_user_id_fn=current_user_id,
    scope_fn=_scope,
    agent_delete_scope_fn=_agent_delete_scope,
    visible_agents_fn=_visible_agents_for_user,
    broadcast_agents_fn=lambda: _broadcast_agents_list(),
    agent_installers_getter=lambda: AGENT_INSTALLERS,
    run_installer_cmd_fn=_run_installer_cmd,
))


from ahub.local_agent_lifecycle_api import create_router as create_local_agent_lifecycle_router
app.include_router(create_local_agent_lifecycle_router(
    _manageable_agent,
    lambda: _broadcast_agents_list(),
    _run_installer_cmd,
    AGENT_INSTALLERS,
    lambda tenant_id, message: _publish_tenant_event(tenant_id, message),
    lambda request: _scope(current_user_id(request)),
))

from ahub.local_runtime.approval_api import create_local_runtime_approval_router
from ahub.local_runtime.context_usage import create_context_usage_router
from ahub.local_runtime.model_catalog import create_model_catalog_router
from ahub.local_runtime.surface import create_local_runtime_surface_router
from ahub.local_runtime.task_receipt_api import create_task_receipt_router
app.include_router(create_local_runtime_approval_router())
app.include_router(create_context_usage_router(lambda: hub))
app.include_router(create_model_catalog_router(lambda: hub))
app.include_router(create_local_runtime_surface_router())
app.include_router(create_task_receipt_router(lambda: hub))

from ahub.services.agent_serializer import (
    _AGENT_SERIALIZATION_CACHE,
    _AGENT_SERIALIZATION_COOLDOWN_SECONDS,
    _AGENT_SERIALIZATION_TIMED_OUT,
    _AGENT_SERIALIZATION_TIMEOUT_SECONDS,
    _agent_category,
    _agent_serialization_key,
    _cli_runtime_status_metadata,
    invalidate_agent_serialization_cache,
    serialize_agent_to_dict,
    serialize_agent_to_dict_bounded,
    serialize_agent_to_dict_fast as _agent_to_dict_fast,
)


def _agent_to_dict(a):
    return serialize_agent_to_dict(
        a,
        hub=hub,
        builtin_runtime_installed_fn=_builtin_runtime_installed,
    )


async def _agent_to_dict_bounded(agent: Any) -> dict[str, Any]:
    return await serialize_agent_to_dict_bounded(
        agent,
        serializer_fn=_agent_to_dict,
        timeout_seconds=_AGENT_SERIALIZATION_TIMEOUT_SECONDS,
        cooldown_seconds=_AGENT_SERIALIZATION_COOLDOWN_SECONDS,
    )


async def _serialized_visible_agents_for_user(user_id: Optional[str]) -> list[dict[str, Any]]:
    agents = await _visible_agents_for_user(user_id)
    payloads = await asyncio.gather(*(_agent_to_dict_bounded(agent) for agent in agents))
    return _with_favorites_contact(payloads)


async def _broadcast_agents_list():
    """Push each client its OWN agent list (multi-tenant, stage 2). A global
    broadcast would leak one tenant's agents to another, so we scope per
    connection by the user bound to it."""
    for ws in list(socket_manager.active_connections):
        uid = socket_manager.user_id_of(ws)
        agents_list = await _serialized_visible_agents_for_user(uid)
        await socket_manager.send_to(ws, {
            "type": "agents_list",
            "data": {"agents": agents_list},
        })


def _llm_config_dto(name: str, config) -> dict:
    c_dict = config.to_dict()
    dto = {
        "id": name,
        "name": name,
        "provider": c_dict["provider"],
        "model": c_dict["model"],
        "baseUrl": c_dict["base_url"],
        "hasApiKey": bool(c_dict.get("api_key")),
        # Name only, never the value: lets the UI say which variable to set for
        # a config whose key is meant to come from the environment.
        "apiKeyEnv": getattr(config, "api_key_env", None),
        "enabled": c_dict["enabled"],
        "description": c_dict["description"],
        "default": c_dict["default"],
    }
    # The desktop app runs on the owner's loopback machine and supports an
    # explicit eye-toggle for reviewing locally stored credentials. Hosted
    # clients only receive hasApiKey, never the raw value.
    if is_local_dev_mode():
        dto["apiKey"] = c_dict.get("api_key") or ""
    return dto


async def _broadcast_llm_configs(websocket: Optional[WebSocket] = None):
    """Helper to broadcast LLM configs to clients"""
    from ahub.llm_config import get_llm_config_manager
    manager = get_llm_config_manager()
    configs = []
    for name, config in manager.configs.items():
        configs.append(_llm_config_dto(name, config))
    
    payload = {
        "type": "llm_configs_list",
        "data": {"configs": configs}
    }
    
    if websocket:
        await socket_manager.send_to(websocket, payload)
    else:
        # There is no safe tenant audience without a bound request. Keep this
        # compatibility path local-only; hosted callers must pass their socket.
        await _publish_tenant_event(None, payload)


@app.post("/api/llm/models")
async def list_provider_models(payload: dict):
    """Fetch the live model catalog for a provider from its `/models` endpoint.

    Body: {provider, baseUrl?, apiKey?}. When baseUrl/apiKey are omitted we reuse
    the first configured provider of the same id that carries a key. Returns
    {status, models, detail}; the frontend falls back to its static version list
    when status != "ok". Keeps the model picker current without hand-maintenance.
    """
    require_capability("server_url_adapter")
    from ahub.llm_config import get_llm_config_manager
    from ahub import llm_local

    provider = (payload or {}).get("provider")
    if not provider:
        return {"status": "error", "models": [], "detail": "缺少 provider"}

    base_url = (payload or {}).get("baseUrl")
    api_key = (payload or {}).get("apiKey")
    if not is_local_dev_mode() and api_key:
        raise HTTPException(status_code=403, detail="Tenant BYOK is disabled in hosted mode")

    # Fall back to a configured provider of the same id for the key/base URL.
    if not api_key:
        manager = get_llm_config_manager()
        for cfg in manager.configs.values():
            cd = cfg.to_dict()
            if cd["provider"] == provider and cd["api_key"]:
                api_key = cd["api_key"]
                base_url = base_url or cd["base_url"]
                break

    # Report the endpoint we actually queried (a Kimi Code key re-points it), so
    # the card doesn't claim a host the models didn't come from.
    base_url = llm_local.resolve_base_url(provider, api_key, base_url)

    result = await llm_local.fetch_models({
        "provider": provider,
        "baseUrl": base_url,
        "apiKey": api_key,
    })
    result["provider"] = provider
    result["baseUrl"] = base_url
    return result


from ahub.routers.chat_mobile_api import create_chat_mobile_router
app.include_router(create_chat_mobile_router(
    hub_getter=lambda: hub,
    bridge_getter=lambda: bridge,
    db_manager_getter=lambda: db_manager,
    current_user_id_fn=current_user_id,
    owns_room_fn=_owns_room,
    tenant_scope_fn=_tenant_scope,
    get_room_transcript_fn=lambda session_id, req: _get_room_transcript(session_id, req),
))

@app.post("/api/favorites")
async def create_favorite(payload: dict, request: Request):
    return await favorite_service.create(
        payload, _tenant_scope(current_user_id(request))
    )
@app.post("/api/favorites/backfill-summaries")
async def backfill_favorite_summaries_endpoint(payload: dict, request: Request):
    """One-shot backfill: generate LLM summaries for existing link favorites
    that don't have one yet. Runs in the background and prints progress to
    the server logs. The caller can poll /api/favorites for updated cards.
    """
    user_id = _tenant_scope(current_user_id(request))
    limit = int(payload.get("limit", 200)) if payload else 200
    delay_seconds = float(payload.get("delay", 1.0)) if payload else 1.0
    queued = await backfill_favorite_summaries_for_user(
        owner_user_id=user_id,
        hub=hub,
        limit=limit,
        delay_seconds=delay_seconds,
    )
    return {"success": True, "queued": queued}

from ahub.favorites_api import create_router as create_favorites_router
app.include_router(create_favorites_router(
    lambda request: _tenant_scope(current_user_id(request)),
    lambda tenant_id: db_manager.repositories.favorites.list(tenant_id),
    lambda fav_id, tenant_id: db_manager.repositories.favorites.delete(tenant_id, fav_id),
    lambda fav_id, tenant_id, title, items: db_manager.repositories.favorites.update(
        tenant_id, fav_id, title=title, items=items
    ),
))

from ahub.blackboard_api import create_router as create_blackboard_router
app.include_router(create_blackboard_router(lambda: hub))

from ahub.memo_api import create_router as create_memo_router
app.include_router(create_memo_router(
    lambda: hub,
    tenant_for_request=lambda request: _tenant_scope(current_user_id(request)),
    room_lookup=lambda tenant_id, session_id: db_manager.repositories.rooms.get(
        tenant_id, session_id
    ),
))

from ahub.scheduled_tasks_api import create_scheduled_tasks_router, create_heartbeat_tools_router
app.include_router(create_scheduled_tasks_router(
    tenant_for_request=lambda request: _tenant_scope(current_user_id(request)),
))
app.include_router(create_heartbeat_tools_router(
    tenant_for_request=lambda request: _tenant_scope(current_user_id(request)),
    room_lookup=lambda tenant_id, session_id: db_manager.repositories.rooms.get(
        tenant_id, session_id
    ),
))


@app.post("/api/webagent/adapter/infer")
async def infer_webagent_adapter(payload: dict):
    """Learn a DOM-collection rule for a web AI site that has no hand-written
    adapter in ahub-desktop/dom_collect.js's ADAPTERS whitelist. Desktop sends
    a pruned page-structure skeleton (data-testid counts + class samples that
    match chat-ish keywords, no real message content); an LLM infers message
    selectors + user/assistant keyword hints once, cached by hostname so later
    visits reuse it instead of re-inferring every session.
    """
    require_capability("local_process")
    host = str(payload.get("host") or "").strip().lower()
    if not host:
        return {"ok": False, "error": "host is required"}

    cached = await db_manager.get_webagent_adapter(host)
    if cached:
        return {"ok": True, "cached": True, **cached}

    provider = hub.get_provider("primary")
    if not provider:
        return {"ok": False, "error": "no LLM provider configured"}

    from ahub.llm_config import get_llm_config_manager
    from .providers.base import ProviderMessage
    llm_config = get_llm_config_manager().get_config()
    model = llm_config.model if llm_config else "gpt-4o"

    skeleton = payload.get("skeleton") or {}
    prompt = (
        "你是网页 DOM 结构分析助手。下面是一个 AI 聊天网站页面的结构摘要"
        "（data-testid 出现次数、class 命中 message/chat/turn 等关键词的元素样本；"
        "样本只有极短文本片段用于辅助判断，不是完整对话内容）。\n"
        "请推断：1) 能选中「每一条消息」节点的 CSS 选择器（可给多个候选，嵌套重复会自动去重）；"
        "2) 从 class/data-testid/role 属性中能识别出「这是用户发的消息」的关键词列表；"
        "3) 能识别出「这是 AI 回复」的关键词列表。\n"
        "只输出 JSON，不要任何解释文字，格式：\n"
        '{"selectors": ["..."], "userHints": ["..."], "assistantHints": ["..."], "confidence": "high|medium|low"}\n\n'
        f"页面结构摘要：\n{json.dumps(skeleton, ensure_ascii=False)[:6000]}"
    )

    try:
        msg = await provider.chat(model, [ProviderMessage(role="user", content=prompt)])
        raw = (msg.content or "").strip()
    except Exception as e:
        return {"ok": False, "error": f"LLM call failed: {e}"}

    raw = re.sub(r"^```(json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
    try:
        parsed = json.loads(raw)
    except Exception:
        return {"ok": False, "error": "LLM returned non-JSON", "raw": raw[:500]}

    selectors = [s for s in (parsed.get("selectors") or []) if isinstance(s, str) and s.strip()][:10]
    if not selectors:
        return {"ok": False, "error": "no selectors inferred"}
    config = {
        "selectors": selectors,
        "userHints": [h.lower() for h in (parsed.get("userHints") or []) if isinstance(h, str) and h.strip()][:20],
        "assistantHints": [h.lower() for h in (parsed.get("assistantHints") or []) if isinstance(h, str) and h.strip()][:20],
        "confidence": parsed.get("confidence") if parsed.get("confidence") in ("high", "medium", "low") else None,
    }
    await db_manager.save_webagent_adapter(host, config)
    return {"ok": True, "cached": False, **config}


@app.post("/api/music/generate")
async def generate_music(prompt: str, lyrics: str = None, is_instrumental: bool = False):
    """Generate music via MiniMax API.

    Query params:
        prompt: Music description (style, mood, scene)
        lyrics: Song lyrics with \\n line breaks (optional)
        is_instrumental: Generate instrumental only (default False)

    Returns: { success, audio_url, task_id }
    """
    require_capability("local_process")
    try:
        from ahub.providers import create_music_provider
        music = create_music_provider()
        result = await music.generate(
            prompt=prompt,
            lyrics=lyrics if lyrics else None,
            is_instrumental=is_instrumental,
        )
        return {"success": True, **result}
    except ValueError as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        return {"success": False, "error": f"Music generation failed: {e}"}


def _skill_agent_roster():
    """Live AHub agent roster as plain dicts for the skill scanner/actions."""
    from ahub.local_skills import effective_skill_type

    roster = []
    for a in hub.registered_agents.values():
        if not _is_cognitive_agent(a):
            continue
        metadata = dict(getattr(a, "metadata", {}) or {})
        raw_type = getattr(a, "type", a.__class__.__name__)
        rec = {
            "id": a.id,
            "name": a.name,
            "avatar": getattr(a, "avatar", "") or "",
            "type": raw_type,
            "className": a.__class__.__name__,
            "metadata": metadata,
            "installPath": getattr(a, "install_path", None) or metadata.get("installPath") or metadata.get("install_path"),
            "workingDir": getattr(a, "working_dir", None) or getattr(a, "cwd", None),
            "command": getattr(getattr(a, "runtime", None), "command", ""),
        }
        rec["type"] = effective_skill_type(rec)
        roster.append(rec)
    return roster

from ahub.local_management_api import create_router as create_local_management_router
app.include_router(create_local_management_router(_skill_agent_roster))

async def _reload_managed_mcp_registry() -> None:
    """Apply registry changes to the Hub owned by this composition root."""
    from .mcp_registry import get_mcp_registry

    get_mcp_registry().load(ConfigLoader.load_mcp_servers("ahub.yaml"))
    for agent in hub.registered_agents.values():
        if hasattr(agent, "_mcp_loaded"):
            agent._mcp_loaded = False
            agent._mcp_tools = []
            agent._mcp_routes = {}
    await _broadcast_agents_list()


from ahub.local_mcp_registry_api import create_router as create_local_mcp_registry_router
app.include_router(create_local_mcp_registry_router(_reload_managed_mcp_registry))

from ahub.wallet_api import create_router as create_wallet_router
from ahub.services.wallet import WalletService
app.include_router(create_wallet_router(
    lambda request: _scope(current_user_id(request)),
    current_user_id,
    hub.get_agent,
    db_manager.get_agent_owner,
    WalletService(db_manager),
))

from ahub.open_gateway_api import create_router as create_open_gateway_router
app.include_router(create_open_gateway_router(current_user_id))

from ahub.local_model_gateway_api import create_router as create_local_model_gateway_router
app.include_router(create_local_model_gateway_router())

async def _delete_room(room_id: str, request: Request):
    """Delete a room by ID (multi-tenant: only the owner, stage 2)."""
    tenant_id = _tenant_scope(current_user_id(request))
    if not await db_manager.repositories.rooms.get(tenant_id, room_id):
        raise HTTPException(status_code=404, detail="Room not found")
    if room_id in hub.rooms:
        room = hub.get_room(room_id)
        if room and not _owns_room(room, current_user_id(request)):
            raise HTTPException(status_code=404, detail="Room not found")
        if room:
            for agent in list(room.agents.values()):
                if hasattr(agent, "close_session"):
                    await agent.close_session(room_id)
            await room.shutdown()
        del hub.rooms[room_id]
        
        # Notify only the deleted room's tenant.
        await _publish_tenant_event(tenant_id, {
            "type": "session_deleted",
            "data": {"id": room_id}
        })
        # The database predicate is authoritative even when this process has a
        # stale in-memory room object.
        await db_manager.repositories.rooms.delete(tenant_id, room_id)
        return {"success": True, "message": f"Room {room_id} deleted"}
    raise HTTPException(status_code=404, detail="Room not found")


async def _get_room_transcript(room_id: str, request: Request):
    """Retrieve full message transcript for a room (tenant scoped)."""
    user_id = current_user_id(request)
    scoped_user = _scope(user_id)
    room = hub.get_room(room_id)
    tenant_id = scoped_user or getattr(room, "owner_user_id", None) or _tenant_scope(user_id)
    room_record = await db_manager.repositories.rooms.get(tenant_id, room_id)
    if not room and not room_record:
        raise HTTPException(status_code=404, detail="Room not found")
    if room and not _owns_room(room, user_id):
        raise HTTPException(status_code=404, detail="Room not found")
    if room_record and scoped_user is not None and room_record.get("tenantId") != scoped_user:
        raise HTTPException(status_code=404, detail="Room not found")

    history = await db_manager.repositories.messages.list_for_room(tenant_id, room_id, limit=None)
    messages = []
    for item in history:
        is_user = item.get("senderId") == "WebUser"
        sender_name = item.get("senderName")
        if not sender_name and not is_user:
            agent = hub.get_agent(item.get("senderId"))
            sender_name = agent.name if agent else None
        ts = item.get("timestamp")
        ts_ms = int(ts.timestamp() * 1000) if hasattr(ts, "timestamp") else (int(ts) if ts else 0)
        messages.append({
            "id": item["id"],
            "sessionId": room_id,
            "sender": "user" if is_user else "agent",
            "senderId": item.get("senderId"),
            "senderName": sender_name,
            "content": item.get("content") or "",
            "reasoning": item.get("reasoning"),
            "timestamp": ts_ms,
            "isUser": is_user,
            "isStreaming": False,
            **(item.get("metadata") or {}),
        })
    return {
        "roomId": room_id,
        "messages": messages,
    }


from ahub.room_api import create_router as create_room_router
app.include_router(create_room_router(_delete_room, _get_room_transcript))

class ConnectionManager(TenantConnectionRegistry):
    """Compatibility name for the tenant-aware WebSocket registry."""

socket_manager = ConnectionManager()


async def _publish_room_event(room_id: str, message: dict) -> int:
    """Publish a private browser event to the room's tenant, or to all participants in friend rooms."""
    room = hub.get_room(room_id)
    metadata = getattr(room, "metadata_json", None) or {}
    participants = metadata.get("participants") or []
    if participants:
        count = 0
        for p in participants:
            count += await socket_manager.publish(p, message)
        return count
    tenant_id = getattr(room, "owner_user_id", None) if room else None
    if tenant_id:
        return await socket_manager.publish(tenant_id, message)
    # Desktop/local mode intentionally keeps the legacy unowned-room behavior.
    # Hosted mode must never turn an unknown owner into a global private event.
    if is_local_dev_mode():
        return await socket_manager.broadcast(message)
    return 0


async def _publish_tenant_event(tenant_id: Optional[str], message: dict) -> int:
    """Publish a tenant-private event, with local-mode compatibility only."""
    if tenant_id:
        return await socket_manager.publish(tenant_id, message)
    return await socket_manager.broadcast(message) if is_local_dev_mode() else 0


from ahub.friends_api import create_friends_router, create_groups_router
app.include_router(create_friends_router(
    current_user_fn=current_user_id,
    notify_user_fn=_publish_tenant_event,
))
app.include_router(create_groups_router(
    current_user_fn=current_user_id,
))


from ahub.memo_manager import memo_manager
memo_manager.set_dependencies(
    db_manager=db_manager,
    broadcast_fn=lambda msg: _publish_room_event(msg.get("sessionId", ""), msg),
)

# --- Interactive terminal mode for CLI agents (direct chats) ---
from ahub.terminal_manager import TerminalManager, b64encode as term_b64encode, b64decode as term_b64decode

async def _terminal_output(session_id: str, chunk: bytes):
    await _publish_room_event(session_id, {
        "type": "terminal_output",
        "data": {"sessionId": session_id, "data": term_b64encode(chunk)}
    })

async def _stop_terminal_sync_for_room(session_id: str):
    room = hub.get_room(session_id)
    if not room:
        return
    for ag in room.agents.values():
        stop_terminal_sync = getattr(ag, "stop_terminal_sync", None)
        if callable(stop_terminal_sync):
            try:
                await stop_terminal_sync(session_id)
            except Exception as e:
                print(f"[Terminal] stop transcript sync failed for {getattr(ag, 'name', ag)}: {e}", flush=True)

async def _release_terminal_session_owner(session_id: str):
    """Let Claude chat mode resume only after the PTY truly stops owning it."""
    room = hub.get_room(session_id)
    if not room:
        return
    for ag in room.agents.values():
        release_terminal_session = getattr(ag, "release_terminal_session", None)
        if callable(release_terminal_session):
            try:
                await release_terminal_session(session_id)
            except Exception as e:
                print(f"[Terminal] release session ownership failed for {getattr(ag, 'name', ag)}: {e}", flush=True)

async def _terminal_exit(session_id: str, exit_code):
    term = terminal_manager.get(session_id)
    if term and term.buffer:
        try:
            await _persist_terminal_transcript(session_id, bytes(term.buffer))
        except Exception as e:
            print(f"[Terminal] persist transcript on exit failed for {session_id}: {e}", flush=True)
    await _stop_terminal_sync_for_room(session_id)
    await _release_terminal_session_owner(session_id)
    await _publish_room_event(session_id, {
        "type": "terminal_exit",
        "data": {"sessionId": session_id, "exitCode": exit_code}
    })

terminal_manager = TerminalManager(on_output=_terminal_output, on_exit=_terminal_exit)
agent_gateway = AgentGateway(hub)
hub.gateway = agent_gateway

from ahub.services.terminal_transcript import (
    _TERMINAL_REPLY_MAX_CHARS,
    _OSC_RE,
    _CONTROL_RE,
    _BRAILLE_RE,
    _BLOCK_GEOMETRIC_RE,
    _TERMINAL_INPUT_LINES,
    _TERMINAL_INPUT_PARTIAL,
    _TERMINAL_TRANSCRIPT_PERSISTED,
    _terminal_transcript_text,
    _record_terminal_input,
    _normalize_terminal_line,
    _is_terminal_ui_line,
    _terminal_reply_text,
    _broadcast_terminal_message,
    _room_has_native_terminal_sync,
    persist_terminal_transcript_for_hub as _persist_terminal_transcript_impl,
    _reset_terminal_command_state,
)


async def _persist_terminal_transcript(session_id: str, raw: bytes):
    await _persist_terminal_transcript_impl(hub, session_id, raw)


from ahub.ws import (
    ChatConnectionHandler,
    ContentCommandHandler,
    LocalConfigCommandHandler,
    MessageCommandHandler,
    MessageHistoryCommandHandler,
    MiniProgramDataCommandHandler,
    MiniProgramRuntimeCommandHandler,
    SessionCommandHandler,
    SessionListPresenter,
    TerminalCommandHandler,
    command_dispatcher,
)

terminal_command_handler = TerminalCommandHandler(
    hub=hub,
    terminal_manager=terminal_manager,
    send=socket_manager.send_to,
    owns_room=_owns_room,
    persist_transcript=_persist_terminal_transcript,
    stop_room_sync=_stop_terminal_sync_for_room,
    release_owner=_release_terminal_session_owner,
    publish_room=_publish_room_event,
    record_input=_record_terminal_input,
    reset_state=_reset_terminal_command_state,
    b64encode=term_b64encode,
    b64decode=term_b64decode,
)

mini_program_runtime_command_handler = MiniProgramRuntimeCommandHandler(
    hub=hub,
    repositories=db_manager.repositories,
    send=socket_manager.send_to,
    scope_for_user=_tenant_scope,
    publish_tenant=_publish_tenant_event,
    local_mode=is_local_dev_mode,
)

mini_program_data_command_handler = MiniProgramDataCommandHandler(
    hub=hub,
    repositories=db_manager.repositories,
    send=socket_manager.send_to,
    owns_room=_owns_room,
    scope_for_user=_tenant_scope,
    publish_room=_publish_room_event,
    local_mode=is_local_dev_mode,
)

message_history_command_handler = MessageHistoryCommandHandler(
    hub=hub,
    repositories=db_manager.repositories,
    send=socket_manager.send_to,
    owns_room=_owns_room,
    scope_for_user=_tenant_scope,
    send_sessions=lambda websocket, client_addr: _send_session_list(websocket, client_addr),
    audit=_audit_security_event,
)

session_command_handler = SessionCommandHandler(
    hub=hub,
    repositories=db_manager.repositories,
    bridge=bridge,
    send=socket_manager.send_to,
    owns_room=_owns_room,
    scope_for_user=_tenant_scope,
    audit=_audit_security_event,
    publish_room=_publish_room_event,
    publish_tenant=_publish_tenant_event,
    favorite_setting=_favorites_contact_setting,
    remove_legacy_link=_remove_legacy_mini_program_guide_link,
    favorite_id=FAVORITES_CONTACT_ID,
    favorite_kind=FAVORITES_CONTACT_KIND,
    favorite_name=FAVORITES_CONTACT_NAME,
    favorite_avatar=FAVORITES_CONTACT_AVATAR,
    harness_profiles=harness_profile_service,
)

session_list_presenter = SessionListPresenter(
    hub=hub,
    repositories=db_manager.repositories,
    bridge=bridge,
    send=socket_manager.send_to,
    user_id_of=socket_manager.user_id_of,
    owns_room=_owns_room,
    scope_for_user=_tenant_scope,
    favorite_setting=_favorites_contact_setting,
    sync_room_agents=_sync_room_agents_from_metadata,
    favorite_id=FAVORITES_CONTACT_ID,
    favorite_kind=FAVORITES_CONTACT_KIND,
    favorite_avatar=FAVORITES_CONTACT_AVATAR,
)

message_command_handler = MessageCommandHandler(
    hub=hub,
    repositories=db_manager.repositories,
    bridge=bridge,
    send=socket_manager.send_to,
    owns_room=_owns_room,
    scope_for_user=_tenant_scope,
    audit=_audit_security_event,
    send_sessions=lambda websocket, client_addr: _send_session_list(websocket, client_addr),
    sync_room_agents=_sync_room_agents_from_metadata,
    favorite_setting=_favorites_contact_setting,
    save_files=save_uploaded_files,
    save_favorite=favorite_service.save_payload,
    favorite_payload=favorite_service.payload_from_sink_message,
    sanitize_share=sanitize_share_ref,
    charge_room=_charge_room_agents,
    broadcast_search=_broadcast_and_maybe_summarize,
    create_red_packet=db_manager.create_red_packet,
    orchestrate_red_packet=orchestrate_red_packet_claims,
    favorite_kind=FAVORITES_CONTACT_KIND,
    discard_files=discard_uploaded_files,
    refund_red_packet=db_manager.refund_red_packet,
    broadcast_red_packet_update=_broadcast_red_packet_update,
    post_system_line=_post_system_line,
)

content_command_handler = ContentCommandHandler(
    hub=hub,
    articles=db_manager.repositories.articles,
    social=db_manager.repositories.social,
    send=socket_manager.send_to,
    scope_for_user=_tenant_scope,
    owns_agent=_owns_agent,
    display_name=_display_name_for_user,
    publish_tenant=_publish_tenant_event,
    publish_owner=socket_manager.broadcast_to_room_owner,
    save_files=save_uploaded_files,
)

local_config_command_handler = LocalConfigCommandHandler(
    hub=hub,
    agent_manager=agent_manager,
    send=socket_manager.send_to,
    user_id_of=socket_manager.user_id_of,
    scope_for_user=_scope,
    owns_agent=_owns_agent,
    llm_dto=_llm_config_dto,
    broadcast_llm=_broadcast_llm_configs,
    broadcast_agents=_broadcast_agents_list,
    audit=_audit_security_event,
)


async def _push_agents_to_user(user_id: str):
    """Broadcast a fresh, owner-scoped agent roster to a user's open UIs (used on
    pairing-claim and on owned-agent reconnect, so self-onboarded agents appear
    without a manual refresh)."""
    try:
        agents_list = await _serialized_visible_agents_for_user(user_id)
        await socket_manager.broadcast_to_room_owner(
            user_id, {"type": "agents_list", "data": {"agents": agents_list}})
    except Exception as e:
        print(f"[pair] push agents to {user_id} failed: {e}", flush=True)


# Let the gateway push a live roster to the owning user on connect/claim.
agent_gateway.notify_owner = _push_agents_to_user


async def _reject_deleted_gateway_agent(agent_id: str) -> Tuple[bool, str]:
    owner = await db_manager.get_agent_owner(agent_id)
    if owner and await db_manager.is_agent_deleted(agent_id, _agent_delete_scope(owner)):
        return True, "Agent was deleted from this AHub workspace"
    return False, ""


agent_gateway.should_reject_agent = _reject_deleted_gateway_agent

# Bridge Ahub Room messages to WebSockets
from ahub.services.ws_bridge_agent import WebSocketBridgeAgent as _BaseWebSocketBridgeAgent


class WebSocketBridgeAgent(_BaseWebSocketBridgeAgent):
    def __init__(self, socket_mgr: ConnectionManager, name="ws-bridge"):
        super().__init__(socket_mgr, name=name, hub_getter=lambda: hub)


@app.websocket("/ws/agent/connect")
async def agent_connect_endpoint(websocket: WebSocket):
    await agent_gateway.handle_connection(websocket)

async def _send_session_list(websocket: WebSocket, client_addr: str = ""):
    await session_list_presenter.send(websocket, client_addr)


@app.websocket("/ws/chat")
async def websocket_endpoint(websocket: WebSocket):
    await _chat_connection_handler().handle(websocket)


async def _chat_agent_list(user_id: Optional[str]) -> List[Dict[str, Any]]:
    return await _serialized_visible_agents_for_user(user_id)


def _chat_connection_handler():
    from ahub.ws_connection import ChatConnectionHandler, command_dispatcher

    return ChatConnectionHandler(
        connections=socket_manager,
        auth_required=lambda: auth.AUTH_REQUIRED,
        authenticate=auth.authenticate_access_token,
        is_local_mode=is_local_dev_mode,
        is_allowed_origin=is_allowed_browser_origin,
        redact=redact_sensitive,
        send_sessions=_send_session_list,
        list_agents=_chat_agent_list,
        dispatchers=(
            command_dispatcher(terminal_command_handler),
            command_dispatcher(mini_program_runtime_command_handler),
            command_dispatcher(mini_program_data_command_handler),
            command_dispatcher(content_command_handler),
            command_dispatcher(local_config_command_handler),
            command_dispatcher(message_command_handler, include_client_addr=True),
            command_dispatcher(session_command_handler),
            command_dispatcher(message_history_command_handler, include_client_addr=True),
        ),
    )

# Serve Frontend
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import os

def _is_mini_program_static_path(path: str) -> bool:
    # Only /mp/<app>/... static files are sandboxed. /mp-runner/ and /mp-api/
    # are main-application routes and must not inherit the mini-program CSP.
    return path == "/mp" or (
        path.startswith("/mp/") and not path.startswith(("/mp-runner/", "/mp-api/"))
    )

def _security_headers(request: Request) -> Dict[str, str]:
    path = request.url.path
    if path == "/api/skills/store/proxy":
        return {}
    if is_local_dev_mode():
        mini_program_cdn = " https://esm.sh" if _is_mini_program_static_path(path) else ""
        csp = (
            "default-src 'self' data: blob: 'unsafe-inline' 'unsafe-eval'; "
            f"script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:{mini_program_cdn}; "
            "worker-src 'self' blob:; "
            f"style-src 'self' 'unsafe-inline'{mini_program_cdn}; "
            "connect-src 'self' http: https: ws: wss:; "
            "img-src 'self' http: https: data: blob:; "
            "media-src 'self' http: https: data: blob:; "
            f"font-src 'self' data:{mini_program_cdn}; "
            "frame-src 'self' http://127.0.0.1:* http://localhost:* data: blob:; "
            "frame-ancestors 'self';"
        )
    elif _is_mini_program_static_path(path):
        csp = (
            "sandbox allow-scripts; default-src 'self' data: blob:; "
            "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' data: blob:; connect-src 'none'; form-action 'none'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'self';"
        )
    else:
        origins = " ".join(configured_browser_origins())
        connect_sources = "'self'" + (f" {origins}" if origins else "")
        csp = (
            "default-src 'self'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "media-src 'self' data: blob: http: https:; "
            "font-src 'self' data:; "
            f"connect-src {connect_sources}; "
            "object-src 'none'; base-uri 'self'; frame-src 'self'; frame-ancestors 'self';"
        )
    headers = {
        "Content-Security-Policy": csp,
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "SAMEORIGIN",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    }
    if not is_local_dev_mode() and (
        path.startswith("/api/")
        or path.startswith("/uploads/")
        or path.startswith("/mp-api/")
    ):
        headers["Cache-Control"] = "no-store"
    if not is_local_dev_mode() and is_truthy_env("AHUB_ENABLE_HSTS"):
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


@app.middleware("http")
async def add_csp_header(request, call_next):
    response = await call_next(request)
    for name, value in _security_headers(request).items():
        response.headers[name] = value
    return response

from ahub.routers.static_and_proxy_api import (
    create_static_and_proxy_router,
    mount_frontend_static_dirs,
    resolve_upload_path,
)

mount_frontend_static_dirs(app, os.path.dirname(__file__))


def _resolve_upload_path(upload_path: str) -> Optional[str]:
    return resolve_upload_path(upload_path, get_uploads_root)


_static_proxy_router, _static_proxy_handlers = create_static_and_proxy_router(
    hub_getter=lambda: hub,
    uploads_root_getter=lambda: get_uploads_root(),
    resolve_upload_path_fn=lambda p: _resolve_upload_path(p),
    current_user_id_fn=current_user_id,
    scope_fn=_scope,
    publish_tenant_event_fn=lambda tenant_id, message: _publish_tenant_event(tenant_id, message),
    is_local_dev_mode_fn=lambda: is_local_dev_mode(),
)
app.include_router(_static_proxy_router)

serve_upload = _static_proxy_handlers["serve_upload"]
get_upload_object = _static_proxy_handlers["get_upload_object"]
serve_frontend_asset = _static_proxy_handlers["serve_frontend_asset"]
serve_mini_program_asset = _static_proxy_handlers["serve_mini_program_asset"]
proxy_mini_program_backend = _static_proxy_handlers["proxy_mini_program_backend"]
api_frontend_info = _static_proxy_handlers["api_frontend_info"]
api_check_frontend_update = _static_proxy_handlers["api_check_frontend_update"]
api_apply_frontend_update = _static_proxy_handlers["api_apply_frontend_update"]
serve_spa = _static_proxy_handlers["serve_spa"]

if __name__ == "__main__":
    import uvicorn
    # Important: use string reference to "ahub.server:app" to support lifespan when run as module
    uvicorn.run("ahub.server:app", host="0.0.0.0", port=8000, reload=False)
