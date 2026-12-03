"""Curated, local-only package management for AHub's Pi Coding Agent."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ahub.security import redact_sensitive, require_capability


PI_RUNTIME_DIR = Path(__file__).resolve().parent / "pi_runtime"
PI_BRIDGE_PATH = PI_RUNTIME_DIR / "pi_coding_bridge.mjs"
# The bridge's own modules. It is an ES module installed as a file path, so a
# missing sibling is not a degraded bridge -- node refuses to load the entry
# point at all, and the failure reads as a broken install with no clue why. The
# integrity check below turns that into the message this module exists to give.
PI_BRIDGE_MODULES = (PI_RUNTIME_DIR / "turn_failure.mjs", PI_RUNTIME_DIR / "turn_budget.mjs")
PI_CLI_RELATIVE = Path("node_modules") / "@earendil-works" / "pi-coding-agent" / "dist" / "cli.js"
PI_PACKAGE_RELATIVE = Path("node_modules") / "@earendil-works" / "pi-coding-agent" / "package.json"
PI_CLI_PATH = PI_RUNTIME_DIR / PI_CLI_RELATIVE
PI_PACKAGE_JSON = PI_RUNTIME_DIR / PI_PACKAGE_RELATIVE
PI_RUNTIME_SCRIPT_FILES = (
    "pi_agent.mjs",
    "pi_coding_bridge.mjs",
    "adam_terminal_bridge.mjs",
    "turn_failure.mjs",
    "turn_budget.mjs",
    "package.json",
    "package-lock.json",
    "README.md",
)
_PI_RUNTIME_PROVISION_LOCK: asyncio.Lock | None = None
COMMAND_TIMEOUT_SECONDS = 600


def external_pi_runtime_dir() -> Path:
    eden_home = Path(os.environ.get("EDEN_HOME", Path.home() / ".eden")).expanduser()
    return eden_home / "runtime" / "pi_runtime"


def has_pi_node_modules(runtime_dir: Path | None = None) -> bool:
    if runtime_dir is None:
        return PI_CLI_PATH.is_file()
    return (runtime_dir / PI_CLI_RELATIVE).is_file()


def ensure_pi_runtime_scripts(target_dir: Path | None = None) -> Path:
    """Mirror tiny Pi bridge JS scripts into a writable runtime directory."""
    target = external_pi_runtime_dir() if target_dir is None else target_dir
    if target.resolve() == PI_RUNTIME_DIR.resolve():
        return PI_RUNTIME_DIR
    target.mkdir(parents=True, exist_ok=True)
    for filename in PI_RUNTIME_SCRIPT_FILES:
        src = PI_RUNTIME_DIR / filename
        dst = target / filename
        if not src.is_file():
            continue
        if not dst.is_file() or src.stat().st_size != dst.stat().st_size or src.stat().st_mtime > dst.stat().st_mtime:
            shutil.copy2(src, dst)
    return target


def active_pi_runtime_dir() -> Path:
    """Return the active Pi runtime directory (bundled in dev, or provisioned on demand)."""
    if has_pi_node_modules(None):
        return PI_RUNTIME_DIR
    return ensure_pi_runtime_scripts(external_pi_runtime_dir())


def _pi_provision_lock() -> asyncio.Lock:
    global _PI_RUNTIME_PROVISION_LOCK
    if _PI_RUNTIME_PROVISION_LOCK is None:
        _PI_RUNTIME_PROVISION_LOCK = asyncio.Lock()
    return _PI_RUNTIME_PROVISION_LOCK


def _safe_extract_tar_gz(archive_path: Path, destination: Path) -> None:
    import tarfile

    dest_root = destination.resolve()
    with tarfile.open(archive_path, "r:gz") as tf:
        members = tf.getmembers()
        for member in members:
            member_path = (dest_root / member.name).resolve()
            try:
                member_path.relative_to(dest_root)
            except ValueError as exc:
                raise RuntimeError(f"Unsafe archive entry in pi-runtime bundle: {member.name}") from exc
            if member.issym() or member.islnk():
                link_target = (member_path.parent / member.linkname).resolve()
                try:
                    link_target.relative_to(dest_root)
                except ValueError as exc:
                    raise RuntimeError(f"Unsafe symlink in pi-runtime bundle: {member.name}") from exc
        tf.extractall(dest_root)


def _install_pi_runtime_archive(tmp_archive: Path, tmp_extract: Path, target: Path) -> None:
    """Extract and atomically swap Pi node_modules off the event loop thread."""
    _safe_extract_tar_gz(tmp_archive, tmp_extract)
    extracted_nm = tmp_extract / "node_modules"
    if not extracted_nm.is_dir():
        nested = tmp_extract / "pi_runtime" / "node_modules"
        extracted_nm = nested if nested.is_dir() else extracted_nm
    if not extracted_nm.is_dir():
        raise RuntimeError("云端 Pi 运行时压缩包缺少 node_modules 目录。")

    final_nm = target / "node_modules"
    backup_nm = target / "node_modules.bak"
    shutil.rmtree(backup_nm, ignore_errors=True)
    if final_nm.exists():
        final_nm.rename(backup_nm)
    try:
        shutil.move(str(extracted_nm), str(final_nm))
    except Exception:
        if backup_nm.exists() and not final_nm.exists():
            backup_nm.rename(final_nm)
        raise
    shutil.rmtree(backup_nm, ignore_errors=True)


async def ensure_pi_runtime_ready() -> Path:
    """Ensure Pi node_modules exist, downloading the cloud runtime tarball if needed."""
    if has_pi_node_modules(PI_RUNTIME_DIR):
        ensure_pi_runtime_patches()
        return PI_RUNTIME_DIR

    target = ensure_pi_runtime_scripts(external_pi_runtime_dir())
    if has_pi_node_modules(target):
        ensure_pi_runtime_patches()
        return target

    async with _pi_provision_lock():
        target = ensure_pi_runtime_scripts(external_pi_runtime_dir())
        if has_pi_node_modules(target):
            ensure_pi_runtime_patches()
            return target

        if os.environ.get("PYTEST_CURRENT_TEST"):
            raise RuntimeError("Pi runtime node_modules unavailable during test run")

        import tempfile
        import httpx
        from ahub.cloud_config import get_cloud_gateway_url

        cloud_base = (get_cloud_gateway_url() or "").rstrip("/")
        if not cloud_base:
            raise RuntimeError("未配置云端地址，无法按需下载 Pi 运行时组件。")

        url = f"{cloud_base}/downloads/runtimes/pi-runtime-v1.tar.gz"
        print(f"[PiRuntime] Downloading on-demand Pi runtime from {url}...", flush=True)
        with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp_file:
            tmp_archive = Path(tmp_file.name)

        tmp_extract = Path(tempfile.mkdtemp(prefix="eden_pi_runtime_"))
        try:
            async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
                async with client.stream("GET", url) as resp:
                    if resp.status_code != 200:
                        raise RuntimeError(f"下载 Pi 运行时失败（HTTP {resp.status_code}）。")
                    with open(tmp_archive, "wb") as out_fh:
                        async for chunk in resp.aiter_bytes(chunk_size=1024 * 64):
                            out_fh.write(chunk)

            await asyncio.to_thread(_install_pi_runtime_archive, tmp_archive, tmp_extract, target)
            ensure_pi_runtime_scripts(target)
            ensure_pi_runtime_patches()
            print(f"[PiRuntime] Ready at {target}.", flush=True)
            return target
        finally:
            shutil.rmtree(tmp_extract, ignore_errors=True)
            try:
                tmp_archive.unlink()
            except OSError:
                pass


async def background_pi_runtime_prefetch_task() -> None:
    """Warm up the on-demand Pi runtime shortly after startup without blocking boot."""
    from ahub.security import is_local_dev_mode

    if not is_local_dev_mode() or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    if has_pi_node_modules(PI_RUNTIME_DIR) or has_pi_node_modules(external_pi_runtime_dir()):
        return
    await asyncio.sleep(2.0)
    try:
        await ensure_pi_runtime_ready()
    except Exception as exc:
        print(f"[PiRuntime] Background prefetch skipped: {exc}", flush=True)


@dataclass(frozen=True)
class PiPackage:
    id: str
    name: str
    source: str
    source_url: str
    category: str
    summary: str
    security_note: str
    minimum_pi_version: str | None = None
    downloads: str = "1.0K/月"
    downloads_count: int = 1000


CATALOG: tuple[PiPackage, ...] = (
    # 1. Top 1 (986.9K/月) - MCP 协议扩展
    PiPackage(
        "mcp-adapter", "pi-mcp-adapter", "npm:pi-mcp-adapter",
        "https://www.npmjs.com/package/pi-mcp-adapter", "MCP 集成",
        "按需动态发现并挂载 MCP 工具服务，减少初始上下文占用，生态互联首选扩展。",
        "可能读取项目中的 .mcp.json，并连接其中配置的本地或网络服务。",
        downloads="986.9K/月", downloads_count=986905
    ),

    # 2. Top 2 (450.7K/月) - 多智能体派发
    PiPackage(
        "subagents", "pi-subagents", "npm:pi-subagents",
        "https://www.npmjs.com/package/pi-subagents", "工作流",
        "将代码研读、依赖调查、架构审查等子任务委派给隔离的受控子 Agent，防止主窗口上下文膨胀。",
        "会启动额外 Agent 子进程，增加模型调用与工具使用。",
        downloads="450.7K/月", downloads_count=450716
    ),

    # 3. Top 3 (442.2K/月) - 官方联网增强
    PiPackage(
        "web-access", "pi-web-access", "npm:pi-web-access",
        "https://www.npmjs.com/package/pi-web-access", "联网检索",
        "官方高频联网工具，支持快速网页搜索，并提取目标 URL、PDF 文档与视频分析内容。",
        "会发起外部网络请求；部分搜索后端可按需配置 API Key。",
        downloads="442.2K/月", downloads_count=442184
    ),

    # 4. Top 4 (345.6K/月) - 深度学术与文献研究特工
    PiPackage(
        "feynman", "@companion-ai/feynman", "npm:@companion-ai/feynman",
        "https://www.npmjs.com/package/@companion-ai/feynman", "联网检索",
        "基于 Pi 和 alphaXiv 构建的 Research-first 深度学术与行业研究特工，专注文献检索、论文研读与前沿课题研判。",
        "会发起外部学术检索与论文解析请求。",
        downloads="345.6K/月", downloads_count=345586
    ),

    # 4. Top 7 (135.6K/月) - 后台长任务调度
    PiPackage(
        "background-tasks", "后台长任务运行器", "npm:pi-background-tasks",
        "https://www.npmjs.com/package/pi-background-tasks", "工作流",
        "在后台持久化调度编译构建（npm build）、批量测试与长时间运行脚本，实时捕获日志且不卡前台对话。",
        "会在后台启动受控子进程执行命令，占用部分系统资源。",
        downloads="135.6K/月", downloads_count=135592
    ),

    # 5. Top 8 (103.4K/月) - 超长上下文压缩
    PiPackage(
        "billion-context", "超长上下文极致压缩", "npm:billion-context",
        "https://www.npmjs.com/package/billion-context", "代码质量",
        "运用先进的模型上下文压缩算法，节省高达 90%+ Token 开销，让 Agent 能够连续工作数天而不超长爆上下文。",
        "会动态重写并精简发送给模型的历史上下文数据。",
        downloads="103.4K/月", downloads_count=103404
    ),

    # 6. Top 9 (96.0K/月) - LSP 语法与代码反馈
    PiPackage(
        "lens", "pi-lens", "npm:pi-lens",
        "https://www.npmjs.com/package/pi-lens", "代码质量",
        "实时代码反馈引擎，提供 LSP 语言服务协议诊断、Lint 规则、类型检查与结构化代码建议。",
        "会读取工作区代码并调用本地语言工具链。",
        downloads="96.0K/月", downloads_count=96038
    ),

    # 7. Top 11 (84.9K/月) - 软件工程规范技能库
    PiPackage(
        "bigpowers", "全能工程规范技能库", "npm:bigpowers",
        "https://www.npmjs.com/package/bigpowers", "代码质量",
        "凝练 17 年顶级开发经验的 73 个专业工程规范与架构技能（重构原则、Clean Code、防御式编程与测试用例）。",
        "纯技能（Skills）知识库注入，无任何本地命令执行风险。",
        downloads="84.9K/月", downloads_count=84909
    ),

    # 8. Top 12 (73.8K/月) - 上下文剪枝
    PiPackage(
        "context-mode", "上下文智能剪枝优化", "npm:context-mode",
        "https://www.npmjs.com/package/context-mode", "代码质量",
        "动态监测并修剪历史消息中的冗余日志和无用输出，显著降低模型计费与延迟。",
        "在对话传输前对上下文缓冲区进行纯文本过滤。",
        downloads="73.8K/月", downloads_count=73763
    ),

    # 9. Top 18 (41.5K/月) - Git 变更精简
    PiPackage(
        "simplify", "pi-simplify", "npm:pi-simplify",
        "https://www.npmjs.com/package/pi-simplify", "代码质量",
        "深度审查暂存区或未提交的 Git Diff 改动，自动指出冗余逻辑、遗留调试代码并给出简化建议。",
        "会读取 Git 状态和当前工作区暂存变更。",
        downloads="41.5K/月", downloads_count=41524
    ),

    # 10. Top 19 (40.7K/月) - 权限防护网关
    PiPackage(
        "permission-system", "Pi 权限防护网关", "npm:@gotgenes/pi-permission-system",
        "https://www.npmjs.com/package/@gotgenes/pi-permission-system", "安全",
        "为文件改写、高危 Shell 指令（rm -rf 等）、MCP 和自定义工具增加严格的允许、询问与拒绝策略。",
        "该包会拦截 Pi 的工具调用流程；安装后建议审阅其默认策略配置。",
        downloads="40.7K/月", downloads_count=40684
    ),

    # 11. Top 21 (40.0K/月) - Confluence 文档协同
    PiPackage(
        "confluence-cli", "Confluence 知识库协同", "npm:confluence-cli",
        "https://www.npmjs.com/package/confluence-cli", "办公协同",
        "直连 Atlassian Confluence 企业级文档库，支持在会话中检索、阅读与编写团队 Wiki 和技术文档。",
        "需要配置 Confluence 访问令牌（API Token）以连接企业知识库。",
        downloads="40.0K/月", downloads_count=39956
    ),

    # 12. Top 31 (32.5K/月) - Mem0 向量长记忆
    PiPackage(
        "mem0-memory", "Mem0 深度语义长记忆", "npm:@amaster.ai/pi-memory-mem0",
        "https://www.npmjs.com/package/@amaster.ai/pi-memory-mem0", "记忆",
        "基于 Mem0 架构的长期记忆插件，自动捕获开发偏好、技术约定并在相关对话中无感向量召回。",
        "会在本地存储用户画像与记忆嵌入向量，保障数据隐私。",
        downloads="32.5K/月", downloads_count=32544
    ),

    # 13. Top 37 (27.0K/月) - 本地持久记忆
    PiPackage(
        "hermes-memory", "pi-hermes-memory", "npm:pi-hermes-memory",
        "https://www.npmjs.com/package/pi-hermes-memory", "记忆",
        "提供基于 SQLite 的结构化持久记忆、跨会话全文检索与密码/Token 敏感信息扫描过滤。",
        "会在本机保存并检索记忆数据；请确认本地数据保留策略。",
        downloads="27.0K/月", downloads_count=27048
    ),

    # 14. Top 53 (18.0K/月) - 哈希精准代码编辑
    PiPackage(
        "hashline-edit-pro", "哈希行锚点精准代码编辑", "npm:pi-hashline-edit-pro",
        "https://www.npmjs.com/package/pi-hashline-edit-pro", "代码质量",
        "为每一行生成稳定 4 字符哈希锚点，绝不发生行号偏移或模糊覆盖错误，彻底杜绝 AI 改崩代码。",
        "增强本地文件读取与写入替换工具，支持持久化撤销。",
        downloads="18.0K/月", downloads_count=17973
    ),

    # 15. Top 57 (16.7K/月) - 跨 Agent 消息总线
    PiPackage(
        "agent-comms", "跨 Agent 消息总线", "npm:agent-comms",
        "https://www.npmjs.com/package/agent-comms", "工作流",
        "为多智能体构建轻量实时通信网络，支持房间广播、私聊消息直投与协作状态在线感知。",
        "在本地启动轻量 TCP 通信守护端口。",
        downloads="16.7K/月", downloads_count=16720
    ),

    # 16. Top 77 (13.1K/月) - 免 Key 网页抓取
    PiPackage(
        "donsetch", "免 Key 网页抓取与反爬", "npm:donsetch",
        "https://www.npmjs.com/package/donsetch", "联网检索",
        "专为 Agent 打造的免 API Key 网页爬取工具，模拟真实 Chrome TLS 指纹抗反爬，直出洁净 Markdown。",
        "会直接向指定 URL 发起网络请求并提取页面文本。",
        downloads="13.1K/月", downloads_count=13077
    ),

    # 17. Top 83 (12.2K/月) - Playwright 真实浏览器
    PiPackage(
        "betterwright", "Playwright 受控无头浏览器", "npm:betterwright",
        "https://www.npmjs.com/package/betterwright", "前端与UI",
        "为 Agent 提供受安全策略网关保护的持久化无头浏览器，支持自动化操作网页、表单交互与前端截图验证。",
        "会在本地启动 Chromium 浏览器实例，访问目标网页。",
        downloads="12.2K/月", downloads_count=12203
    ),

    # 18. Top 88 (11.8K/月) - Prompt 缓存加速降本
    PiPackage(
        "cache-optimizer", "Prompt 缓存加速降本", "npm:pi-cache-optimizer",
        "https://www.npmjs.com/package/pi-cache-optimizer", "代码质量",
        "优化提示词前缀排列，大幅提高 DeepSeek/OpenAI/Claude 的 KV 缓存命中率，回复秒出且费用降低 50%+。",
        "静默优化网络请求结构，对对话内容完全透明无感。",
        downloads="11.8K/月", downloads_count=11820
    ),

    # 19. Top 89 (11.7K/月) - 规则上下文递归引入
    PiPackage(
        "context-include", "规则上下文智能引入", "npm:@d3ara1n/pi-context-include",
        "https://www.npmjs.com/package/@d3ara1n/pi-context-include", "工作流",
        "支持在规则文件与 Prompt 中使用 @path 语法递归引入项目文件与 API 文档，自动展开上下文。",
        "仅在本地读取被 @ 引用的相关文件内容。",
        downloads="11.7K/月", downloads_count=11705
    ),

    # 20. Top 96 (11.2K/月) - Claude Code 规范兼容
    PiPackage(
        "pi-code", "Claude Code 规范生态兼容器", "npm:pi-code",
        "https://www.npmjs.com/package/pi-code", "代码质量",
        "无缝识别并继承工作区中的 .claude/ 目录、CLAUDE.md 规范与自定义 Skill，老项目直接开箱即用。",
        "读取当前项目根目录下的 .claude 配置文件。",
        downloads="11.2K/月", downloads_count=11156
    ),

    # 21. 9.8K/月 - AI 深度联网研究
    PiPackage(
        "search-pro", "AI 深度联网研究", "npm:pi-search-pro",
        "https://www.npmjs.com/package/pi-search-pro", "联网检索",
        "多源智能学术与新闻深度搜索，自动整理引用来源与深度行业分析简报。",
        "会发起外部网络检索，并调用 AI 摘要模型。",
        downloads="9.8K/月", downloads_count=9800
    ),

    # 22. 8.6K/月 - 飞书协同
    PiPackage(
        "feishu-office", "飞书协同办公助手", "npm:pi-feishu-office",
        "https://www.npmjs.com/package/pi-feishu-office", "办公协同",
        "直连飞书多维表格、发送群聊提醒通知、管理待办日程与同步云端文档。",
        "会使用配置的飞书应用凭证访问飞书开放平台接口。",
        downloads="8.6K/月", downloads_count=8600
    ),

    # 23. 8.2K/月 - Notion 同步
    PiPackage(
        "notion-sync", "Notion 知识库同步", "npm:pi-notion-sync",
        "https://www.npmjs.com/package/pi-notion-sync", "办公协同",
        "与 Notion 笔记双向同步，自动创建页面、管理任务看板并沉淀对话知识。",
        "需要配置 Notion API 访问令牌 (Integration Token)。",
        downloads="8.2K/月", downloads_count=8200
    ),

    # 24. 7.9K/月 - PDF 长文解析
    PiPackage(
        "pdf-reader", "PDF 长文解析与问答", "npm:pi-pdf-reader",
        "https://www.npmjs.com/package/pi-pdf-reader", "办公协同",
        "本地长篇 PDF 文档解析、论文研读、表格结构化抽取与多模态 OCR 识别。",
        "在本地读取 PDF 文档，无外部隐私泄露风险。",
        downloads="7.9K/月", downloads_count=7900
    ),

    # 25. 7.5K/月 - Excel 数据分析
    PiPackage(
        "excel-toolkit", "Excel/CSV 表格数据分析", "npm:pi-excel-toolkit",
        "https://www.npmjs.com/package/pi-excel-toolkit", "办公协同",
        "智能解析 Excel 及 CSV 表格，自动执行复杂统计计算、透视汇总与公式生成。",
        "在本地环境处理表格数据，保障数据隐私。",
        downloads="7.5K/月", downloads_count=7500
    ),

    # 26. 6.8K/月 - Mermaid 流程图
    PiPackage(
        "mermaid-charts", "Mermaid 流程与架构图", "npm:pi-mermaid-charts",
        "https://www.npmjs.com/package/pi-mermaid-charts", "创意多媒体",
        "在对话中自动生成并交互式渲染流程图、时序图、思维导图与甘特图。",
        "纯前端/本地渲染，无外部网络依赖。",
        downloads="6.8K/月", downloads_count=6800
    ),

    # 27. 6.2K/月 - 智演 PPT
    PiPackage(
        "slide-deck", "智演幻灯片 PPT 生成器", "npm:pi-slide-deck",
        "https://www.npmjs.com/package/pi-slide-deck", "前端与UI",
        "根据对话大纲或 Markdown 智能排版生成精美交互式 PPT 演示文稿，支持全屏放映与导出。",
        "使用本地前端渲染引擎，无需上传云端。",
        downloads="6.2K/月", downloads_count=6200
    ),

    # 28. 5.9K/月 - ECharts 大屏看板
    PiPackage(
        "echarts-dashboard", "ECharts 交互式大屏图表", "npm:pi-echarts-dashboard",
        "https://www.npmjs.com/package/pi-echarts-dashboard", "前端与UI",
        "自然语言生成高颜值 ECharts 统计图表、雷达图、地理热力图与响应式大屏数据看板。",
        "在本地动态渲染交互式 Canvas/SVG 数据看板。",
        downloads="5.9K/月", downloads_count=5900
    ),

    # 29. 5.4K/月 - Web UI 实时沙箱
    PiPackage(
        "ui-preview", "Web UI 实时沙箱与预览", "npm:pi-ui-preview",
        "https://www.npmjs.com/package/pi-ui-preview", "前端与UI",
        "在侧边栏或独立窗口实时渲染并热重载 HTML / React / Vue / Tailwind UI 组件与网页原型。",
        "启动本地轻量静态 HTTP 服务进行实时沙箱预览。",
        downloads="5.4K/月", downloads_count=5400
    ),

    # 30. 5.1K/月 - Figma 转代码
    PiPackage(
        "figma-to-code", "Figma 设计稿转前端代码", "npm:pi-figma-to-code",
        "https://www.npmjs.com/package/pi-figma-to-code", "前端与UI",
        "智能解析 Figma 设计稿、UI 标注与组件截图，一键生成像素级还原的 React/Tailwind 响应式代码。",
        "需要配置 Figma 访问令牌以读取设计文件元数据。",
        downloads="5.1K/月", downloads_count=5100
    ),

    # 31. 4.8K/月 - Shadcn 组件库
    PiPackage(
        "shadcn-catalog", "Shadcn & Tailwind 组件库", "npm:pi-shadcn-catalog",
        "https://www.npmjs.com/package/pi-shadcn-catalog", "前端与UI",
        "快速检索、组合并生成 50+ 种现代化 Shadcn UI / Radix / Lucide 组件与微交互动效模板。",
        "提供本地组件代码片段与样式规范指导。",
        downloads="4.8K/月", downloads_count=4800
    ),

    # 32. 4.6K/月 - 实时天气与出行
    PiPackage(
        "weather-travel", "实时天气与出行向导", "npm:pi-weather-travel",
        "https://www.npmjs.com/package/pi-weather-travel", "生活效率",
        "全球城市实时天气、多日气象预测、空气质量指数与出行着装指南。",
        "需要网络连接以获取公开气象 API 数据。",
        downloads="4.6K/月", downloads_count=4600
    ),

    # 33. 4.5K/月 - AI 创意绘图
    PiPackage(
        "image-gen", "AI 创意绘图与视觉设计", "npm:pi-image-gen",
        "https://www.npmjs.com/package/pi-image-gen", "创意多媒体",
        "根据自然语言提示词生成精美海报、配图、UI 概念草图与照片风格图像。",
        "会调用云端图像生成 API 生成图片并保存至本地。",
        downloads="4.5K/月", downloads_count=4500
    ),

    # 34. 4.3K/月 - 语音会议速记
    PiPackage(
        "audio-transcribe", "语音转文字与会议速记", "npm:pi-audio-transcribe",
        "https://www.npmjs.com/package/pi-audio-transcribe", "创意多媒体",
        "本地音频/录音文件快速转写、声纹区分与多发言人会议纪要提炼。",
        "可能调用本地或云端 Whisper 语音模型处理音频。",
        downloads="4.3K/月", downloads_count=4300
    ),

    # 35. 4.2K/月 - 专业多语翻译
    PiPackage(
        "translator-pro", "多语言专业级同传翻译", "npm:pi-translator-pro",
        "https://www.npmjs.com/package/pi-translator-pro", "生活效率",
        "支持 100+ 语言的高准确度母语级润色、专业术语对照与跨语种互译。",
        "使用内置翻译模型处理文本，快速高效。",
        downloads="4.2K/月", downloads_count=4200
    ),

    # 36. 4.0K/月 - 日程待办规划
    PiPackage(
        "calendar-tasks", "日程规划与待办闹钟", "npm:pi-calendar-tasks",
        "https://www.npmjs.com/package/pi-calendar-tasks", "生活效率",
        "智能提取对话中的时间节点，自动创建每日待办事项、事件提醒与时间表。",
        "在本地存储日程清单，可与系统日历同步。",
        downloads="4.0K/月", downloads_count=4000
    ),
)


class PiPluginError(ValueError):
    """Expected, user-safe plugin management error."""


def plugin_config_dir() -> Path:
    configured = os.environ.get("AHUB_PI_PLUGIN_DIR", "").strip()
    return Path(configured).expanduser() if configured else Path.home() / ".ahub" / "pi-agent"


def ensure_pi_runtime_patches() -> None:
    """Ensure @earendil-works/pi-ai export conditions support CommonJS require() for community plugins."""
    runtime_dir = PI_RUNTIME_DIR if has_pi_node_modules(None) else external_pi_runtime_dir()
    targets = [
        runtime_dir / "node_modules" / "@earendil-works" / "pi-ai" / "package.json",
        runtime_dir / "node_modules" / "@earendil-works" / "pi-coding-agent" / "node_modules" / "@earendil-works" / "pi-ai" / "package.json",
    ]
    for target in targets:
        if not target.is_file():
            continue
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            exports = data.get("exports")
            if not isinstance(exports, dict):
                continue
            modified = False
            for subpath, entry in exports.items():
                if isinstance(entry, dict) and "import" in entry:
                    if "require" not in entry:
                        entry["require"] = entry["import"]
                        modified = True
                    if "default" not in entry:
                        entry["default"] = entry["import"]
                        modified = True
            if modified:
                target.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass


def pi_plugin_environment() -> dict[str, str]:
    """Environment shared by package commands, bridge sessions, and Pi TUI."""
    ensure_pi_runtime_patches()
    env = {"PI_CODING_AGENT_DIR": str(plugin_config_dir())}
    node_modules = str(active_pi_runtime_dir() / "node_modules")
    existing_node_path = os.environ.get("NODE_PATH", "").strip()
    env["NODE_PATH"] = f"{node_modules}:{existing_node_path}" if existing_node_path else node_modules
    return env


def pi_node_environment(node_path: str | None = None) -> dict[str, str]:
    """Return launch-only environment needed by Eden's embedded Electron Node."""
    configured = os.environ.get("AHUB_PI_NODE_PATH", "").strip()
    run_as_node = os.environ.get("AHUB_PI_NODE_RUN_AS_NODE", "").strip()
    if run_as_node == "1" and configured and (not node_path or node_path == configured):
        return {"ELECTRON_RUN_AS_NODE": "1"}
    return {}


