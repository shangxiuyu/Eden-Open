"""Standalone Node.js Runtime Provisioner for Eden.

Automatically provisions an isolated, zero-privilege (no sudo required)
Node.js LTS runtime under ~/.eden/runtime/node for users without a system
Node.js/npm installation. Enables one-click installation of npm-based CLIs
(Claude Code, Codex, etc.) without interrupting the user.
"""

from __future__ import annotations

import asyncio
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

NODE_VERSION = "v22.22.0"

_DOWNLOAD_URLS = [
    # Primary: Fast domestic CDN mirror (Alibaba / npmmirror)
    f"https://npmmirror.com/mirrors/node/{NODE_VERSION}/node-{NODE_VERSION}-{{target}}.tar.gz",
    # Secondary: Fast domestic cloud mirror (Huawei Cloud)
    f"https://repo.huaweicloud.com/nodejs/{NODE_VERSION}/node-{NODE_VERSION}-{{target}}.tar.gz",
    # Fallback: Official Node.js release (Overseas / with proxy)
    f"https://nodejs.org/dist/{NODE_VERSION}/node-{NODE_VERSION}-{{target}}.tar.gz",
]

_provision_lock = asyncio.Lock()


def get_eden_node_dir() -> Path:
    """Return the base directory for Eden's managed Node.js runtime."""
    return Path.home() / ".eden" / "runtime" / "node"


def get_eden_node_bin_dir() -> Path:
    """Return the bin directory containing node, npm, npx binaries."""
    return get_eden_node_dir() / "bin"


EDEN_NODE_ROOT = get_eden_node_dir()
EDEN_NODE_BIN = get_eden_node_bin_dir()


def _resolve_target_platform() -> Optional[str]:
    """Resolve the Node.js distribution target string for current OS and arch."""
    system = platform.system().lower()
    machine = platform.machine().lower()

    if system == "darwin":
        if machine in ("arm64", "aarch64"):
            return "darwin-arm64"
        elif machine in ("x86_64", "amd64"):
            return "darwin-x64"
    elif system == "linux":
        if machine in ("arm64", "aarch64"):
            return "linux-arm64"
        elif machine in ("x86_64", "amd64"):
            return "linux-x64"

    return None


def is_eden_node_installed() -> bool:
    """Check if Eden's managed Node.js runtime is installed and runnable."""
    bin_dir = get_eden_node_bin_dir()
    node_bin = bin_dir / "node"
    npm_bin = bin_dir / "npm"
    return node_bin.is_file() and os.access(node_bin, os.X_OK) and npm_bin.exists()


