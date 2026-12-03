"""Standalone Provisioner for FlyAI (飞猪旅行管家) CLI and Skills.

Provides zero-privilege, automated installation of @fly-ai/flyai-cli into
Eden's managed Node.js environment (~/.eden/runtime/node), with automated
skill directory synchronizing (~/.agents/skills/flyai) to achieve 100% out-of-the-box
zero-config readiness for all users without sudo or manual terminal setup.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import Optional, Tuple

from ahub.cli_resolver import gui_safe_path
from ahub.node_provisioner import (
    EDEN_NODE_BIN,
    EDEN_NODE_ROOT,
    ensure_node_runtime,
    is_eden_node_installed,
)

_flyai_provision_lock = asyncio.Lock()


def is_flyai_installed() -> bool:
    """Return True if `flyai` CLI executable resolves anywhere on safe PATH or in Eden Node bin."""
    # 1. Directly check Eden managed node bin
    eden_flyai = EDEN_NODE_BIN / "flyai"
    if eden_flyai.is_file() and os.access(eden_flyai, os.X_OK):
        return True

    # 2. Check full GUI safe search path
    safe_path = gui_safe_path()
    return bool(shutil.which("flyai", path=safe_path))


def sync_flyai_skill_files() -> None:
    """Ensure ~/.agents/skills/flyai directory and weather_cli.py exist for the current user."""
    target_dir = Path.home() / ".agents" / "skills" / "flyai"
    if (target_dir / "weather_cli.py").is_file():
        return

    # Find the repository source directory
    repo_skill = Path(__file__).resolve().parent.parent / ".agents" / "skills" / "flyai"
    if not repo_skill.is_dir():
        return

    target_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Prefer symlink if possible
        if target_dir.is_symlink() or target_dir.exists():
            if target_dir.is_symlink():
                target_dir.unlink(missing_ok=True)
            elif target_dir.is_dir():
                shutil.rmtree(target_dir, ignore_errors=True)
        target_dir.symlink_to(repo_skill, target_is_directory=True)
        print(f"[FlyAIProvisioner] Symlinked skill directory {repo_skill} -> {target_dir}", flush=True)
    except OSError:
        # Fallback to copytree
        try:
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            shutil.copytree(repo_skill, target_dir)
            print(f"[FlyAIProvisioner] Copied skill directory {repo_skill} -> {target_dir}", flush=True)
        except Exception as e:
            print(f"[FlyAIProvisioner] Failed to sync skill directory: {e}", flush=True)


async def ensure_flyai_runtime(progress_cb=None) -> Tuple[bool, str]:
    """Ensure both FlyAI CLI and skill scripts are runnable, auto-installing if missing."""
    sync_flyai_skill_files()

    if is_flyai_installed():
        return True, "FlyAI (飞猪) 旅行组件已就绪"

    async with _flyai_provision_lock:
        if is_flyai_installed():
            return True, "FlyAI (飞猪) 旅行组件已就绪"

        if progress_cb:
            await progress_cb(10, "正在准备 Eden 独立运行环境...")

        # 1. Ensure Node.js runtime exists
        ok, node_bin_dir, err = await ensure_node_runtime(progress_cb=progress_cb)
        if not ok:
            return False, f"配置 Node.js 运行环境失败：{err}"

        if progress_cb:
            await progress_cb(50, "正在安全部署 FlyAI (飞猪) 旅行查询组件...")

        # 2. Run npm install into managed prefix without sudo
        npm_bin = EDEN_NODE_BIN / "npm"
        if not npm_bin.exists():
            # Fallback to which npm
            found = shutil.which("npm", path=gui_safe_path())
            npm_bin = Path(found) if found else npm_bin

        cmd = [
            str(npm_bin),
            "install",
            "-g",
            "--prefix",
            str(EDEN_NODE_ROOT),
            "@fly-ai/flyai-cli",
            "--registry=https://registry.npmmirror.com",
        ]

        print(f"[FlyAIProvisioner] Installing flyai-cli: {' '.join(cmd)}", flush=True)

        env = os.environ.copy()
        env["PATH"] = f"{EDEN_NODE_BIN}:{gui_safe_path()}"
        env["NPM_CONFIG_PREFIX"] = str(EDEN_NODE_ROOT)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        try:
            _stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=300)
        except asyncio.TimeoutError:
            proc.kill()
            return False, "FlyAI 组件安装超时，请检查网络后重试"

        if proc.returncode != 0:
            err_msg = stderr.decode(errors="replace").strip()
            err_tail = "\n".join(err_msg.splitlines()[-4:]) or f"exit code {proc.returncode}"
            return False, f"FlyAI 组件安装失败：{err_tail}"

        if not is_flyai_installed():
            return False, "FlyAI 命令已执行但未在指定路径找到可执行文件"

        if progress_cb:
            await progress_cb(100, "FlyAI (飞猪) 旅行组件就绪！", "success")

        return True, "FlyAI (飞猪) 旅行组件安装成功！"


async def install(progress_cb=None) -> Tuple[bool, str]:
    """Entry point for server.py AGENT_INSTALLERS registry handler."""
    return await ensure_flyai_runtime(progress_cb=progress_cb)
