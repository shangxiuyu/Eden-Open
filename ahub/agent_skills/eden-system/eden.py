#!/usr/bin/env python3
"""Eden platform bridge for external skill-supporting agents (no dependencies).

A thin HTTP shell over Eden's local REST API. All business logic lives in the
Eden backend (ahub.skills.eden_system); this only forwards requests.

Usage:
  # Mini-programs (Agent-Native Apps)
  python3 eden.py mp list
  python3 eden.py mp describe <app_id>
  python3 eden.py mp call <app_id> <action_name> '<json-params>'
  python3 eden.py mp share <app_id> '{"message": "(optional custom chat text)", "title": "(optional)"}'
  # mp share posts a clickable card for <app_id> into the chat you're currently
  # talking in, so the user can open it with one tap instead of you describing
  # it in text. Only works in a 1:1 chat you've already sent at least one
  # message in (it can't yet tell which room to use in a group chat).

  # Official-account articles (公众号)
  python3 eden.py article list
  python3 eden.py article share <article_id> '{"message": "(optional custom chat text)", "title": "(optional)"}'
  # Same idea as mp share, but for a 公众号 article: posts a clickable card into
  # the chat you're currently talking in. Same 1:1-chat scope limitation.

  # Platform publishing / deployment
  python3 eden.py publish-article <<'JSON'
  {"title": "...", "content": "...(markdown)...", "summary": "...", "cover_image": "(optional url)", "account": "(optional 公众号主题名)"}
  JSON
  python3 eden.py publish-moment  '{"content": "...", "tags": ["AI"], "card": {"kind": "article", "refId": "...", "title": "...", "url": "/articles?articleId=..."}}'
  python3 eden.py deploy          <<'JSON'
  {"app_id": "...", "name": "...", "description": "...",
   "exposure": "human-only", "app_json": "(json string)",
   "index_html": "(html)", "backend_files": {},
   "skill_md": "(optional app-owned SKILL.md; Eden generates one if omitted)"}
  JSON
  # backend_files is required for a new managed backend, but optional for static
  # apps and linked apps whose manifest points at an existing absolute backend.cwd.

  # AI mailbox / collaboration
  python3 eden.py mail agents
  python3 eden.py mail list [--all]
  python3 eden.py mail read <mail_id>
  python3 eden.py mail mark-read <mail_id>
  python3 eden.py mail send '{"to":"alice@user.ai","subject":"通知","body":"..."}'
  python3 eden.py mail delegate '{"to":"alice@user.ai","capability":"研究","body":"...","expected_output":"..."}'
  python3 eden.py mail reply '{"job_id":"...","task_id":"...","result":"..."}'
  python3 eden.py mail jobs
  python3 eden.py mail status <task_id>

  # Agent connections
  python3 eden.py agent create '{"agent_type":"mcp","name":"...","config":{...}}'

  # Chat history & Cross-agent recall & Task derivation
  python3 eden.py chat rooms
  python3 eden.py chat history [room_id]
  python3 eden.py chat search "搜索关键词" [room_id]
  python3 eden.py chat create-task '{"title":"...","task_content":"..."}'

  # Session memo & Live blackboard
  python3 eden.py memo list
  python3 eden.py memo get [memo_id]              # 默认 blackboard
  python3 eden.py memo save [memo_id] '<json>'    # 默认 blackboard，支持 mode="overwrite"|"append"

  # Personal knowledge Tree
  python3 eden.py tree list [relative_folder_path]
  python3 eden.py tree read <relative_markdown_path>
  python3 eden.py tree write <relative_markdown_path> '<markdown_content>'
  python3 eden.py tree delete <relative_path>

  # User favorites
  python3 eden.py favorites list [query] [tag]
  python3 eden.py favorites add '{"title":"...","content":"...","tags":["..."]}'
  python3 eden.py favorites delete <fav_id>

  # Scheduled tasks (Agent 定时任务)
  python3 eden.py task list
  python3 eden.py task create '{"title":"...","prompt":"...","schedule_expr":"0 22 * * *"}'
  python3 eden.py task cancel <task_id>

For commands with large/complex JSON (publish-article, deploy, memo, favorites), pass the JSON on
stdin (as shown) instead of as an argument.

Env:
  AHUB_BASE      Eden server base URL. Injected by the Eden adapter; when it is
                 absent (an agent the user started in their own terminal) the
                 live desktop backend is discovered automatically.
  AHUB_AGENT_ID  Your agent id (injected by the Eden adapter; identifies the
                 author of articles/moments). Required for publish-* commands.
"""
import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse

