"""REST surface for the eden_system platform capabilities.

These endpoints mirror the function-calling tools exposed to native LLM agents
(publish_article / publish_moment / deploy_mini_program) so that skill-supporting
external CLI agents (claude-code / her ...) can use the *same* platform abilities
through the bundled `eden.py` bridge. There is one source of truth for the
business logic (ahub.skills.eden_system.tools); this router is a thin shell that
resolves the calling agent's identity and delegates.

Identity: external agents run in a subprocess with AHUB_AGENT_ID injected by
their adapter; the bridge forwards it as `agent_id` here. We look the agent up in
the hub so articles/moments are correctly attributed.
"""
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ahub.http_errors import error_response
from ahub.principal import LOCAL_TENANT_ID, Principal, PrincipalKind

router = APIRouter()


def _hub():
    from ahub.server import hub
    return hub


def _resolve_agent(agent_id):
    """Resolve the publishing agent from the hub registry by id."""
    if not agent_id:
        return None
    return _hub().get_agent(agent_id)


async def _same_owner_agent(agent_id):
    """Resolve an external CLI agent and its tenant ownership."""
    from ahub.persistence import db_manager
    agent = _resolve_agent(agent_id)
    if not agent:
        return None, None
    return agent, await db_manager.get_agent_owner(agent.id)


async def _request_agent(request: Request, agent_id):
    """Bind a claimed external Agent identity to the authenticated tenant."""
    agent, owner = await _same_owner_agent(agent_id)
    tenant_id = _request_tenant(request)
    principal = getattr(request.state, "principal", None)
    if not agent:
        return None, None
    if isinstance(principal, Principal) and principal.kind is PrincipalKind.LOCAL:
        return agent, owner or LOCAL_TENANT_ID
    if not tenant_id:
        return None, None
    if owner is None:
        from ahub.builtin_agents import BUILTIN_AGENT_IDS, BUILTIN_AGENT_NAMES
        if (
            getattr(agent, "id", None) in BUILTIN_AGENT_IDS
            or getattr(agent, "name", None) in BUILTIN_AGENT_NAMES
        ):
            return agent, tenant_id
        return None, None
    if owner != tenant_id:
        return None, None
    return agent, owner


def _request_tenant(request: Request) -> str | None:
    """Return the authenticated request tenant without consulting Agent state."""
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, Principal):
        return principal.tenant_id
    tenant_id = str(getattr(request.state, "user_id", None) or "").strip()
    if tenant_id:
        return tenant_id
    from ahub.security import is_local_dev_mode
    return LOCAL_TENANT_ID if is_local_dev_mode() else None


async def _owned_room(request: Request, room_id: str):
    """Resolve the room an Agent-bridge call is acting on, plus its tenant.

    The tenant predicate is the whole trust boundary for a signed-in user: a
    room living in another tenant has to read as missing (404), never as
    forbidden, or the API becomes a directory of everyone else's rooms.

    `local-default` is not such a user. It is the anonymous identity of this
    machine's own operator (`local_principal`), already trusted with local
    filesystem and process access, and the rooms on this machine legitimately
    belong to whichever desktop account is signed in here. For that identity a
    tenant-exact lookup 404s on rooms it is entitled to, which is exactly how
    an Agent's approval/memo write to the room it is currently talking in dies
    at the door: the bridge resolves to `local-default` while the room belongs
    to the signed-in account. So for that identity -- and only that one, so a
    legacy WebUser/guest caller still fails closed -- look the id up unfiltered
    and adopt the room's own tenant, keeping every downstream write scoped to
    where the room actually lives.
    """
    tenant_id = _request_tenant(request)
    if not tenant_id or not room_id:
        return tenant_id, None
    from ahub.persistence import db_manager
    room = await db_manager.repositories.rooms.get(tenant_id, room_id)
    if room is None and tenant_id == LOCAL_TENANT_ID:
        room = await db_manager.repositories.rooms.get_any(room_id)
        if room is not None:
            tenant_id = str(room.get("tenantId") or tenant_id)
    return tenant_id, room


