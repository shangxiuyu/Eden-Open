"""Install DeepSeek Harness together with Eden's native Channel plugin.

The public ``deepseek-ai/deepseek-harness`` repository is a pnpm workspace
monorepo: its members depend on each other through pnpm's ``workspace:``
protocol, so ``npm install`` cannot resolve the graph at all
(``EUNSUPPORTEDPROTOCOL``) and only pnpm can build it.

Upstream also does not ship ``@deepseek-ai/dsh-eden-channel``. The plugin that
lets a Harness turn talk to an Eden room is Eden-side and travels with this app
under ``deepseek_harness_payload``. Together with the workspace registration the
overlay needs, a working install is four steps the upstream README never
mentions: check out the pinned revision, overlay the plugin, install with pnpm,
build the plugin.

The revision is pinned to the release the plugin was authored against, because
later revisions move and delete packages it imports (``packages/examples``,
``@deepseek-ai/dsh-agent-spine-demo``), so a floating checkout cannot build it.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from ahub.node_provisioner import EDEN_NODE_BIN, ensure_node_runtime, node_version_of

HARNESS_REPO = "https://github.com/deepseek-ai/deepseek-harness.git"
HARNESS_TAG = "dsh-v0.2.0-rc.2"

# The monorepo declares `packageManager: pnpm@11.7.0`; pnpm itself is run through
# npx so a user's machine never gains a global install.
PNPM_VERSION = "11.7.0"
NPM_REGISTRY = "https://registry.npmmirror.com"

# Harness engines field: ^22.19.0 || >=24.0.0
MIN_NODE_VERSION = (22, 19, 0)

PLUGIN_NAME = "@deepseek-ai/dsh-eden-channel"
PAYLOAD_DIRNAME = "deepseek_harness_payload"
PLUGIN_TARGET_RELPATH = ("packages", "examples", "eden-channel")
CHANNEL_CONFIG_TARGET_RELPATH = ("examples", "eden-channel-agent")
PLUGIN_TSCONFIG_REFERENCE = "./packages/examples/eden-channel"

GIT_TIMEOUT = 900
# pnpm resolves most of a 1.3GB node_modules tree on a cold cache, and the plugin
# build type-checks its referenced project graph on top of that.
PNPM_TIMEOUT = 1800
BUILD_TIMEOUT = 1800

_NETWORK_HINTS = (
    "etimedout",
    "econnrefused",
    "econnreset",
    "enotfound",
    "fetch failed",
    "could not resolve host",
    "failed to connect",
    "connection refused",
    "network is unreachable",
    "socket hang up",
    "ssl_error",
    "certificate",
)


def install_root() -> Path:
    """Target checkout. Matches the first probe in ``_resolve_deepseek_harness_root``."""
    override = os.environ.get("AHUB_DEEPSEEK_HARNESS_PATH")
    return Path(override).expanduser() if override else Path.home() / ".deepseek-harness"


def payload_root() -> Optional[Path]:
    """Locate the plugin payload shipped next to this module.

    Resolved from ``__file__`` rather than ``cwd``: the packaged backend runs with
    the user's data directory as its working directory.
    """
    override = os.environ.get("AHUB_DEEPSEEK_HARNESS_PAYLOAD")
    candidates = [
        Path(override).expanduser() if override else None,
        Path(__file__).resolve().parent / PAYLOAD_DIRNAME,
    ]
    for candidate in candidates:
        if candidate and candidate.is_dir():
            return candidate.resolve()
    return None


def register_workspace_project(examples_manifest: Path) -> bool:
    """Declare the plugin in the ``examples`` workspace umbrella.

    Its dependencies are what make plain Node — and the Cordis loader — resolve
    ``@deepseek-ai/dsh-eden-channel`` out of the checkout. Returns whether the
    manifest changed.
    """
    data = json.loads(examples_manifest.read_text(encoding="utf-8"))
    dependencies = data.setdefault("dependencies", {})
    if dependencies.get(PLUGIN_NAME) == "workspace:*":
        return False
    dependencies[PLUGIN_NAME] = "workspace:*"
    examples_manifest.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return True


def register_host_project(host_tsconfig: Path) -> bool:
    """Add the plugin to the host TypeScript project references.

    ``tsconfig.host.json`` is JSONC, so the reference is inserted textually rather
    than round-tripped through a JSON parser. Returns whether the file changed.
    """
    text = host_tsconfig.read_text(encoding="utf-8")
    if PLUGIN_TSCONFIG_REFERENCE in text:
        return False

    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if '"references"' not in line:
            continue
        indent = ""
        for following in lines[index + 1:]:
            if following.strip():
                indent = following[: len(following) - len(following.lstrip())]
                break
        lines.insert(index + 1, f'{indent}{{ "path": "{PLUGIN_TSCONFIG_REFERENCE}" }},\n')
        host_tsconfig.write_text("".join(lines), encoding="utf-8")
        return True
    raise RuntimeError("tsconfig.host.json 中未找到 references 段")


def stage_payload(root: Path, payload: Path) -> None:
    """Overlay the Eden Channel plugin and its Cordis config onto a checkout."""
    for source_name, target_relpath in (
        ("eden-channel", PLUGIN_TARGET_RELPATH),
        ("eden-channel-agent", CHANNEL_CONFIG_TARGET_RELPATH),
    ):
        source = payload / source_name
        if not source.is_dir():
            raise RuntimeError(f"插件资源缺失：{source}")
        target = root.joinpath(*target_relpath)
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)

    register_workspace_project(root / "examples" / "package.json")
    register_host_project(root / "tsconfig.host.json")


async def _run(
    argv: List[str],
    *,
    cwd: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: float = 300,
) -> Tuple[int, str]:
    """Run a command and return (returncode, combined output). 124 means timeout."""
    from ahub.security import require_capability

    require_capability("local_process")
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        return 124, ""
    return process.returncode or 0, output.decode(errors="replace")


def _output_tail(output: str, lines: int = 6) -> str:
    rows = [row for row in output.strip().splitlines() if row.strip()]
    return "\n".join(rows[-lines:]) or "无输出"


def _failure(stage: str, output: str) -> str:
    detail = _output_tail(output)
    lowered = output.lower()
    if any(pattern in lowered for pattern in _NETWORK_HINTS):
        return f"{stage}失败（网络连接异常）：{detail}。建议检查网络或开启代理后重试。"
    return f"{stage}失败：{detail}"


def _node_candidates() -> List[str]:
    from ahub.cli_resolver import gui_safe_path

    candidates = [str(EDEN_NODE_BIN / "node")]
    for name in ("node",):
        found = shutil.which(name, path=gui_safe_path())
        if found:
            candidates.append(found)
    candidates.extend(["/opt/homebrew/bin/node", "/usr/local/bin/node"])

    seen: set = set()
    unique: List[str] = []
    for candidate in candidates:
        resolved = os.path.realpath(candidate)
        if resolved in seen or not Path(candidate).is_file():
            continue
        seen.add(resolved)
        unique.append(candidate)
    return unique


async def _resolve_node(progress_cb: Optional[Callable] = None) -> Tuple[Optional[str], Optional[str]]:
    """Find a Node that satisfies Harness's engines floor, provisioning if needed."""
    best_seen: Optional[Tuple[int, int, int]] = None
    for candidate in _node_candidates():
        version = node_version_of(Path(candidate))
        if version is None:
            continue
        if version >= MIN_NODE_VERSION:
            return candidate, None
        if best_seen is None or version > best_seen:
            best_seen = version

    await _notify(progress_cb, 12, "本机 Node 版本不满足要求，正在准备 Eden 独立运行环境...")

    def node_progress(stage: str, percent: int, _downloaded: int, _total_size: int) -> None:
        if not progress_cb:
            return
        if stage == "downloading":
            text = f"正在下载 Eden 独立 Node.js 运行环境 ({percent}%)..."
            asyncio.create_task(progress_cb(12 + int(percent * 0.13), text))
        else:
            asyncio.create_task(progress_cb(26, "正在解压并配置独立运行环境..."))

    ok, _bin_dir, err = await ensure_node_runtime(
        progress_cb=node_progress, minimum_version=MIN_NODE_VERSION
    )
    managed = EDEN_NODE_BIN / "node"
    managed_version = node_version_of(managed) if managed.is_file() else None
    if ok and managed_version and managed_version >= MIN_NODE_VERSION:
        return str(managed), None

    found = "v" + ".".join(str(part) for part in best_seen) if best_seen else "未检测到 Node.js"
    return None, (
        f"DeepSeek Harness 需要 Node.js ≥ 22.19（或 ≥ 24），本机可用版本：{found}。"
        + (f"自动准备独立运行环境失败：{err}" if err else "")
    )