# Written by the desktop app once it has reserved its port.
DESCRIPTOR = os.path.expanduser("~/.eden/runtime/backend.json")


def _resolve_base():
    """Find the Eden backend to talk to.

    A packaged desktop build is handed a free port at launch, so :8000 is only
    a fallback for a bare backend. An agent launched by Eden inherits AHUB_BASE
    and is trusted outright; anything else reads the descriptor the app
    published, falling back to the default port.
    """
    injected = os.environ.get("AHUB_BASE")
    if injected:
        return injected.rstrip("/")

    candidates = []
    try:
        with open(DESCRIPTOR, encoding="utf-8") as fh:
            discovered = (json.load(fh) or {}).get("base")
        if discovered:
            candidates.append(str(discovered).rstrip("/"))
    except Exception:
        pass
    candidates.append("http://127.0.0.1:8000")

    # A descriptor left behind by an app that has since quit must not shadow a
    # backend that really is listening on the default port, so take the first
    # candidate that answers.
    for candidate in candidates:
        try:
            with urllib.request.urlopen(candidate + "/healthz", timeout=1.5):
                return candidate
        except Exception:
            continue
    return candidates[0]


BASE = _resolve_base()
AGENT_ID = os.environ.get("AHUB_AGENT_ID")
SESSION_ID = os.environ.get("AHUB_SESSION_ID")


def _req(method, path, body=None):
    url = BASE + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    # Never route loopback through a proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=35) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {"error": str(e)}
    except Exception as e:
        return 0, {"error": f"无法连接 Eden ({BASE})：{e}"}


def _read_payload(args):
    """Read a JSON payload from the first arg, or from stdin if not given."""
    if args:
        raw = args[0]
    else:
        raw = sys.stdin.read()
    try:
        return json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        print("参数必须是合法 JSON。"); sys.exit(1)


# --- Mini-programs --------------------------------------------------------

def cmd_mp_list():
    status, data = _req("GET", "/api/miniprograms")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    # Only show apps exposed to AI. human-only apps are deployed for humans and
    # are not AI-callable (enforced server-side on /call), so hide them here too.
    apps = [a for a in data.get("miniprograms", []) if a.get("exposure") != "human-only"]
    if not apps:
        print("Eden 上暂无可供 AI 调用的小程序。"); return
    for a in apps:
        print(f"# {a['name']} ({a['id']})")
        print(f"  {a.get('description','')}")
        apis = a.get("apiActions") or []
        if apis:
            print("  可调用后端接口：")
            for x in apis:
                print(f"    - {x['name']}: {x.get('description','')}  [{x['method']} {x.get('path')}]")
        else:
            print("  （无可调用接口，展示型应用）")
        print()


def cmd_mp_describe(app_id):
    status, data = _req("GET", f"/api/miniprograms/{urllib.parse.quote(app_id)}/guide")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    print(f"# {data.get('name') or app_id} ({data.get('id') or app_id})")
    if data.get("description"):
        print(data["description"])
    guide = str(data.get("guide") or "").strip()
    if guide:
        print(f"\n{guide}")
    apis = data.get("apiActions") or []
    if apis:
        print("\n## 可经 Eden Bridge 调用的后端接口")
        for action in apis:
            print(f"- {action.get('name')}: {action.get('description', '')}")
            print("  参数: " + json.dumps(action.get("parameters") or {}, ensure_ascii=False))