def node_version_of(node_binary: Path) -> Optional[Tuple[int, int, int]]:
    """Read `node --version` as a comparable tuple, or None when unusable."""
    if not node_binary.is_file():
        return None
    try:
        raw = subprocess.run(
            [str(node_binary), "--version"], capture_output=True, text=True, timeout=25
        ).stdout
    except Exception:
        return None
    match = re.match(r"v(\d+)\.(\d+)\.(\d+)", raw.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _node_is_at_least(node_binary: Path, minimum_version: Tuple[int, int, int]) -> bool:
    version = node_version_of(node_binary)
    return version is not None and version >= minimum_version


import ssl
import time

def find_system_npm() -> Optional[str]:
    """Check if npm already exists on system PATH or known GUI safe paths."""
    from .cli_resolver import gui_safe_path

    # First check managed node bin
    managed_npm = get_eden_node_bin_dir() / "npm"
    managed_node = get_eden_node_bin_dir() / "node"
    if managed_npm.exists() and node_version_of(managed_node) is not None:
        return str(managed_npm)

    candidate = shutil.which("npm", path=gui_safe_path())
    if candidate:
        # Verify candidate's companion node is actually runnable and not broken/killed
        candidate_node = Path(candidate).parent / "node"
        if not candidate_node.is_file():
            system_node = shutil.which("node", path=gui_safe_path())
            candidate_node = Path(system_node) if system_node else candidate_node
        if node_version_of(candidate_node) is not None:
            return candidate
        else:
            print(
                f"[NodeProvisioner] Detected npm at {candidate}, but companion node "
                f"({candidate_node}) is broken/unrunnable; bypassing system runtime.",
                flush=True,
            )

    return None


def _download_via_curl(url: str, dest_file: Path, is_domestic: bool, progress_cb=None) -> bool:
    """Download tarball using system native curl with robust timeouts and proxy bypass."""
    curl_bin = shutil.which("curl")
    if not curl_bin:
        return False

    cmd = [
        curl_bin,
        "-fL",
        "--connect-timeout", "15",
        "--max-time", "360",
        "--retry", "2",
        "--retry-delay", "1",
    ]
    if is_domestic:
        # Bypass stale local VPN proxies for fast direct domestic CDN download
        cmd.extend(["--noproxy", "*"])
    cmd.extend(["-o", str(dest_file), url])

    try:
        if progress_cb:
            progress_cb("downloading", 20, 0, 0)
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        # Monitor file size while downloading to report progress
        while proc.poll() is None:
            time.sleep(0.5)
            if dest_file.exists():
                curr_size = dest_file.stat().st_size
                # Node tarball is approx 50MB
                pct = min(98, max(5, int(curr_size * 100 / (50 * 1024 * 1024))))
                if progress_cb:
                    progress_cb("downloading", pct, curr_size, 50 * 1024 * 1024)

        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.returncode == 0 and dest_file.exists() and dest_file.stat().st_size > 10 * 1024 * 1024:
            if progress_cb:
                progress_cb("downloading", 100, dest_file.stat().st_size, dest_file.stat().st_size)
            return True
        print(f"[NodeProvisioner] curl exit={proc.returncode}, stderr={stderr.strip()}", flush=True)
    except Exception as e:
        print(f"[NodeProvisioner] curl invocation failed: {e}", flush=True)
    return False


def _download_via_urllib(url: str, dest_file: Path, is_domestic: bool, progress_cb=None) -> bool:
    """Fallback download via urllib with robust SSL context and proxy handling."""
    handlers = []
    if is_domestic:
        # Avoid stale local VPN proxies
        handlers.append(urllib.request.ProxyHandler({}))

    try:
        ctx = ssl.create_default_context()
    except Exception:
        ctx = None

    if ctx:
        handlers.append(urllib.request.HTTPSHandler(context=ctx))

    opener = urllib.request.build_opener(*handlers) if handlers else urllib.request.build_opener()
    req = urllib.request.Request(url, headers={"User-Agent": "Eden-Runtime-Provisioner/1.0"})

    with opener.open(req, timeout=120) as resp, open(dest_file, "wb") as out:
        content_len_header = resp.headers.get("Content-Length")
        total_size = int(content_len_header) if content_len_header and content_len_header.isdigit() else 0
        downloaded = 0
        chunk_size = 1024 * 128  # 128KB chunks
        while True:
            chunk = resp.read(chunk_size)
            if not chunk:
                break
            out.write(chunk)
            downloaded += len(chunk)
            if progress_cb and total_size > 0:
                pct = min(100, int(downloaded * 100 / total_size))
                progress_cb("downloading", pct, downloaded, total_size)
    return dest_file.exists() and dest_file.stat().st_size > 10 * 1024 * 1024


def _download_and_extract_sync(target: str, dest_dir: Path, progress_cb=None) -> None:
    """Download the standalone tarball and extract it into dest_dir."""
    dest_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="eden_node_install_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        tarball_path = tmp_path / f"node-{NODE_VERSION}-{target}.tar.gz"

        download_success = False
        errors = []

        for url_template in _DOWNLOAD_URLS:
            url = url_template.format(target=target)
            is_domestic = "npmmirror.com" in url or "huaweicloud.com" in url
            print(f"[NodeProvisioner] Downloading standalone Node.js from {url}...", flush=True)

            # Try native curl first (handles SSL & redirects reliably on macOS)
            if _download_via_curl(url, tarball_path, is_domestic, progress_cb):
                download_success = True
                print(f"[NodeProvisioner] Successfully downloaded Node.js via curl from {url}", flush=True)
                break

            # Fallback to urllib
            try:
                if _download_via_urllib(url, tarball_path, is_domestic, progress_cb):
                    download_success = True
                    print(f"[NodeProvisioner] Successfully downloaded Node.js via urllib from {url}", flush=True)
                    break
            except Exception as e:
                print(f"[NodeProvisioner] Download failed from {url}: {e}", flush=True)
                errors.append(f"{url} ({e})")

        if not download_success:
            err_summary = "; ".join(errors) or "所有可用镜像下载均未成功"
            raise RuntimeError(f"无法下载 Node.js 绿色安装包：{err_summary}")

        if progress_cb:
            progress_cb("extracting", 100, 0, 0)

        # Extract tarball into temporary folder
        extract_tmp = tmp_path / "extracted"
        extract_tmp.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tarball_path, "r:gz") as tar:
            tar.extractall(extract_tmp)

        # The extracted archive typically contains a single root directory like node-v22.14.0-darwin-arm64
        subdirs = [p for p in extract_tmp.iterdir() if p.is_dir()]
        source_root = subdirs[0] if subdirs else extract_tmp

        # Copy contents into destination directory
        for item in source_root.iterdir():
            target_path = dest_dir / item.name
            if target_path.exists():
                if target_path.is_dir():
                    shutil.rmtree(target_path, ignore_errors=True)
                else:
                    target_path.unlink(missing_ok=True)
            if item.is_dir():
                shutil.copytree(item, target_path, symlinks=True)
            else:
                shutil.copy2(item, target_path, follow_symlinks=False)

        # Ensure executable permissions and correct symlinks on bin directory
        bin_dir = dest_dir / "bin"
        if bin_dir.is_dir():
            npm_cli = dest_dir / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"
            npx_cli = dest_dir / "lib" / "node_modules" / "npm" / "bin" / "npx-cli.js"
            npm_bin = bin_dir / "npm"
            npx_bin = bin_dir / "npx"
            if npm_cli.is_file():
                try:
                    if npm_bin.exists() or npm_bin.is_symlink():
                        npm_bin.unlink(missing_ok=True)
                    npm_bin.symlink_to("../lib/node_modules/npm/bin/npm-cli.js")
                except OSError:
                    pass
            if npx_cli.is_file():
                try:
                    if npx_bin.exists() or npx_bin.is_symlink():
                        npx_bin.unlink(missing_ok=True)
                    npx_bin.symlink_to("../lib/node_modules/npm/bin/npx-cli.js")
                except OSError:
                    pass

            for binary in bin_dir.iterdir():
                try:
                    binary.chmod(binary.stat().st_mode | 0o755)
                except OSError:
                    pass


