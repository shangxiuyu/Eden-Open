"""Curated CLI agent installer catalog and isolated execution runner."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import Any, Dict

from ahub.security import require_capability

DEEPSEEK_HARNESS_DOWNLOAD_URL = "https://www.deepseek.com/harness/"
ANTIGRAVITY_DOWNLOAD_URL = "https://antigravity.google/"

# One-click install registry, keyed by agent name (as in ahub.yaml). Only CLIs
# with a public install channel belong here; desktop-app agents redirect to
# their official installer download page instead of cloning source checkouts.
AGENT_INSTALLERS: Dict[str, Dict[str, Any]] = {
    "claude-code": {
        "requires": "npm",
        "cmd": "npm install -g @anthropic-ai/claude-code --registry=https://registry.npmmirror.com",
        "label": "Claude Code CLI",
    },
    "her": {  # her is a Claude Code wrapper -> same CLI
        "requires": "npm",
        "cmd": "npm install -g @anthropic-ai/claude-code --registry=https://registry.npmmirror.com",
        "label": "Claude Code CLI",
    },
    "codex": {
        "requires": "npm",
        "cmd": "npm install -g @openai/codex --registry=https://registry.npmmirror.com",
        "label": "OpenAI Codex CLI",
    },
    "opencode": {
        "requires": "curl",
        "cmd": "(command -v npm >/dev/null 2>&1 && npm install -g @opencode/cli --registry=https://registry.npmmirror.com) || (curl -fsSL https://opencode.ai/install | bash) && (mkdir -p ~/.local/bin && [ -f ~/.opencode/bin/opencode ] && ln -sf ~/.opencode/bin/opencode ~/.local/bin/opencode || true)",
        "label": "OpenCode CLI",
    },
    "kimi": {
        "requires": "curl",
        "cmd": "curl -fsSL https://code.kimi.com/kimi-code/install.sh | bash",
        "label": "Kimi Code CLI",
    },
    "hermes": {
        "requires": "curl",
        "cmd": "(curl -fsSL https://hermes-agent.nousresearch.com/install.sh 2>/dev/null || curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh 2>/dev/null || curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh) | bash -s -- --non-interactive && (mkdir -p ~/.local/bin && [ -f ~/.hermes/hermes-agent/.hermes/bin/hermes ] && ln -sf ~/.hermes/hermes-agent/.hermes/bin/hermes ~/.local/bin/hermes || true)",
        "label": "Hermes Agent CLI",
    },
    "qwen-code": {
        "requires": "npm",
        "cmd": "npm install -g @qwen-code/qwen-code --registry=https://registry.npmmirror.com && BIN_DIR=\"$(npm prefix -g)/bin\" && ln -sf \"$BIN_DIR/qwen\" \"$BIN_DIR/qwen-code\"",
        "label": "Qwen Code CLI",
    },
    "minimax-code": {
        "requires": "curl",
        "cmd": "curl -fsSL https://filecdn.minimax.chat/public/install.sh | bash && (mkdir -p ~/.local/bin && [ -f ~/.minimax-code/bin/mcode ] && ln -sf ~/.minimax-code/bin/mcode ~/.local/bin/mcode || true)",
        "label": "MiniMax Code CLI",
        "hint": "安装完成后在终端运行 mcode login（或配置 BYOK API Key）即可使用。",
    },
    "mcode": {
        "requires": "curl",
        "cmd": "curl -fsSL https://filecdn.minimax.chat/public/install.sh | bash && (mkdir -p ~/.local/bin && [ -f ~/.minimax-code/bin/mcode ] && ln -sf ~/.minimax-code/bin/mcode ~/.local/bin/mcode || true)",
        "label": "MiniMax Code CLI",
        "hint": "安装完成后在终端运行 mcode login（或配置 BYOK API Key）即可使用。",
    },
    "DeepSeek Harness": {
        "downloadUrl": DEEPSEEK_HARNESS_DOWNLOAD_URL,
        "label": "DeepSeek Harness 官方安装包",
        "hint": "请前往 DeepSeek Harness 官网下载并安装桌面应用；安装完成后点击「重新检测」即可接入 Eden（含 ACP 对话与原生 Web UI）。",
    },
    "Antigravity": {
        "downloadUrl": ANTIGRAVITY_DOWNLOAD_URL,
        "label": "Antigravity 官方安装包",
        "hint": "请前往 Antigravity 官网下载安装桌面端（首次打开并登录会自动初始化 ~/.gemini/bin/agy），完成后点击「重新检测」即可接入 Eden。",
    },
    "antigravity": {
        "downloadUrl": ANTIGRAVITY_DOWNLOAD_URL,
        "label": "Antigravity 官方安装包",
        "hint": "请前往 Antigravity 官网下载安装桌面端（首次打开并登录会自动初始化 ~/.gemini/bin/agy），完成后点击「重新检测」即可接入 Eden。",
    },
    "飞猪AI": {
        "requires": "npm",
        "cmd": "npm install -g @fly-ai/flyai-cli --registry=https://registry.npmmirror.com",
        "handler": "flyai_provisioner",
        "label": "FlyAI (飞猪) CLI",
        "hint": "✈️ 飞猪旅行管家通过 Eden 独立运行环境安全部署，支持实时查询机票、酒店、火车票、景点与天气，免管理员权限。",
    },
    "flyai": {
        "requires": "npm",
        "cmd": "npm install -g @fly-ai/flyai-cli --registry=https://registry.npmmirror.com",
        "handler": "flyai_provisioner",
        "label": "FlyAI (飞猪) CLI",
        "hint": "✈️ 飞猪旅行管家通过 Eden 独立运行环境安全部署，支持实时查询机票、酒店、火车票、景点与天气，免管理员权限。",
    },
}

_REQUIRE_HINTS = {
    "npm": "未检测到 Node.js（npm）。请先安装 Node.js（https://nodejs.org）后重试。",
    "curl": "未检测到 curl 命令。请先安装 curl 后重试。",
    "git": "未检测到 git 命令。macOS 可运行 xcode-select --install，或前往 https://git-scm.com 安装后重试。",
}

_NETWORK_ERR_PATTERNS = (
    "etimedout",
    "econnrefused",
    "econnreset",
    "enotfound",
    "fetch failed",
    "could not resolve host",
    "failed to connect",
    "connection refused",
    "network is unreachable",
    "ssl_error",
    "certificate",
)


async def _run_installer_cmd(installer: Dict[str, Any], progress_cb=None):
    """Run a single curated install command (from AGENT_INSTALLERS)."""
    require_capability("local_process")
    label = installer.get("label", "")
    req = installer.get("requires")
    extra_path_entries = []

    handler_name = installer.get("handler")
    if handler_name:
        from importlib import import_module
        handler = import_module(f"ahub.{handler_name}")
        return await handler.install(progress_cb=progress_cb)

    download_url = installer.get("downloadUrl")
    if download_url and not installer.get("cmd"):
        return False, installer.get("hint") or f"请前往官网下载安装 {label or '该应用'}：{download_url}"

    if progress_cb:
        await progress_cb(10, f"正在准备 {label} 安装环境...")

    if req == "npm":
        from ahub.node_provisioner import ensure_node_runtime, find_system_npm
        npm_bin = find_system_npm()
        if not npm_bin:
            print(f"[Server] No system npm detected for {label}, automatically provisioning standalone Node.js...", flush=True)
            if progress_cb:
                await progress_cb(15, "未检测到 Node.js，正在自动准备独立运行环境...")

            def node_on_progress(stage, pct, downloaded, total_size):
                if progress_cb:
                    if stage == "downloading":
                        overall = 15 + int(pct * 0.5)
                        dl_mb = f"{downloaded / (1024 * 1024):.1f}MB"
                        tot_mb = f"{total_size / (1024 * 1024):.1f}MB" if total_size else ""
                        text = f"正在下载 Node.js LTS 核心 ({dl_mb}/{tot_mb})..." if tot_mb else f"正在下载 Node.js LTS 核心 ({pct}%)..."
                        asyncio.create_task(progress_cb(overall, text))
                    elif stage == "extracting":
                        asyncio.create_task(progress_cb(68, "正在解压并配置独立运行环境..."))

            ok, node_bin_dir, err = await ensure_node_runtime(progress_cb=node_on_progress)
            if not ok:
                return False, f"自动配置 Node.js 运行环境失败：{err}"
            if node_bin_dir:
                extra_path_entries.append(node_bin_dir)
        else:
            extra_path_entries.append(str(Path(npm_bin).parent))
    elif req and not shutil.which(req):
        return False, _REQUIRE_HINTS.get(req, f"缺少依赖：{req}")

    from ahub.node_provisioner import EDEN_NODE_ROOT, EDEN_NODE_BIN

    if progress_cb:
        await progress_cb(72, f"正在执行 {label} 安装命令...")

    print(f"[Server] Installing {label}: {installer['cmd']}", flush=True)
    install_env = os.environ.copy()
    managed_node_bin = str(EDEN_NODE_BIN)
    default_path = f"{managed_node_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    if extra_path_entries:
        default_path = ":".join(extra_path_entries) + ":" + default_path
    install_env["PATH"] = default_path + ":" + install_env.get("PATH", "")
    if managed_node_bin in default_path:
        install_env.setdefault("NPM_CONFIG_PREFIX", str(EDEN_NODE_ROOT))
    proc = await asyncio.create_subprocess_shell(
        installer["cmd"],
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=install_env,
    )
    try:
        _stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=600)
    except asyncio.TimeoutError:
        proc.kill()
        return False, f"{label} 安装超时（超过 10 分钟），请检查网络连接后重试"

    if proc.returncode != 0:
        raw_stderr = stderr.decode(errors="replace").strip()
        err_tail = raw_stderr.splitlines()[-5:]
        err_msg = "\n".join(err_tail) or f"exit code {proc.returncode}"

        low_err = raw_stderr.lower()
        if any(pat in low_err for pat in _NETWORK_ERR_PATTERNS):
            return False, f"{label} 安装失败（网络连接异常）：{err_msg}。建议检查网络或开启网络代理后重试。"

        return False, f"{label} 安装失败：{err_msg}"

    if str(EDEN_NODE_BIN) not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{EDEN_NODE_BIN}:{os.environ.get('PATH', '')}"

    return True, f"{label} 安装成功"