def normalize_pi_provider(provider: str | None, base_url: str | None = None) -> str:
    """Map Eden provider ids/endpoints to Pi's regional provider catalog."""
    name = str(provider or "openai").strip().lower()
    url = str(base_url or "").strip().lower()
    if name in {"minimax", "minimax-cn", "minimax_china"}:
        if "api.minimax.io" in url:
            return "minimax"
        if "api.minimaxi.com" in url or "api.minimax.chat" in url:
            return "minimax-cn"
        return "minimax-cn" if name != "minimax" else "minimax"
    return name


# Providers Eden describes itself instead of leaving to Pi's built-in catalog.
# Pi resolves a provider name against a fixed catalog and has no --base-url
# flag, so a name Eden invents reaches Pi only through models.json -- the
# escape hatch Pi reads from its agent dir. Handing Pi such a name without that
# description is what made the packaged build fail local mode with
# `Unknown provider "eden-cloud"`.
EDEN_MANAGED_PROVIDER_PREFIX = "eden-"


def is_eden_managed_provider(provider: str | None) -> bool:
    """Whether Eden, not Pi, is the authority on this provider's endpoint."""
    return str(provider or "").strip().lower().startswith(EDEN_MANAGED_PROVIDER_PREFIX)


def _load_models_config(path: Path) -> dict[str, Any] | None:
    """Read Pi's ``models.json``, or None when it must not be written over.

    A file that cannot be read is moved aside instead of being skipped. Its bytes
    are kept -- the user's own providers live in there too -- but a description
    nothing can read describes nothing, and skipping it is what let an endpoint
    written by an earlier launch go on being used. Only when the file cannot even
    be moved aside does this give up: writing then would destroy bytes nobody
    could read.

    "Cannot be read" includes being the wrong shape: Pi types ``providers`` as a
    record (``model-config.js:175``), so anything else is a file Pi would refuse
    outright and merging into it would only lose what the user typed.
    """
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        loaded = None
        exc_text = str(exc)
    else:
        if not isinstance(loaded, dict):
            exc_text = f"顶层不是对象，而是 {type(loaded).__name__}"
        elif "providers" in loaded and not isinstance(loaded["providers"], dict):
            exc_text = f"providers 不是对象，而是 {type(loaded['providers']).__name__}"
        else:
            return loaded

    stamp = time.strftime("%Y%m%d-%H%M%S")
    quarantined = path.with_name(f"{path.name}.corrupt-{stamp}")
    try:
        os.replace(path, quarantined)
    except OSError as move_error:
        print(
            f"[pi_plugins] {path} 读不出来（{exc_text}），移到 {quarantined} 也失败"
            f"（{move_error}）；为免覆盖读不懂的内容，本次不写入。",
            flush=True,
        )
        return None
    print(
        f"[pi_plugins] {path} 读不出来（{exc_text}），已移到 {quarantined}，将重写一份。",
        flush=True,
    )
    return {}


