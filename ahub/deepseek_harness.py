"""DeepSeek Harness session-mode policy shared by Eden WebSocket handlers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional


AGENT_ID = "deepseek-harness@local"
METADATA_KEY = "deepseekHarness"
DEFAULT_PRESET = "standard"
PRESETS = frozenset({"standard", "code", "minimal", "cordis"})
UI_MODES = frozenset({"workspace", "native"})


def has_agent(member_ids: list[str]) -> bool:
    """Return whether a room contains the native DeepSeek Harness agent."""
    return AGENT_ID in member_ids


def normalize(value: Any) -> Optional[dict[str, Any]]:
    """Validate the persisted, room-scoped Harness configuration."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("DeepSeek Harness mode must be an object")
    preset = value.get("preset", DEFAULT_PRESET)
    if not isinstance(preset, str) or preset not in PRESETS:
        allowed = ", ".join(sorted(PRESETS))
        raise ValueError(f"Unsupported DeepSeek Harness mode. Choose one of: {allowed}")
    configured = {"preset": preset}
    profile_id = value.get("profileId")
    profile_revision = value.get("profileRevision")
    if profile_id is not None or profile_revision is not None:
        if not isinstance(profile_id, str) or not profile_id.strip():
            raise ValueError("DeepSeek Harness Profile ID must be a non-empty string")
        if (
            not isinstance(profile_revision, int)
            or isinstance(profile_revision, bool)
            or profile_revision < 1
        ):
            raise ValueError("DeepSeek Harness Profile revision must be a positive integer")
        configured["profileId"] = profile_id.strip()
        configured["profileRevision"] = profile_revision
    if "uiMode" in value:
        ui_mode = value["uiMode"]
        if not isinstance(ui_mode, str) or ui_mode not in UI_MODES:
            allowed = ", ".join(sorted(UI_MODES))
            raise ValueError(f"Unsupported DeepSeek Harness UI mode. Choose one of: {allowed}")
        configured["uiMode"] = ui_mode
    if "nativeUi" in value:
        native_ui = value["nativeUi"]
        if not isinstance(native_ui, bool):
            raise ValueError("DeepSeek Harness native UI setting must be true or false")
        configured["nativeUi"] = native_ui
    if "surfacePluginId" in value:
        surface_plugin_id = value["surfacePluginId"]
        if surface_plugin_id is None:
            pass
        elif (
            not isinstance(surface_plugin_id, str)
            or not surface_plugin_id.strip()
            or len(surface_plugin_id) > 128
        ):
            raise ValueError("DeepSeek Harness surface plugin ID must be a non-empty string")
        else:
            configured["surfacePluginId"] = surface_plugin_id.strip()
    return configured


def configured(value: Any) -> dict[str, Any]:
    """Return the effective Harness configuration with the default filled in."""
    return normalize(value) or {"preset": DEFAULT_PRESET}


def has_substantive_history(room: Any) -> bool:
    """Mode changes are unsafe after either side has started a chat turn."""
    for message in getattr(room, "history", []) or []:
        if getattr(message, "type", "chat") != "chat":
            continue
        sender_id = getattr(message, "sender_id", "")
        if sender_id and sender_id != "ws-bridge":
            return True
    return False