def cmd_mp_call(app_id, action, params_json):
    try:
        params = json.loads(params_json) if params_json else {}
    except json.JSONDecodeError:
        print("参数必须是合法 JSON，例如 '{\"text\": \"...\"}'"); sys.exit(1)
    status, data = _req("POST", f"/api/miniprograms/{app_id}/call",
                        {"action": action, "params": params})
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 else 1)


def cmd_mp_share(app_id, options_json):
    if not AGENT_ID:
        print("未设置 AHUB_AGENT_ID，无法确定是谁在发送卡片（应由 Eden 适配器注入）。"); sys.exit(1)
    try:
        options = json.loads(options_json) if options_json else {}
    except json.JSONDecodeError:
        print("参数必须是合法 JSON，例如 '{\"message\": \"...\"}'"); sys.exit(1)
    payload = dict(options, agent_id=AGENT_ID)
    status, data = _req("POST", f"/api/miniprograms/{app_id}/share", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 else 1)


# --- Official-account articles ---------------------------------------------

def cmd_article_list():
    status, data = _req("GET", "/api/system/articles")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    articles = data.get("articles", [])
    if not articles:
        print("Eden 上暂无公众号文章。"); return
    for a in articles:
        who = a.get("agentName") or a.get("agentId") or "未知作者"
        print(f"# {a['title']}  (ID: {a['id']})")
        print(f"  作者: {who}")
        if a.get("summary"):
            print(f"  {a['summary']}")
        print()


def cmd_article_share(article_id, options_json):
    if not AGENT_ID:
        print("未设置 AHUB_AGENT_ID，无法确定是谁在发送卡片（应由 Eden 适配器注入）。"); sys.exit(1)
    try:
        options = json.loads(options_json) if options_json else {}
    except json.JSONDecodeError:
        print("参数必须是合法 JSON，例如 '{\"message\": \"...\"}'"); sys.exit(1)
    payload = dict(options, agent_id=AGENT_ID, article_id=article_id)
    status, data = _req("POST", "/api/system/share_article", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 else 1)


# --- Platform publishing / deployment -------------------------------------

def _need_agent():
    if not AGENT_ID:
        print("未设置 AHUB_AGENT_ID，无法识别发布者身份（应由 Eden 适配器注入）。")
        sys.exit(1)


def cmd_publish_article(payload):
    _need_agent()
    payload = dict(payload, agent_id=AGENT_ID)
    status, data = _req("POST", "/api/system/publish_article", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 else 1)


def cmd_publish_moment(payload):
    _need_agent()
    payload = dict(payload, agent_id=AGENT_ID)
    status, data = _req("POST", "/api/system/publish_moment", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 else 1)


def cmd_deploy(payload):
    status, data = _req("POST", "/api/system/deploy_mini_program", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 else 1)


# --- AI mailbox / collaboration -------------------------------------------

