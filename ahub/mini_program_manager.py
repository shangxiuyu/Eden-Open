import os
import re
import json
import html
import urllib.parse
from pathlib import Path
from typing import Dict, List, Any, Optional, Callable
from ahub.core import active_mini_program_session_id, active_session_id
from ahub.security import is_local_dev_mode
from ahub.url_safety import UnsafeURL, request_public_http, validate_http_url

# LLM tool names must match ^[a-zA-Z0-9_-]+$. Mini-program ids/actions may contain
# other characters (e.g. Chinese), so sanitize. tools-definition and functions-
# registration MUST call this identically so the AI's tool name maps back to a handler.
_TOOL_NAME_INVALID = re.compile(r'[^a-zA-Z0-9_-]')


async def _charge_mp_use(app) -> Optional[str]:
    """Charge the acting user for one use of a paid mini-program before its
    action runs. Returns an error string (surfaced to the AI) when the charge
    fails so the action is refused; returns None to proceed (free app, billing
    off, or charge succeeded)."""
    try:
        from ahub.billing import billing
        from ahub.persistence import InsufficientBalanceError
        if not billing.enabled or not getattr(app, "price", 0) or app.price <= 0:
            return None
        session_id = active_mini_program_session_id.get() or active_session_id.get()
        from ahub.server import hub
        room = hub.get_room(session_id) if session_id else None
        payer = getattr(room, "owner_user_id", None) or "WebUser"
        try:
            await billing.charge_service(
                payer, "miniprogram", app.id, app.owner, app.price,
                description=f"使用小程序 {app.name}")
            return None
        except InsufficientBalanceError:
            return (f"Error: Token 余额不足。使用小程序「{app.name}」每次需 {app.price} Token，"
                    f"请提示用户到「我的 → 钱包」充值后再试。")
    except Exception as e:
        print(f"[Billing] mini-program charge error: {e}")
        return "Error: Token 扣费暂时失败，本次小程序操作未执行，请稍后重试。"


def safe_tool_name(name: str) -> str:
    return _TOOL_NAME_INVALID.sub('_', name)


# Per-app guides are loaded only after the model explicitly selects that app, so
# they can be substantially richer than the old all-apps-at-once prompt block.
_MAX_SKILL_CHARS = 12000

_DEFAULT_ICON_PALETTES = [
    ("#F3E5D8", "#9F6F4D"),
    ("#DCEFE8", "#4F8E78"),
    ("#DFEAF6", "#5C7FA8"),
    ("#F2DFE4", "#A76474"),
    ("#E9E1F2", "#7D68A5"),
    ("#E5EED7", "#6F8947"),
    ("#F0E5C9", "#937642"),
    ("#DCEEF3", "#4F8C9B"),
]


def default_mini_program_icon(app_id: str, name: str = "") -> str:
    """Return a stable SVG data URI for mini-programs without a custom icon."""
    seed = f"{app_id or ''}:{name or ''}"
    total = sum((idx + 1) * ord(ch) for idx, ch in enumerate(seed)) or 1
    bg, text = _DEFAULT_ICON_PALETTES[total % len(_DEFAULT_ICON_PALETTES)]
    letter = html.escape((name or app_id or "A").strip()[:1].upper() or "A")
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">
  <rect width="96" height="96" rx="24" fill="{bg}"/>
  <text x="48" y="60" text-anchor="middle" font-family="Inter, PingFang SC, Hiragino Sans GB, Arial, sans-serif" font-size="34" font-weight="700" fill="{text}">{letter}</text>
</svg>"""
    return "data:image/svg+xml," + urllib.parse.quote(svg, safe="")


def _read_app_skill(app_path: str) -> str:
    """Return the body of a mini-program's SKILL.md (YAML frontmatter stripped),
    or "" if absent. Used to surface per-app usage guidance to the AI."""
    skill_path = os.path.join(app_path, "SKILL.md")
    if not os.path.exists(skill_path):
        return ""
    try:
        with open(skill_path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return ""
    # Strip a leading --- ... --- YAML frontmatter block.
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4:]
    text = text.strip()
    if len(text) > _MAX_SKILL_CHARS:
        text = text[:_MAX_SKILL_CHARS] + "\n…(指南已截断)"
    return text


def build_default_app_skill(app_id: str, manifest: Dict[str, Any]) -> str:
    """Build a compact physical SKILL.md for an AI-callable mini-program.

    A custom app-owned SKILL.md is preferred. This deterministic fallback keeps
    newly deployed apps understandable even when the caller only supplied a
    manifest with scenarios and action schemas.
    """
    name = str(manifest.get("name") or app_id).strip()
    description = str(manifest.get("description") or name).strip()
    lines = [
        "---",
        f"name: eden-mini-program-{app_id}",
        f"description: {json.dumps(description, ensure_ascii=False)}",
        "---",
        "",
        f"# {name}",
        "",
        description,
    ]

    scenarios = [item for item in (manifest.get("scenarios") or []) if isinstance(item, dict)]
    if scenarios:
        lines.extend(["", "## 适用场景", ""])
        for scenario in scenarios:
            title = scenario.get("title") or scenario.get("id") or "未命名场景"
            detail = str(scenario.get("description") or "").strip()
            maps_to = [str(item) for item in (scenario.get("maps_to") or []) if str(item).strip()]
            suffix = f"（对应：{', '.join(maps_to)}）" if maps_to else ""
            lines.append(f"- **{title}**：{detail}{suffix}" if detail else f"- **{title}**{suffix}")

    actions = []
    for source, kind in ((manifest.get("actions") or [], "界面动作"), (manifest.get("apiActions") or [], "后端接口")):
        for action in source:
            if isinstance(action, dict) and action.get("name"):
                actions.append((action, kind))
    if actions:
        lines.extend(["", "## 可调用操作", ""])
        for action, kind in actions:
            detail = str(action.get("description") or "").strip()
            lines.append(f"- `{action['name']}`（{kind}）：{detail}" if detail else f"- `{action['name']}`（{kind}）")

    lines.extend([
        "",
        "## 使用规则",
        "",
        "- 先读取当前状态或列表，再执行会改变数据或界面的操作。",
        "- 只在用户意图与上述场景匹配时调用，不要猜测不存在的操作或参数。",
        "- 完成后说明实际结果；需要用户打开界面时，将小程序卡片分享到当前聊天。",
        "",
    ])
    return "\n".join(lines)


def build_app_capability_guide(app: "MiniProgram") -> str:
    """Return one selected app's complete, self-owned AI usage guide."""
    custom = _read_app_skill(app.path)
    if custom:
        return custom
    manifest = {
        "name": app.name,
        "description": app.description,
        "scenarios": app.scenarios,
        "actions": app.actions,
        "apiActions": app.api_actions,
    }
    generated = build_default_app_skill(app.id, manifest)
    if generated.startswith("---"):
        end = generated.find("\n---", 3)
        if end != -1:
            generated = generated[end + 4 :].strip()
    return generated


def resolve_app_mode(backend: Any, url: Optional[str] = None) -> str:
    """Resolve the current runtime shape without requiring a manifest migration."""
    if url and (not isinstance(backend, dict) or not backend.get("command")):
        return "remote"
    if not isinstance(backend, dict) or not backend.get("command"):
        return "static"
    return "linked" if backend.get("cwd") else "managed"


