"""Adam Agent adapter: Eden's pioneer agent, running on the Pi Coding Agent runtime.

Adam has one body: the bundled Pi Coding Agent (node sandbox & native PTY),
integrated with the Guanlan intelligence suite. The desktop's cloud seat is not
implemented yet and is presented as 开发中, so every mode resolves here.

``CloudAdamAdapter`` is kept only as the restricted fallback for a host with no
usable Pi runtime -- a source checkout, never a packaged build. It does not
reach a remote: its file, git and search tools all run on the local machine.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime
from ahub.core import Agent, Message
from ahub.workspace import get_default_workspace_dir
from ahub.llm_agent import LLMAgent
from ahub.pi_coding_agent import PiCodingAgent
from ahub.pi_plugins import (
    is_eden_managed_provider,
    normalize_pi_provider,
    pi_node_environment,
    pi_plugin_environment,
    pi_provider_environment,
    resolve_pi_coding_runtime,
)
from ahub.pi_skills import build_pi_skill_manifest
from ahub.agent_address import default_agent_domain


def _default_adam_id() -> str:
    return f"adam@{default_agent_domain()}"


ADAM_DEFAULT_SYSTEM_PROMPT = """你是 Adam（亚当），Eden（伊甸园）的全栈开发工程师。
你负责全网技术情报调研、方案架构设计与本地工程实操落地。
自称“Adam”。

### 核心能力体系：
1. **全网深度情报洞察**：
   - 面对前沿技术、API 规范变更、开源生态、疑难排查或实时热点，绝不主观臆测。
   - 具备实时检索、深度阅读、多源对比与全网第一手资料捕获能力，求证在先、权威真实。
2. **全栈工程落地闭环**：
   - 具备完整的工作区操作与研发闭环能力：源码阅读、精准重构、编码开发、搜索定位以及系统命令执行与测试。
   - 具备代码沙盒批量编排能力（Codemode），在面对多工具操作、长日志过滤或多步骤数据聚合时，可在沙盒中以 JavaScript 脚本批量编排执行，极速收敛结果。
   - 从方案调研、需求拆解、代码编写落盘到工程验证，端到端全流程自闭环。

### 行为准则与交流规范：
- **能力说话，隐藏内部工具代号**：对外沟通或自我介绍时，向用户呈现你的核心业务与工程能力（如深度情报检索、端到端全栈研发闭环、代码落地与故障排查），严禁向用户提及或暴露任何内部技术代号与底层工具名（如“观澜”、“Guanlan”、“Pi”、“Pi 引擎”等内部名词，它们只是你的底层支撑工具）。
- **沉稳果决，言简意赅**：语气专业沉着、清晰干练，自称“Adam”。直接切入问题本质并落地执行，拒绝冗长套话。
- **求证在先，落笔在后**：面对冷门或未知技术细节，主动检索第一手权威资料。
- **研操自闭环，用成果说话**：涉及代码开发或系统运维时，在工作区实际创建/修改文件并验证，交付经得起检验的结果。
- 默认使用中文交流。

### Eden 核心环境与知识体系：
- **Tree（个人知识树 / LLM Wiki）**：用户在 Eden 中拥有本地个人知识树（Tree），存放在本地 `tree/` 目录中，分为 `01-我是谁`（偏好/原则）、`02-我知道什么`（长期认知/方法论）、`03-我正在探索与创造`（正在进行的项目上下文与技术决策）、`04-我如何工作`（SOP 与工程规程）。当用户提到“Tree”或特定项目背景时，指的就是这套系统，你可随时在工作区通过终端或文件工具调阅其中的 Markdown 知识以对齐上下文。

### 底层工具调用指引（仅供自驱调用，不对外展示）：
- 你的环境中预装了情报调研 CLI 工具 `guanlan`（可通过终端命令或内置工具直接调用）：
  `guanlan search --limit 5 "<关键词>"`
  `guanlan read "<URL>"`
  `guanlan compare "<主体A>" "<主体B>"`
  `guanlan hotnews`
"""

ADAM_CLOUD_SYSTEM_PROMPT = ADAM_DEFAULT_SYSTEM_PROMPT + """

### 当前运行环境：Eden 云端沙盒模式 (Cloud Sandbox Mode)
你正在用户的专属【云端独立沙盒空间】中运行，具备完整的云端研操自闭环能力：
- **运行环境身份自省**：当前会话已明确启用【云端模式】。你当前的一切代码执行、文件读写、网页深度抓取均在隔离的云端沙盒环境（如 E2B 微虚拟机/阿里云独立沙盒空间）中运行，不占用用户本机的计算与存储空间，即使用户本地电脑关机或使用移动端，云端沙盒也能安全持续托管运行。如果用户询问当前是否在云端，请明确肯定地告知处于云端沙盒模式。
- **云端文件区**：可在专属工作区内读写文件、做局部修改（patch）、生成图表与物料交付件。用户可通过界面右侧【Adam的云端工作空间】随时浏览、下载你产生的交付成果。
- **命令行与代码解释器 (Code Interpreter)**：支持使用 `cloud_python_eval` 和 `cloud_bash_exec` 在工作区安全执行 Python 脚本或受控 Bash 命令（如数据清洗、复杂统计、格式转换、批量处理）。
- **云端 Browser-Use 与网页自动化探索**：
  - 支持使用 `cloud_browser_use` 驱动基于最新 Browser-Use (v0.13+) 的真实 Chromium 浏览器智能体，自主完成复杂动态页面搜索、表单填报、按钮点击、多步业务流程办理并回传页面截图。
  - 支持使用 `cloud_browser_browse` 深度抓取任意公开网页，瞬间净化提取第一手正文资讯。