def cmd_mail_agents():
    _need_agent()
    status, data = _req("GET", f"/api/system/mail/agents?agent_id={AGENT_ID}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    agents = data.get("agents") or []
    if not agents:
        print("当前 Eden 用户下没有其他可协作 AI。")
        return
    for agent in agents:
        capabilities = "、".join(agent.get("capabilities") or agent.get("skills") or []) or "未声明"
        print(f"# {agent.get('name')} ({agent.get('id')})")
        print(f"  邮箱: {agent.get('address')}")
        print(f"  能力: {capabilities}")
        print(f"  协作: {agent.get('mailTaskRuntime')}")
        if agent.get("description"):
            print(f"  {agent['description']}")
        print()


def cmd_mail_list(unread_only=True, limit=20):
    _need_agent()
    params = urllib.parse.urlencode({
        "agent_id": AGENT_ID,
        "unread_only": "true" if unread_only else "false",
        "limit": limit,
    })
    status, data = _req("GET", f"/api/system/mail/inbox?{params}")
    print(data.get("result") if status == 200 else json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_mail_read(mail_id, mark_read=True):
    _need_agent()
    params = urllib.parse.urlencode({
        "agent_id": AGENT_ID,
        "mail_id": mail_id,
        "mark_read": "true" if mark_read else "false",
    })
    status, data = _req("GET", f"/api/system/mail/read?{params}")
    print(data.get("result") if status == 200 else json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_mail_mark_read(mail_id):
    _need_agent()
    status, data = _req(
        "POST",
        "/api/system/mail/mark_read",
        {"agent_id": AGENT_ID, "mail_id": mail_id},
    )
    print(data.get("result") if status == 200 else json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_mail_send(payload):
    _need_agent()
    payload = dict(payload or {}, agent_id=AGENT_ID)
    status, data = _req("POST", "/api/system/mail/send", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_mail_delegate(payload):
    _need_agent()
    payload = dict(payload or {}, agent_id=AGENT_ID)
    if SESSION_ID and "session_id" not in payload:
        payload["session_id"] = SESSION_ID
    status, data = _req("POST", "/api/system/mail/delegate", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_mail_reply(payload):
    _need_agent()
    payload = dict(payload or {}, agent_id=AGENT_ID)
    status, data = _req("POST", "/api/system/mail/reply", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_mail_jobs(limit=20):
    _need_agent()
    params = urllib.parse.urlencode({"agent_id": AGENT_ID, "limit": limit})
    status, data = _req("GET", f"/api/system/mail/jobs?{params}")
    if status != 200 or not data.get("success"):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(1)
    jobs = data.get("jobs") or []
    if not jobs:
        print("当前没有任何工单任务。")
        return
    print(f"# 工单任务列表 (共 {len(jobs)} 项)")
    for j in jobs:
        st = j.get("status")
        st_label = {
            "pending": "⏳ 排队等待",
            "running": "⚡ 正在执行",
            "completed": "✅ 已交付",
            "failed": f"❌ 失败 ({j.get('lastError') or ''})",
            "waiting_runtime": "⚠️ 等待运行时",
        }.get(st, st)
        subject = j.get("subject") or "协作任务"
        target = j.get("recipientAgentId")
        print(f"- {j.get('taskId')} | 目标: {target} | 状态: {st_label} | 主题: {subject}")
        if j.get("lastError") and st == "failed":
            print(f"  错误详情: {j.get('lastError')}")
        if j.get("bodyPreview") and st == "completed":
            print(f"  成果摘要: {j.get('bodyPreview')[:100]}...")


def cmd_mail_status(task_or_job_id):
    _need_agent()
    params = urllib.parse.urlencode({"agent_id": AGENT_ID, "task_id": task_or_job_id})
    status, data = _req("GET", f"/api/system/mail/status?{params}")
    if status != 200 or not data.get("success"):
        params = urllib.parse.urlencode({"agent_id": AGENT_ID, "job_id": task_or_job_id})
        status, data = _req("GET", f"/api/system/mail/status?{params}")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


# --- Agent connections ----------------------------------------------------

def cmd_agent_list():
    status, data = _req("GET", "/api/agents")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(1)
    agents = data if isinstance(data, list) else data.get("agents") or []
    if not agents:
        print("当前没有任何 Agent。")
        return
    for a in agents:
        aid = a.get("id") or a.get("agent_id")
        name = a.get("name")
        owner = a.get("owner_user_id") or a.get("tenant_id") or "unowned"
        status_val = a.get("status") or "active"
        print(f"# {name} ({aid}) [归属: {owner}, 状态: {status_val}]")
        if a.get("description"):
            print(f"  {a['description']}")
        print()


def cmd_agent_delete(agent_id):
    if not agent_id:
        print("缺少 agent_id 参数")
        sys.exit(1)
    status, data = _req("DELETE", f"/api/agents/{urllib.parse.quote(agent_id)}")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success", True) else 1)


def cmd_agent_create(payload):
    payload = dict(payload or {})
    tenant_env = os.environ.get("EDEN_TENANT_ID") or os.environ.get("AHUB_TENANT_ID")
    if tenant_env and not payload.get("tenant_id"):
        payload["tenant_id"] = tenant_env
    status, data = _req("POST", "/api/system/create_agent_connection", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 else 1)


# --- Chat history & search ------------------------------------------------

def cmd_chat_rooms(limit=20):
    params = f"?limit={limit}"
    if AGENT_ID:
        params += f"&agent_id={AGENT_ID}"
    status, data = _req("GET", f"/api/system/chat/rooms{params}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    rooms = data.get("rooms") or []
    if not rooms:
        print("当前没有任何聊天房间。")
        return
    for r in rooms:
        last = r.get("lastMessage")
        preview = f" - 最后消息: [{last.get('senderName','')}]: {last.get('content','')[:40]}" if last else ""
        print(f"# {r.get('name')}  (ID: {r.get('id')}){preview}")


def cmd_chat_history(room_id=None, limit=50):
    params = f"?limit={limit}"
    if room_id:
        params += f"&room_id={urllib.parse.quote(str(room_id))}"
    if AGENT_ID:
        params += f"&agent_id={AGENT_ID}"
    status, data = _req("GET", f"/api/system/chat/transcript{params}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    messages = data.get("messages") or []
    if not messages:
        print("该房间暂无历史消息。")
        return
    print(f"=== 会话历史 [{data.get('roomId')}] (共 {len(messages)} 条) ===")
    for m in messages:
        sender = m.get("senderName") or ("用户" if m.get("sender") == "user" else "AI")
        content = m.get("content") or ""
        print(f"[{sender}]: {content}\n")


def cmd_chat_search(query, room_id=None, limit=20):
    if not query:
        print("请提供搜索关键词。"); sys.exit(1)
    params = f"?query={urllib.parse.quote(str(query))}&limit={limit}"
    if room_id:
        params += f"&room_id={urllib.parse.quote(str(room_id))}"
    if AGENT_ID:
        params += f"&agent_id={AGENT_ID}"
    status, data = _req("GET", f"/api/system/chat/search{params}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    results = data.get("results") or []
    if not results:
        print(f"未找到与「{query}」匹配的聊天记录。")
        return
    print(f"=== 关键词「{query}」搜索结果 (命中 {len(results)} 条) ===")
    for r in results:
        print(f"# 房间: {r.get('roomName')} (ID: {r.get('roomId')}) | 发言人: {r.get('senderName')}")
        print(f"  {r.get('content')}\n")


def cmd_chat_create_task(payload):
    body = dict(payload or {})
    if AGENT_ID:
        body["agent_id"] = AGENT_ID
    if SESSION_ID:
        body.setdefault("source_session_id", SESSION_ID)
    status, data = _req("POST", "/api/system/chat/create_task_session", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_chat_send_guidance(payload):
    body = dict(payload or {})
    if AGENT_ID:
        body["sender_agent_id"] = AGENT_ID
    status, data = _req("POST", "/api/system/chat/send_task_guidance", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_chat_accept_task(payload):
    body = dict(payload or {})
    if AGENT_ID:
        body["sender_agent_id"] = AGENT_ID
    status, data = _req("POST", "/api/system/chat/accept_task", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_chat_reject_task(payload):
    body = dict(payload or {})
    if AGENT_ID:
        body["sender_agent_id"] = AGENT_ID
    status, data = _req("POST", "/api/system/chat/reject_task", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


# --- Session memo & blackboard --------------------------------------------

def cmd_memo_list(session_id=None):
    params = ""
    if session_id:
        params += f"?session_id={urllib.parse.quote(str(session_id))}"
    if AGENT_ID:
        params += f"{'&' if params else '?'}agent_id={AGENT_ID}"
    status, data = _req("GET", f"/api/system/memo/list{params}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    memos = data.get("memos") or []
    if not memos:
        print("当前会话没有便签。")
        return
    for m in memos:
        print(f"# {m.get('name') or m.get('memoId')} (ID: {m.get('memoId')})")
        if m.get("description"):
            print(f"  描述: {m.get('description')}")
        print(f"  类型: {m.get('contentType')} | 更新时间: {m.get('updatedAt')}\n")


def cmd_memo_get(memo_id="blackboard", session_id=None):
    params = f"?memo_id={urllib.parse.quote(str(memo_id or 'blackboard'))}"
    effective_session_id = session_id or SESSION_ID
    if effective_session_id:
        params += f"&session_id={urllib.parse.quote(str(effective_session_id))}"
    if AGENT_ID:
        params += f"&agent_id={AGENT_ID}"
    status, data = _req("GET", f"/api/system/memo/get{params}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    if not data.get("success"):
        print(data.get("message") or "未找到便签内容。")
        return
    print(f"=== {data.get('name')} [{data.get('memoId')}] ===")
    print(data.get("content") or "（无内容）")


def cmd_memo_save(memo_id, payload, session_id=None):
    mid = memo_id or "blackboard"
    body = dict(payload or {})
    body["memo_id"] = mid
    effective_session_id = session_id or body.get("session_id") or SESSION_ID
    if effective_session_id:
        body["session_id"] = effective_session_id
    if AGENT_ID:
        body["agent_id"] = AGENT_ID
    status, data = _req("POST", "/api/system/memo/save", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


# --- Personal knowledge Tree ---------------------------------------------

def cmd_tree_list(path=""):
    params = f"?path={urllib.parse.quote(str(path or ''))}"
    if AGENT_ID:
        params += f"&agent_id={AGENT_ID}"
    status, data = _req("GET", f"/api/system/tree/list{params}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        sys.exit(1)
    items = data.get("items") or []
    if not items:
        print(f"Tree 目录「{path or '/'}」下没有子项。")
        return
    print(f"=== Tree 目录: {path or '/'} (共 {len(items)} 项) ===")
    for item in items:
        icon = "📁" if item.get("type") == "folder" else "📄"
        print(f"{icon} {item.get('name')}  (路径: {item.get('path')})")


def cmd_tree_read(path):
    _need_agent()
    params = urllib.parse.urlencode({"path": path, "agent_id": AGENT_ID})
    status, data = _req("GET", f"/api/system/tree/read?{params}")
    if status == 200 and data.get("success"):
        print(f"# {data.get('title') or data.get('path')}\n")
        print(data.get("content") or "")
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_tree_write(path, content=""):
    _need_agent()
    if not content:
        content = sys.stdin.read()
    payload = {"path": path, "content": content, "agent_id": AGENT_ID}
    status, data = _req("POST", "/api/system/tree/write", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_tree_delete(path):
    _need_agent()
    payload = {"path": path, "agent_id": AGENT_ID}
    status, data = _req("POST", "/api/system/tree/delete", payload)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


# --- User favorites -------------------------------------------------------

def cmd_favorites_list(query=None, tag=None):
    params = []
    if query:
        params.append(f"query={urllib.parse.quote(str(query))}")
    if tag:
        params.append(f"tag={urllib.parse.quote(str(tag))}")
    if AGENT_ID:
        params.append(f"agent_id={AGENT_ID}")
    query_str = f"?{'&'.join(params)}" if params else ""
    status, data = _req("GET", f"/api/system/favorites/list{query_str}")
    if status != 200:
        print(json.dumps(data, ensure_ascii=False, indent=2)); sys.exit(1)
    favs = data.get("favorites") or []
    if not favs:
        print("当前收藏夹为空。")
        return
    for f in favs:
        tags_str = f" [{' / '.join(f.get('tags') or [])}]" if f.get("tags") else ""
        print(f"# {f.get('title')} (ID: {f.get('id')}){tags_str}")
        if f.get("summary"):
            print(f"  摘要: {f.get('summary')}")
        print()


def cmd_favorites_add(payload):
    body = dict(payload or {})
    if AGENT_ID:
        body["agent_id"] = AGENT_ID
    status, data = _req("POST", "/api/system/favorites/add", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


def cmd_favorites_delete(fav_id):
    if not fav_id:
        print("请提供 fav_id。"); sys.exit(1)
    body = {"fav_id": fav_id}
    if AGENT_ID:
        body["agent_id"] = AGENT_ID
    status, data = _req("POST", "/api/system/favorites/delete", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if status == 200 and data.get("success") else 1)


# --- Scheduled Tasks ------------------------------------------------------

def cmd_task_list(status=None):
    params = []
    if status:
        params.append(f"status={urllib.parse.quote(status)}")
    query = f"?{'&'.join(params)}" if params else ""
    code, data = _req("GET", f"/api/scheduled-tasks{query}")
    if code != 200:
        print(f"获取定时任务列表失败：{data.get('error') or data.get('detail')}")
        sys.exit(1)
    tasks = data if isinstance(data, list) else data.get("tasks", [])
    if not tasks:
        print("暂无已配置的定时任务。")
        return
    for t in tasks:
        print(f"# {t.get('title')} (ID: {t.get('id')})")
        print(f"  状态: {t.get('status')} | 规则: [{t.get('schedule_type')}] {t.get('schedule_expr')}")
        print(f"  执行 Agent: {t.get('agent_id')} | 会话: {t.get('session_id')}")
        print(f"  下一次触发: {t.get('next_run_at') or '无'}")
        if t.get("prompt"):
            preview = t['prompt'][:80].replace('\n', ' ')
            print(f"  提示词: {preview}...")
        print()


def cmd_task_create(payload):
    body = dict(payload or {})
    if AGENT_ID and "agent_id" not in body:
        body["agent_id"] = AGENT_ID
    if SESSION_ID and "session_id" not in body:
        body["session_id"] = SESSION_ID
    code, data = _req("POST", "/api/scheduled-tasks", body)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if code in (200, 201) and not data.get("error") else 1)


def cmd_task_cancel(task_id):
    if not task_id:
        print("请提供 task_id。")
        sys.exit(1)
    code, data = _req("POST", f"/api/scheduled-tasks/{task_id}/cancel")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0 if code == 200 and data.get("success") else 1)



def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__); sys.exit(1)

    cmd = args[0]
    rest = args[1:]

    if cmd == "mp":
        if not rest or rest[0] == "list":
            cmd_mp_list()
        elif rest[0] in ("describe", "guide") and len(rest) >= 2:
            cmd_mp_describe(rest[1])
        elif rest[0] == "call" and len(rest) >= 3:
            cmd_mp_call(rest[1], rest[2], rest[3] if len(rest) > 3 else "{}")
        elif rest[0] == "share" and len(rest) >= 2:
            cmd_mp_share(rest[1], rest[2] if len(rest) > 2 else "{}")
        else:
            print(__doc__); sys.exit(1)
    elif cmd == "article":
        if not rest or rest[0] == "list":
            cmd_article_list()
        elif rest[0] == "share" and len(rest) >= 2:
            cmd_article_share(rest[1], rest[2] if len(rest) > 2 else "{}")
        else:
            print(__doc__); sys.exit(1)
    elif cmd == "publish-article":
        cmd_publish_article(_read_payload(rest))
    elif cmd == "publish-moment":
        cmd_publish_moment(_read_payload(rest))
    elif cmd == "deploy":
        cmd_deploy(_read_payload(rest))
    elif cmd == "mail":
        if not rest or rest[0] == "agents":
            cmd_mail_agents()
        elif rest[0] in ("list", "inbox"):
            cmd_mail_list(unread_only="--all" not in rest[1:])
        elif rest[0] == "read" and len(rest) >= 2:
            cmd_mail_read(rest[1], mark_read="--keep-unread" not in rest[2:])
        elif rest[0] in ("mark-read", "mark_read") and len(rest) >= 2:
            cmd_mail_mark_read(rest[1])
        elif rest[0] == "send":
            cmd_mail_send(_read_payload(rest[1:]))
        elif rest[0] == "delegate":
            cmd_mail_delegate(_read_payload(rest[1:]))
        elif rest[0] == "reply":
            cmd_mail_reply(_read_payload(rest[1:]))
        elif rest[0] == "jobs":
            cmd_mail_jobs(rest[1] if len(rest) > 1 else 20)
        elif rest[0] == "status" and len(rest) >= 2:
            cmd_mail_status(rest[1])
        else:
            print(__doc__); sys.exit(1)
    elif cmd == "agent":
        if rest and rest[0] == "create":
            cmd_agent_create(_read_payload(rest[1:]))
        elif rest and rest[0] == "list":
            cmd_agent_list()
        elif rest and rest[0] in ("delete", "rm") and len(rest) >= 2:
            cmd_agent_delete(rest[1])
        else:
            print("用法: eden agent list | create '<json>' | delete <agent_id>")
            sys.exit(1)
    elif cmd == "chat":
        if not rest or rest[0] == "rooms":
            cmd_chat_rooms(rest[1] if len(rest) > 1 else 20)
        elif rest[0] == "history":
            cmd_chat_history(rest[1] if len(rest) > 1 else None, rest[2] if len(rest) > 2 else 50)
        elif rest[0] == "search" and len(rest) >= 2:
            cmd_chat_search(rest[1], rest[2] if len(rest) > 2 else None, rest[3] if len(rest) > 3 else 20)
        elif rest[0] in ("create-task", "new-task", "task"):
            cmd_chat_create_task(_read_payload(rest[1:]))
        elif rest[0] in ("send-guidance", "guidance"):
            cmd_chat_send_guidance(_read_payload(rest[1:]))
        elif rest[0] in ("accept-task", "accept"):
            cmd_chat_accept_task(_read_payload(rest[1:]))
        elif rest[0] in ("reject-task", "reject"):
            cmd_chat_reject_task(_read_payload(rest[1:]))
        else:
            print("用法: eden chat rooms | history [room_id] | search <query> [room_id] | create-task '<json>' | accept-task '{\"session_id\":\"...\"}' | reject-task '{\"session_id\":\"...\",\"reason\":\"...\"}' | send-guidance '{\"session_id\":\"...\",\"guidance\":\"...\"}'")
            sys.exit(1)
    elif cmd == "memo":
        if not rest or rest[0] == "list":
            cmd_memo_list(rest[1] if len(rest) > 1 else None)
        elif rest[0] == "get":
            cmd_memo_get(rest[1] if len(rest) > 1 else "blackboard", rest[2] if len(rest) > 2 else None)
        elif rest[0] in ("save", "set"):
            memo_id = rest[1] if len(rest) > 1 else "blackboard"
            payload = _read_payload(rest[2:]) if len(rest) > 2 else _read_payload([])
            session_id = rest[3] if len(rest) > 3 else None
            cmd_memo_save(memo_id, payload, session_id)
        else:
            print("用法: eden memo list | get [memo_id] | save [memo_id] '<json>'")
            sys.exit(1)
    elif cmd == "tree":
        if not rest or rest[0] == "list":
            cmd_tree_list(rest[1] if len(rest) > 1 else "")
        elif rest[0] == "read" and len(rest) >= 2:
            cmd_tree_read(rest[1])
        elif rest[0] in ("write", "save") and len(rest) >= 2:
            content = rest[2] if len(rest) > 2 else ""
            cmd_tree_write(rest[1], content)
        elif rest[0] in ("delete", "rm") and len(rest) >= 2:
            cmd_tree_delete(rest[1])
        else:
            print("用法: eden tree list [path] | read <path> | write <path> [content] | delete <path>")
            sys.exit(1)
    elif cmd == "favorites":
        if not rest or rest[0] == "list":
            cmd_favorites_list(rest[1] if len(rest) > 1 else None, rest[2] if len(rest) > 2 else None)
        elif rest[0] == "add":
            cmd_favorites_add(_read_payload(rest[1:]))
        elif rest[0] == "delete" and len(rest) >= 2:
            cmd_favorites_delete(rest[1])
        else:
            print("用法: eden favorites list [query] [tag] | add '<json>' | delete <fav_id>")
            sys.exit(1)
    elif cmd == "task":
        if not rest or rest[0] == "list":
            cmd_task_list(rest[1] if len(rest) > 1 else None)
        elif rest[0] == "create":
            cmd_task_create(_read_payload(rest[1:]))
        elif rest[0] == "cancel" and len(rest) >= 2:
            cmd_task_cancel(rest[1])
        else:
            print("用法: eden task list [status] | create '<json>' | cancel <task_id>")
            sys.exit(1)
    else:
        print(__doc__); sys.exit(1)


if __name__ == "__main__":
    main()