async def ensure_deepseek_harness_running(hub: Any, timeout: float = 8.0) -> tuple[bool, Optional[str]]:
    """Ensure DeepSeek Harness agent process is running and connected to the gateway.

    If the local process is not running, attempts to automatically launch it.
    Returns (True, None) on success or (False, failure_reason) on failure.
    """
    import asyncio
    import time
    from ahub.process_manager import process_manager
    from ahub.builtin_agents import _get_deepseek_harness_config
    from ahub.deepseek_harness_runtime import resolve_dsh_cli_resolution
    from ahub.agent_factory import build_agent

    gateway = getattr(hub, "gateway", None)
    if gateway and gateway.has_live_connection(AGENT_ID):
        return True, None

    if not resolve_dsh_cli_resolution().found:
        return (
            False,
            "未在本机检测到 DeepSeek Harness 客户端，请先前往官网下载安装：https://www.deepseek.com/harness/",
        )

    fresh_config = _get_deepseek_harness_config()

    mp = process_manager._managed.get(AGENT_ID)
    if mp:
        runtime = getattr(mp.agent, "runtime", None)
        proc = getattr(runtime, "_process", None)
        is_alive = proc is not None and proc.returncode is None

        if fresh_config.get("command") and getattr(mp.agent, "command", None) != fresh_config["command"]:
            mp.agent.command = fresh_config["command"]
            if hasattr(runtime, "command"):
                runtime.command = fresh_config["command"]
        if fresh_config.get("env"):
            mp.agent.env = fresh_config["env"]
            if hasattr(runtime, "env"):
                runtime.env = fresh_config["env"]

        if not is_alive:
            print(f"[DeepSeek Harness] Auto-starting stopped managed process for {AGENT_ID}...", flush=True)
            started = await process_manager.start_agent(AGENT_ID)
            if not started:
                return False, "进程管理器尝试自动拉起 DeepSeek Harness 子进程失败"
    else:
        try:
            agent = build_agent("socket", fresh_config)
            if not agent:
                return False, "构建 DeepSeek Harness 适配器失败"
            process_manager.register(agent)
            print(f"[DeepSeek Harness] Registered and auto-starting {AGENT_ID}...", flush=True)
            started = await process_manager.start_agent(AGENT_ID)
            if not started:
                return False, "启动 DeepSeek Harness 本地进程失败"
        except Exception as e:
            return False, f"初始化并启动 DeepSeek Harness 失败: {e}"

    start_time = time.monotonic()
    while time.monotonic() - start_time < timeout:
        if gateway and gateway.has_live_connection(AGENT_ID):
            return True, None

        mp = process_manager._managed.get(AGENT_ID)
        if mp:
            runtime = getattr(mp.agent, "runtime", None)
            proc = getattr(runtime, "_process", None)
            if proc and proc.returncode is not None and proc.returncode != 0:
                return False, f"DeepSeek Harness 本地进程异常退出 (退出码: {proc.returncode})"
        await asyncio.sleep(0.3)

    return False, f"等待 DeepSeek Harness 服务握手超时 (在 {int(timeout)} 秒内未建立 WebSocket 连接)"