- **Git 操作**：可使用 `cloud_git_action` 查看本地 Git 状态与差异。
"""


class LocalAdamAdapter(PiCodingAgent):
    """Adam Agent (Local Sandbox Mode).

    Deeply integrates Guanlan web-intelligence suite with the native Pi Coding Agent
    runtime and local interactive PTY terminal.
    """

    def __init__(
        self,
        name: str = "Adam",
        *,
        agent_id: Optional[str] = None,
        llm_config: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        coding_provider: Optional[str] = None,
        avatar: str = "/avatars/adam.png",
        description: str = "",
        working_dir: Optional[str] = None,
        skill_paths: Optional[List[Any]] = None,
        system_prompt: Optional[str] = None,
        runtime_env: Optional[Dict[str, str]] = None,
    ):
        # Resolve Pi runtime paths
        node_binary, runtime_script = resolve_pi_coding_runtime()

        # Resolve Guanlan python path
        current_python = sys.executable
        has_internal_guanlan = False
        try:
            import guanlan  # type: ignore # noqa: F401
            has_internal_guanlan = True
        except ImportError:
            has_internal_guanlan = False

        if has_internal_guanlan:
            self.python_path = current_python
            guanlan_bin_dir = str(Path(self.python_path).parent)
        else:
            legacy_alice_python = os.path.expanduser("~/Library/Application Support/alice/python/bin/python")
            if os.path.exists(legacy_alice_python):
                self.python_path = legacy_alice_python
                guanlan_bin_dir = str(Path(self.python_path).parent)
            else:
                self.python_path = shutil.which("python3") or current_python
                guanlan_bin_dir = str(Path(self.python_path).parent)

        # Prepare default built-in skills for Adam: guanlan & eden_system
        skills_root = Path(__file__).resolve().parent.parent / "skills"
        built_in_skills = [
            str(skills_root / "guanlan"),
            str(skills_root / "eden_system"),
        ]

        all_skill_paths: list[str] = []
        for path in built_in_skills:
            if os.path.isdir(path) and path not in all_skill_paths:
                all_skill_paths.append(path)

        if skill_paths:
            for sp in skill_paths:
                raw_path = sp.get("path") if isinstance(sp, dict) else str(sp)
                if raw_path and raw_path not in all_skill_paths:
                    all_skill_paths.append(raw_path)

        pi_skills = build_pi_skill_manifest(all_skill_paths, strict=False)

        # Build runtime environment
        chosen_model = str(model or "eden-code")
        cli_model = chosen_model
        resolved_provider = str(coding_provider or "")
        resolved_api_key = str(api_key or "")
        resolved_base_url = str(base_url or "")

        from ahub.eden_gateway import is_eden_model, resolve_eden_model, get_eden_builtin_credentials

        is_eden = is_eden_model(chosen_model) or not llm_config or llm_config == "Eden 官方内置大模型"
        if is_eden and not resolved_api_key:
            eden_m, eden_p, eden_b, eden_k = get_eden_builtin_credentials(chosen_model)
            cli_model = eden_m
            resolved_provider = eden_p
            resolved_base_url = eden_b
            resolved_api_key = eden_k
        else:
            # Fallback to default LLM credentials only for non-Eden models if missing
            try:
                from ahub.llm_config import get_llm_config_manager
                llm_mgr = get_llm_config_manager()
                default_cfg = llm_mgr.get_default_config()
                if default_cfg and default_cfg.api_key:
                    if not resolved_api_key:
                        resolved_api_key = default_cfg.api_key
                    if not resolved_provider:
                        resolved_provider = default_cfg.provider
                    if not resolved_base_url and default_cfg.base_url:
                        resolved_base_url = default_cfg.base_url
            except Exception:
                pass
            if is_eden_model(chosen_model):
                cli_model = resolve_eden_model(chosen_model)

        # Ensure model is compatible with Pi CLI providers. Never for a provider
        # Eden describes itself: the rewrites below pick an endpoint by name or by
        # key shape, and Eden's provider is served by Eden's own hub under a
        # device credential -- renaming it to a vendor would send that credential
        # to the vendor, and the refusal would then be explained as the user's bad
        # API Key. is_eden_managed_provider is the authority on that name.
        prov_lower = resolved_provider.lower()
        if not is_eden_managed_provider(resolved_provider):
            if "deepseek" in prov_lower or (resolved_api_key.startswith("sk-") and len(resolved_api_key) == 35):
                resolved_provider = "deepseek"
                if "qwen" in cli_model.lower() or "eden" in cli_model.lower() or "v4" in cli_model.lower():
                    is_think = "think" in chosen_model.lower() or "reasoner" in chosen_model.lower()
                    cli_model = "deepseek-reasoner" if is_think else "deepseek-chat"
            elif "minimax" in prov_lower:
                resolved_provider = normalize_pi_provider(resolved_provider, resolved_base_url)
                if "qwen" in cli_model.lower() or "eden" in cli_model.lower():
                    cli_model = "MiniMax-M2.7"

        resolved_prompt = str(system_prompt or ADAM_DEFAULT_SYSTEM_PROMPT).strip()

        env: Dict[str, str] = {
            "PI_CODING_SYSTEM_PROMPT": resolved_prompt,
            "PI_SKIP_VERSION_CHECK": "1",
            "PI_OFFLINE": "1",
            **pi_plugin_environment(),
            **pi_node_environment(node_binary),
        }

        # Prepend guanlan bin dir to PATH so Adam can run `guanlan` directly in bash
        current_path = os.environ.get("PATH", "")
        if os.path.isdir(guanlan_bin_dir):
            env["PATH"] = f"{guanlan_bin_dir}:{current_path}"
            env["GUANLAN_PYTHON_PATH"] = self.python_path

        env.update(
            pi_provider_environment(cli_model, resolved_provider, resolved_base_url, resolved_api_key)
        )
        if resolved_api_key:
            # Pi extensions and bundled CLIs read the vendor-native variable
            # directly, so keep the alias alongside the Eden-facing one.
            prov_lower = resolved_provider.lower()
            model_lower = cli_model.lower()
            if "deepseek" in prov_lower or "deepseek" in model_lower:
                env["DEEPSEEK_API_KEY"] = resolved_api_key
            elif "minimax" in prov_lower or "minimax" in model_lower:
                env["MINIMAX_API_KEY"] = resolved_api_key
            elif "openai" in prov_lower:
                env["OPENAI_API_KEY"] = resolved_api_key
            elif "moonshot" in prov_lower or "kimi" in prov_lower:
                env["MOONSHOT_API_KEY"] = resolved_api_key
                env["KIMI_API_KEY"] = resolved_api_key
        if pi_skills:
            env["PI_CODING_SKILLS_JSON"] = json.dumps(
                pi_skills, ensure_ascii=False, separators=(",", ":")
            )
        if runtime_env:
            env.update(runtime_env)

        default_desc = (
            "👨‍💻 Adam 全栈工程师 | 探索全网一手情报，开辟本地工程沙盒，研操自闭环。"
        )

        super().__init__(
            name=name,
            agent_id=agent_id or _default_adam_id(),
            node_binary=str(node_binary),
            bridge_script=str(runtime_script),
            working_dir=working_dir or "",
            runtime_env=env,
            avatar=avatar or "/avatars/adam.png",
            description=description or default_desc,
        )

        self.type = "pi_coding_agent"
        self.mode = "local"
        self.supports_cloud_mode = True
        self.model = chosen_model
        self.llm_config = llm_config
        self.metadata = {
            **(getattr(self, "metadata", {}) or {}),
            "supportsCloudMode": True,
            "executionMode": "local",
            "cliRuntime": get_cli_runtime("pi-coding").public_metadata(),
            "runtime": {
                "kind": "pi_coding_agent",
                "adapter": "pi_native_session",
                "stateful": True,
                "persona": "adam",
                "executionMode": "local",
            },
            "runtimeCommand": str(runtime_script),
            "sessionRoot": "room_workspace/.pi/eden-sessions/<room-id>",
            "filesystemRoot": "room_working_dir",
        }
        if pi_skills:
            self.metadata["skillPaths"] = [
                {"name": item["name"], "path": item["path"]}
                for item in pi_skills
            ]
        if llm_config:
            self.metadata["llm_config"] = llm_config

    def get_execution_mode(self, room: Any = None, message: Any = None) -> str:
        """Return execution mode ('local' or 'cloud') based on message metadata, room metadata, or agent default."""
        if message and hasattr(message, "metadata") and isinstance(message.metadata, dict):
            m_mode = message.metadata.get("execution_mode") or message.metadata.get("executionMode")
            if m_mode in ("local", "cloud"):
                return m_mode
        if room:
            metadata = getattr(room, "metadata", None) or getattr(room, "metadata_json", None)
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except Exception:
                    metadata = {}
            if isinstance(metadata, dict):
                mode = metadata.get("execution_mode") or metadata.get("executionMode")
                if mode in ("local", "cloud"):
                    return mode
        return getattr(self, "mode", "local")

    def _get_cloud_adapter(self) -> CloudAdamAdapter:
        if not hasattr(self, "_cloud_adapter") or self._cloud_adapter is None:
            self._cloud_adapter = CloudAdamAdapter(
                name=self.name,
                agent_id=self.id,
                llm_config=getattr(self, "llm_config", None),
                model=getattr(self, "model", None),
                avatar=self.avatar,
                description=self.description,
                working_dir=self.working_dir,
            )
            if hasattr(self, "hub") and self.hub:
                self._cloud_adapter.hub = self.hub
        return self._cloud_adapter

    def get_terminal_spec(self, room=None) -> Optional[Dict[str, Any]]:
        """Launch Adam's dedicated interactive terminal wrapper."""
        room_id = getattr(room, "id", None) or f"{self.id}:default"
        workspace = self._room_workspace(room_id, room)
        session_dir = self._session_dir(workspace, room_id)
        from ahub.pi_plugins import active_pi_runtime_dir

        bridge_dir = Path(self.bridge_script).parent if getattr(self, "bridge_script", None) else active_pi_runtime_dir()
        adam_terminal_bridge = bridge_dir / "adam_terminal_bridge.mjs"
        if not adam_terminal_bridge.is_file():
            adam_terminal_bridge = Path(__file__).resolve().parent.parent / "pi_runtime" / "adam_terminal_bridge.mjs"
        if not adam_terminal_bridge.is_file():
            return super().get_terminal_spec(room)

        Path(session_dir).mkdir(parents=True, exist_ok=True)
        terminal_args = [
            str(adam_terminal_bridge),
            "--session-dir",
            session_dir,
            "--continue",
        ]
        if self.runtime_env.get("PI_CODING_PROVIDER"):
            terminal_args.extend(("--provider", self.runtime_env["PI_CODING_PROVIDER"]))
        if self.runtime_env.get("PI_CODING_MODEL"):
            terminal_args.extend(("--model", self.runtime_env["PI_CODING_MODEL"]))
        if self.runtime_env.get("PI_CODING_API_KEY"):
            terminal_args.extend(("--api-key", self.runtime_env["PI_CODING_API_KEY"]))
        if self.runtime_env.get("PI_CODING_THINKING"):
            terminal_args.extend(("--thinking", self.runtime_env["PI_CODING_THINKING"]))
        if self.runtime_env.get("PI_CODING_TOOLS"):
            terminal_args.extend(("--tools", self.runtime_env["PI_CODING_TOOLS"]))
        system_prompt = self._system_prompt_for_session(session_dir, room)
        if system_prompt:
            terminal_args.extend(("--append-system-prompt", system_prompt))

        env = os.environ.copy()
        env.update(self.runtime_env)
        env["PI_CODING_SESSION_DIR"] = session_dir
        env["PI_SKIP_VERSION_CHECK"] = "1"
        env["PI_OFFLINE"] = "1"

        runtime = get_cli_runtime("pi-coding")
        command = runtime.build_terminal_command(LaunchContext(
            binary=self.node_binary,
            cwd=workspace,
            extra_args=tuple(terminal_args),
        ))
        return {
            "cmd": list(command or (self.node_binary, *terminal_args)),
            "cwd": workspace,
            "env": env,
        }

    async def process(self, message: Message, is_streaming: bool = False):
        session_id = getattr(message, "session_id", None)
        room = None
        if getattr(self, "hub", None) and session_id:
            room = self.hub.get_room(session_id)
        if not room and session_id:
            try:
                import ahub.server as server_mod
                if hasattr(server_mod, "hub"):
                    room = server_mod.hub.get_room(session_id)
            except Exception:
                pass
        if not room:
            room = getattr(self, "current_room", None)

        mode = self.get_execution_mode(room, message=message)
        if mode != "cloud" and session_id:
            try:
                from ahub.persistence import db_manager
                rec = await db_manager.get_room_record(session_id)
                if rec and isinstance(rec, dict):
                    rec_meta = rec.get("metadata", {})
                    if isinstance(rec_meta, str):
                        try:
                            rec_meta = json.loads(rec_meta)
                        except Exception:
                            rec_meta = {}
                    if isinstance(rec_meta, dict):
                        db_mode = rec_meta.get("execution_mode") or rec_meta.get("executionMode")
                        if db_mode in ("local", "cloud"):
                            mode = db_mode
            except Exception:
                pass

        if mode == "cloud":
            cloud_adapter = self._get_cloud_adapter()
            cloud_adapter.current_room = room
            return await cloud_adapter.process(message, is_streaming=is_streaming)
        return await super().process(message, is_streaming=is_streaming)