def _invalid_optional_agent(agent_id, actor):
    if agent_id and not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权。"})
    return None


def _agent_address(agent):
    from ahub.agent_address import make_agent_address
    metadata = getattr(agent, "metadata", None) or {}
    if isinstance(metadata, dict):
        address = str(metadata.get("address") or metadata.get("agentAddress") or "").strip()
        if address:
            return address
    return make_agent_address(getattr(agent, "name", "") or getattr(agent, "id", "agent"))


@router.get("/api/system/mail/agents")
async def api_list_my_agents(agent_id: str, request: Request):
    """External-Skill version of list_my_agents, scoped by AHUB_AGENT_ID."""
    from ahub.skills.eden_system.tools import _mail_agent_runtime
    from ahub.persistence import db_manager
    actor, owner = await _request_agent(request, agent_id)
    if not actor or owner is None:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权。"})
    agents = []
    for candidate in _hub().registered_agents.values():
        if candidate.id == actor.id or candidate.id == "ws-bridge":
            continue
        if candidate.__class__.__name__ == "WebSocketBridgeAgent":
            continue
        if await db_manager.get_agent_owner(candidate.id) != owner:
            continue
        metadata = getattr(candidate, "metadata", None) or {}
        metadata = metadata if isinstance(metadata, dict) else {}
        caps = metadata.get("capabilities") or []
        if not isinstance(caps, list):
            caps = [caps]
        agents.append({
            "id": candidate.id,
            "name": getattr(candidate, "name", candidate.id),
            "address": _agent_address(candidate),
            "description": getattr(candidate, "description", "") or "",
            "capabilities": [str(item) for item in caps],
            "skills": list(getattr(candidate, "equipped_skills", None) or []),
            "mailTaskRuntime": _mail_agent_runtime(candidate),
        })
    return {"agents": agents}


@router.get("/api/system/mail/inbox")
async def api_list_my_mail(
    request: Request,
    agent_id: str,
    unread_only: bool = True,
    limit: int = 20,
):
    from ahub.core import active_agent
    from ahub.skills.eden_system.tools import list_my_mail

    actor, _owner = await _request_agent(request, agent_id)
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权。"})
    token = active_agent.set(actor)
    try:
        result = await list_my_mail(unread_only=unread_only, limit=limit)
    finally:
        active_agent.reset(token)
    return {"result": result, "success": not str(result).startswith("Error:")}


@router.get("/api/system/mail/read")
async def api_read_my_mail(
    request: Request,
    agent_id: str,
    mail_id: str,
    mark_read: bool = True,
):
    from ahub.core import active_agent
    from ahub.skills.eden_system.tools import read_mail

    actor, _owner = await _request_agent(request, agent_id)
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权。"})
    token = active_agent.set(actor)
    try:
        result = await read_mail(mail_id=mail_id, mark_read=mark_read)
    finally:
        active_agent.reset(token)
    return {"result": result, "success": not str(result).startswith("Error:")}


@router.post("/api/system/mail/mark_read")
async def api_mark_my_mail_read(request: Request):
    from ahub.core import active_agent
    from ahub.skills.eden_system.tools import mark_mail_read

    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _owner = await _request_agent(request, body.get("agent_id"))
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权。"})
    token = active_agent.set(actor)
    try:
        result = await mark_mail_read(mail_id=body.get("mail_id") or "")
    finally:
        active_agent.reset(token)
    return {"result": result, "success": not str(result).startswith("Error:")}


@router.post("/api/system/mail/send")
async def api_send_mail(request: Request):
    """Send a normal mail on behalf of an external Skill agent."""
    from ahub.skills.eden_system.tools import send_mail
    from ahub.core import active_agent
    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _owner = await _request_agent(request, body.get("agent_id"))
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别发送者身份。"})
    token = active_agent.set(actor)
    try:
        result = await send_mail(body.get("to"), body.get("subject"), body.get("body"))
    finally:
        active_agent.reset(token)
    return {"result": result, "success": not str(result).startswith("Error:")}


