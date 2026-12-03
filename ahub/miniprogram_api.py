"""REST surface for mini-programs, used by *external* agents.

External agents (claude-code, hermes, codex, …) run their own runtimes; Eden
can't inject in-process tools into them. So we give them a thin, language-neutral
REST callback: the symlinked `ahub-miniprograms` agent-skill bundles an `mp.py`
helper that curls these endpoints. That turns "the agent knows about a mini-
program" (via the skill's SKILL.md) into "the agent can actually call it".

Endpoints:
  GET  /api/miniprograms                      -> list apps + what each exposes
  GET  /api/miniprograms/{app_id}/guide       -> one app's independent AI guide
  POST /api/miniprograms/{app_id}/call        -> call a backend apiAction
       body: {"action": "<name>", "params": {...}}

Only backend `apiActions` are callable here (they hit the app's own backend and
need no session). Front-end `actions`/`get_state` are session-scoped and stay on
the in-process skill path for Eden's own LLM agents.
"""
import os
import re
import shlex
import shutil
import sys
import subprocess
from pathlib import Path
import httpx
from typing import Optional
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ahub.http_errors import error_response
from ahub.principal import Principal, PrincipalKind
from ahub.security import CapabilityDenied, is_local_dev_mode, require_capability
from ahub.url_safety import UnsafeURL, request_public_http

router = APIRouter()


def build_mention_injection(text: str, allowed_app_ids: set[str] | None = None):
    """Path 2 (for external agents that don't support skills): if the user's
    message mentions a deployed mini-program, return a short context block (what
    it is + how to call it via mp.py) to prepend to that turn only. Relevance-
    gated — returns None when nothing is mentioned, so it costs nothing normally.
    """
    if not text:
        return None
    from ahub.server import hub
    mgr = getattr(hub, "mini_program_manager", None)
    if not mgr:
        return None
    if allowed_app_ids is None and not is_local_dev_mode():
        from ahub.core import active_agent
        owner = getattr(active_agent.get(), "owner_user_id", None)
        if not owner:
            from ahub.principal import active_principal, PrincipalKind
            principal = active_principal.get()
            if principal and principal.kind is PrincipalKind.USER:
                owner = principal.tenant_id
        allowed_app_ids = mgr.app_ids_for_tenant(owner) if owner else set()
    low = text.lower()
    hit = []
    for app in mgr.get_all_apps():
        if allowed_app_ids is not None and app.id not in allowed_app_ids:
            continue
        core_name = re.sub(r"[（(].*", "", app.name).strip()
        if app.id.lower() in low or (core_name and core_name in text):
            hit.append(app)
    if not hit:
        return None

    lines = ["[Eden 小程序] 用户提到了以下部署在 Eden 上的小程序，你可以用它们来完成任务："]
    callable_apps = []
    for app in hit:
        if not app.agent_allowed:
            lines.append(
                f"- {app.name} (`{app.id}`)：{app.description}　"
                "这是 human-only 应用，不能由 AI 调用；只能引导用户在 Eden 小程序界面中打开。"
            )
            continue
        callable_apps.append(app)
        apis = [a for a in app.api_actions if a.get("name")]
        if apis:
            sig = ", ".join(
                f"{a['name']}({','.join((a.get('parameters',{}).get('properties') or {}).keys())})"
                for a in apis
            )
            lines.append(f"- {app.name} (`{app.id}`)：{app.description}　可调接口：{sig}")
        else:
            lines.append(f"- {app.name} (`{app.id}`)：{app.description}　（展示型应用，无可调接口，只能向用户描述）")
    if callable_apps:
        cmd = eden_cli_command()
        lines.append(
            f"先加载具体说明：{cmd} mp describe <app_id>；"
            f"调用方式：{cmd} mp call <app_id> <action> '<json参数>'；"
            f"查看全部：{cmd} mp list"
        )
    return "\n".join(lines)


def format_mini_program_summary_token(app_id: str, app_name: str) -> str:
    """Format an app ID and name into a concise token like 'excalidraw 白板' or 'doc Word'."""
    aid = (app_id or "").strip()
    name = (app_name or "").strip()
    if not name or name.lower() == aid.lower():
        return aid
    if name.lower().startswith(aid.lower()):
        rest = name[len(aid):].strip(" -_:：")
        return f"{aid} {rest}".strip() if rest else aid
    return f"{aid} {name}"