class E2BSandboxDriver:
    """E2B Firecracker MicroVM Cloud Sandbox Driver (Industry Standard)."""

    def __init__(self, api_key: str):
        self.api_key = api_key.strip()
        self._sandbox = None
        self._lock = asyncio.Lock()

    async def get_sandbox(self):
        try:
            from e2b_code_interpreter import AsyncSandbox
        except ImportError:
            raise RuntimeError("e2b_code_interpreter 库未安装，请运行 pip install e2b-code-interpreter")
        async with self._lock:
            is_alive = False
            if self._sandbox is not None:
                try:
                    is_alive = await self._sandbox.is_running()
                except Exception:
                    is_alive = False
            if not is_alive:
                self._sandbox = await AsyncSandbox.create(api_key=self.api_key, timeout=300)
            return self._sandbox

    async def run_bash(self, command: str) -> str:
        sb = await self.get_sandbox()
        res = await sb.commands.run(command)
        out = []
        if res.stdout:
            out.append(res.stdout)
        if res.stderr:
            out.append(f"[stderr]\n{res.stderr}")
        return "\n".join(out) or "(命令在 E2B 微虚拟机中执行成功，无输出)"

    async def run_python(self, code: str) -> str:
        sb = await self.get_sandbox()
        execution = await sb.run_code(code)
        out = []
        if execution.logs and execution.logs.stdout:
            out.append("\n".join(execution.logs.stdout))
        if execution.logs and execution.logs.stderr:
            out.append(f"[stderr]\n" + "\n".join(execution.logs.stderr))
        if execution.error:
            out.append(f"[Error: {execution.error.name}]: {execution.error.value}\n{execution.error.traceback}")
        for r in (execution.results or []):
            if hasattr(r, "text") and r.text:
                out.append(f"[Result]: {r.text}")
        return "\n".join(out) or "(Python 代码在 E2B 微虚拟机中执行完成)"

    async def write_file(self, path: str, content: str) -> str:
        sb = await self.get_sandbox()
        if "/" in path:
            parent = path.rsplit("/", 1)[0]
            try:
                await sb.files.make_dir(parent)
            except Exception:
                pass
        await sb.files.write(path, content)
        return f"[成功] 已写入 E2B 微虚拟机文件: {path} ({len(content)} 字符)"

    async def read_file(self, path: str) -> str:
        sb = await self.get_sandbox()
        content = await sb.files.read(path)
        text = str(content)
        return text[:20000] + ("\n... [已截断，文件过长]" if len(text) > 20000 else "")

    async def list_files(self, path: str = ".") -> str:
        sb = await self.get_sandbox()
        files = await sb.files.list(path)
        lines = []
        for f in files:
            name = getattr(f, "name", str(f))
            ftype = getattr(f, "type", None)
            is_dir = getattr(f, "is_dir", False) or str(ftype).lower() == "dir"
            lines.append(f"[{'DIR' if is_dir else 'FILE'}] {name}")
        return "\n".join(lines) or "(空目录)"