def validate_backend_definition(backend: Any) -> List[str]:
    """Return structural/runtime errors for an explicitly declared backend."""
    if not isinstance(backend, dict):
        return ["app.json 的 backend 必须是一个对象。"]

    errors: List[str] = []
    command = backend.get("command")
    if command is not None:
        if isinstance(command, str):
            if not command.strip():
                errors.append("backend.command 不能为空字符串。")
        elif isinstance(command, list):
            if not command or any(not isinstance(arg, str) or not arg.strip() for arg in command):
                errors.append("backend.command 数组必须包含至少一个非空字符串参数。")
        else:
            errors.append("backend.command 必须是非空字符串或字符串数组。")

    cwd = backend.get("cwd")
    if cwd is not None:
        if not isinstance(cwd, str) or not cwd.strip():
            errors.append("backend.cwd 必须是非空绝对路径。")
        elif not os.path.isabs(cwd):
            errors.append(f"backend.cwd 必须是绝对路径（当前：{cwd}）。")
        elif not os.path.isdir(cwd):
            errors.append(f"backend.cwd 指向的目录不存在（当前：{cwd}）。")

    health_path = backend.get("healthPath")
    if health_path is not None:
        if not isinstance(health_path, str) or not health_path.startswith("/"):
            errors.append("backend.healthPath 必须是以 '/' 开头的本地路径。")
        else:
            parsed = urllib.parse.urlsplit(health_path)
            if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
                errors.append("backend.healthPath 只能填写本地路径，不能包含 URL、查询参数或片段。")

    if backend.get("serveUi") is True and not command:
        errors.append("backend.serveUi=true 时必须同时声明 backend.command。")

    return errors


def validate_app_definition(app_json: Dict[str, Any], index_html: str = "") -> Dict[str, List[str]]:
    """Validate a mini-program definition before it is deployed.

    Borrowed from WeChat's "capabilities derived from / verified against code"
    principle: a declared action that the page never implements would silently
    no-op when the AI calls it. We can't fully derive capabilities from the HTML
    cheaply, so instead we cross-check the declaration against the source and
    surface mismatches.

    Returns {"errors": [...], "warnings": [...]}.
    - errors  => structural breakage; caller should refuse to deploy.
    - warnings => declared/implemented drift or missing bridge; deploy anyway
      but feed back so the agent can self-correct.
    """
    errors: List[str] = []
    warnings: List[str] = []
    html = index_html or ""

    if not isinstance(app_json, dict):
        return {"errors": ["app.json 必须是一个 JSON 对象。"], "warnings": []}

    if not app_json.get("name"):
        warnings.append("app.json 缺少 name 字段（展示名称），建议补上。")

    # --- remote url ---
    remote_url = app_json.get("url") or app_json.get("remoteUrl")
    if remote_url is not None:
        try:
            validate_http_url(remote_url)
        except (TypeError, UnsafeURL):
            errors.append("app.json 的 url / remoteUrl 必须是安全的公网 http(s) 地址。")

    # --- backend runtime ---
    backend = app_json.get("backend", {})
    is_remote = bool(
        remote_url
        and not (isinstance(backend, dict) and backend.get("command"))
    )
    if "backend" in app_json:
        errors.extend(validate_backend_definition(backend))
    if not isinstance(backend, dict):
        backend = {}

    # --- stateSchema ---
    state_schema = app_json.get("stateSchema")
    if not isinstance(state_schema, dict) or not state_schema.get("properties"):
        if not is_remote:
            warnings.append(
                "app.json 缺少有效的 stateSchema.properties；AI 通过 get_state 读到的状态结构会不明确。"
            )

    # --- actions: structural checks (hard errors) ---
    actions = app_json.get("actions", [])
    if not isinstance(actions, list):
        errors.append("app.json 的 actions 必须是一个数组。")
        return {"errors": errors, "warnings": warnings}

    seen_sanitized: Dict[str, str] = {}
    valid_action_names: List[str] = []
    for i, action in enumerate(actions):
        if not isinstance(action, dict):
            errors.append(f"actions[{i}] 必须是对象。")
            continue
        name = action.get("name")
        if not name or not isinstance(name, str):
            errors.append(f"actions[{i}] 缺少合法的 name 字段。")
            continue
        params = action.get("parameters")
        if params is not None and not isinstance(params, dict):
            errors.append(f"动作 '{name}' 的 parameters 必须是 JSON Schema 对象。")
        sanitized = safe_tool_name(name)
        if sanitized in seen_sanitized:
            errors.append(
                f"动作 '{name}' 与 '{seen_sanitized[sanitized]}' 清洗后同名（{sanitized}），"
                "会导致工具冲突，请改名。"
            )
        else:
            seen_sanitized[sanitized] = name
            valid_action_names.append(name)
        if not action.get("description"):
            warnings.append(f"动作 '{name}' 缺少 description，AI 可能不知道何时调用它。")

    # --- backend apiActions: structural checks; share the mp_<id>_<name> namespace ---
    api_actions = app_json.get("apiActions", [])
    valid_api_names: List[str] = []
    if api_actions and not isinstance(api_actions, list):
        errors.append("app.json 的 apiActions 必须是一个数组。")
        api_actions = []
    has_backend = bool(isinstance(backend, dict) and backend.get("command"))
    for i, action in enumerate(api_actions or []):
        if not isinstance(action, dict):
            errors.append(f"apiActions[{i}] 必须是对象。")
            continue
        name = action.get("name")
        if not name or not isinstance(name, str):
            errors.append(f"apiActions[{i}] 缺少合法的 name 字段。")
            continue
        valid_api_names.append(name)
        action_url = action.get("url")
        path = action.get("path")
        is_action_remote = bool(
            action_url or is_remote or (path and (str(path).startswith("http://") or str(path).startswith("https://")))
        )
        if not has_backend and not is_action_remote:
            warnings.append(f"声明了 apiActions[{name}]，但既没有 backend.command 也没有配置远程 url，接口可能无法调用。")

        if action_url:
            try:
                validate_http_url(action_url)
            except (TypeError, UnsafeURL):
                errors.append(f"后端接口 '{name}' 的 url 必须是安全的公网 http(s) 地址。")
        elif not path:
            errors.append(f"后端接口 '{name}' 缺少 path 或 url 字段。")
        elif not (str(path).startswith("/") or str(path).startswith("http://") or str(path).startswith("https://")):
            errors.append(f"后端接口 '{name}' 的 path 必须以 '/' 或 'http://'/'https://' 开头（当前：{path}）。")
        elif str(path).startswith(("http://", "https://")):
            try:
                validate_http_url(path)
            except (TypeError, UnsafeURL):
                errors.append(f"后端接口 '{name}' 的 path 必须是安全的公网 http(s) 地址。")

        method = action.get("method")
        if method and str(method).upper() not in ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"):
            warnings.append(f"后端接口 '{name}' 的 method '{method}' 不是常见 HTTP 方法。")
        api_params = action.get("parameters")
        if api_params is not None and not isinstance(api_params, dict):
            errors.append(f"后端接口 '{name}' 的 parameters 必须是 JSON Schema 对象。")
        sanitized = safe_tool_name(name)
        if sanitized in seen_sanitized:
            errors.append(
                f"后端接口 '{name}' 与 '{seen_sanitized[sanitized]}' 清洗后同名（{sanitized}），"
                "会导致工具冲突，请改名。"
            )
        else:
            seen_sanitized[sanitized] = name

    # --- scenarios (意图层 / Manifest)：可选。声明则校验 maps_to 不漂移 + 粒度护栏。 ---
    scenarios = app_json.get("scenarios", [])
    if scenarios and not isinstance(scenarios, list):
        errors.append("app.json 的 scenarios 必须是一个数组。")
        scenarios = []
    declared_names = set(valid_action_names) | set(valid_api_names)
    for i, sc in enumerate(scenarios or []):
        if not isinstance(sc, dict):
            errors.append(f"scenarios[{i}] 必须是对象。")
            continue
        label = sc.get("title") or sc.get("id") or f"#{i}"
        if not sc.get("title") and not sc.get("id"):
            warnings.append(f"scenarios[{i}] 缺少 id/title，AI 难以理解这个场景。")
        maps_to = sc.get("maps_to", []) or []
        if not isinstance(maps_to, list):
            errors.append(f"场景 '{label}' 的 maps_to 必须是数组。")
            continue
        if not maps_to:
            warnings.append(f"场景 '{label}' 没有用 maps_to 关联任何接口，AI 无法据此调用。")
        for ref in maps_to:
            if ref not in declared_names:
                warnings.append(f"场景 '{label}' 的 maps_to 引用了未声明的接口 '{ref}'（契约漂移）。")
        if len(maps_to) > 5:
            warnings.append(f"场景 '{label}' 关联了 {len(maps_to)} 个接口，粒度可能过粗，建议拆分。")

    # --- consistency: declared actions vs. index.html implementation (warnings) ---
    if not is_remote and not html.strip():
        warnings.append("index.html 为空，小程序无法渲染。")
        return {"errors": errors, "warnings": warnings}

    # Full-stack apps or remote apps may talk to their own backend/server instead
    # of the postMessage state bridge, so only warn about the bridge for pure local front-end apps.
    if not has_backend and not is_remote and html.strip():
        if "syncState" not in html:
            warnings.append("index.html 未处理 'syncState'，界面不会接收来自后端/AI 的状态同步。")
        if "postMessage" not in html:
            warnings.append("index.html 未调用 window.parent.postMessage，状态/动作不会回传，AI 读不到最新状态。")
    if valid_action_names and html.strip() and "mp_action" not in html and not is_remote:
        warnings.append(
            "声明了 actions，但 index.html 没有 'mp_action' 分支，AI 调用任何动作都会静默失败。"
        )

    if not is_remote and html.strip():
        for name in valid_action_names:
            if name not in html:
                warnings.append(
                    f"动作 '{name}' 在 index.html 中找不到对应实现，AI 调用它时界面不会有反应（静默失败）。"
                )

    return {"errors": errors, "warnings": warnings}