def get_installed_mini_programs(allowed_app_ids: set[str] | None = None) -> list[tuple[str, str]]:
    """Return [(app_id, app_name), ...] of installed, AI-allowed mini-programs."""
    import json
    from ahub.server import hub
    mgr = getattr(hub, "mini_program_manager", None)
    if mgr:
        if allowed_app_ids is None and not is_local_dev_mode():
            try:
                from ahub.core import active_agent
                owner = getattr(active_agent.get(), "owner_user_id", None)
                if not owner:
                    from ahub.principal import active_principal, PrincipalKind
                    principal = active_principal.get()
                    if principal and principal.kind is PrincipalKind.USER:
                        owner = principal.tenant_id
                if owner:
                    allowed_app_ids = mgr.app_ids_for_tenant(owner)
            except Exception:
                pass

        results = []
        for app in mgr.get_all_apps():
            if not getattr(app, "agent_allowed", True):
                continue
            if allowed_app_ids is not None and app.id not in allowed_app_ids:
                continue
            results.append((app.id, app.name or app.id))
        if results:
            return results

    # Fallback: scan local mini_programs directories if manager is not ready
    results = []
    seen_ids = set()
    candidate_roots = [
        os.path.abspath("mini_programs"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mini_programs"),
    ]
    for root in candidate_roots:
        if not os.path.isdir(root):
            continue
        try:
            for item in sorted(os.listdir(root)):
                if item.startswith(".") or item.startswith("__") or item in seen_ids:
                    continue
                app_json = os.path.join(root, item, "app.json")
                if os.path.isfile(app_json):
                    try:
                        with open(app_json, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        if data.get("exposure") == "human-only":
                            continue
                        app_id = str(data.get("app_id") or data.get("id") or item).strip()
                        if app_id in seen_ids:
                            continue
                        app_name = str(data.get("name") or app_id).strip()
                        if allowed_app_ids is not None and app_id not in allowed_app_ids:
                            continue
                        seen_ids.add(app_id)
                        results.append((app_id, app_name))
                    except Exception:
                        continue
        except Exception:
            continue
    return results


def installed_mini_programs_brief(allowed_app_ids: set[str] | None = None) -> str:
    """Return a single-line summary of installed, AI-callable mini-programs.
    E.g.: 'excalidraw 白板 / doc Word / sheet Excel / ...'
    """
    apps = get_installed_mini_programs(allowed_app_ids=allowed_app_ids)
    if not apps:
        return ""
    tokens = [format_mini_program_summary_token(app_id, name) for app_id, name in apps]
    return " / ".join(tokens)



def _hub():
    from ahub.server import hub
    return hub


async def _request_can_access_app(request: Request, app_id: str) -> bool:
    """Check principal, tenant ownership, and the explicit local compatibility case.

    Hosted callers never gain access merely because an app has no ownership row:
    migration or provisioning must claim it first.  The only unscoped behavior is
    the explicit local principal used by the desktop runtime.
    """
    principal = getattr(request.state, "principal", None)
    if not isinstance(principal, Principal) or not principal.has_scope("tenant:read"):
        return False
    if principal.kind is PrincipalKind.LOCAL:
        return is_local_dev_mode()
    if principal.kind is not PrincipalKind.USER:
        return False

    from ahub.persistence import db_manager
    return await db_manager.repositories.mini_programs.get_owner(
        principal.tenant_id, app_id
    ) is not None


def _backend_execution_permitted() -> bool:
    """Return whether this deployment is allowed to execute tenant backend code."""
    try:
        require_capability("mini_program_backend")
    except CapabilityDenied:
        return False
    return True


async def _ensure_backend(app):
    if not _backend_execution_permitted():
        return None
    hub = _hub()
    runtime = getattr(hub, "mini_program_runtime", None)
    if not runtime:
        return None
    if runtime.is_running(app.id):
        return runtime.port_for(app.id)
    if not app.has_backend:
        return None
    status = await runtime.start(app)
    return status.get("port")


@router.get("/api/miniprograms")
async def list_miniprograms(request: Request):
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    runtime = getattr(hub, "mini_program_runtime", None)
    principal = getattr(request.state, "principal", None)
    if not isinstance(principal, Principal):
        return error_response(request, 401, "Authentication required")
    if principal.kind is PrincipalKind.LOCAL and is_local_dev_mode():
        app_ids = None
    elif principal.kind is PrincipalKind.USER and principal.has_scope("tenant:read"):
        from ahub.persistence import db_manager
        app_ids = set(await db_manager.repositories.mini_programs.list(principal.tenant_id))
    else:
        return error_response(request, 403, "Mini-program capability is not allowed")
    apps = []
    if mgr:
        if principal.kind is PrincipalKind.LOCAL and is_local_dev_mode():
            mgr.discover_apps()
        for app in mgr.get_all_apps():
            if app_ids is not None and app.id not in app_ids:
                continue
            apps.append({
                "id": app.id,
                "name": app.name,
                "description": app.description,
                "version": app.version,
                "icon": app.icon,
                "cover": app.cover,
                "author": app.author,
                "exposure": app.exposure,
                "scenarios": app.scenarios,
                "resetStateOnClose": app.reset_state_on_close,
                "url": getattr(app, "url", ""),
                "remoteUrl": getattr(app, "url", ""),
                "isRemote": getattr(app, "is_remote", False),
                "appMode": app.app_mode,
                "hasBackend": app.has_backend,
                "serveUi": bool(app.backend.get("serveUi")),
                "running": runtime.is_running(app.id) if runtime else False,
                "actions": [a.get("name") for a in app.actions if a.get("name")],
                "apiActions": [
                    {
                        "name": a.get("name"),
                        "description": a.get("description", ""),
                        "method": (a.get("method") or "GET").upper(),
                        "path": a.get("path"),
                        "url": a.get("url"),
                        "parameters": a.get("parameters", {"type": "object", "properties": {}}),
                    }
                    for a in app.api_actions if a.get("name")
                ],
            })
    return {"miniprograms": apps}


async def _fetch_store_catalog() -> Optional[list]:
    """The published store catalog, or None when there isn't a usable one.

    The catalog is plain static content on the cloud mount, so this is a thin
    fetch: an unconfigured, unreachable or malformed catalog is indistinguishable
    from "not published yet" and must not raise.
    """
    from .eden_gateway import cloud_base_url

    base = cloud_base_url()
    if not base:
        return None

    url = f"{base}/downloads/miniprograms/catalog.json"
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            res = await client.get(url)
    except Exception as exc:
        print(f"[MiniProgramAPI] store catalog unreachable: {exc}", flush=True)
        return None

    if res.status_code != 200:
        print(f"[MiniProgramAPI] store catalog returned HTTP {res.status_code}", flush=True)
        return None

    try:
        items = res.json()
    except Exception:
        return None
    return items if isinstance(items, list) else None


def _catalog_entry(items: Optional[list], app_id: str) -> Optional[dict]:
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("appId") or item.get("id") or "").strip() == app_id:
            return item
    return None


def _is_remote_entry(entry: dict) -> bool:
    """Whether a catalog entry is a hosted app rather than a downloadable one.

    The published ``package`` is authoritative: an entry that ships a zip is
    installed, and one that does not is opened in place.
    """
    return not (entry.get("package") or {}).get("url")


def _client_entry(body: dict) -> Optional[dict]:
    """The storefront's own description of an app, for when nothing is published.

    Narrowed to the fields ``install_remote_app`` reads, so the request cannot put
    anything else into the manifest that gets written.
    """
    def text(key: str) -> str:
        value = body.get(key)
        return value.strip() if isinstance(value, str) else ""

    entry_url = text("entryUrl")
    if not entry_url:
        return None
    return {
        "entryUrl": entry_url,
        "name": text("name"),
        "description": text("description"),
        "version": text("version"),
        "author": text("author"),
    }


def _install_entry(items: Optional[list], body: dict, app_id: str) -> Optional[dict]:
    """Whichever description of an app decides how it gets installed.

    The catalog wins whenever one exists: a client cannot turn a downloadable app
    into a hosted one, nor add an app the catalog left out. Only when nothing is
    published -- so there is no catalog to consult -- does the storefront listing
    the client already rendered stand in.
    """
    entry = _catalog_entry(items, app_id)
    if entry is None and not items:
        return _client_entry(body)
    return entry


@router.get("/api/miniprograms/store")
async def get_miniprogram_store():
    """The published mini-program store catalog.

    Served through the backend so the browser talks to one origin only. The
    frontend keeps its own storefront copy, so an empty result is expected and
    not an error.
    """
    items = await _fetch_store_catalog()
    if items is None:
        return {"source": "none", "items": []}
    return {"source": "cloud", "items": items}


@router.get("/api/miniprograms/{app_id}/guide")
async def get_miniprogram_guide(app_id: str, request: Request):
    """Return one selected app's self-owned guidance and callable schemas."""
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    app = mgr.get_app(app_id) if mgr else None
    if not app or not await _request_can_access_app(request, app_id):
        return error_response(request, 404, "Mini-program not found")
    if not app.agent_allowed:
        return error_response(request, 403, "Mini-program capability is not allowed")

    from ahub.mini_program_manager import build_app_capability_guide

    return {
        "id": app.id,
        "name": app.name,
        "description": app.description,
        "scenarios": app.scenarios,
        "guide": build_app_capability_guide(app),
        "actions": [
            {
                "name": item.get("name"),
                "description": item.get("description", ""),
                "parameters": item.get("parameters", {"type": "object", "properties": {}}),
            }
            for item in app.actions
            if item.get("name")
        ],
        "apiActions": [
            {
                "name": item.get("name"),
                "description": item.get("description", ""),
                "method": (item.get("method") or "GET").upper(),
                "path": item.get("path"),
                "parameters": item.get("parameters", {"type": "object", "properties": {}}),
            }
            for item in app.api_actions
            if item.get("name")
        ],
    }


@router.post("/api/miniprograms/{app_id}/call")
async def call_miniprogram(app_id: str, request: Request):
    import httpx
    import urllib.parse
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    app = mgr.get_app(app_id) if mgr else None
    if not app:
        return error_response(request, 404, "Mini-program not found")
    if not await _request_can_access_app(request, app_id):
        return error_response(request, 404, "Mini-program not found")
    if not _backend_execution_permitted() and not getattr(app, "is_remote", False):
        return error_response(request, 403, "Mini-program backends are disabled in hosted mode")
    # Exposure gate: this REST path is how AI (CLI agents / external) calls a
    # mini-program's backend. human-only apps are deployed and usable by humans
    # (front-end fetches go through the runtime proxy, not here), but must not be
    # callable by AI. Enforced here so the authorization is not client-trust.
    if not app.agent_allowed:
        return error_response(request, 403, "Mini-program capability is not allowed")

    try:
        body = await request.json()
    except Exception:
        body = {}
    action_name = body.get("action")
    params = body.get("params") or {}

    action = next((a for a in app.api_actions if a.get("name") == action_name), None)
    if not action:
        callable_names = [a.get("name") for a in app.api_actions if a.get("name")]
        return JSONResponse(status_code=400, content={
            "error": f"小程序 '{app_id}' 没有可经 REST 调用的后端接口 '{action_name}'。",
            "callable": callable_names,
        })

    method = (action.get("method") or "GET").upper()
    action_url = action.get("url")
    path = action.get("path") or "/"

    # Path parameter interpolation: e.g. /api/documents/{doc_id} -> /api/documents/6baf370c
    req_params = params
    if isinstance(params, dict):
        consumed_keys = []
        for key, val in params.items():
            token = f"{{{key}}}"
            quoted_val = urllib.parse.quote(str(val), safe="")
            if token in path:
                path = path.replace(token, quoted_val)
                consumed_keys.append(key)
            if action_url and token in action_url:
                action_url = action_url.replace(token, quoted_val)
                consumed_keys.append(key)
        if method == "GET":
            req_params = {k: v for k, v in params.items() if k not in consumed_keys}

    is_direct_remote = bool(
        action_url or path.startswith("http://") or path.startswith("https://") or getattr(app, "is_remote", False)
    )

    if is_direct_remote:
        if action_url:
            target_url = action_url
        elif path.startswith("http://") or path.startswith("https://"):
            target_url = path
        elif getattr(app, "url", ""):
            target_url = urllib.parse.urljoin(app.url, path)
        else:
            target_url = path

        req_headers = {}
        if isinstance(getattr(app, "headers", None), dict):
            req_headers.update(app.headers)
        if isinstance(action.get("headers"), dict):
            req_headers.update(action.get("headers"))

        try:
            resp = await request_public_http(
                method,
                target_url,
                params=req_params if method == "GET" else None,
                json_body=req_params if method != "GET" else None,
                headers=req_headers,
            )
        except UnsafeURL as e:
            return error_response(request, 400, f"远程接口地址不安全：{e}")
        except Exception as e:
            return JSONResponse(status_code=502, content={"error": f"调用远程接口 '{action_name}' 失败: {e}"})

        ctype = resp.headers.get("content-type", "")
        try:
            payload = resp.json() if "application/json" in ctype else resp.text
        except Exception:
            payload = resp.text
        return {
            "appId": app_id,
            "action": action_name,
            "status": resp.status_code,
            "runtime": None,
            "result": payload,
        }

    port = await _ensure_backend(app)
    if not port:
        return JSONResponse(status_code=503, content={"error": f"小程序 '{app_id}' 后端未能启动。"})

    runtime = getattr(hub, "mini_program_runtime", None)
    runtime_headers = runtime.request_headers(app_id) if callable(
        getattr(runtime, "request_headers", None)
    ) else {}
    url = f"http://127.0.0.1:{port}{path}"
    try:
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
            if method == "GET":
                resp = await client.get(
                    url,
                    params=req_params,
                    headers=runtime_headers,
                )
            else:
                resp = await client.request(
                    method,
                    url,
                    json=req_params,
                    headers=runtime_headers,
                )
    except Exception as e:
        return JSONResponse(status_code=502, content={"error": f"调用后端失败: {e}"})

    ctype = resp.headers.get("content-type", "")
    payload = resp.json() if "application/json" in ctype else resp.text
    return {
        "appId": app_id,
        "action": action_name,
        "status": resp.status_code,
        "runtime": runtime.status(app_id) if runtime else None,
        "result": payload,
    }


@router.post("/api/miniprograms/{app_id}/share")
async def share_miniprogram(app_id: str, request: Request):
    """Let an external agent (Hermes, claude-code, ...) attach a clickable
    mini-program card to a message in the chat it's currently talking in —
    e.g. "I finished the drawing, here's the card to open it" — instead of
    just describing the result in text.

    Reuses the same ShareRef/ShareCard the human-composed "share" picker
    already produces (share_refs.sanitize_share_ref, ChatWindow's ShareCard), so
    no frontend changes are needed: the card renders and opens
    /mp-runner/<sessionId>/<appId> exactly like a user-shared one.

    Scope (v1, by design): only reliable for an agent that's in a single 1:1
    chat. `agent_last_session_id` is last-write-wins per agent_id, so an agent
    concurrently mid-turn in multiple rooms (e.g. also in a group chat) could
    have this resolve to the wrong room.
    """
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    app = mgr.get_app(app_id) if mgr else None
    if not app:
        return error_response(request, 404, "Mini-program not found")
    if not await _request_can_access_app(request, app_id):
        return error_response(request, 404, "Mini-program not found")
    if not app.agent_allowed:
        return error_response(request, 403, "Mini-program capability is not allowed")

    try:
        body = await request.json()
    except Exception:
        body = {}

    agent_id = body.get("agent_id")
    agent = hub.get_agent(agent_id) if agent_id else None
    if not agent:
        return JSONResponse(status_code=400, content={
            "error": "缺少或无效的 agent_id（应由 AHUB_AGENT_ID 环境变量提供）。"})

    from ahub.core import agent_last_session_id
    session_id = agent_last_session_id.get(agent_id)
    if not session_id or not hub.get_room(session_id):
        return JSONResponse(status_code=400, content={
            "error": f"无法确定「{agent.name}」当前所在的聊天（它还没在任何会话里说过话，或会话已不存在），暂时没法发送卡片。请先在聊天里让它说句话再试。"})

    from ahub.share_refs import sanitize_share_ref
    share = sanitize_share_ref({
        "type": "miniProgram",
        "id": app.id,
        "title": (body.get("title") or "").strip() or app.name,
        "description": (body.get("description") or "").strip() or app.description,
    })
    if not share:
        return JSONResponse(status_code=500, content={"error": "生成卡片失败。"})

    message_text = (body.get("message") or "").strip() or f"「{app.name}」已经准备好了，点开看看："
    await agent.send(content=message_text, metadata={"share": share}, session_id=session_id)
    return {"success": True, "sessionId": session_id}


@router.post("/api/miniprograms/install")
async def install_miniprogram(request: Request):
    """Acquire a store mini-program: download it, or register it when hosted.

    A published entry that ships no package is a hosted app -- its UI never
    leaves the cloud host -- so it is added to the user's list as a manifest
    rather than downloaded. The catalog is the authority for that, so a client
    cannot turn a downloadable app into a remote one by asking.

    While no catalog is published the storefront listing the client already
    rendered is the only thing that knows an app is hosted, so it stands in for
    the catalog. It is compiled into the desktop app rather than user input, and
    it only fills the gap -- a published catalog still decides membership and
    which apps are hosted.
    """
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    if not mgr:
        return JSONResponse(status_code=500, content={"success": False, "error": "小程序管理器未初始化"})
    try:
        body = await request.json()
    except Exception:
        body = {}
    app_id = (body.get("appId") or body.get("app_id") or "").strip()
    if not app_id:
        return JSONResponse(status_code=400, content={"success": False, "error": "缺少小程序标识 (appId)"})

    entry = _install_entry(await _fetch_store_catalog(), body, app_id)
    force = bool(body.get("force"))
    package_url = str(body.get("packageUrl") or body.get("package_url") or "").strip()
    if package_url:
        res = await mgr.install_app_from_url(app_id, package_url)
    elif entry and _is_remote_entry(entry):
        res = await mgr.install_remote_app(app_id, entry)
    else:
        if force:
            runtime = getattr(hub, "mini_program_runtime", None)
            if runtime is not None and callable(getattr(runtime, "stop", None)):
                try:
                    await runtime.stop(app_id)
                except Exception:
                    pass
        remote_sha = str(((entry or {}).get("package") or {}).get("sha256") or "").strip() or None
        res = await mgr.install_or_deploy_app(app_id, force=force, package_sha256=remote_sha)
    return JSONResponse(status_code=200 if res.get("success") else 400, content=res)


@router.post("/api/miniprograms/{app_id}/publish-temp")
async def publish_temp_miniprogram(app_id: str, request: Request):
    """打包本地小程序并上传到 Eden 云托管（1天有效期，100MB限制）。"""
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    if not mgr:
        return JSONResponse(status_code=500, content={"success": False, "error": "小程序管理器未初始化"})
    app = mgr.get_app(app_id)
    if not app or not await _request_can_access_app(request, app_id):
        return JSONResponse(status_code=404, content={"success": False, "error": "小程序不存在"})
    res = await mgr.publish_temp_app(app_id)
    return JSONResponse(status_code=200 if res.get("success") else 400, content=res)


@router.delete("/api/miniprograms/{app_id}")
async def delete_miniprogram(app_id: str, request: Request):
    """Remove a local mini-program directory."""
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    runtime = getattr(hub, "mini_program_runtime", None)
    if not mgr:
        return JSONResponse(status_code=500, content={"success": False, "error": "小程序管理器未初始化"})

    # If backend runtime is running, shut it down
    if runtime and hasattr(runtime, "stop") and runtime.is_running(app_id):
        try:
            await runtime.stop(app_id)
        except Exception:
            pass

    success = mgr.delete_app(app_id)
    if success:
        return {"success": True, "message": f"小程序「{app_id}」已成功删除"}
    return JSONResponse(status_code=400, content={"success": False, "error": f"未能删除小程序「{app_id}」"})


@router.post("/api/miniprograms/{app_id}/open-folder")
async def open_miniprogram_folder(app_id: str, request: Request):
    """Open the local folder containing the mini-program for user customization."""
    hub = _hub()
    mgr = getattr(hub, "mini_program_manager", None)
    if not mgr:
        return JSONResponse(status_code=500, content={"success": False, "error": "小程序管理器未初始化"})
    app = mgr.get_app(app_id)
    app_dir = app.path if app else os.path.join(mgr.mp_dir, app_id)
    if not os.path.isdir(app_dir):
        return JSONResponse(status_code=404, content={"success": False, "error": f"本地不存在小程序「{app_id}」的源码目录"})

    real_path = os.path.realpath(app_dir)
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", real_path])
        elif sys.platform.startswith("linux"):
            subprocess.Popen(["xdg-open", real_path])
        elif sys.platform.startswith("win"):
            os.startfile(real_path)  # type: ignore[attr-defined]
        else:
            return JSONResponse(status_code=400, content={"success": False, "error": "不支持当前操作系统打开目录"})
        return {"success": True, "path": real_path}
    except Exception as exc:
        return JSONResponse(status_code=500, content={"success": False, "error": f"打开目录失败: {exc}"})


SKILL_NAME = "eden-system"
SKILL_SOURCE = os.path.join(os.path.dirname(__file__), "agent_skills", SKILL_NAME)
# Marks a skill directory as one Eden owns and may refresh. Without it we leave
# whatever is already there alone.
SKILL_MARKER = ".eden-managed"
LEGACY_SKILL_NAMES = ("ahub-miniprograms", "ahub-system")


# Eden's canonical install targets: ~/.agents/skills is the standard global
# store and ~/.claude/skills is kept for legacy compatibility. Both are always
# written.
CANONICAL_SKILL_DIRS = ("~/.agents/skills", "~/.claude/skills")

# Skill stores owned by a specific CLI tool. Each reads its own directory rather
# than the shared one (ahub.local_skills maps the same stores), so the skill has
# to be placed in each. Only written when that tool's home already exists, so a
# fresh machine doesn't collect empty directories for tools it doesn't have.
TOOL_SKILL_DIRS = (
    ("~/.codex", "skills"),
    ("~/.hermes", "skills"),
    ("~/.alice", "skills"),
    ("~/.gemini", "skills"),
    ("~/.kimi-code", "skills"),
)


def skill_install_dirs():
    """Global skill stores that skill-supporting external agents read."""
    dirs = [os.path.expanduser(d) for d in CANONICAL_SKILL_DIRS]
    for tool_home, store in TOOL_SKILL_DIRS:
        home = os.path.expanduser(tool_home)
        if os.path.isdir(home):
            dirs.append(os.path.join(home, store))
    return dirs


def eden_script_path():
    """Absolute path to the eden.py bridge an external agent should run.

    Prefer the installed copy: it is the stable path agents are told about and
    survives the app bundle being moved or replaced.
    """
    for base in skill_install_dirs():
        candidate = os.path.join(base, SKILL_NAME, "eden.py")
        if os.path.isfile(candidate):
            return candidate
    return os.path.join(SKILL_SOURCE, "eden.py")


def eden_cli_bin_dir() -> str:
    """User-writable bin directory holding the stable ``eden`` CLI launcher."""
    return str(Path.home() / ".eden" / "bin")


def eden_cli_path() -> str:
    """Stable path to the ``eden`` CLI launcher (``eden.cmd`` on Windows)."""
    name = "eden.cmd" if os.name == "nt" else "eden"
    return os.path.join(eden_cli_bin_dir(), name)


def _quote_cli_token(token: str) -> str:
    if not token:
        return token
    if os.name == "nt":
        return f'"{token}"' if any(ch.isspace() for ch in token) else token
    return shlex.quote(token) if any(ch.isspace() for ch in token) else token


def eden_cli_command() -> str:
    """Shell command prefix for invoking the Eden CLI without system python3.

    Prefers the stable ``~/.eden/bin/eden`` shim written on startup so agents
    never hit macOS's Xcode stub or a missing Windows ``python3`` binary.
    """
    launcher = eden_cli_path()
    if os.path.isfile(launcher):
        return _quote_cli_token(launcher)

    executable = sys.executable or ""
    if getattr(sys, "frozen", False) and executable:
        return f"{_quote_cli_token(executable)} --as-eden"
    if executable:
        return f"{_quote_cli_token(executable)} {_quote_cli_token(eden_script_path())}"
    return f"python3 {_quote_cli_token(eden_script_path())}"


def ensure_eden_cli_shim() -> Optional[str]:
    """Create or refresh ``~/.eden/bin/eden`` pointing at the active runtime.

    In frozen desktop builds this invokes ``ahub-backend --as-eden`` directly,
    requiring neither system Python nor Node. In source checkouts it pins the
    active virtualenv's ``sys.executable`` so ``python3`` need not be on PATH.
    """
    executable = sys.executable
    if not executable:
        return None

    target = Path(eden_cli_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    is_frozen = bool(getattr(sys, "frozen", False))
    script = eden_script_path()

    if os.name == "nt":
        if is_frozen:
            content = f'@echo off\r\n"{executable}" --as-eden %*\r\n'
        else:
            content = f'@echo off\r\n"{executable}" "{script}" %*\r\n'
    else:
        if is_frozen:
            content = f"#!/bin/sh\nexec {shlex.quote(executable)} --as-eden \"$@\"\n"
        else:
            content = (
                f"#!/bin/sh\nexec {shlex.quote(executable)} {shlex.quote(script)} \"$@\"\n"
            )

    existing = target.read_text(encoding="utf-8") if target.is_file() else None
    if existing != content:
        target.write_text(content, encoding="utf-8")
    if os.name != "nt":
        os.chmod(target, 0o755)
    return str(target)


def _install_skill_dir(target):
    """Place the skill at `target`, replacing only something Eden owns.

    A frozen release copies: the bundle's internal path changes between versions
    and `os.symlink` needs privileges most Windows users don't have. A source
    checkout symlinks instead, so edits to the skill are live for the developer.
    """
    if os.path.islink(target):
        # A link that still resolves to a skill is someone's deliberate setup --
        # a developer's checkout link, or a hand-made one. Overwriting it would
        # silently detach them from the copy they meant to use.
        if os.path.isfile(os.path.join(os.path.realpath(target), "SKILL.md")):
            return
        os.unlink(target)          # dangling: left over from a moved bundle
    elif os.path.isdir(target):
        if not os.path.isfile(os.path.join(target, SKILL_MARKER)):
            print(f"[EdenSystem] Keeping unmanaged directory {target}")
            return
        shutil.rmtree(target, ignore_errors=True)
    elif os.path.exists(target):
        print(f"[EdenSystem] Keeping unmanaged file {target}")
        return

    if getattr(sys, "frozen", False):
        shutil.copytree(SKILL_SOURCE, target)
        # Baked into the copied directory so a later start can recognize it as ours.
        with open(os.path.join(target, SKILL_MARKER), "w", encoding="utf-8") as fh:
            fh.write("managed by Eden\n")
    else:
        os.symlink(SKILL_SOURCE, target)
    print(f"[EdenSystem] Installed agent-skill into {target}")


def ensure_external_skill_link():
    """Install Eden's unified agent-skill into the standard global skills dirs
    (~/.agents/skills as standard, and ~/.claude/skills for legacy compatibility)
    so skill-supporting external agents discover it natively. Idempotent; safe to
    call on every startup. Also retires legacy ahub-miniprograms and ahub-system
    links."""
    if not os.path.isdir(SKILL_SOURCE):
        # Not fatal, but it means every installed agent is blind to Eden — say so
        # rather than returning quietly, or a packaging gap looks like success.
        print(
            f"[EdenSystem] Agent-skill source is missing, so no external agent "
            f"will discover Eden: {SKILL_SOURCE}"
        )
        return

    for target_dir in skill_install_dirs():
        try:
            os.makedirs(target_dir, exist_ok=True)
            # Retire legacy links
            for legacy_name in LEGACY_SKILL_NAMES:
                legacy = os.path.join(target_dir, legacy_name)
                if os.path.islink(legacy):
                    os.unlink(legacy)
                    print(f"[EdenSystem] Removed legacy skill link {legacy}")

            _install_skill_dir(os.path.join(target_dir, SKILL_NAME))
        except Exception as e:
            print(f"[EdenSystem] Could not install agent-skill into {target_dir}: {e}")

    try:
        ensure_eden_cli_shim()
    except Exception as e:
        print(f"[EdenSystem] Could not install Eden CLI shim: {e}")