def _install_env(node_binary: str) -> Dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = str(Path(node_binary).parent) + os.pathsep + env.get("PATH", "/usr/bin:/bin")
    # npm lower-cases npm_config_* into the environment; set both spellings so the
    # npx download and the pnpm resolve behind it both use the fast mirror.
    env["NPM_CONFIG_REGISTRY"] = NPM_REGISTRY
    env["npm_config_registry"] = NPM_REGISTRY
    env["COREPACK_ENABLE_DOWNLOAD_PROMPT"] = "0"
    # pnpm treats CI=true as --frozen-lockfile, which cannot work here: overlaying
    # the plugin changes the workspace, so the lockfile has to be updated.
    env.pop("CI", None)
    return env


def _pnpm_argv(node_binary: str, args: List[str]) -> Optional[List[str]]:
    """Build a pinned-pnpm invocation that installs nothing globally."""
    real_node = Path(os.path.realpath(node_binary))
    npm_cli = real_node.parent.parent / "lib" / "node_modules" / "npm" / "bin"
    if (npm_cli / "npx-cli.js").is_file():
        return [node_binary, str(npm_cli / "npx-cli.js"), "--yes", f"pnpm@{PNPM_VERSION}", *args]
    fallback = shutil.which("pnpm")
    if fallback:
        return [fallback, *args]
    return None