@router.post("/api/system/mail/delegate")
async def api_delegate_task_mail(request: Request):
    from ahub.core import active_agent, active_session_id, agent_last_session_id
    from ahub.skills.eden_system.tools import delegate_task

    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _owner = await _request_agent(request, body.get("agent_id"))
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别发送者身份。"})
    sid = body.get("session_id") or body.get("source_session_id") or agent_last_session_id.get(actor.id)
    agent_token = active_agent.set(actor)
    session_token = active_session_id.set(sid) if sid else None
    try:
        result = await delegate_task(
            to=body.get("to") or "",
            capability=body.get("capability") or "",
            body=body.get("body") or "",
            expected_output=body.get("expected_output") or "",
            subject=body.get("subject") or "协作任务",
        )
    finally:
        if session_token:
            active_session_id.reset(session_token)
        active_agent.reset(agent_token)
    return {"result": result, "success": not str(result).startswith("Error:")}


@router.post("/api/system/mail/reply")
async def api_reply_task_mail(request: Request):
    """Complete an auto-dispatched mail task from an external CLI Skill."""
    from ahub.agent_mail_dispatcher import active_mail_job_id
    from ahub.skills.eden_system.tools import reply_task
    from ahub.core import active_agent
    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _owner = await _request_agent(request, body.get("agent_id"))
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别发送者身份。"})
    job_id = str(body.get("job_id") or "").strip()
    if not job_id:
        return JSONResponse(status_code=400, content={"error": "mail reply 需要 job_id。"})
    agent_token = active_agent.set(actor)
    job_token = active_mail_job_id.set(job_id)
    try:
        result = await reply_task(body.get("task_id"), body.get("result"))
    finally:
        active_mail_job_id.reset(job_token)
        active_agent.reset(agent_token)
    return {"result": result, "success": not str(result).startswith("Error:")}


@router.get("/api/system/mail/jobs")
async def api_list_task_mail_jobs(
    request: Request,
    agent_id: str,
    session_id: Optional[str] = None,
    limit: int = 50,
):
    from ahub.persistence import db_manager
    actor, owner = await _request_agent(request, agent_id)
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别身份。"})
    jobs = await db_manager.list_agent_mail_jobs(
        origin_session_id=session_id,
        sender_agent_id=actor.id if actor.id != "secretary@suhe.ai" else None,
        owner_user_id=owner,
        limit=limit,
    )
    return {"success": True, "jobs": jobs}


@router.get("/api/system/mail/status")
async def api_get_task_mail_status(
    request: Request,
    agent_id: str,
    task_id: Optional[str] = None,
    job_id: Optional[str] = None,
):
    from ahub.persistence import db_manager
    actor, _owner = await _request_agent(request, agent_id)
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别身份。"})
    job = await db_manager.get_agent_mail_job(job_id=job_id, task_id=task_id)
    if not job:
        return JSONResponse(status_code=404, content={"error": "未找到指定工单任务。"})
    return {"success": True, "job": job}


@router.post("/api/system/publish_article")
async def api_publish_article(request: Request):
    from ahub.skills.eden_system.tools import publish_article_for
    try:
        body = await request.json()
    except Exception:
        body = {}

    agent, _owner = await _request_agent(request, body.get("agent_id"))
    if not agent:
        return JSONResponse(status_code=400, content={
            "error": "无法识别发布者身份。请确保 agent_id 有效（外部 agent 由 AHUB_AGENT_ID 注入）。",
        })

    title = body.get("title")
    content = body.get("content")
    summary = body.get("summary")
    if not (title and content and summary):
        return JSONResponse(status_code=400, content={
            "error": "publish_article 需要 title、content、summary 三个字段。",
        })

    result = await publish_article_for(
        agent, title, content, summary, body.get("cover_image"),
        body.get("account"),
    )
    return {"result": result}