async def ensure_node_runtime(
    progress_cb=None, minimum_version: Optional[Tuple[int, int, int]] = None
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Ensure a usable Node.js and npm are available.

    Returns (True, bin_dir, None) with the bin dir to put on PATH — Eden's managed
    runtime when it exists, otherwise whatever the system provides — or
    (False, None, error_message).

    Passing `minimum_version` raises the bar: a runtime below it does not count as
    available, and Eden's own runtime is provisioned instead. That also upgrades a
    managed copy that is already present but too old, since the download extracts
    over the existing tree.
    """
    existing_npm = find_system_npm()
    if existing_npm and (
        minimum_version is None
        or _node_is_at_least(Path(existing_npm).parent / "node", minimum_version)
    ):
        bin_dir = str(Path(existing_npm).parent)
        return True, bin_dir, None

    target = _resolve_target_platform()
    if not target:
        return False, None, f"暂不支持在当前平台 ({platform.system()} {platform.machine()}) 自动部署 Node.js"

    async with _provision_lock:
        # Double check after acquiring lock
        if is_eden_node_installed() and (
            minimum_version is None
            or _node_is_at_least(get_eden_node_bin_dir() / "node", minimum_version)
        ):
            return True, str(get_eden_node_bin_dir()), None

        dest_dir = get_eden_node_dir()
        try:
            print(f"[NodeProvisioner] Provisioning standalone Node.js {NODE_VERSION} into {dest_dir}...", flush=True)
            await asyncio.to_thread(_download_and_extract_sync, target, dest_dir, progress_cb)
            if is_eden_node_installed() and (
                minimum_version is None
                or _node_is_at_least(get_eden_node_bin_dir() / "node", minimum_version)
            ):
                print("[NodeProvisioner] Standalone Node.js runtime successfully ready!", flush=True)
                return True, str(get_eden_node_bin_dir()), None
            else:
                return False, None, "Node.js 解压完成但未检测到有效可执行二进制文件"
        except Exception as err:
            print(f"[NodeProvisioner] Failed to provision Node.js: {err}", flush=True)
            return False, None, f"自动部署 Node.js 失败: {err}"