async def _notify(progress_cb: Optional[Callable], percent: int, text: str) -> None:
    if progress_cb:
        await progress_cb(percent, text)


async def _sync_checkout(root: Path, env: Dict[str, str]) -> Tuple[bool, str]:
    """Check out the pinned revision, reusing an existing Eden-managed clone."""
    if (root / ".git").is_dir():
        code, output = await _run(
            [
                "git", "-C", str(root), "fetch", "--depth", "1", "origin",
                f"refs/tags/{HARNESS_TAG}:refs/tags/{HARNESS_TAG}",
            ],
            env=env,
            timeout=GIT_TIMEOUT,
        )
        if code != 0:
            return False, _failure("获取源码", output)
        # --force because the previous run's overlay edits tracked files
        # (examples/package.json, tsconfig.host.json); the overlay is re-applied
        # right after, so nothing Eden needs is lost.
        code, output = await _run(
            ["git", "-C", str(root), "checkout", "--force", f"refs/tags/{HARNESS_TAG}"],
            env=env,
            timeout=GIT_TIMEOUT,
        )
        if code != 0:
            return False, _failure("切换固定版本", output)
        return True, ""

    if root.exists() and any(root.iterdir()):
        return False, (
            f"{root} 已存在且不是 Eden 管理的 git 检出（缺少 .git）。"
            "请先把它移走或改名，再重试安装。"
        )

    root.parent.mkdir(parents=True, exist_ok=True)
    repo_candidates = [
        HARNESS_REPO,
        "https://ghfast.top/https://github.com/deepseek-ai/deepseek-harness.git",
        "https://ghproxy.net/https://github.com/deepseek-ai/deepseek-harness.git",
    ]
    last_output = ""
    for repo_url in repo_candidates:
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
        code, output = await _run(
            [
                "git", "-c", "advice.detachedHead=false", "clone", "--depth", "1",
                "--branch", HARNESS_TAG, repo_url, str(root),
            ],
            env=env,
            timeout=GIT_TIMEOUT,
        )
        if code == 0:
            return True, ""
        last_output = output
        print(f"[DeepSeekHarness] git clone failed from {repo_url}: {output}", flush=True)

    return False, _failure("克隆 DeepSeek Harness 源码", last_output)