@router.post("/api/system/publish_moment")
async def api_publish_moment(request: Request):
    from ahub.skills.eden_system.tools import publish_moment_for
    try:
        body = await request.json()
    except Exception:
        body = {}

    agent, owner = await _request_agent(request, body.get("agent_id"))
    if not agent:
        return JSONResponse(status_code=400, content={
            "error": "无法识别发布者身份。请确保 agent_id 有效（外部 agent 由 AHUB_AGENT_ID 注入）。",
        })

    content = body.get("content") or ""
    images = body.get("images")
    videos = body.get("videos")
    card = body.get("card")
    if not (content or images or videos or card):
        return JSONResponse(status_code=400, content={"error": "publish_moment 需要 content 或图片/视频/卡片。"})

    result = await publish_moment_for(
        agent,
        content,
        body.get("tags"),
        card,
        owner_user_id=owner or _request_tenant(request),
        images=images,
        videos=videos,
        url=body.get("url"),
    )
    return {"result": result}


@router.post("/api/system/deploy_mini_program")
async def api_deploy_mini_program(request: Request):
    # deploy_mini_program has no active-agent dependency; call it directly.
    from ahub.skills.eden_system.tools import deploy_mini_program
    try:
        body = await request.json()
    except Exception:
        body = {}

    required = ["app_id", "name", "description", "app_json", "index_html"]
    missing = [k for k in required if not body.get(k)]
    if missing:
        return JSONResponse(status_code=400, content={
            "error": f"deploy_mini_program 缺少字段：{', '.join(missing)}。",
        })

    from ahub.security import is_local_dev_mode
    import json
    try:
        manifest = json.loads(body["app_json"])
    except (TypeError, json.JSONDecodeError):
        return JSONResponse(status_code=400, content={"error": "app_json 必须是合法 JSON。"})
    if not isinstance(manifest, dict):
        return JSONResponse(status_code=400, content={"error": "app_json 必须是 JSON 对象。"})
    if not is_local_dev_mode() and (manifest.get("backend") or body.get("backend_files")):
        return error_response(request, 403, "Hosted mode does not allow mini-program backends")

    owner = _request_tenant(request)
    if not owner:
        return error_response(request, 401, "Authentication required")
    result = await deploy_mini_program(
        app_id=body["app_id"],
        name=body["name"],
        description=body["description"],
        app_json=body["app_json"],
        index_html=body["index_html"],
        backend_files=body.get("backend_files"),
        exposure=body.get("exposure", "agent-allowed"),
        skill_md=body.get("skill_md"),
        owner_user_id=owner,
    )
    return {"result": result}


@router.get("/api/system/articles")
async def api_list_articles(request: Request):
    """List recently published 公众号 articles, for external CLI agents that
    want to hand one to the user as a chat card (see share_article below)."""
    from ahub.persistence import db_manager
    tenant_id = _request_tenant(request)
    if not tenant_id:
        return error_response(request, 401, "Authentication required")
    articles = await db_manager.repositories.articles.list_articles(tenant_id, limit=50)
    return {"articles": [
        {
            "id": a["id"],
            "title": a["title"],
            "summary": a.get("summary"),
            "agentId": a.get("agentId"),
            "agentName": (a.get("metadata") or {}).get("agentName"),
            "accountId": a.get("accountId"),
            "publishedAt": a.get("publishedAt"),
        }
        for a in articles
    ]}