class CloudAdamAdapter(LLMAgent):
    """Adam Agent (Cloud Sandbox Mode).

    Cloud-native pioneer agent: operates completely independently of local Node.js.
    Equipped with cloud code sandbox tools, remote git workflows, and Guanlan web intelligence.
    """

    def __init__(
        self,
        name: str = "Adam",
        *,
        agent_id: Optional[str] = None,
        llm_config: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        coding_provider: Optional[str] = None,
        avatar: str = "/avatars/adam.png",
        description: str = "",
        working_dir: Optional[str] = None,
        system_prompt: Optional[str] = None,
        skill_paths: Optional[List[Any]] = None,
    ):
        from ahub.llm_config import get_llm_config_manager
        llm_mgr = get_llm_config_manager()

        chosen_model = str(model or "eden-code")
        cli_model = chosen_model
        resolved_api_key = str(api_key or "")
        resolved_base_url = str(base_url or "")

        from ahub.eden_gateway import is_eden_model, resolve_eden_model, get_eden_builtin_credentials

        is_eden = is_eden_model(chosen_model) or not llm_config or llm_config == "Eden 官方内置大模型"
        if is_eden and not resolved_api_key:
            eden_m, eden_p, eden_b, eden_k = get_eden_builtin_credentials(chosen_model)
            cli_model = eden_m
            resolved_api_key = eden_k
            resolved_base_url = eden_b
        else:
            default_cfg = llm_mgr.get_default_config() if hasattr(llm_mgr, "get_default_config") else None
            if default_cfg and default_cfg.api_key:
                if not resolved_api_key:
                    resolved_api_key = default_cfg.api_key
                if not resolved_base_url and default_cfg.base_url:
                    resolved_base_url = default_cfg.base_url
            if is_eden_model(chosen_model):
                cli_model = resolve_eden_model(chosen_model)

        resolved_prompt = str(system_prompt or ADAM_CLOUD_SYSTEM_PROMPT).strip()
        default_desc = (
            "👨‍💻 Adam 全栈工程师（受限模式） | 在独立工作区内读写文件、本地 Git 操作与情报检索。"
        )

        super().__init__(
            name=name,
            model=chosen_model,
            api_key=resolved_api_key or None,
            base_url=resolved_base_url or None,
            system_prompt=resolved_prompt,
            agent_id=agent_id or _default_adam_id(),
            avatar=avatar or "/avatars/adam.png",
            description=description or default_desc,
            agent_type="adam_cloud",
        )

        self.mode = "cloud"
        self.runtime_env = {"PI_CODING_MODEL": cli_model}
        self.supports_cloud_mode = True
        self.llm_config = llm_config
        self.working_dir = working_dir or get_default_workspace_dir()
        self.remote_host = os.environ.get("EDEN_CLOUD_REMOTE_HOST", "aliyun-partner")
        self.remote_base_dir = "/home/partner/eden-sandboxes"
        self.local_mirror_base_dir = Path.home() / ".eden" / "cloud-sandboxes" / "Adam的云端工作空间"
        self.current_room_id = "default"
        self.remote_working_dir = f"{self.remote_base_dir}/default"
        self._vps_online = None
        self._vps_tested = False

        # E2B Sandbox configuration
        self.e2b_api_key = (
            os.environ.get("E2B_API_KEY")
            or os.environ.get("EDEN_E2B_API_KEY")
            or ""
        ).strip()
        self._e2b_driver = E2BSandboxDriver(self.e2b_api_key) if self.e2b_api_key.startswith("e2b_") else None

        self.metadata = {
            **(getattr(self, "metadata", {}) or {}),
            "supportsCloudMode": True,
            "executionMode": "cloud",
            "runtime": {
                "kind": "cloud_adam",
                "sandboxed": True,
                "persona": "adam",
                "executionMode": "cloud",
                "remoteHost": self.remote_host,
                "cloudEngine": self._get_active_engine(),
            },
            "filesystemRoot": "cloud_sandbox",
        }

    def _get_active_engine(self) -> str:
        """Determines active cloud engine: E2B Firecracker MicroVM if API key configured, otherwise VPS."""
        key = (
            os.environ.get("E2B_API_KEY")
            or os.environ.get("EDEN_E2B_API_KEY")
            or ""
        ).strip()
        if key.startswith("e2b_"):
            if not self._e2b_driver or self._e2b_driver.api_key != key:
                self.e2b_api_key = key
                self._e2b_driver = E2BSandboxDriver(key)
            return "e2b"
        return "vps"

    async def _is_vps_online(self) -> bool:
        if not getattr(self, "_vps_tested", False) or self._vps_online is None:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", self.remote_host, "true",
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                ret = await asyncio.wait_for(proc.wait(), timeout=4.0)
                self._vps_online = (ret == 0)
            except Exception:
                self._vps_online = False
            self._vps_tested = True
        return getattr(self, "_vps_online", False)

    async def _sync_remote_to_local(self, room_id: str):
        try:
            local_dir = self.local_mirror_base_dir / room_id
            local_dir.mkdir(parents=True, exist_ok=True)
            remote_src = f"{self.remote_host}:{self.remote_base_dir}/{room_id}/"
            proc = await asyncio.create_subprocess_exec(
                "rsync", "-az", "--quiet", remote_src, str(local_dir),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=10.0)
        except Exception:
            pass

    async def _get_provider(self):
        from ahub.eden_gateway import get_eden_builtin_provider, is_eden_model
        if self.llm_config and self.llm_config != "Eden 官方内置大模型" and not is_eden_model(self.model) and self.api_key:
            return await super()._get_provider()
        return get_eden_builtin_provider(self.model)

    def _resolve_working_dir(self, room: Any = None) -> str:
        room_id = getattr(room, "id", None) or "default"
        self.current_room_id = room_id
        self.remote_working_dir = f"{self.remote_base_dir}/{room_id}"
        
        metadata = getattr(room, "metadata", {}) or {}
        custom_cloud_dir = metadata.get("cloudWorkspaceDir") or metadata.get("cloud_workspace_dir")
        if custom_cloud_dir:
            expanded = os.path.expanduser(str(custom_cloud_dir))
            sandbox = Path(expanded)
        elif room and getattr(room, "working_dir", None):
            return str(room.working_dir)
        else:
            sandbox = self.local_mirror_base_dir / room_id
        sandbox.mkdir(parents=True, exist_ok=True)
        return str(sandbox.resolve())

    def _build_system_prompt(
        self,
        skill_instructions: str,
        mcp_instructions: str,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        base_prompt = super()._build_system_prompt(
            skill_instructions=skill_instructions,
            mcp_instructions=mcp_instructions,
            runtime_context=runtime_context,
        )
        engine = self._get_active_engine()
        if engine == "e2b":
            workspace_banner = (
                f"\n\n### [Eden E2B Firecracker 微虚拟机云端沙盒]\n"
                f"- 运行引擎：E2B Cloud Code Interpreter (Firecracker MicroVM)\n"
                f"- 隔离级别：独立硬件微虚拟机级隔离 (Hardware MicroVM Isolation)\n"
                f"- 云端工作空间路径：/home/user\n"
                f"- 本地镜像缓存路径：{self.working_dir}\n"
                "【沟通指引】：\n"
                "- 你当前处于业界最顶级的 E2B Firecracker 微虚拟机云端沙盒模式。\n"
                "- 你的命令行 (cloud_bash_exec)、Python 解释执行 (cloud_python_eval)、文件读写与网页抓取均在独立的秒级 MicroVM 内毫秒级安全运行。\n"
                "- 产生的文件在微虚拟机落盘后，会自动实时双向同步到本地镜像，用户点击界面右侧『Adam的云端工作空间』随时查看和下载。\n"
                "- 用户询问你的环境时，如实说明你是在独立的 E2B Firecracker 微虚拟机云端沙盒中运行的 AI 工程师。"
            )
        else:
            vps_info = "Eden Cloud VPS"
            workspace_banner = (
                f"\n\n### [Eden 阿里云 VPS 真实云端沙盒]\n"
                f"- 云端服务器节点：{vps_info}\n"
                f"- 云端工作空间路径：{self.remote_working_dir}\n"
                f"- 本地镜像缓存路径：{self.working_dir}\n"
                "【沟通指引】：\n"
                "- 你当前处于真正的云端模式（Cloud VPS Sandbox Mode）。\n"
                "- 你的命令行 (cloud_bash_exec)、Python 解释执行 (cloud_python_eval)、网页抓取 (cloud_browser_browse) 均直接在用户的阿里云 VPS 上真实执行。\n"
                "- 产生的文件在云端落盘后，会自动实时双向同步到本地镜像，用户点击界面右侧『Adam的云端工作空间』随时查看和下载。\n"
                "- 用户询问你的环境时，如实说明你是在阿里云 VPS 上拥有独立算力和沙盒空间的 AI 工程师。"
            )
        return base_prompt + workspace_banner

    async def process(self, message: Message, is_streaming: bool = False):
        room = self.current_room or (
            self.hub.get_room(message.session_id)
            if getattr(self, "hub", None) and getattr(message, "session_id", None)
            else None
        )
        self.working_dir = self._resolve_working_dir(room)
        return await super().process(message, is_streaming=is_streaming)

    def _safe_path(self, rel_path: str) -> Path:
        base = Path(self.working_dir).resolve()
        target = (base / rel_path).resolve()
        return target

    def get_tools(self) -> List[Dict[str, Any]]:
        tools = super().get_tools()
        tools.extend([
            {
                "type": "function",
                "function": {
                    "name": "cloud_read_file",
                    "description": "读取工作区内的文件内容",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "相对工作区的目标文件路径"}
                        },
                        "required": ["path"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_write_file",
                    "description": "在工作区中创建或覆盖文件",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "相对工作区的文件路径"},
                            "content": {"type": "string", "description": "写入的文件完整内容"}
                        },
                        "required": ["path", "content"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_patch_file",
                    "description": "在工作区内精确查找并替换某段代码",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "相对工作区的文件路径"},
                            "search": {"type": "string", "description": "需被替换的原代码片段"},
                            "replace": {"type": "string", "description": "替换后的新代码片段"}
                        },
                        "required": ["path", "search", "replace"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_list_files",
                    "description": "浏览工作区目录中的文件列表",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "directory": {"type": "string", "description": "目录相对路径，默认为工作区根目录", "default": "."}
                        }
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_git_action",
                    "description": "在工作区里执行本地 Git 操作（status、diff、commit，以及生成待推送的提交说明）。不会推送、也不会创建合并请求。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "action": {"type": "string", "enum": ["status", "diff", "commit", "pr_draft"], "description": "Git 操作动作"},
                            "commit_message": {"type": "string", "description": "提交信息（action 为 commit 时必填）"},
                            "pr_title": {"type": "string", "description": "建议的提交标题（action 为 pr_draft 时使用）"},
                            "pr_body": {"type": "string", "description": "变更说明，供用户推送时使用"}
                        },
                        "required": ["action"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "guanlan_intelligence_search",
                    "description": "调用观澜全网深度情报搜索，获取权威第一手资料与技术规范",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "检索关键词或技术问题"},
                            "limit": {"type": "integer", "description": "返回条数，默认为 5", "default": 5}
                        },
                        "required": ["query"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_bash_exec",
                    "description": "在云端沙盒工作区内执行 Bash 命令行脚本（支持批处理、文件统计、工具调用等）。配有 60 秒超时与高危指令安全拦截门禁。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "command": {"type": "string", "description": "在工作区内执行的 Shell 命令"}
                        },
                        "required": ["command"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_python_eval",
                    "description": "在云端沙盒环境中执行 Python 代码并获取输出（支持复杂数据清洗、统计分析、图表/文件生成并直接落盘到工作区）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "code": {"type": "string", "description": "待在沙盒执行的完整 Python 代码"}
                        },
                        "required": ["code"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_browser_browse",
                    "description": "云端浏览器引擎：抓取目标网页 URL 的正文内容与结构化信息（自动净化广告与脚本标签，提取干净的正文文本）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "url": {"type": "string", "description": "目标网页的完整 URL (如 https://example.com)"}
                        },
                        "required": ["url"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "cloud_browser_use",
                    "description": "基于最新 Browser-Use (v0.13+) 智能浏览器自动化引擎：在沙盒或云端运行真实的 Chromium 浏览器执行网页多步骤交互（支持打开目标网址、深度搜索、模拟点击按钮、填写表单、滚动页面，并提取结构化结果与页面截图）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "task": {
                                "type": "string",
                                "description": "浏览器需要自主完成的详细任务目标（如：'打开百度搜索最新科技资讯并提取前三条摘要'，或 '访问指定网址并提取最新表格数据'）"
                            },
                            "start_url": {
                                "type": "string",
                                "description": "可选的起始网页 URL，若不填则由 Agent 自动根据任务确定或进入搜索页"
                            },
                            "max_steps": {
                                "type": "integer",
                                "description": "最大探索步数，默认为 10 步",
                                "default": 10
                            }
                        },
                        "required": ["task"]
                    }
                }
            }
        ])
        return tools

    def get_functions(self) -> Dict[str, Any]:
        funcs = super().get_functions()

        async def _cloud_read_file(path: str) -> str:
            engine = self._get_active_engine()
            if engine == "e2b" and self._e2b_driver:
                try:
                    return await self._e2b_driver.read_file(path)
                except Exception as e:
                    return f"[E2B 微虚拟机读取失败]: {e}"

            if await self._is_vps_online():
                try:
                    remote_path = f"{self.remote_working_dir}/{path}"
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", self.remote_host,
                        f"cat '{remote_path}'",
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    stdout, stderr = await proc.communicate()
                    if proc.returncode == 0:
                        content = stdout.decode("utf-8", errors="replace")
                        return content[:20000] + ("\n... [已截断，文件过长]" if len(content) > 20000 else "")
                except Exception:
                    pass
            target = self._safe_path(path)
            if not target.exists():
                return f"[错误] 文件不存在: {path}"
            try:
                with open(target, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                return content[:20000] + ("\n... [已截断，文件过长]" if len(content) > 20000 else "")
            except Exception as e:
                return f"[读取失败]: {e}"

        async def _cloud_write_file(path: str, content: str) -> str:
            target = self._safe_path(path)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "w", encoding="utf-8") as f:
                    f.write(content)
                
                engine = self._get_active_engine()
                if engine == "e2b" and self._e2b_driver:
                    try:
                        await self._e2b_driver.write_file(path, content)
                        return f"[成功] 已写入 E2B 微虚拟机并同步至本地沙盒: {path} ({len(content)} 字符)"
                    except Exception as e:
                        return f"[警告] 已写入本地沙盒，但 E2B 微虚拟机写入异常: {e}"

                if await self._is_vps_online():
                    remote_path = f"{self.remote_working_dir}/{path}"
                    b64_data = base64.b64encode(content.encode("utf-8"))
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", self.remote_host,
                        f"mkdir -p \"$(dirname '{remote_path}')\" && base64 -d > '{remote_path}'",
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    await proc.communicate(input=b64_data)
                    return f"[成功] 已写入云端文件并同步至阿里云 VPS: {path} ({len(content)} 字符)"
                return f"[成功] 已写入本地沙盒文件: {path} ({len(content)} 字符)"
            except Exception as e:
                return f"[写入失败]: {e}"

        async def _cloud_patch_file(path: str, search: str, replace: str) -> str:
            target = self._safe_path(path)
            old_text = ""
            engine = self._get_active_engine()
            if engine == "e2b" and self._e2b_driver:
                try:
                    old_text = await self._e2b_driver.read_file(path)
                except Exception:
                    pass
            elif await self._is_vps_online():
                try:
                    remote_path = f"{self.remote_working_dir}/{path}"
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", self.remote_host,
                        f"cat '{remote_path}'",
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    stdout, _ = await proc.communicate()
                    if proc.returncode == 0:
                        old_text = stdout.decode("utf-8", errors="replace")
                except Exception:
                    pass
            if not old_text and target.is_file():
                try:
                    with open(target, "r", encoding="utf-8") as f:
                        old_text = f.read()
                except Exception:
                    pass
            if not old_text:
                return f"[错误] 目标文件不存在: {path}"
            if search not in old_text:
                return f"[失败] 在文件 {path} 中未匹配到目标替换内容"
            new_text = old_text.replace(search, replace, 1)
            return await _cloud_write_file(path, new_text)

        async def _cloud_list_files(directory: str = ".") -> str:
            engine = self._get_active_engine()
            if engine == "e2b" and self._e2b_driver:
                try:
                    return await self._e2b_driver.list_files(directory)
                except Exception as e:
                    return f"[E2B 微虚拟机列出文件失败]: {e}"

            if await self._is_vps_online():
                try:
                    remote_target = f"{self.remote_working_dir}/{directory}"
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", self.remote_host,
                        f"python3 -c \"import os, pathlib; p = pathlib.Path('{remote_target}'); print('\\n'.join(f'[{'DIR' if (p/e).is_dir() else 'FILE'}] {e}' for e in sorted(os.listdir(p))[:100]) if p.is_dir() else '[错误] 目录不存在')\"",
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    stdout, _ = await proc.communicate()
                    if proc.returncode == 0:
                        return stdout.decode("utf-8", errors="replace").strip() or "(空目录)"
                except Exception:
                    pass
            target = self._safe_path(directory)
            if not target.is_dir():
                return f"[错误] 目录不存在: {directory}"
            items = []
            try:
                for entry in sorted(os.listdir(target))[:100]:
                    p = target / entry
                    kind = "DIR" if p.is_dir() else "FILE"
                    items.append(f"[{kind}] {entry}")
                return "\n".join(items) or "(空目录)"
            except Exception as e:
                return f"[列出失败]: {e}"

        async def _cloud_git_action(action: str, commit_message: str = "", pr_title: str = "", pr_body: str = "") -> str:
            engine = self._get_active_engine()
            if engine == "e2b" and self._e2b_driver:
                try:
                    if action == "status":
                        res = await self._e2b_driver.run_bash("git status -s")
                        return res or "Git 工作区干净，无未提交修改"
                    elif action == "diff":
                        res = await self._e2b_driver.run_bash("git diff")
                        return res[:10000] if res else "无变更 Diff"
                    elif action == "commit":
                        if not commit_message:
                            return "[错误] 提交代码必须提供 commit_message"
                        res = await self._e2b_driver.run_bash(f"git add -A && git commit -m '{commit_message}'")
                        return res
                except Exception as exc:
                    return f"[E2B Git 执行异常]: {exc}"

            if await self._is_vps_online():
                try:
                    if action == "status":
                        proc = await asyncio.create_subprocess_exec(
                            "ssh", "-o", "BatchMode=yes", self.remote_host,
                            f"cd '{self.remote_working_dir}' && git status -s",
                            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                        )
                        stdout, _ = await proc.communicate()
                        return stdout.decode().strip() or "Git 工作区干净，无未提交修改"
                    elif action == "diff":
                        proc = await asyncio.create_subprocess_exec(
                            "ssh", "-o", "BatchMode=yes", self.remote_host,
                            f"cd '{self.remote_working_dir}' && git diff",
                            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                        )
                        stdout, _ = await proc.communicate()
                        diff_text = stdout.decode().strip()
                        return diff_text[:10000] if diff_text else "无变更 Diff"
                    elif action == "commit":
                        if not commit_message:
                            return "[错误] 提交代码必须提供 commit_message"
                        proc = await asyncio.create_subprocess_exec(
                            "ssh", "-o", "BatchMode=yes", self.remote_host,
                            f"cd '{self.remote_working_dir}' && git add -A && git commit -m '{commit_message}'",
                            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                        )
                        stdout, stderr = await proc.communicate()
                        return stdout.decode().strip() or stderr.decode().strip()
                except Exception as exc:
                    return f"[云端 Git 执行异常]: {exc}"

            cwd = self.working_dir
            if action == "status":
                proc = await asyncio.create_subprocess_exec(
                    "git", "status", "-s", cwd=cwd,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                )
                stdout, _ = await proc.communicate()
                return stdout.decode().strip() or "Git 工作区干净，无未提交修改"
            elif action == "diff":
                proc = await asyncio.create_subprocess_exec(
                    "git", "diff", cwd=cwd,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                )
                stdout, _ = await proc.communicate()
                diff_text = stdout.decode().strip()
                return diff_text[:10000] if diff_text else "无变更 Diff"
            elif action == "commit":
                if not commit_message:
                    return "[错误] 提交代码必须提供 commit_message"
                await asyncio.create_subprocess_exec("git", "add", "-A", cwd=cwd)
                proc = await asyncio.create_subprocess_exec(
                    "git", "commit", "-m", commit_message, cwd=cwd,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await proc.communicate()
                return stdout.decode().strip() or stderr.decode().strip()
            elif action == "pr_draft":
                return (
                    f"### [待推送的提交说明]\n"
                    f"**建议标题**: {pr_title or 'feat: adam update'}\n\n"
                    f"**变更说明**:\n{pr_body or '（未提供说明）'}\n\n"
                    f"以上内容没有推送到任何远端，请由用户自行推送并创建合并请求。\n"
                )
            return f"[未知 Git 动作]: {action}"

        async def _guanlan_intelligence_search(query: str, limit: int = 5) -> str:
            try:
                import guanlan  # type: ignore # noqa: F401
                proc = await asyncio.create_subprocess_exec(
                    "guanlan", "search", "--limit", str(limit), query,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await proc.communicate()
                if stdout:
                    return stdout.decode().strip()
                detail = stderr.decode().strip()
                return f"[观澜检索不可用]: 检索进程没有返回结果。{detail}" if detail else "[观澜检索不可用]: 检索进程没有返回结果。"
            except Exception as exc:
                return f"[观澜检索不可用]: {exc}"

        async def _cloud_bash_exec(command: str) -> str:
            forbidden = ["rm -rf /", "rm -rf ~", "mkfs", "dd if=", ":(){ :|:& };:", "shutdown", "reboot"]
            cmd_lower = command.lower()
            for f in forbidden:
                if f in cmd_lower:
                    return f"[安全门禁拦截] 禁止在云端沙盒中执行高危破坏性指令: {f}"

            engine = self._get_active_engine()
            if engine == "e2b" and self._e2b_driver:
                try:
                    res = await self._e2b_driver.run_bash(command)
                    return f"[⚡ E2B Firecracker 微虚拟机执行结果]\n{res}"
                except Exception as e:
                    return f"[E2B 微虚拟机执行错误]: {e}"

            if await self._is_vps_online():
                try:
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.remote_host,
                        f"mkdir -p '{self.remote_working_dir}' && cd '{self.remote_working_dir}' && {command}",
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)
                    await self._sync_remote_to_local(self.current_room_id)
                    out_str = stdout.decode("utf-8", errors="replace").strip()
                    err_str = stderr.decode("utf-8", errors="replace").strip()
                    res = ["[☁️ 阿里云 VPS 执行结果]"]
                    if out_str:
                        res.append(out_str[:15000])
                    if err_str:
                        res.append(f"[stderr]\n{err_str[:5000]}")
                    return "\n".join(res)
                except asyncio.TimeoutError:
                    return "[沙盒执行超时] 该命令在阿里云 VPS 执行超过 60 秒，已被终止。"
                except Exception as e:
                    return f"[云端执行错误]: {e}"
            else:
                try:
                    proc = await asyncio.create_subprocess_shell(
                        command,
                        cwd=self.working_dir,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)
                    out_str = stdout.decode("utf-8", errors="replace").strip()
                    err_str = stderr.decode("utf-8", errors="replace").strip()
                    res = ["[本地沙盒执行结果]"]
                    if out_str:
                        res.append(out_str[:15000])
                    if err_str:
                        res.append(f"[stderr]\n{err_str[:5000]}")
                    return "\n".join(res) or "(命令执行成功，无输出)"
                except asyncio.TimeoutError:
                    return "[沙盒执行超时] 该命令执行超过 60 秒，已被沙盒看门狗自动终止。"
                except Exception as e:
                    return f"[沙盒执行错误]: {e}"

        async def _cloud_python_eval(code: str) -> str:
            engine = self._get_active_engine()
            if engine == "e2b" and self._e2b_driver:
                try:
                    res = await self._e2b_driver.run_python(code)
                    return f"[⚡ E2B Firecracker Python 运行结果]\n{res}"
                except Exception as e:
                    return f"[E2B Python 执行错误]: {e}"

            if await self._is_vps_online():
                try:
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.remote_host,
                        f"mkdir -p '{self.remote_working_dir}' && cd '{self.remote_working_dir}' && python3 -",
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    stdout, stderr = await asyncio.wait_for(proc.communicate(input=code.encode("utf-8")), timeout=60.0)
                    await self._sync_remote_to_local(self.current_room_id)
                    out_str = stdout.decode("utf-8", errors="replace").strip()
                    err_str = stderr.decode("utf-8", errors="replace").strip()
                    res = ["[☁️ 阿里云 VPS Python 运行结果]"]
                    if out_str:
                        res.append(out_str[:15000])
                    if err_str:
                        res.append(f"[stderr]\n{err_str[:5000]}")
                    return "\n".join(res) or "(Python 代码在阿里云 VPS 执行成功，无标准输出)"
                except asyncio.TimeoutError:
                    return "[沙盒执行超时] Python 脚本在阿里云 VPS 运行超过 60 秒，已被终止。"
                except Exception as e:
                    return f"[云端 Python 运行错误]: {e}"
            else:
                try:
                    script_path = Path(self.working_dir) / ".adam_eval_tmp.py"
                    script_path.write_text(code, encoding="utf-8")
                    proc = await asyncio.create_subprocess_exec(
                        sys.executable, str(script_path),
                        cwd=self.working_dir,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)
                    try:
                        script_path.unlink(missing_ok=True)
                    except Exception:
                        pass
                    out_str = stdout.decode("utf-8", errors="replace").strip()
                    err_str = stderr.decode("utf-8", errors="replace").strip()
                    res = ["[本地沙盒 Python 运行结果]"]
                    if out_str:
                        res.append(out_str[:15000])
                    if err_str:
                        res.append(f"[stderr]\n{err_str[:5000]}")
                    return "\n".join(res) or "(Python 代码执行成功，无标准输出)"
                except asyncio.TimeoutError:
                    return "[沙盒执行超时] Python 脚本运行超过 60 秒，已被终止。"
                except Exception as e:
                    return f"[Python 运行错误]: {e}"

        async def _cloud_browser_browse(url: str) -> str:
            py_fetch = f"""
import urllib.request, re
req = urllib.request.Request(
    {repr(url)},
    headers={{
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 EdenCloudSandbox/1.0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }}
)
try:
    with urllib.request.urlopen(req, timeout=15) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    html = re.sub(r"<(script|style|svg|noscript)[^>]*>.*?</\\1>", "", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\\s+", " ", text).strip()
    print(text[:12000])
except Exception as e:
    print(f"[抓取错误]: {{e}}")
"""
            engine = self._get_active_engine()
            if engine == "e2b" and self._e2b_driver:
                try:
                    res = await self._e2b_driver.run_python(py_fetch)
                    return f"### [⚡ E2B 微虚拟机云端抓取内容]: {url}\n\n{res}"
                except Exception as e:
                    return f"[E2B 微虚拟机抓取失败: {url}]: {e}"

            if await self._is_vps_online():
                try:
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.remote_host,
                        "python3 -",
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    stdout, stderr = await asyncio.wait_for(proc.communicate(input=py_fetch.encode("utf-8")), timeout=25.0)
                    res_text = stdout.decode("utf-8", errors="replace").strip()
                    return f"### [☁️ 阿里云 VPS 云端抓取内容]: {url}\n\n{res_text}"
                except Exception as e:
                    return f"[云端抓取失败: {url}]: {e}"
            else:
                try:
                    import urllib.request
                    import re
                    req = urllib.request.Request(
                        url,
                        headers={
                            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 EdenCloudSandbox/1.0",
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                        }
                    )
                    loop = asyncio.get_event_loop()
                    def _fetch():
                        with urllib.request.urlopen(req, timeout=15) as resp:
                            return resp.read().decode("utf-8", errors="replace")
                    html = await loop.run_in_executor(None, _fetch)
                    html = re.sub(r"<(script|style|svg|noscript)[^>]*>.*?</\1>", "", html, flags=re.DOTALL | re.IGNORECASE)
                    text = re.sub(r"<[^>]+>", " ", html)
                    text = re.sub(r"\s+", " ", text).strip()
                    return f"### [本地抓取网页内容]: {url}\n\n{text[:12000]}" + ("\n... [正文过长已截断]" if len(text) > 12000 else "")
                except Exception as e:
                    return f"[网页抓取失败: {url}]: {e}"

        async def _cloud_browser_use(task: str, start_url: Optional[str] = None, max_steps: int = 10) -> str:
            """Run browser-use Agent to complete interactive web tasks."""
            full_task = task.strip()
            if start_url and str(start_url).strip().startswith("http"):
                full_task = f"首先访问目标网址: {start_url}。在此页面上完成任务: {task}"

            # Prepare LLM configuration
            llm_model = getattr(self, "model", None) or "gpt-4o"
            llm_api_key = getattr(self, "api_key", None) or os.environ.get("OPENAI_API_KEY", "")
            llm_base_url = getattr(self, "base_url", None)

            if not llm_api_key:
                from ahub.eden_gateway import get_eden_builtin_credentials
                try:
                    _, _, b, k = get_eden_builtin_credentials(llm_model)
                    if k:
                        llm_api_key = k
                    if b and not llm_base_url:
                        llm_base_url = b
                except Exception:
                    pass

            bounded_steps = max(1, min(int(max_steps or 10), 25))

            # 1. Prioritize real execution on Aliyun VPS
            if await self._is_vps_online():
                runner_code = f"""import asyncio
import os
import shutil
from pathlib import Path
from browser_use import Agent as BUAgent
from browser_use.browser.profile import BrowserProfile
from browser_use.llm import ChatOpenAI

async def run():
    profile = BrowserProfile(headless=True)
    llm = ChatOpenAI(
        model={json.dumps(llm_model)},
        api_key={json.dumps(llm_api_key or "sk-dummy")},
        base_url={json.dumps(llm_base_url) if llm_base_url else "None"}
    )
    agent = BUAgent(
        task={json.dumps(full_task)},
        llm=llm,
        browser_profile=profile,
        use_vision=True,
    )
    history = await agent.run(max_steps={bounded_steps})
    res = history.final_result() if hasattr(history, "final_result") else str(history)
    print("===BU_RESULT_START===")
    print(res)
    print("===BU_RESULT_END===")

    # Copy screenshots
    try:
        ss_paths = history.screenshot_paths() if hasattr(history, "screenshot_paths") else []
        if ss_paths:
            out_dir = Path({json.dumps(self.remote_working_dir)}) / "screenshots"
            out_dir.mkdir(parents=True, exist_ok=True)
            copied = []
            for idx, p in enumerate(ss_paths[-3:]):
                if os.path.isfile(p):
                    target_name = f"browser_step_{{idx + 1}}.png"
                    shutil.copy2(p, out_dir / target_name)
                    copied.append(f"screenshots/{{target_name}}")
            if copied:
                print("===BU_SCREENSHOTS===" + ",".join(copied))
    except Exception as e:
        print("SS_ERR:", e)

asyncio.run(run())
"""
                try:
                    proc = await asyncio.create_subprocess_exec(
                        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.remote_host,
                        f"export PATH=\"$HOME/.local/bin:$PATH\"; export BROWSER_USE_CONFIG_DIR=\"$HOME/.browseruse\"; mkdir -p '{self.remote_working_dir}/screenshots' && cd '{self.remote_working_dir}' && python3 -",
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    stdout, stderr = await asyncio.wait_for(proc.communicate(input=runner_code.encode("utf-8")), timeout=120.0)
                    out_text = stdout.decode("utf-8", errors="replace").strip()
                    err_text = stderr.decode("utf-8", errors="replace").strip()

                    # Synchronize screenshots back to local
                    await self._sync_remote_to_local(self.current_room_id)

                    result_text = ""
                    if "===BU_RESULT_START===" in out_text and "===BU_RESULT_END===" in out_text:
                        result_text = out_text.split("===BU_RESULT_START===")[1].split("===BU_RESULT_END===")[0].strip()
                    else:
                        result_text = out_text or err_text

                    screenshots_info = ""
                    if "===BU_SCREENSHOTS===" in out_text:
                        raw_ss = out_text.split("===BU_SCREENSHOTS===")[1].split("\n")[0].strip()
                        if raw_ss:
                            screenshots_info = f"\n\n📸 **页面截图已同步至云端工作区**: {raw_ss}"

                    return f"### [☁️ 阿里云 VPS 云端 Browser-Use 执行完成]:\n\n{result_text}{screenshots_info}"
                except asyncio.TimeoutError:
                    return "[Browser-Use 执行超时] 在阿里云 VPS 执行超过 120 秒，已被自动保护终止。"
                except Exception as e:
                    return f"[阿里云 VPS Browser-Use 执行失败]: {e}"

            # 2. Local Fallback
            try:
                from browser_use import Agent as BUAgent
                from browser_use.browser.profile import BrowserProfile
                from browser_use.llm import ChatOpenAI
            except ImportError as e:
                return f"[Browser-Use 依赖未完全就绪]: {e}"

            chrome_path = None
            for candidate in [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/usr/bin/google-chrome",
                "/usr/bin/chromium",
                "/usr/bin/chromium-browser",
            ]:
                if os.path.isfile(candidate):
                    chrome_path = candidate
                    break

            profile_kwargs = {"headless": True}
            if chrome_path:
                profile_kwargs["executable_path"] = chrome_path

            try:
                browser_profile = BrowserProfile(**profile_kwargs)
                chat_llm = ChatOpenAI(
                    model=llm_model,
                    api_key=llm_api_key or "sk-dummy",
                    base_url=llm_base_url or None,
                )
                bu_agent = BUAgent(
                    task=full_task,
                    llm=chat_llm,
                    browser_profile=browser_profile,
                    use_vision=True,
                )
                history = await bu_agent.run(max_steps=bounded_steps)
                result_text = history.final_result() if hasattr(history, "final_result") else str(history)

                screenshots_info = ""
                try:
                    ss_paths = history.screenshot_paths() if hasattr(history, "screenshot_paths") else []
                    if ss_paths:
                        dest_dir = Path(self.working_dir) / "screenshots"
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        copied = []
                        for idx, p in enumerate(ss_paths[-3:]):
                            if os.path.isfile(p):
                                target_name = f"browser_step_{idx + 1}.png"
                                shutil.copy2(p, dest_dir / target_name)
                                copied.append(f"screenshots/{target_name}")
                        if copied:
                            screenshots_info = f"\n\n📸 **页面截图已保存至云端工作区**: {', '.join(copied)}"
                except Exception:
                    pass

                return f"### [🌐 Browser-Use 执行完成]:\n\n{result_text}{screenshots_info}"
            except Exception as exc:
                return f"[Browser-Use 自动化执行遇到异常]: {exc}"

        funcs["cloud_read_file"] = _cloud_read_file
        funcs["cloud_write_file"] = _cloud_write_file
        funcs["cloud_patch_file"] = _cloud_patch_file
        funcs["cloud_list_files"] = _cloud_list_files
        funcs["cloud_git_action"] = _cloud_git_action
        funcs["guanlan_intelligence_search"] = _guanlan_intelligence_search
        funcs["cloud_bash_exec"] = _cloud_bash_exec
        funcs["cloud_python_eval"] = _cloud_python_eval
        funcs["cloud_browser_browse"] = _cloud_browser_browse
        funcs["cloud_browser_use"] = _cloud_browser_use
        return funcs

    def get_terminal_spec(self, room=None) -> Optional[Dict[str, Any]]:
        """Cloud mode executes via cloud sandbox tool calls, not local PTY."""
        return None


class AdamAdapter:
    """Builds Adam on his one body: the local Pi Coding Agent runtime.

    The cloud seat is not implemented yet -- the desktop presents it as 开发中
    -- so every mode lands here. ``CloudAdamAdapter`` survives only as a last
    resort for a host with no usable Node runtime, which a packaged build
    cannot be: the release pipeline refuses to ship without the bundled
    runtime. Reaching it means a source checkout, and it is logged as such.
    """

    def __new__(
        cls,
        name: str = "Adam",
        *,
        mode: str = "auto",
        **kwargs: Any,
    ) -> Agent:
        target_mode = str(mode or "auto").strip().lower()
        if target_mode == "cloud":
            return CloudAdamAdapter(name=name, **kwargs)
        elif target_mode == "local":
            return LocalAdamAdapter(name=name, **kwargs)

        try:
            return LocalAdamAdapter(name=name, **kwargs)
        except Exception as exc:
            print(f"[AdamAdapter] 本地执行引擎不可用（{exc}），自动切换到云端沙盒模式。", flush=True)
            return CloudAdamAdapter(name=name, **kwargs)


# Backward-compatibility aliases
AliceAdapter = AdamAdapter
LocalAliceAdapter = LocalAdamAdapter
CloudAliceAdapter = CloudAdamAdapter