DEEPSEEK_HARNESS_DOWNLOAD_URL = "https://www.deepseek.com/harness/"


async def install(progress_cb: Optional[Callable] = None) -> Tuple[bool, str]:
    """Deprecated source-checkout installer replaced by official desktop bundle download."""
    msg = (
        "DeepSeek Harness 已统一使用官方桌面安装包，不再从 GitHub 拉取源码构建。"
        f"请前往官网下载安装：{DEEPSEEK_HARNESS_DOWNLOAD_URL}"
    )
    await _notify(progress_cb, 0, msg)
    return False, msg


async def _legacy_source_install(progress_cb: Optional[Callable] = None) -> Tuple[bool, str]:
    """Retained only as an unreferenced helper for historical checkout tests."""
    await _notify(progress_cb, 3, "正在检查安装环境...")

    if shutil.which("git") is None:
        return False, "缺少 git，macOS 可运行 xcode-select --install 后重试。"

    payload = payload_root()
    if payload is None:
        return False, "Eden 安装包内缺少 DeepSeek Harness 插件资源，请重新安装完整的 Eden。"

    node_binary, node_error = await _resolve_node(progress_cb)
    if not node_binary:
        return False, node_error or "未找到兼容的 Node.js 运行时"

    env = _install_env(node_binary)
    root = install_root()

    pnpm_argv = _pnpm_argv(node_binary, [])
    if pnpm_argv is None:
        return False, "未找到可用的 npm/npx，无法安装依赖。请先安装 Node.js 后重试。"

    await _notify(progress_cb, 32, "正在获取 DeepSeek Harness 源码（固定版本）...")
    ok, message = await _sync_checkout(root, env)
    if not ok:
        return False, message

    is_v2 = (root / "apps" / "cli").is_dir()
    if not is_v2:
        await _notify(progress_cb, 45, "正在植入 Eden Channel 插件...")
        try:
            stage_payload(root, payload)
        except Exception as err:
            return False, f"Eden Channel 插件植入失败（上游结构可能已变化）：{err}"

    await _notify(progress_cb, 55, "正在安装依赖（首次约 5-10 分钟，请保持 Eden 开启）...")
    code, output = await _run(
        # --ignore-scripts: the root postinstall wires up lefthook git hooks,
        # which a user's machine has no reason to gain. Dependency build scripts
        # were already skipped by pnpm's default allowlist policy.
        [*pnpm_argv, "install", "--no-frozen-lockfile", "--ignore-scripts"],
        cwd=root,
        env=env,
        timeout=PNPM_TIMEOUT,
    )
    if code == 124:
        return False, "依赖安装超时（超过 30 分钟），请检查网络后重试。"
    if code != 0:
        return False, _failure("依赖安装", output)

    if not is_v2:
        await _notify(progress_cb, 85, "正在构建 Eden Channel 插件...")
        code, output = await _run(
            [*pnpm_argv, "--filter", PLUGIN_NAME, "run", "build"],
            cwd=root,
            env=env,
            timeout=BUILD_TIMEOUT,
        )
        if code == 124:
            return False, "插件构建超时（超过 30 分钟）。"
        if code != 0:
            return False, _failure("插件构建", output)
    else:
        await _notify(progress_cb, 85, "正在就绪 DeepSeek Harness 原生运行时...")

    await _notify(progress_cb, 95, "正在验证安装结果...")
    from ahub.builtin_agents import _resolve_deepseek_harness_root

    if _resolve_deepseek_harness_root() is None:
        return False, "安装完成但未通过校验（缺少 CLI 入口或 tsx），请重试或反馈日志。"

    return True, "DeepSeek Harness 安装成功"