class MiniProgram:
    def __init__(self, path: str):
        self.path = path
        self.id = os.path.basename(path)
        self.name = self.id
        self.description = ""
        self.version = "1.0.0"
        self.logo = ""
        self.github_url = ""
        # Manifest / store metadata (app.json is the single Manifest, no second file).
        self.icon = ""           # store/desktop icon (falls back to logo)
        self.cover = ""          # store cover image
        self.author = {}         # {"userId": ..., "name": ...}
        self.scenarios = []      # intent-layer: [{id,title,description,maps_to:[action/apiAction names]}]
        self.reset_state_on_close = False
        self.state_schema = {}
        self.actions = []        # front-end actions, dispatched to the iframe via postMessage
        self.api_actions = []    # backend HTTP endpoints, called server-side via the runtime
        self.backend = {}  # optional: {"command": "...", "healthPath": "..."} for full-stack apps
        self.url = ""            # optional: remote URL for web apps/cloud services
        self.headers = {}        # optional: custom default headers for remote requests
        # Exposure: whether this app's actions are surfaced to AI as callable tools.
        # Default "agent-allowed" for BACKWARD COMPATIBILITY — existing on-disk
        # app.json files have no `exposure` field and must keep their current
        # AI-visible behavior (zero regression). The safer ideal default is
        # "human-only"; it can be flipped once existing apps are migrated.
        self.exposure = "agent-allowed"  # "agent-allowed" | "human-only"
        self.price = 0           # Token charged per action call; 0 = free
        self.owner = None        # user_id the price is paid to
        self.is_builtin = False  # shipped app code, not user-deployed code
        self.legacy_data_dir = None
        self._load()

    @property
    def has_backend(self) -> bool:
        return bool(isinstance(self.backend, dict) and self.backend.get("command"))

    @property
    def is_remote(self) -> bool:
        return bool(self.url and not self.has_backend)

    @property
    def app_mode(self) -> str:
        return resolve_app_mode(self.backend, self.url)

    @property
    def agent_allowed(self) -> bool:
        """Whether this app is exposed to AI as callable tools. human-only apps
        are still deployed and usable by humans, just not registered as AI tools."""
        return self.exposure != "human-only"

    def _load(self):
        app_json_path = os.path.join(self.path, "app.json")
        if os.path.exists(app_json_path):
            try:
                with open(app_json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    # NOTE: id is intentionally NOT taken from app.json. It must
                    # stay equal to the directory name, because static serving
                    # (/mp/<id>/index.html), the frontend route, and the SQLite
                    # state key all key off the directory. Letting app.json
                    # override it would cause 404s and state-key mismatches when
                    # the two differ.
                    self.name = data.get("name", self.name)
                    self.description = data.get("description", self.description)
                    self.version = data.get("version", self.version)
                    self.logo = data.get("logo", "")
                    self.github_url = data.get("githubUrl", data.get("repository", ""))
                    self.icon = data.get("icon", "") or self.logo or default_mini_program_icon(self.id, self.name)
                    self.cover = data.get("cover", "")
                    self.author = data.get("author", {}) or {}
                    self.scenarios = data.get("scenarios", []) or []
                    self.reset_state_on_close = bool(data.get("resetStateOnClose", False))
                    self.state_schema = data.get("stateSchema", {})
                    self.actions = data.get("actions", [])
                    self.api_actions = data.get("apiActions", []) or []
                    raw_backend = data.get("backend", {}) or {}
                    self.backend = raw_backend if isinstance(raw_backend, dict) else {}
                    self.url = str(data.get("url") or data.get("remoteUrl") or "").strip()
                    raw_headers = data.get("headers", {})
                    self.headers = raw_headers if isinstance(raw_headers, dict) else {}
                    self.exposure = data.get("exposure", "agent-allowed") or "agent-allowed"
                    self.price = int(data.get("price", 0) or 0)
                    self.owner = data.get("owner")
                    self.is_builtin = bool(data.get("builtin", False))
            except Exception as e:
                print(f"[MiniProgram] Error loading metadata for {self.id}: {e}")

class MiniProgramManager:
    def __init__(self, workspace_dir: str, *, builtin_dir: Optional[str] = None):
        self.workspace_dir = workspace_dir
        self.mp_dir = os.path.join(workspace_dir, "mini_programs")
        self.builtin_dir = os.path.abspath(builtin_dir) if builtin_dir else None
        self.apps: Dict[str, MiniProgram] = {}
        self._builtin_ids: set[str] = set()
        # Database-backed ownership snapshot used to build synchronous tool
        # schemas. Runtime calls still perform an authoritative tenant check.
        self._tenant_app_ids: Dict[str, set[str]] = {}
        self.ensure_directory()
        self.discover_apps()

    def ensure_directory(self):
        if not os.path.exists(self.mp_dir):
            os.makedirs(self.mp_dir, exist_ok=True)
            print(f"[MiniProgramManager] Created mini_programs directory: {self.mp_dir}")

    def discover_apps(self):
        self.apps.clear()
        builtin_apps = self._discover_builtin_apps()
        self._builtin_ids = {app.id for app in builtin_apps}
        self._discover_user_apps()
        # Built-ins are immutable resources.  They deliberately win any stale
        # legacy copy under the desktop user-data directory; that copy remains
        # available only as a migration source for durable app data.
        for app in builtin_apps:
            legacy_data_dir = os.path.join(self.mp_dir, app.id, "data")
            if os.path.abspath(legacy_data_dir) != os.path.abspath(os.path.join(app.path, "data")):
                app.legacy_data_dir = legacy_data_dir
            self._register_app(app)
        # Keep the synchronous tool-schema snapshot from advertising files that
        # have been removed outside the normal delete command. Database checks
        # remain authoritative when a handler actually executes.
        known_ids = set(self.apps)
        for tenant, app_ids in list(self._tenant_app_ids.items()):
            app_ids.intersection_update(known_ids)
            if not app_ids:
                self._tenant_app_ids.pop(tenant, None)

    def _discover_builtin_apps(self) -> List[MiniProgram]:
        if not self.builtin_dir or not os.path.isdir(self.builtin_dir):
            return []
        return self._discover_from_directory(self.builtin_dir, shipped_resource=True)

    def _discover_user_apps(self) -> None:
        if not os.path.exists(self.mp_dir):
            return
        for app in self._discover_from_directory(self.mp_dir):
            if app.id not in self._builtin_ids:
                self._register_app(app)

    def _discover_from_directory(
        self, root: str, *, shipped_resource: bool = False
    ) -> List[MiniProgram]:
        apps = []
        for item in os.listdir(root):
            if item.startswith(".") or item.startswith("__"):
                continue
            app_path = os.path.join(root, item)
            if os.path.isdir(app_path):
                app_json_path = os.path.join(app_path, "app.json")
                if os.path.exists(app_json_path):
                    has_index = os.path.exists(os.path.join(app_path, "index.html"))
                    is_valid = has_index
                    if not is_valid:
                        try:
                            with open(app_json_path, "r", encoding="utf-8") as f:
                                data = json.load(f)
                                if data.get("url") or data.get("remoteUrl"):
                                    is_valid = True
                        except Exception:
                            pass
                    if is_valid:
                        try:
                            app = MiniProgram(app_path)
                            app.is_builtin = shipped_resource
                            apps.append(app)
                        except Exception as e:
                            print(f"[MiniProgramManager] Failed to load app {item}: {e}")
        return apps

    def _register_app(self, app: MiniProgram) -> None:
        # A persisted remote manifest is untrusted deployment input too. Do not
        # expose an unsafe iframe target or an unsafe direct API target merely
        # because the file was written outside the deploy tool.
        remote_targets = []
        if app.is_remote and app.url:
            remote_targets.append(app.url)
        for action in app.api_actions:
            if not isinstance(action, dict):
                continue
            action_url = action.get("url")
            action_path = action.get("path")
            if action_url:
                remote_targets.append(action_url)
            elif isinstance(action_path, str) and action_path.startswith(("http://", "https://")):
                remote_targets.append(action_path)
        for target in remote_targets:
            try:
                validate_http_url(target)
            except (TypeError, UnsafeURL) as exc:
                print(f"[MiniProgramManager] Rejected unsafe remote app: {app.id}: {exc}")
                return
        if app.has_backend and not is_local_dev_mode():
            # A stored manifest is untrusted deployment input. Excluding it
            # from discovery prevents recovery paths from turning it into a
            # runnable hosted application.
            print(f"[MiniProgramManager] Rejected backend app in hosted mode: {app.id}")
            return
        self.apps[app.id] = app
        origin = "built-in" if app.is_builtin else "user"
        print(f"[MiniProgramManager] Loaded {origin} app: {app.name} ({app.id})")

    def get_app(self, app_id: str) -> Optional[MiniProgram]:
        return self.apps.get(app_id)

    def is_builtin_app_id(self, app_id: str) -> bool:
        return app_id in self._builtin_ids

    def static_asset_path(self, app_id: str, relative_path: str) -> Optional[str]:
        """Resolve one app asset without letting a URL escape its app root."""
        app = self.get_app(app_id)
        if app is None:
            return None
        root = Path(app.path).resolve()
        target = (root / relative_path).resolve()
        if root not in target.parents or not target.is_file():
            return None
        return str(target)

    def get_all_apps(self) -> List[MiniProgram]:
        return list(self.apps.values())

    def set_ownership_map(self, owners: Dict[str, str]) -> None:
        scoped: Dict[str, set[str]] = {}
        for app_id, tenant_id in (owners or {}).items():
            tenant = str(tenant_id or "").strip()
            if tenant:
                scoped.setdefault(tenant, set()).add(str(app_id))
        self._tenant_app_ids = scoped

    def add_tenant_owner(self, tenant_id: str, app_id: str) -> None:
        tenant = str(tenant_id or "").strip()
        if tenant:
            self._tenant_app_ids.setdefault(tenant, set()).add(str(app_id))

    def remove_tenant_owner(self, tenant_id: str, app_id: str) -> None:
        tenant = str(tenant_id or "").strip()
        app_ids = self._tenant_app_ids.get(tenant)
        if app_ids is None:
            return
        app_ids.discard(str(app_id))
        if not app_ids:
            self._tenant_app_ids.pop(tenant, None)

    def app_ids_for_tenant(self, tenant_id: str) -> set[str]:
        return set(self._tenant_app_ids.get(str(tenant_id or "").strip(), set()))

    async def install_or_deploy_app(
        self,
        app_id: str,
        repo_url: Optional[str] = None,
        *,
        force: bool = False,
        package_sha256: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Deploy or update a mini-program in the user's local mini_programs/ workspace.

        When ``force=True``, preserves the user's ``data/`` directory while replacing code
        and asset files cleanly. Writes ``.eden-origin.json`` after cloud zip deployment so
        future updates can distinguish unmodified official apps from user customizations.
        """
        import hashlib
        import io
        import shutil
        import tempfile
        import zipfile
        import httpx

        from .eden_gateway import cloud_base_url

        clean_id = re.sub(r'[^a-zA-Z0-9_-]', '', app_id)
        if not clean_id:
            return {"success": False, "error": "无效的小程序标识"}

        target_dir = Path(self.mp_dir) / clean_id
        if not force and (target_dir / "app.json").is_file() and (target_dir / "index.html").is_file():
            self.discover_apps()
            return {"success": True, "message": f"小程序「{clean_id}」已在本地就绪", "appId": clean_id}

        target_dir.mkdir(parents=True, exist_ok=True)

        # 1. Local builtin / bundled template directory (only when not forcing a cloud update)
        if not force and self.builtin_dir:
            src_dir = Path(self.builtin_dir) / clean_id
            if (src_dir / "app.json").is_file() and (src_dir / "index.html").is_file():
                try:
                    shutil.copytree(str(src_dir), str(target_dir), dirs_exist_ok=True)
                    self.discover_apps()
                    return {"success": True, "message": f"小程序「{clean_id}」已从本地模板部署完毕", "appId": clean_id}
                except Exception as e:
                    print(f"[MiniProgramManager] Local template copy failed for {clean_id}: {e}")

        # 2. Eden's own package host. Stage into a temp dir first so a failed or corrupt
        # download never damages an existing installation or user data.
        cloud_base = cloud_base_url()
        if cloud_base:
            package_url = f"{cloud_base}/downloads/miniprograms/{clean_id}.zip"
            try:
                async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
                    res = await client.get(package_url)
                if res.status_code == 200 and res.content[:2] == b"PK":
                    zip_sha256 = package_sha256 or hashlib.sha256(res.content).hexdigest()
                    with tempfile.TemporaryDirectory(prefix=f"eden_mp_{clean_id}_") as tmp_root:
                        stage_dir = Path(tmp_root)
                        with zipfile.ZipFile(io.BytesIO(res.content)) as bundle:
                            for member in bundle.namelist():
                                if member.startswith(("/", "..")) or ".." in Path(member).parts:
                                    continue
                                bundle.extract(member, stage_dir)
                        if (stage_dir / "app.json").is_file() and (stage_dir / "index.html").is_file():
                            if force:
                                _clean_app_code_preserving_data(target_dir)
                            for entry in stage_dir.iterdir():
                                if entry.name == "data" and (target_dir / "data").exists():
                                    continue
                                dst = target_dir / entry.name
                                if entry.is_dir():
                                    shutil.copytree(entry, dst, dirs_exist_ok=True)
                                else:
                                    shutil.copy2(entry, dst)
                            _write_origin_marker(target_dir, package_sha256=zip_sha256)
                            self.discover_apps()
                            verb = "更新" if force else "下载并部署"
                            return {
                                "success": True,
                                "message": f"小程序「{clean_id}」已从 Eden 云端{verb}完毕",
                                "appId": clean_id,
                                "updated": force,
                            }
            except Exception as e:
                print(f"[MiniProgramManager] Cloud package fetch failed for {clean_id}: {e}")

        if force:
            return {"success": False, "error": f"无法从云端获取「{clean_id}」的最新安装包，已保留本地版本"}

        # 3. Remote sources (Mirror first for domestic speed, fallback to GitHub)
        source_prefixes = [
            f"https://raw.gitmirror.com/shangxiuyu/Eden-AI/main/mini_programs/{clean_id}",
            f"https://raw.githubusercontent.com/shangxiuyu/Eden-AI/main/mini_programs/{clean_id}",
        ]

        success_prefix = None
        app_meta: Dict[str, Any] = {}
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            for prefix in source_prefixes:
                try:
                    res = await client.get(f"{prefix}/app.json")
                    if res.status_code == 200 and res.text.strip().startswith("{"):
                        (target_dir / "app.json").write_text(res.text, encoding="utf-8")
                        try:
                            app_meta = json.loads(res.text)
                        except Exception:
                            pass
                        success_prefix = prefix
                        break
                except Exception:
                    continue

            if not success_prefix:
                return {"success": False, "error": f"无法从远程仓库获取「{clean_id}」小程序源码，请检查网络后重试"}

            # Download common code files
            files_to_fetch = ["index.html", "SKILL.md", "server.py"]
            icon_path = app_meta.get("icon")
            if icon_path and isinstance(icon_path, str) and not icon_path.startswith(("http://", "https://", "data:")):
                files_to_fetch.append(icon_path)

            for filename in files_to_fetch:
                try:
                    res = await client.get(f"{success_prefix}/{filename}")
                    if res.status_code == 200:
                        dest = target_dir / filename
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(res.content)
                except Exception:
                    pass

        self.discover_apps()
        return {"success": True, "message": f"小程序「{clean_id}」已成功下载并部署至本地工作区！", "appId": clean_id}

    MAX_TEMP_PACKAGE_BYTES = 100 * 1024 * 1024
    _SKIP_ZIP_DIRS = frozenset({".git", "__pycache__", ".venv", "venv", "node_modules"})

    def package_app_zip(self, app_id: str) -> tuple[Optional[bytes], Optional[str]]:
        """将本地小程序目录打包为内存 ZIP（限制 100 MB 以内）。"""
        import io
        import zipfile

        app = self.get_app(app_id)
        if not app:
            return None, f"未找到本地小程序「{app_id}」"

        app_root = Path(app.path)
        if not app_root.is_dir() or not (app_root / "app.json").is_file() or not (app_root / "index.html").is_file():
            return None, f"「{app_id}」不是完整的本地小程序目录（缺少 app.json 或 index.html）"

        if app.app_mode == "linked":
            return None, f"「{app_id}」为本地关联项目（linked 模式），后端依赖本机绝对路径，请先改为自包含模式后再打包发布"

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(app_root):
                dirs[:] = [d for d in dirs if d not in self._SKIP_ZIP_DIRS]
                for fname in files:
                    if fname == ".DS_Store":
                        continue
                    full_path = Path(root) / fname
                    rel_path = full_path.relative_to(app_root)
                    zf.write(full_path, rel_path.as_posix())
                    if buf.tell() > self.MAX_TEMP_PACKAGE_BYTES:
                        return None, "小程序打包后超过 100 MB 上限，无法上传到云托管"

        raw = buf.getvalue()
        if len(raw) > self.MAX_TEMP_PACKAGE_BYTES:
            return None, "小程序打包后超过 100 MB 上限，无法上传到云托管"
        return raw, None

    async def publish_temp_app(self, app_id: str) -> Dict[str, Any]:
        """打包本地小程序并上传到 Eden 云端临时托管（1 天有效期，<=100MB）。"""
        from .eden_gateway import cloud_upload_temp_miniprogram

        zip_bytes, err = self.package_app_zip(app_id)
        if err or zip_bytes is None:
            return {"success": False, "error": err or "小程序打包失败"}

        return await cloud_upload_temp_miniprogram(app_id, zip_bytes)

    async def install_app_from_url(self, app_id: str, package_url: str) -> Dict[str, Any]:
        """从云端临时托管 URL 下载并安装小程序到本地工作区。"""
        import io
        import zipfile
        import httpx

        clean_id = re.sub(r'[^a-zA-Z0-9_-]', '', app_id)
        if not clean_id:
            return {"success": False, "error": "无效的小程序标识"}

        try:
            validate_http_url(package_url)
        except (TypeError, UnsafeURL) as exc:
            return {"success": False, "error": f"不合法的小程序下载地址: {exc}"}

        target_dir = Path(self.mp_dir) / clean_id
        if (target_dir / "app.json").is_file() and (target_dir / "index.html").is_file():
            self.discover_apps()
            return {"success": True, "message": f"小程序「{clean_id}」已在本地就绪", "appId": clean_id}

        try:
            async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
                res = await client.get(package_url)
        except Exception as exc:
            return {"success": False, "error": f"下载云托管小程序失败: {exc}"}

        if res.status_code == 410:
            return {"success": False, "error": "该云托管小程序已过 1 天保质期并自动删除"}
        if res.status_code == 404:
            return {"success": False, "error": "云托管小程序不存在或已被清理"}
        if res.status_code != 200 or res.content[:2] != b"PK":
            return {"success": False, "error": f"下载小程序包失败 (HTTP {res.status_code})"}
        if len(res.content) > self.MAX_TEMP_PACKAGE_BYTES:
            return {"success": False, "error": "小程序包大小超过 100 MB 安全限制"}

        target_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(res.content)) as bundle:
            members = [m for m in bundle.namelist() if m and not m.endswith("/")]
            top_prefix = ""
            if members and not any(m == "app.json" for m in members):
                first_parts = {Path(m).parts[0] for m in members if len(Path(m).parts) > 1}
                if len(first_parts) == 1:
                    candidate = next(iter(first_parts))
                    if f"{candidate}/app.json" in members:
                        top_prefix = f"{candidate}/"

            for member in bundle.namelist():
                if member.startswith(("/", "..")) or ".." in Path(member).parts:
                    continue
                rel_name = member[len(top_prefix):] if top_prefix and member.startswith(top_prefix) else member
                if not rel_name or rel_name.endswith("/"):
                    continue
                dest = (target_dir / rel_name).resolve()
                if not str(dest).startswith(str(target_dir.resolve())):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as src, open(dest, "wb") as dst:
                    dst.write(src.read())

        if not ((target_dir / "app.json").is_file() and (target_dir / "index.html").is_file()):
            return {"success": False, "error": "解压后的小程序缺少 app.json 或 index.html"}

        self.discover_apps()
        return {"success": True, "message": f"小程序「{clean_id}」已从云托管下载并安装完毕", "appId": clean_id}

    async def install_remote_app(self, app_id: str, entry: Dict[str, Any]) -> Dict[str, Any]:
        """Add a cloud-hosted mini-program to the user's local list.

        A remote app's UI is served from its own host, so there is nothing to
        download. The local directory holds only the manifest, which is what
        makes the app show up among the user's mini-programs and tells the shell
        where to point its webview. Requiring an ``index.html`` here -- as the
        packaged install path does -- would reject every remote app.
        """
        clean_id = re.sub(r'[^a-zA-Z0-9_-]', '', app_id)
        if not clean_id:
            return {"success": False, "error": "无效的小程序标识"}

        entry_url = str(entry.get("entryUrl") or entry.get("url") or "").strip()
        if not entry_url:
            return {"success": False, "error": f"「{clean_id}」缺少云端入口地址"}
        # A catalog is remote input; an unvalidated target would become an
        # iframe src in the desktop shell.
        try:
            validate_http_url(entry_url)
        except (TypeError, UnsafeURL) as exc:
            return {"success": False, "error": f"不合法的云端入口地址: {exc}"}

        target_dir = Path(self.mp_dir) / clean_id
        if (target_dir / "app.json").is_file():
            self.discover_apps()
            return {"success": True, "message": f"小程序「{clean_id}」已在我的小程序中", "appId": clean_id}

        target_dir.mkdir(parents=True, exist_ok=True)
        author = str(entry.get("author") or "").strip()
        # No `runtime` marker: `resolve_app_mode` already derives remote-ness from
        # the presence of a url with no backend command, and a field nothing reads
        # is a field that can silently disagree with that.
        manifest = {
            "name": str(entry.get("name") or clean_id),
            "description": str(entry.get("description") or ""),
            "version": str(entry.get("version") or "1.0.0"),
            "url": entry_url,
        }
        if author:
            manifest["author"] = {"name": author}
        (target_dir / "app.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self.discover_apps()
        return {
            "success": True,
            "message": f"「{manifest['name']}」已添加到我的小程序",
            "appId": clean_id,
        }

    def delete_app(self, app_id: str) -> bool:
        """Remove a local mini-program directory."""
        import shutil
        clean_id = re.sub(r'[^a-zA-Z0-9_-]', '', app_id)
        if not clean_id:
            return False
        target_dir = Path(self.mp_dir) / clean_id
        if target_dir.is_dir():
            shutil.rmtree(str(target_dir), ignore_errors=True)
            self.discover_apps()
            return True
        return False

    def _visible_apps(self, allowed_app_ids: Optional[set[str]] = None) -> List[MiniProgram]:
        return [
            app
            for app in self.apps.values()
            if app.agent_allowed and (allowed_app_ids is None or app.id in allowed_app_ids)
        ]

    def generate_capability_index(self, allowed_app_ids: Optional[set[str]] = None) -> str:
        """Return the lightweight L1 index used before a concrete app is loaded."""
        visible = self._visible_apps(allowed_app_ids)
        if not visible:
            return "当前没有允许 AI 调用的小程序。"
        lines = [
            "### 可用小程序索引",
            "先根据用户意图选择一个小程序，再调用 `load_mini_program(app_id=...)` 加载它的独立说明与工具。",
        ]
        for app in visible:
            scenario_titles = [
                str(item.get("title") or item.get("id"))
                for item in app.scenarios
                if isinstance(item, dict) and (item.get("title") or item.get("id"))
            ]
            scenario_hint = f"；场景：{'、'.join(scenario_titles)}" if scenario_titles else ""
            remote_hint = "；在线云应用" if app.is_remote else ""
            lines.append(
                f"- **{app.name}** (`{app.id}`)：{app.description or app.name}{scenario_hint}{remote_hint}"
            )
        return "\n".join(lines)

    def generate_app_capability_instructions(
        self,
        app_ids: set[str],
        allowed_app_ids: Optional[set[str]] = None,
    ) -> str:
        """Return L2 guidance only for apps explicitly selected by the model."""
        selected = [
            app
            for app in self._visible_apps(allowed_app_ids)
            if app.id in app_ids
        ]
        blocks = []
        for app in selected:
            action_names = [item.get("name") for item in app.actions if item.get("name")]
            api_names = [item.get("name") for item in app.api_actions if item.get("name")]
            guide = build_app_capability_guide(app)
            lines = [
                f"### 小程序：{app.name} (`{app.id}`)",
                "这是当前任务已选择的小程序。只使用下面已暴露的操作，不要猜测接口。",
            ]
            if action_names:
                lines.append(f"- 界面动作：{', '.join(action_names)}")
            if api_names:
                lines.append(f"- 后端接口：{', '.join(api_names)}")
            if guide:
                lines.extend(["", guide])
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    def generate_capability_instructions(self, allowed_app_ids: Optional[set[str]] = None) -> str:
        """Backward-compatible all-app view for callers outside eden-system.

        The eden-system skill itself now uses ``generate_capability_index`` and
        ``generate_app_capability_instructions`` for multi-level disclosure.
        """
        visible_ids = {app.id for app in self._visible_apps(allowed_app_ids)}
        index = self.generate_capability_index(allowed_app_ids)
        details = self.generate_app_capability_instructions(visible_ids, allowed_app_ids)
        return "\n\n".join(part for part in (index, details) if part)

    def generate_agent_tools(self, allowed_app_ids: Optional[set[str]] = None) -> List[Dict[str, Any]]:
        """Generate OpenAI compatible tool definitions for all registered mini-programs."""
        tools = []
        for app in self.apps.values():
            if allowed_app_ids is not None and app.id not in allowed_app_ids:
                continue
            if not app.agent_allowed:
                continue  # human-only apps are not exposed to AI
            # 1. Add get_state tool
            tools.append({
                "type": "function",
                "function": {
                    "name": safe_tool_name(f"mp_{app.id}_get_state"),
                    "description": f"[{app.name} 小程序] 获取当前小程序的实时数据状态（例如看板任务列表、表单内容等）。",
                    "parameters": {
                        "type": "object",
                        "properties": {}
                    }
                }
            })

            # 2. Add custom actions defined in app.json
            for action in app.actions:
                name = action.get("name")
                desc = action.get("description", "")
                params = action.get("parameters", {"type": "object", "properties": {}})

                tools.append({
                    "type": "function",
                    "function": {
                        "name": safe_tool_name(f"mp_{app.id}_{name}"),
                        "description": f"[{app.name} 小程序] {desc}",
                        "parameters": params
                    }
                })

            # 3. Add backend API actions (full-stack or remote HTTP apps).
            for action in app.api_actions:
                name = action.get("name")
                desc = action.get("description", "")
                params = action.get("parameters", {"type": "object", "properties": {}})
                tag = "远程接口" if app.is_remote or action.get("url") else "后端"
                tools.append({
                    "type": "function",
                    "function": {
                        "name": safe_tool_name(f"mp_{app.id}_{name}"),
                        "description": f"[{app.name} 小程序·{tag}] {desc}",
                        "parameters": params
                    }
                })
        return tools

    def generate_agent_functions(self, broadcast_action_cb: Callable,
                                 ensure_backend_cb: Optional[Callable] = None,
                                 allowed_app_ids: Optional[set[str]] = None,
                                 backend_headers_cb: Optional[Callable[[str], Dict[str, str]]] = None) -> Dict[str, Callable]:
        """Generate executable python handlers for the tools.

        broadcast_action_cb(session_id, app_id, action, params): push a front-end
            action to the iframe over WebSocket.
        ensure_backend_cb(app_id) -> Optional[int]: ensure the app's backend is
            running and return its port (None if it has no backend / failed to
            start). Required for local apiActions; pass from the hub which owns the
            MiniProgramRuntime.
        backend_headers_cb(app_id) -> Dict[str, str]: credentials (such as
            X-AHub-MiniProgram-Token) AHub must attach when communicating with
            its managed backend subprocess.
        """
        funcs = {}

        def _active_tenant_id() -> Optional[str]:
            from ahub.core import active_agent

            owner = getattr(active_agent.get(), "owner_user_id", None)
            if owner:
                return str(owner)
            from ahub.principal import active_principal, PrincipalKind

            principal = active_principal.get()
            if principal and principal.kind is PrincipalKind.USER:
                return principal.tenant_id
            return None

        async def _tenant_app_allowed(target_app_id: str) -> bool:
            if allowed_app_ids is not None and target_app_id not in allowed_app_ids:
                return False
            if is_local_dev_mode():
                return True
            owner = _active_tenant_id()
            if not owner:
                return False
            from ahub.persistence import db_manager
            repositories = getattr(db_manager, "repositories", None)
            mini_programs = getattr(repositories, "mini_programs", None)
            if mini_programs is None or not hasattr(mini_programs, "get_owner"):
                return False
            return await mini_programs.get_owner(owner, target_app_id) is not None

        for app in self.apps.values():
            if allowed_app_ids is not None and app.id not in allowed_app_ids:
                continue
            if not app.agent_allowed:
                continue  # human-only apps are not exposed to AI
            # 1. Bind get_state
            app_id = app.id
            
            async def get_state_handler(target_app_id=app_id):
                session_id = active_mini_program_session_id.get() or active_session_id.get()
                if not session_id:
                    return "Error: No active session context."
                if not await _tenant_app_allowed(target_app_id):
                    return "Error: Mini-program is not owned by the active tenant."
                from ahub.persistence import db_manager
                from ahub.principal import LOCAL_TENANT_ID
                tenant_id = _active_tenant_id() or LOCAL_TENANT_ID
                repository = getattr(db_manager, "repositories", None)
                if (not is_local_dev_mode()
                        and repository is not None
                        and hasattr(repository.mini_programs, "get_state")):
                    state = await repository.mini_programs.get_state(
                        tenant_id, session_id, target_app_id
                    )
                else:
                    state = await db_manager.get_mp_state(session_id, target_app_id)
                return json.dumps(state, ensure_ascii=False)

            funcs[safe_tool_name(f"mp_{app_id}_get_state")] = get_state_handler

            # 2. Bind custom actions
            for action in app.actions:
                action_name = action.get("name")

                # We use default argument to bind the specific app_id and action_name inside loop.
                # act_name stays the ORIGINAL name so the frontend iframe (which matches on the
                # raw action name) still receives the correct action.
                async def custom_action_handler(target_app_id=app_id, act_name=action_name, _app=app, **kwargs):
                    session_id = active_mini_program_session_id.get() or active_session_id.get()
                    if not session_id:
                        return "Error: No active session context."
                    if not await _tenant_app_allowed(target_app_id):
                        return "Error: Mini-program is not owned by the active tenant."

                    # Token: charge for paid mini-programs before dispatching.
                    charge_err = await _charge_mp_use(_app)
                    if charge_err:
                        return charge_err

                    # Call the callback to broadcast the action via WebSocket to the frontend
                    await broadcast_action_cb(session_id, target_app_id, act_name, kwargs)
                    return f"Action '{act_name}' sent to mini-program '{target_app_id}'."

                # The tool name exposed to the LLM is sanitized; the handler key must match it.
                funcs[safe_tool_name(f"mp_{app_id}_{action_name}")] = custom_action_handler

            # 3. Bind backend API actions (full-stack apps or remote API apps)
            for action in app.api_actions:
                api_name = action.get("name")
                method = (action.get("method") or "GET").upper()
                path = action.get("path") or "/"
                action_url = action.get("url")
                action_headers = action.get("headers", {})

                async def api_action_handler(target_app_id=app_id, _method=method,
                                             _path=path, _name=api_name, _app=app,
                                             _action_url=action_url, _action_headers=action_headers,
                                             **kwargs):
                    if not await _tenant_app_allowed(target_app_id):
                        return "Error: Mini-program is not owned by the active tenant."
                    # Token: charge for paid mini-programs before calling backend.
                    charge_err = await _charge_mp_use(_app)
                    if charge_err:
                        return charge_err

                    import httpx
                    # Check if this is a remote HTTP call
                    is_direct_remote = bool(
                        _action_url or _path.startswith("http://") or _path.startswith("https://") or _app.is_remote
                    )

                    if is_direct_remote:
                        if _action_url:
                            target_url = _action_url
                        elif _path.startswith("http://") or _path.startswith("https://"):
                            target_url = _path
                        elif _app.url:
                            target_url = urllib.parse.urljoin(_app.url, _path)
                        else:
                            target_url = _path

                        req_headers = {}
                        if isinstance(_app.headers, dict):
                            req_headers.update(_app.headers)
                        if isinstance(_action_headers, dict):
                            req_headers.update(_action_headers)

                        try:
                            resp = await request_public_http(
                                _method,
                                target_url,
                                params=kwargs if _method == "GET" else None,
                                json_body=kwargs if _method != "GET" else None,
                                headers=req_headers,
                            )
                        except UnsafeURL as e:
                            return f"Error: 远程接口地址不安全：{e}"
                        except Exception as e:
                            return f"Error: 调用远程接口 '{_name}' 失败: {e}"

                        text = resp.text
                        if len(text) > 8000:
                            text = text[:8000] + "\n…(结果已截断)"
                        return f"[{_method} {resp.url} -> {resp.status}]\n{text}"

                    if not ensure_backend_cb:
                        return f"Error: 小程序后端运行时不可用，无法调用 '{_name}'。"
                    port = await ensure_backend_cb(target_app_id)
                    if not port:
                        return (f"Error: 小程序 '{target_app_id}' 的后端未能启动，"
                                f"无法调用 '{_name}'。请检查其 backend 配置。")
                    url = f"http://127.0.0.1:{port}{_path}"
                    req_headers = {}
                    if isinstance(_action_headers, dict):
                        req_headers.update(_action_headers)
                    if backend_headers_cb:
                        try:
                            extra_hdrs = backend_headers_cb(target_app_id)
                            if isinstance(extra_hdrs, dict):
                                req_headers.update(extra_hdrs)
                        except Exception:
                            pass
                    try:
                        # trust_env=False: loopback must never go through a proxy.
                        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
                            if _method == "GET":
                                resp = await client.get(url, params=kwargs, headers=req_headers)
                            else:
                                resp = await client.request(_method, url, json=kwargs, headers=req_headers)
                    except Exception as e:
                        return f"Error: 调用后端 '{_name}' 失败: {e}"
                    text = resp.text
                    if len(text) > 8000:
                        text = text[:8000] + "\n…(结果已截断)"
                    return f"[{_method} {_path} -> {resp.status_code}]\n{text}"

                funcs[safe_tool_name(f"mp_{app_id}_{api_name}")] = api_action_handler

        return funcs


_ORIGIN_MARKER = ".eden-origin.json"
_ORIGIN_SKIP_DIRS = frozenset({"data", "__pycache__", ".git", ".venv", "venv", "node_modules"})
_ORIGIN_SKIP_FILES = frozenset({_ORIGIN_MARKER, ".DS_Store"})


def _snapshot_app_files(app_dir: Path) -> Dict[str, str]:
    """Compute SHA-256 digests for all code/asset files in an app dir, excluding user data."""
    import hashlib

    digests: Dict[str, str] = {}
    if not app_dir.is_dir():
        return digests
    for root, dirs, files in os.walk(app_dir):
        dirs[:] = sorted(d for d in dirs if d not in _ORIGIN_SKIP_DIRS)
        rel_root = Path(root).relative_to(app_dir)
        for fname in sorted(files):
            if fname in _ORIGIN_SKIP_FILES:
                continue
            fpath = Path(root) / fname
            rel_path = (rel_root / fname).as_posix() if rel_root != Path(".") else fname
            try:
                digests[rel_path] = hashlib.sha256(fpath.read_bytes()).hexdigest()
            except OSError:
                continue
    return digests


def read_origin_info(app_dir: Path) -> Optional[Dict[str, Any]]:
    """Read the official origin manifest if present and valid."""
    marker = app_dir / _ORIGIN_MARKER
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_origin_marker(app_dir: Path, package_sha256: Optional[str] = None) -> None:
    """Record official file checksums so future updates can detect user customization."""
    version = ""
    app_json = app_dir / "app.json"
    if app_json.is_file():
        try:
            version = str(json.loads(app_json.read_text(encoding="utf-8")).get("version") or "").strip()
        except Exception:
            pass
    payload = {
        "version": version,
        "package_sha256": package_sha256 or "",
        "files": _snapshot_app_files(app_dir),
    }
    try:
        (app_dir / _ORIGIN_MARKER).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        pass


def is_app_customized(app_dir: Path) -> bool:
    """Return True if the user customized the app or if no origin marker exists."""
    origin = read_origin_info(app_dir)
    if not origin or not isinstance(origin.get("files"), dict):
        return True
    return _snapshot_app_files(app_dir) != origin["files"]


def _clean_app_code_preserving_data(app_dir: Path) -> None:
    """Remove existing code/asset entries in app_dir while keeping the user's data/ directory."""
    import shutil

    if not app_dir.is_dir():
        return
    for entry in list(app_dir.iterdir()):
        if entry.name == "data":
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            try:
                entry.unlink()
            except OSError:
                pass


def _parse_mp_version(version: Optional[str]) -> Optional[tuple[int, ...]]:
    if not isinstance(version, str):
        return None
    cleaned = version.strip().lstrip("vV")
    if not cleaned:
        return None
    parts: list[int] = []
    for seg in cleaned.split("."):
        if not seg.isdigit():
            return None
        parts.append(int(seg))
    return tuple(parts)


def is_remote_app_newer(remote_version: Optional[str], local_version: Optional[str]) -> bool:
    """Return True when remote_version is strictly newer than local_version."""
    r_parts = _parse_mp_version(remote_version)
    l_parts = _parse_mp_version(local_version)
    if r_parts is None or l_parts is None:
        return False
    width = max(len(r_parts), len(l_parts))
    r_pad = r_parts + (0,) * (width - len(r_parts))
    l_pad = l_parts + (0,) * (width - len(l_parts))
    return r_pad > l_pad


async def sync_unmodified_mini_programs(
    mgr: MiniProgramManager,
    catalog_items: Optional[List[Dict[str, Any]]],
    runtime: Any = None,
) -> List[str]:
    """Silently update locally installed official mini-programs that the user has NOT customized."""
    if not catalog_items:
        return []

    catalog_by_id: Dict[str, Dict[str, Any]] = {}
    for item in catalog_items:
        if not isinstance(item, dict):
            continue
        app_id = str(item.get("appId") or item.get("id") or "").strip()
        pkg = item.get("package") or {}
        if app_id and isinstance(pkg, dict) and pkg.get("url"):
            catalog_by_id[app_id] = item

    updated_ids: List[str] = []
    mgr.discover_apps()
    for app in list(mgr.get_all_apps()):
        remote = catalog_by_id.get(app.id)
        if not remote:
            continue
        app_dir = Path(app.path)
        if is_app_customized(app_dir):
            continue

        origin = read_origin_info(app_dir) or {}
        remote_version = str(remote.get("version") or "").strip()
        remote_sha = str((remote.get("package") or {}).get("sha256") or "").strip()
        local_sha = str(origin.get("package_sha256") or "").strip()

        needs_update = is_remote_app_newer(remote_version, app.version) or (
            bool(remote_sha) and bool(local_sha) and remote_sha != local_sha
        )
        if not needs_update:
            continue

        if runtime is not None and callable(getattr(runtime, "stop", None)):
            try:
                await runtime.stop(app.id)
            except Exception:
                pass

        res = await mgr.install_or_deploy_app(
            app.id, force=True, package_sha256=remote_sha or None
        )
        if res.get("success"):
            updated_ids.append(app.id)

    return updated_ids


async def background_miniprogram_auto_update_task() -> None:
    """Startup task: sync unmodified official mini-programs from the cloud catalog."""
    import asyncio
    from ahub.miniprogram_api import _fetch_store_catalog

    await asyncio.sleep(5)
    try:
        from ahub.server import hub
        mgr = getattr(hub, "mini_program_manager", None)
        runtime = getattr(hub, "mini_program_runtime", None)
        if not mgr:
            return
        items = await _fetch_store_catalog()
        if not items:
            return
        updated = await sync_unmodified_mini_programs(mgr, items, runtime=runtime)
        if updated:
            print(f"[MiniProgramUpdater] Auto-updated unmodified apps: {', '.join(updated)}", flush=True)
    except Exception as exc:
        print(f"[MiniProgramUpdater] Background sync error: {exc}", flush=True)