class HarnessWebUiProcessManager:
    """Manages the lifecycle of the standalone DeepSeek Harness Web UI process (port 3080)."""

    _process: Optional[asyncio.subprocess.Process] = None
    _port: int = 3080
    _authenticated_url: Optional[str] = None
    _lock: Optional[asyncio.Lock] = None

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        if cls._lock is None:
            import asyncio
            cls._lock = asyncio.Lock()
        return cls._lock

    @classmethod
    async def is_port_open(cls, host: str = "127.0.0.1", port: Optional[int] = None, timeout: float = 1.0) -> bool:
        import asyncio
        target_port = port or cls._port
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(host, target_port),
                timeout=timeout,
            )
            writer.close()
            await writer.wait_closed()
            return True
        except Exception:
            return False

    @classmethod
    async def get_status(cls) -> dict[str, Any]:
        alive = await cls.is_port_open()
        return {
            "running": alive,
            "port": cls._port,
            "url": cls._authenticated_url or f"http://127.0.0.1:{cls._port}",
        }

    @classmethod
    def _kill_port_occupants(cls, port: int = 3080):
        import os
        import subprocess
        try:
            out = subprocess.check_output(["lsof", "-ti", f":{port}"], text=True).strip()
            if out:
                for pid_str in out.split():
                    if pid_str.isdigit():
                        pid = int(pid_str)
                        if pid != os.getpid():
                            try:
                                os.kill(pid, 9)
                            except ProcessLookupError:
                                pass
        except Exception:
            pass

    @classmethod
    async def start(cls, timeout: float = 20.0) -> tuple[bool, Optional[str]]:
        import asyncio
        import re
        import time
        from ahub.deepseek_harness_runtime import build_dsh_web_launch, resolve_dsh_cli_resolution
        from ahub.env_utils import get_clean_subprocess_env
        from ahub.workspace import get_default_workspace_dir

        async with cls._get_lock():
            if await cls.is_port_open():
                if cls._authenticated_url:
                    print(f"[HarnessWebUI] start() called and port {cls._port} is open with valid auth URL.", flush=True)
                    return True, None
                print(f"[HarnessWebUI] Port {cls._port} open but missing auth URL; clearing stale process...", flush=True)
                cls._kill_port_occupants(cls._port)
                await asyncio.sleep(0.5)

            cls._authenticated_url = None
            dsh_res = resolve_dsh_cli_resolution()
            if not dsh_res.found:
                print("[HarnessWebUI] start() failed: DeepSeek Harness desktop app/CLI not found.", flush=True)
                return False, "未在本机检测到 DeepSeek Harness 客户端，请先前往官网下载安装：https://www.deepseek.com/harness/"

            launch = build_dsh_web_launch(
                port=cls._port,
                host="127.0.0.1",
                trusted_hosts=("127.0.0.1:8000", "127.0.0.1:3100", "localhost:8000", "localhost:3100"),
                configured_path=dsh_res.path,
            )
            cmd = list(launch.command)
            cwd = get_default_workspace_dir()
            env = get_clean_subprocess_env(launch.env)

            try:
                cls._process = await asyncio.create_subprocess_exec(
                    *cmd,
                    cwd=cwd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env,
                )
            except Exception as e:
                print(f"[HarnessWebUI] start() failed to spawn process: {e}", flush=True)
                return False, f"启动 Web UI 进程失败: {e}"

            async def _read_stream(stream):
                try:
                    while stream:
                        line = await stream.readline()
                        if not line:
                            break
                        decoded = line.decode("utf-8", "ignore").strip()
                        if "token=" in decoded:
                            m = re.search(r"(https?://[^\s]+token=[^\s]+)", decoded)
                            if m:
                                cls._authenticated_url = m.group(1)
                                print(f"[HarnessWebUI] Captured auth URL: {cls._authenticated_url}", flush=True)
                except Exception:
                    pass

            if cls._process.stdout:
                asyncio.create_task(_read_stream(cls._process.stdout))
            if cls._process.stderr:
                asyncio.create_task(_read_stream(cls._process.stderr))

            print(f"[HarnessWebUI] Spawned Web UI process (pid={cls._process.pid}) in {cwd}, waiting for port {cls._port}...", flush=True)
            start_time = time.monotonic()
            while time.monotonic() - start_time < timeout:
                if cls._process and cls._process.returncode is not None:
                    returncode = cls._process.returncode
                    _, err = await cls._process.communicate()
                    err_msg = err.decode("utf-8", "ignore").strip()
                    cls._process = None
                    print(f"[HarnessWebUI] Process exited early (code {returncode}): {err_msg}", flush=True)
                    return False, f"Web UI 进程退出 (退出码 {returncode}): {err_msg}"
                if await cls.is_port_open():
                    print(f"[HarnessWebUI] Port {cls._port} is open; Web UI ready after {time.monotonic() - start_time:.1f}s.", flush=True)
                    for _ in range(10):
                        if cls._authenticated_url:
                            break
                        await asyncio.sleep(0.2)
                    return True, None
                await asyncio.sleep(0.4)

            print(f"[HarnessWebUI] Timed out after {int(timeout)}s waiting for port {cls._port}; killing process.", flush=True)
            return False, f"启动 Web UI 超时 ({int(timeout)} 秒内端口 {cls._port} 未就绪)"

    @classmethod
    async def stop(cls) -> bool:
        import asyncio
        async with cls._get_lock():
            if cls._process and cls._process.returncode is None:
                print(f"[HarnessWebUI] stop() terminating process (pid={cls._process.pid}).", flush=True)
                try:
                    cls._process.terminate()
                    await asyncio.wait_for(cls._process.wait(), timeout=3.0)
                except Exception:
                    print("[HarnessWebUI] Graceful terminate timed out; killing process.", flush=True)
                    cls._process.kill()
            else:
                print("[HarnessWebUI] stop() called with no running process.", flush=True)
            cls._process = None
            return True