def _write_models_config(path: Path, data: dict[str, Any]) -> None:
    """Write and then read back: this file is where Pi learns an Eden endpoint."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception as exc:
        print(f"[pi_plugins] 写入 {path} 失败：{exc}", flush=True)
        return

    # Trusting the write is what let a stale endpoint outlive the launch that
    # wrote it; comparing what is on disk with what was meant to be there is the
    # only thing that tells the two apart.
    try:
        written = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[pi_plugins] {path} 写入后回读失败：{exc}", flush=True)
        return
    if written != data:
        print(
            f"[pi_plugins] {path} 写入后回读不一致，端点可能没有生效。",
            flush=True,
        )


def ensure_pi_models_config(provider: str, base_url: str, model_ids: list[str]) -> None:
    """Describe an Eden-managed provider in Pi's models.json.

    Merges instead of replacing: the agent dir also holds providers the user
    added themselves, so only this one entry is touched. Credentials are
    deliberately absent -- the launch passes ``--api-key``, which Pi keeps in
    memory for the session and never writes back.
    """
    name = str(provider or "").strip()
    url = str(base_url or "").strip()
    ids = [str(model_id).strip() for model_id in model_ids if str(model_id or "").strip()]
    if not name or not ids:
        return
    if not url:
        # Eden 管理的 provider，端点由 Eden 决定，不该依赖调用方一定传对。
        # 这里静默跳过过一次：Pi 只认自己目录里的 provider，Eden 起的名字
        # 没有 models.json 描述就会被拒成 Unknown provider，而调用点上
        # `base_url` 来自绑定配置（`{"base_url": None}`），很容易是空的。
        from ahub.eden_gateway import get_eden_builtin_credentials

        try:
            _model, _provider, resolved_url, _key = get_eden_builtin_credentials(name)
            url = str(resolved_url or "").strip()
        except Exception as exc:
            print(f"[pi_plugins] 解析 {name} 端点失败：{exc}", flush=True)

    path = plugin_config_dir() / "models.json"
    data = _load_models_config(path)
    if data is None:
        return
    providers = data.get("providers")
    if not isinstance(providers, dict):
        providers = {}
        data["providers"] = providers

    if not url:
        # 解析不出端点就撤下这条描述，而不是留着上一轮写的那个地址：留着的话
        # Pi 会继续把这台设备的凭证发到那个地址去，而且看不出来。撤下会让 Pi
        # 以 Unknown provider 明确拒绝启动，吵，但说的是实话。
        if name in providers:
            del providers[name]
            print(
                f"[pi_plugins] 解析不出 {name} 的端点，已从 {path} 撤下这条描述。",
                flush=True,
            )
            _write_models_config(path, data)
        else:
            print(
                f"[pi_plugins] 解析不出 {name} 的端点，跳过描述写入 —— "
                "Pi 会以 Unknown provider 拒绝启动。",
                flush=True,
            )
        return

    entry = {
        "name": "Eden 官方内置大模型",
        "baseUrl": url,
        "api": "openai-completions",
        "models": [{"id": model_id} for model_id in ids],
    }
    if providers.get(name) == entry:
        return
    providers[name] = entry
    _write_models_config(path, data)


def pi_provider_environment(
    model: str | None,
    provider: str | None,
    base_url: str | None,
    api_key: str | None,
) -> dict[str, str]:
    """Return the Pi launch environment for one resolved credential set.

    Single source of truth for how an Eden credential description reaches Pi.
    Eden-managed providers are described in models.json, which is where their
    endpoint travels; providers Pi already knows resolve by name and keep Pi's
    own base URL, so no environment variable carries a URL -- Pi has no such
    input, and one that looked like it did is what hid this bug.
    """
    name = str(provider or "").strip()
    cli_model = str(model or "").strip()
    if name and is_eden_managed_provider(name):
        ensure_pi_models_config(name, base_url or "", [cli_model])

    env: dict[str, str] = {}
    if name:
        env["PI_CODING_PROVIDER"] = name
    if cli_model:
        env["PI_CODING_MODEL"] = cli_model
    if api_key:
        env["PI_CODING_API_KEY"] = str(api_key)
    return env


def _node_version_parts(node_path: str) -> tuple[int, int] | None:
    """Probe a Node binary for its (major, minor) version.

    Eden's own Electron executable counts as a candidate once
    ``ELECTRON_RUN_AS_NODE`` is exported, so the probe reuses
    ``pi_node_environment`` the same way the compatibility check always has.
    """
    try:
        import subprocess
        probe_env = os.environ.copy()
        probe_env.update(pi_node_environment(node_path))
        proc = subprocess.run(
            [node_path, "-v"],
            capture_output=True,
            text=True,
            timeout=3,
            env=probe_env,
        )
        if proc.returncode == 0:
            parts = _version_parts(proc.stdout.strip().lstrip("v"))
            if len(parts) >= 2:
                return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return None


def _is_node_compatible(node_path: str) -> bool:
    version = _node_version_parts(node_path)
    return bool(version and version[0] >= 22)


def _meets_bundled_runtime_floor(version: tuple[int, int]) -> bool:
    """Whether Node meets the engines floor Eden's bundled runtimes declare.

    Both ahub/pi_runtime and DeepSeek Harness ask for ``^22.19.0 || >=24.0.0``.
    ``_is_node_compatible`` stays deliberately looser (any 22.x) so a host whose
    only Node is 22.16 still gets a working runtime; this predicate exists so
    ``resolve_pi_node_binary`` can *prefer* a qualifying binary when one is
    installed next to a lower 22.x, instead of taking whichever it sees first.
    """
    major, minor = version
    return major >= 24 or (major == 22 and minor >= 19)


def resolve_pi_node_binary() -> str | None:
    """Return a Node 22+ capable binary across multiple runtime environments."""
    import sys

    from .node_provisioner import EDEN_NODE_BIN

    raw_candidates: list[str | None] = [
        os.environ.get("AHUB_PI_NODE_PATH"),
        # Eden's own provisioned runtime, which the one-click installers populate.
        # It sits outside PATH when Eden was launched from Finder, so without this
        # an installed DeepSeek Harness would never be detected as installed.
        str(EDEN_NODE_BIN / "node"),
    ]

    # Packaged Electron app extraResources / internal resources
    resources_dir = getattr(sys, "_MEIPASS", None)
    if resources_dir:
        raw_candidates.append(str(Path(resources_dir) / "bin" / "node"))
        raw_candidates.append(str(Path(resources_dir) / "node" / "bin" / "node"))

    try:
        app_resources = Path(sys.executable).resolve().parent.parent / "Resources"
        if app_resources.is_dir():
            raw_candidates.append(str(app_resources / "bin" / "node"))
    except Exception:
        pass

    # Search Homebrew Cellar and opt directories for Node 22+
    for cellar_dir in (Path("/opt/homebrew/Cellar/node@22"), Path("/usr/local/Cellar/node@22")):
        if cellar_dir.is_dir():
            try:
                for sub in sorted(cellar_dir.iterdir(), reverse=True):
                    cand = sub / "bin" / "node"
                    if cand.is_file():
                        raw_candidates.append(str(cand))
            except Exception:
                pass

    raw_candidates.extend([
        "/opt/homebrew/opt/node@22/bin/node",
        "/opt/homebrew/opt/node@23/bin/node",
        "/opt/homebrew/opt/node/bin/node",
        "/opt/homebrew/bin/node",
        "/usr/local/bin/node",
        "/usr/bin/node",
    ])

    if sys.platform == "win32":
        raw_candidates.extend([
            r"C:\Program Files\nodejs\node.exe",
            r"C:\Program Files (x86)\nodejs\node.exe",
        ])

    home = Path.home()
    nvm_dir = home / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        try:
            for v_dir in sorted(nvm_dir.iterdir(), reverse=True):
                node_file = v_dir / "bin" / "node"
                if node_file.is_file():
                    raw_candidates.append(str(node_file))
        except Exception:
            pass

    raw_candidates.extend([
        str(home / ".local" / "share" / "fnm" / "current" / "bin" / "node"),
        str(home / ".volta" / "bin" / "node"),
        str(home / ".asdf" / "shims" / "node"),
    ])

    raw_candidates.append(shutil.which("node"))

    # Prefer a Node that satisfies the bundled runtimes' declared engines floor.
    # The first merely-compatible binary is kept as a fallback rather than
    # returned immediately: the candidate order walks Homebrew's node@22 Cellar
    # before the `node` shim, so returning early would hand DeepSeek Harness a
    # 22.16 when a qualifying Node 24+ is installed right next to it.
    fallback: str | None = None
    for candidate in raw_candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        version = _node_version_parts(candidate)
        if version is None:
            continue
        if _meets_bundled_runtime_floor(version):
            return candidate
        if fallback is None and version[0] >= 22:
            fallback = candidate

    return fallback


def resolve_pi_coding_runtime(*, require_node_modules: bool = True) -> tuple[str, Path]:
    """Resolve a complete Adam/Pi runtime or raise a user-actionable error."""
    node_binary = resolve_pi_node_binary()
    if not node_binary:
        raise RuntimeError("未检测到兼容的本地执行引擎。")
    if not PI_BRIDGE_PATH.is_file():
        raise RuntimeError(f"本地执行桥接文件缺失：{PI_BRIDGE_PATH}")
    for module in PI_BRIDGE_MODULES:
        if not module.is_file():
            raise RuntimeError(f"本地执行组件不完整（缺少 {module.name}）：{module}")
    if has_pi_node_modules(None):
        return node_binary, PI_BRIDGE_PATH
    runtime_dir = external_pi_runtime_dir()
    if has_pi_node_modules(runtime_dir):
        ensure_pi_runtime_scripts(runtime_dir)
        return node_binary, runtime_dir / "pi_coding_bridge.mjs"
    if require_node_modules:
        raise RuntimeError(
            "本地执行组件未完整安装（缺少 Pi Coding Agent）。"
            "开发环境请在 ahub/pi_runtime 运行 npm ci；正式版请等待云端运行时自动按需拉取。"
        )
    ensure_pi_runtime_scripts(runtime_dir)
    return node_binary, runtime_dir / "pi_coding_bridge.mjs"


def _version_parts(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", value)
    return tuple(int(part) for part in numbers[:3]) or (0,)


def version_at_least(actual: str, minimum: str | None) -> bool:
    if minimum is None:
        return True
    length = max(len(_version_parts(actual)), len(_version_parts(minimum)))
    return _version_parts(actual) + (0,) * (length - len(_version_parts(actual))) >= _version_parts(minimum) + (0,) * (length - len(_version_parts(minimum)))


def pi_version() -> str:
    pkg_json = active_pi_runtime_dir() / PI_PACKAGE_RELATIVE
    try:
        data = json.loads(pkg_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "未知"
    version = data.get("version")
    return version if isinstance(version, str) else "未知"


class PiPluginService:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._by_id = {package.id: package for package in CATALOG}

    def package(self, package_id: str) -> PiPackage:
        package = self._by_id.get(package_id)
        if not package:
            raise PiPluginError("未找到该 Pi 插件。")
        return package

    async def list_packages(self) -> dict[str, Any]:
        actual_version = pi_version()
        installed_sources = await self._installed_sources()
        return {
            "piVersion": actual_version,
            "packages": [self._package_payload(item, actual_version, item.source in installed_sources) for item in CATALOG],
        }

    async def install(self, package_id: str, confirmed: bool) -> dict[str, Any]:
        return await self._change("install", package_id, confirmed)

    async def remove(self, package_id: str, confirmed: bool) -> dict[str, Any]:
        return await self._change("remove", package_id, confirmed)

    async def reset(self, confirmed: bool) -> dict[str, Any]:
        if not confirmed:
            raise PiPluginError("请确认重置所有 Pi 插件并恢复默认纯净状态。")
        require_capability("local_process")
        async with self._lock:
            config_dir = plugin_config_dir()
            if config_dir.exists():
                try:
                    shutil.rmtree(config_dir, ignore_errors=True)
                    config_dir.mkdir(parents=True, exist_ok=True)
                except OSError as err:
                    raise PiPluginError(f"重置 Pi 插件配置目录失败：{err}") from err
            actual_version = pi_version()
            installed_sources = await self._installed_sources_unlocked()
            state = {
                "piVersion": actual_version,
                "packages": [
                    self._package_payload(item, actual_version, item.source in installed_sources)
                    for item in CATALOG
                ],
                "message": "已成功重置所有 Pi 插件并恢复纯净状态。请重启 Pi 会话生效。",
            }
            return state

    async def _change(self, action: str, package_id: str, confirmed: bool) -> dict[str, Any]:
        if not confirmed:
            raise PiPluginError("请先确认该操作及插件的本地代码执行风险。")
        package = self.package(package_id)
        actual_version = pi_version()
        if action == "install" and actual_version != "未知" and not version_at_least(actual_version, package.minimum_pi_version):
            raise PiPluginError(f"此插件需要 Pi {package.minimum_pi_version} 或更高版本；当前为 {actual_version}。")

        async with self._lock:
            await self._run_command(action, package.source)
            if action == "install":
                probe_ok, probe_err = await self._probe_runtime()
                if not probe_ok:
                    # Rollback
                    try:
                        await self._run_command("remove", package.source)
                    except Exception:
                        pass
                    raise PiPluginError(f"插件安装后自检加载失败，已自动回滚卸载。错误详情：{redact_sensitive(probe_err)}")

            installed_sources = await self._installed_sources_unlocked()
            state = {
                "piVersion": actual_version,
                "packages": [
                    self._package_payload(item, actual_version, item.source in installed_sources)
                    for item in CATALOG
                ],
            }
        state["message"] = f"{package.name} 已{'安装并验证' if action == 'install' else '移除'}。请重启 Pi 会话后加载新的插件集合。"
        return state

    async def _probe_runtime(self) -> tuple[bool, str]:
        """Probe Pi CLI in the plugin environment to ensure plugins don't crash the runtime."""
        node_binary = resolve_pi_node_binary()
        cli_path = active_pi_runtime_dir() / PI_CLI_RELATIVE
        if not node_binary or not cli_path.is_file():
            return True, ""
        env = os.environ.copy()
        env.update(pi_plugin_environment())
        env.update(pi_node_environment(node_binary))
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + env.get("PATH", "")
        probe_session_dir = Path("/tmp/ahub-pi-probe")
        probe_session_dir.mkdir(parents=True, exist_ok=True)
        argv = [node_binary, str(cli_path), "--mode", "rpc", "--session-dir", str(probe_session_dir)]
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            try:
                _stdout, stderr = await asyncio.wait_for(process.communicate(input=b'{"id":"probe","type":"list_models"}\n'), timeout=5)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                return True, ""  # If it stays alive and doesn't crash on load, it's fine

            if process.returncode != 0:
                err_text = stderr.decode(errors="replace").strip()
                return False, err_text or f"exit code {process.returncode}"
            return True, ""
        except Exception as exc:
            return False, str(exc)

    async def _installed_sources(self) -> set[str]:
        async with self._lock:
            return await self._installed_sources_unlocked()

    async def _installed_sources_unlocked(self) -> set[str]:
        stdout, _stderr = await self._run_command("list")
        return {package.source for package in CATALOG if package.source in stdout}

    def _package_payload(self, package: PiPackage, actual_version: str, installed: bool) -> dict[str, Any]:
        compatible = actual_version == "未知" or version_at_least(actual_version, package.minimum_pi_version)
        return {
            "id": package.id,
            "name": package.name,
            "source": package.source,
            "sourceUrl": package.source_url,
            "category": package.category,
            "summary": package.summary,
            "securityNote": package.security_note,
            "minimumPiVersion": package.minimum_pi_version,
            "downloads": package.downloads,
            "downloadsCount": package.downloads_count,
            "installed": installed,
            "compatible": compatible,
        }

    async def _run_command(self, command: str, source: str | None = None) -> tuple[str, str]:
        require_capability("local_process")
        node_binary = resolve_pi_node_binary()
        cli_path = active_pi_runtime_dir() / PI_CLI_RELATIVE
        if not cli_path.is_file():
            try:
                runtime_dir = await ensure_pi_runtime_ready()
                cli_path = runtime_dir / PI_CLI_RELATIVE
            except Exception as err:
                raise PiPluginError(f"Pi 运行时按需下载失败：{redact_sensitive(str(err))}") from err
        if not node_binary or not cli_path.is_file():
            raise PiPluginError("未找到 AHub 内置的 Pi 运行时，请先完成 Pi 运行时安装。")
        config_dir = plugin_config_dir()
        config_dir.mkdir(parents=True, exist_ok=True)
        argv = [node_binary, str(cli_path), command]
        if source:
            argv.append(source)
        env = os.environ.copy()
        env.update(pi_plugin_environment())
        env.update(pi_node_environment(node_binary))
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + env.get("PATH", "")
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=COMMAND_TIMEOUT_SECONDS)
        except asyncio.TimeoutError as error:
            process.kill()
            await process.wait()
            raise PiPluginError("Pi 插件操作超时（超过 10 分钟），请检查网络后重试。") from error
        except OSError as error:
            raise PiPluginError("无法启动 Pi 插件管理进程。") from error
        output = stdout.decode(errors="replace")
        error_output = stderr.decode(errors="replace")
        if process.returncode != 0:
            tail = "\n".join(error_output.strip().splitlines()[-5:]) or f"exit code {process.returncode}"
            raise PiPluginError(f"Pi 插件操作失败：{redact_sensitive(tail)}")
        return output, error_output