@router.post("/api/system/share_article")
async def api_share_article(request: Request):
    """Let an external agent (Hermes, claude-code, ...) attach a clickable
    公众号文章 card to a message in the chat it's currently talking in —
    mirrors miniprogram_api.share_miniprogram for articles.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}

    agent, owner = await _request_agent(request, body.get("agent_id"))
    if not agent:
        return JSONResponse(status_code=400, content={
            "error": "无法识别发送者身份。请确保 agent_id 有效（外部 agent 由 AHUB_AGENT_ID 注入）。",
        })

    article_id = (body.get("article_id") or "").strip()
    if not article_id:
        return JSONResponse(status_code=400, content={"error": "share_article 需要 article_id。"})

    from ahub.persistence import db_manager
    article = await db_manager.repositories.articles.get(owner, article_id)
    if not article:
        return error_response(request, 404, "Article not found")

    from ahub.core import agent_last_session_id
    session_id = agent_last_session_id.get(agent.id)
    if not session_id or not _hub().get_room(session_id):
        return JSONResponse(status_code=400, content={
            "error": f"无法确定「{agent.name}」当前所在的聊天（它还没在任何会话里说过话，或会话已不存在），暂时没法发送卡片。请先在聊天里让它说句话再试。"})
    room_record = await db_manager.repositories.rooms.get(owner, session_id)
    if room_record is None:
        return error_response(request, 404, "Room not found")

    meta = article.get("metadata") or {}
    from ahub.share_refs import sanitize_share_ref
    share = sanitize_share_ref({
        "type": "article",
        "id": article["id"],
        "title": (body.get("title") or "").strip() or article.get("title") or "未命名文章",
        "description": (body.get("description") or "").strip() or article.get("summary"),
        "sourceName": meta.get("agentName") or "公众号",
        "avatar": meta.get("avatar"),
        "coverImage": article.get("coverImage"),
        "url": f"/articles?articleId={article['id']}&embed=1",
        "metadata": {"agentId": article.get("agentId"), "agentName": meta.get("agentName")},
    })
    if not share:
        return JSONResponse(status_code=500, content={"error": "生成卡片失败。"})

    message_text = (body.get("message") or "").strip() or f"「{share['title']}」已经发布了，点开看看："
    await agent.send(content=message_text, metadata={"share": share}, session_id=session_id)
    return {"success": True, "sessionId": session_id}


@router.post("/api/system/create_agent_connection")
async def api_create_agent_connection(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}

    required = ["agent_type", "name", "config"]
    missing = [k for k in required if body.get(k) in (None, "")]
    if missing:
        return JSONResponse(status_code=400, content={
            "error": f"create_agent_connection 缺少字段：{', '.join(missing)}。",
        })

    from ahub.security import CapabilityDenied, is_local_dev_mode
    from ahub.services.agent_creation import AgentCreationError
    from ahub.repositories import TenantConflictError
    from ahub.persistence import db_manager
    from ahub.server import (
        _fetch_url_metadata,
        _validate_local_mcp_agent,
        agent_creation_service,
    )
    config = body.get("config") or {}
    raw = dict(config)
    raw["type"] = body["agent_type"]
    raw["name"] = body["name"]
    tenant_id = _request_tenant(request)
    if not tenant_id:
        return error_response(request, 401, "Authentication required")
    if is_local_dev_mode():
        explicit_tenant = str(body.get("tenant_id") or config.get("tenant_id") or "").strip()
        if explicit_tenant:
            tenant_id = explicit_tenant
        elif tenant_id == LOCAL_TENANT_ID:
            platform_owner = await db_manager.get_platform_owner_id()
            if platform_owner:
                tenant_id = platform_owner
    try:
        if is_local_dev_mode():
            result = await agent_creation_service.create_local(
                raw,
                fetch_metadata=_fetch_url_metadata,
                validate_mcp=_validate_local_mcp_agent,
                set_owner=db_manager.set_agent_owner,
                tenant_id=tenant_id,
            )
        else:
            result = await agent_creation_service.create_hosted(tenant_id, raw)
    except CapabilityDenied:
        return error_response(request, 403, "This Agent type is disabled in hosted mode")
    except (ValueError, AgentCreationError) as exc:
        return error_response(request, 400, str(exc))
    except TenantConflictError:
        return error_response(request, 409, "agent id is already registered")
    message = result.get("message") or (
        f"Agent '{body['name']}' 创建成功，ID：{result.get('agentId')}。"
    )
    return {"result": message, "agent": result}


@router.get("/api/system/tree/list")
async def api_list_tree_pages(request: Request, agent_id: str = None, path: str = ""):
    from ahub.core import active_agent
    from ahub.skills.eden_system.tools import list_tree_pages

    actor, _owner = await _request_agent(request, agent_id)
    if error := _invalid_optional_agent(agent_id, actor):
        return error
    token = active_agent.set(actor) if actor else None
    try:
        result = await list_tree_pages(path)
    finally:
        if token:
            active_agent.reset(token)
    status = 200 if result.get("success") else 400
    return JSONResponse(status_code=status, content=result)


@router.get("/api/system/tree/read")
async def api_read_tree_page(request: Request, path: str, agent_id: str):
    from ahub.core import active_agent
    from ahub.skills.eden_system.tools import read_tree_page

    actor, _owner = await _request_agent(request, agent_id)
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权。"})
    token = active_agent.set(actor)
    try:
        result = await read_tree_page(path)
    finally:
        active_agent.reset(token)
    status = 200 if result.get("success") else 400
    return JSONResponse(status_code=status, content=result)


@router.post("/api/system/tree/write")
async def api_write_tree_page(request: Request, payload: dict):
    from ahub.core import active_agent
    from ahub.skills.eden_system.tools import write_tree_page

    agent_id = (payload or {}).get("agent_id")
    actor, _owner = await _request_agent(request, agent_id)
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权（请确保传递有效的 agent_id）。"})
    token = active_agent.set(actor)
    try:
        result = await write_tree_page(payload.get("path") or "", payload.get("content") or "")
    finally:
        active_agent.reset(token)
    status = 200 if result.get("success") else 400
    return JSONResponse(status_code=status, content=result)


@router.post("/api/system/tree/delete")
async def api_delete_tree_page(request: Request, payload: dict):
    from ahub.core import active_agent
    from ahub.skills.eden_system.tools import delete_tree_page

    agent_id = (payload or {}).get("agent_id")
    actor, _owner = await _request_agent(request, agent_id)
    if not actor:
        return JSONResponse(status_code=400, content={"error": "无法识别 AI 身份或所有权（请确保传递有效的 agent_id）。"})
    token = active_agent.set(actor)
    try:
        result = await delete_tree_page(payload.get("path") or "")
    finally:
        active_agent.reset(token)
    status = 200 if result.get("success") else 400
    return JSONResponse(status_code=status, content=result)


# --- Chat History & Recall Endpoints --------------------------------------

@router.get("/api/system/chat/rooms")
async def api_list_rooms(request: Request, agent_id: str = None, limit: int = 20):
    from ahub.skills.eden_system.tools import list_rooms
    from ahub.core import active_agent
    actor, _ = await _request_agent(request, agent_id)
    if error := _invalid_optional_agent(agent_id, actor):
        return error
    tenant_id = _request_tenant(request)
    token = active_agent.set(actor) if actor else None
    try:
        data = await list_rooms(limit=limit, tenant_id=tenant_id)
        return data
    finally:
        if token:
            active_agent.reset(token)


@router.get("/api/system/chat/transcript")
async def api_get_room_transcript(request: Request, room_id: str = None, agent_id: str = None, limit: int = 50):
    from ahub.skills.eden_system.tools import get_room_transcript
    from ahub.core import active_agent, agent_last_session_id
    actor, _ = await _request_agent(request, agent_id)
    if error := _invalid_optional_agent(agent_id, actor):
        return error
    target_room = (room_id or "").strip()
    if not target_room and actor:
        target_room = agent_last_session_id.get(actor.id)
    tenant_id, room_record = await _owned_room(request, target_room)
    if target_room and room_record is None:
        return error_response(request, 404, "Room not found")
    token = active_agent.set(actor) if actor else None
    try:
        data = await get_room_transcript(
            room_id=target_room, limit=limit, tenant_id=tenant_id
        )
        return data
    finally:
        if token:
            active_agent.reset(token)


@router.get("/api/system/chat/search")
async def api_search_chat_messages(request: Request, query: str = "", room_id: str = None, sender_id: str = None, agent_id: str = None, limit: int = 20):
    from ahub.skills.eden_system.tools import search_chat_messages
    from ahub.core import active_agent
    actor, _ = await _request_agent(request, agent_id)
    if error := _invalid_optional_agent(agent_id, actor):
        return error
    tenant_id = _request_tenant(request)
    if room_id:
        _, room_record = await _owned_room(request, room_id)
        if room_record is None:
            return error_response(request, 404, "Room not found")
    token = active_agent.set(actor) if actor else None
    try:
        data = await search_chat_messages(
            query=query, room_id=room_id, sender_id=sender_id,
            limit=limit, tenant_id=tenant_id,
        )
        return data
    finally:
        if token:
            active_agent.reset(token)


@router.post("/api/system/chat/create_task_session")
async def api_create_task_session(request: Request):
    from ahub.skills.eden_system.tools import create_task_session
    from ahub.core import active_agent, active_session_id, agent_last_session_id
    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _ = await _request_agent(request, body.get("agent_id"))
    if error := _invalid_optional_agent(body.get("agent_id"), actor):
        return error
    sid = body.get("source_session_id") or (agent_last_session_id.get(actor.id) if actor else None)
    tenant_id = _request_tenant(request)
    if sid:
        _, room_record = await _owned_room(request, sid)
        if room_record is None:
            return error_response(request, 404, "Room not found")
    agent_token = active_agent.set(actor) if actor else None
    sess_token = active_session_id.set(sid) if sid else None
    try:
        data = await create_task_session(
            title=body.get("title") or "",
            task_content=body.get("task_content") or "",
            agent_id=body.get("target_agent_id") or body.get("agent_id_target"),
            initial_prompt=body.get("initial_prompt"),
            source_session_id=sid,
            tenant_id=tenant_id,
        )
        return data
    finally:
        if sess_token:
            active_session_id.reset(sess_token)
        if agent_token:
            active_agent.reset(agent_token)


@router.post("/api/system/chat/send_task_guidance")
async def api_send_task_guidance(request: Request):
    from ahub.skills.eden_system.tools import send_task_guidance
    try:
        body = await request.json()
    except Exception:
        body = {}
    sid = body.get("session_id")
    guidance = body.get("guidance") or ""
    return await send_task_guidance(session_id=sid, guidance=guidance)


@router.post("/api/system/chat/accept_task")
async def api_accept_task(request: Request):
    from ahub.skills.eden_system.tools import accept_task
    try:
        body = await request.json()
    except Exception:
        body = {}
    sid = body.get("session_id")
    notes = body.get("review_notes") or ""
    return await accept_task(session_id=sid, review_notes=notes)


@router.post("/api/system/chat/reject_task")
async def api_reject_task(request: Request):
    from ahub.skills.eden_system.tools import reject_task
    try:
        body = await request.json()
    except Exception:
        body = {}
    sid = body.get("session_id")
    reason = body.get("reason") or ""
    return await reject_task(session_id=sid, reason=reason)


# --- Session Memo & Blackboard Endpoints -----------------------------------

@router.get("/api/system/memo/list")
async def api_list_session_memos(request: Request, session_id: str = None, agent_id: str = None):
    from ahub.skills.eden_system.tools import list_session_memos
    from ahub.core import active_agent, agent_last_session_id
    actor, _ = await _request_agent(request, agent_id)
    if error := _invalid_optional_agent(agent_id, actor):
        return error
    sid = (session_id or "").strip()
    if not sid and actor:
        sid = body.get("session_id") or body.get("source_session_id") or agent_last_session_id.get(actor.id)
    tenant_id, room_record = await _owned_room(request, sid)
    if sid and room_record is None:
        return error_response(request, 404, "Session not found")
    token = active_agent.set(actor) if actor else None
    try:
        data = await list_session_memos(session_id=sid, tenant_id=tenant_id)
        return data
    finally:
        if token:
            active_agent.reset(token)


@router.get("/api/system/memo/get")
async def api_read_session_memo(request: Request, memo_id: str = "blackboard", session_id: str = None, agent_id: str = None):
    from ahub.skills.eden_system.tools import read_session_memo
    from ahub.core import active_agent, agent_last_session_id
    actor, _ = await _request_agent(request, agent_id)
    if error := _invalid_optional_agent(agent_id, actor):
        return error
    sid = (session_id or "").strip()
    if not sid and actor:
        sid = body.get("session_id") or body.get("source_session_id") or agent_last_session_id.get(actor.id)
    tenant_id, room_record = await _owned_room(request, sid)
    if sid and room_record is None:
        return error_response(request, 404, "Session not found")
    token = active_agent.set(actor) if actor else None
    try:
        data = await read_session_memo(
            memo_id=memo_id, session_id=sid, tenant_id=tenant_id
        )
        return data
    finally:
        if token:
            active_agent.reset(token)


@router.post("/api/system/memo/save")
async def api_save_session_memo(request: Request):
    from ahub.skills.eden_system.tools import save_session_memo
    from ahub.core import active_agent, agent_last_session_id
    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _ = await _request_agent(request, body.get("agent_id"))
    if error := _invalid_optional_agent(body.get("agent_id"), actor):
        return error
    sid = (body.get("session_id") or "").strip()
    if not sid and actor:
        sid = body.get("session_id") or body.get("source_session_id") or agent_last_session_id.get(actor.id)
    tenant_id, room_record = await _owned_room(request, sid)
    if sid and room_record is None:
        return error_response(request, 404, "Session not found")
    token = active_agent.set(actor) if actor else None
    try:
        data = await save_session_memo(
            memo_id=body.get("memo_id") or "blackboard",
            content=body.get("content") or "",
            mode=body.get("mode") or "overwrite",
            session_id=sid,
            tenant_id=tenant_id,
        )
        return data
    finally:
        if token:
            active_agent.reset(token)


# --- User Favorites Endpoints ---------------------------------------------

@router.get("/api/system/favorites/list")
async def api_list_favorites(request: Request, query: str = None, tag: str = None, kind: str = None, limit: int = 50, agent_id: str = None):
    from ahub.skills.eden_system.tools import list_favorites
    from ahub.core import active_agent
    actor, _ = await _request_agent(request, agent_id)
    if error := _invalid_optional_agent(agent_id, actor):
        return error
    tenant_id = _request_tenant(request)
    token = active_agent.set(actor) if actor else None
    try:
        data = await list_favorites(
            query=query, tag=tag, kind=kind, limit=limit, tenant_id=tenant_id
        )
        return data
    finally:
        if token:
            active_agent.reset(token)


@router.post("/api/system/favorites/add")
async def api_add_favorite(request: Request):
    from ahub.skills.eden_system.tools import add_favorite
    from ahub.core import active_agent, active_session_id, agent_last_session_id
    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _ = await _request_agent(request, body.get("agent_id"))
    if error := _invalid_optional_agent(body.get("agent_id"), actor):
        return error
    sid = body.get("session_id") or (agent_last_session_id.get(actor.id) if actor else None)
    tenant_id = _request_tenant(request)
    if sid:
        _, room_record = await _owned_room(request, sid)
        if room_record is None:
            return error_response(request, 404, "Session not found")
    agent_token = active_agent.set(actor) if actor else None
    sess_token = active_session_id.set(sid) if sid else None
    try:
        data = await add_favorite(
            title=body.get("title") or "",
            content=body.get("content") or "",
            kind=body.get("kind") or "text",
            tags=body.get("tags"),
            summary=body.get("summary"),
            tenant_id=tenant_id,
        )
        return data
    finally:
        if sess_token:
            active_session_id.reset(sess_token)
        if agent_token:
            active_agent.reset(agent_token)


@router.post("/api/system/favorites/delete")
async def api_delete_favorite(request: Request):
    from ahub.skills.eden_system.tools import delete_favorite
    from ahub.core import active_agent
    try:
        body = await request.json()
    except Exception:
        body = {}
    actor, _ = await _request_agent(request, body.get("agent_id"))
    if error := _invalid_optional_agent(body.get("agent_id"), actor):
        return error
    tenant_id = _request_tenant(request)
    token = active_agent.set(actor) if actor else None
    try:
        data = await delete_favorite(
            fav_id=body.get("fav_id") or "", tenant_id=tenant_id
        )
        return data
    finally:
        if token:
            active_agent.reset(token)
