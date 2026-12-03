"""Backend runtime for full-stack mini-programs.

Phase 1 of turning AHub mini-programs from "in-session front-end widgets" into
"deployable, runnable apps". A mini-program may declare a backend in app.json:

    "backend": {
      "command": "python3 server.py",   // string or argv array
      "healthPath": "/health"             // optional readiness probe
    }

When started, AHub allocates a free port, spawns the backend as a managed
subprocess (PORT injected via env), waits for readiness, and the app is reached
through the reverse proxy at /mp-api/<app_id>/*. Pure front-end mini-programs
(no "backend" field) are unaffected — start() is a no-op for them.

NOTE (security): this spawns the user's process with full host privileges. That
is acceptable for the current single-user desktop form, but a real sandbox
(container / nsjail / per-tenant isolation) is a hard prerequisite before the
multi-tenant SaaS line. See the SaaS roadmap.
"""
import asyncio
import collections
import os
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import secrets
import uuid
from typing import Any, Dict, Optional

from ahub.security import CapabilityDenied, require_capability


def _reserve_port() -> tuple[int, socket.socket]:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1], s
    except Exception:
        s.close()
        raise


def _free_port() -> int:
    """Compatibility helper for callers that only need a port number."""
    port, reservation = _reserve_port()
    reservation.close()
    return port


def _resolve_python_executable(name: str) -> str:
    """Resolve python/python3 robustly for GUI-launched desktop environments."""
    found = shutil.which(name)
    if found:
        return found
    if sys.executable and os.path.exists(sys.executable):
        return sys.executable
    for candidate in ("/usr/bin/python3", "/opt/homebrew/bin/python3", "/usr/local/bin/python3"):
        if os.path.exists(candidate):
            return candidate
    return name


def _normalize_argv(command) -> list:
    argv = shlex.split(command) if isinstance(command, str) else list(command)
    if argv and os.path.basename(str(argv[0])) in ("python", "python3"):
        argv[0] = _resolve_python_executable(str(argv[0]))
    return argv


class BackendInstance:
    def __init__(
        self,
        app_id: str,
        port: int,
        process: Optional["subprocess.Popen"],
        *,
        data_dir: Optional[str] = None,
        request_token: Optional[str] = None,
    ):
        self.app_id = app_id
        self.port = port
        self.process = process
        self.instance_id = uuid.uuid4().hex
        self.data_dir = data_dir
        self.request_token = request_token
        self.started_at = time.time()
        self.status = "starting"  # starting | running | stopped | error
        self.error: Optional[str] = None
        self.logs = collections.deque(maxlen=500)  # captured stdout/stderr lines
        self._reader: Optional[threading.Thread] = None
        if process and process.stdout:
            self._reader = threading.Thread(target=self._drain, daemon=True)
            self._reader.start()

    def _drain(self):
        # Continuously read the child's output so its pipe never fills up (which
        # would otherwise block the child), keeping the last N lines for the UI.
        try:
            for raw in iter(self.process.stdout.readline, b""):
                self.logs.append(raw.decode("utf-8", "replace").rstrip("\n"))
        except Exception:
            pass

    def alive(self) -> bool:
        return bool(self.process and self.process.poll() is None)


class MiniProgramRuntime:
    def __init__(
        self,
        startup_timeout: float = 8.0,
        *,
        data_root: Optional[str] = None,
    ):
        self.instances: Dict[str, BackendInstance] = {}
        self._lock = asyncio.Lock()
        self._startup_tasks: Dict[str, asyncio.Task] = {}
        self.startup_timeout = startup_timeout
        self.data_root = os.path.abspath(data_root) if data_root else None

    def is_running(self, app_id: str) -> bool:
        inst = self.instances.get(app_id)
        return bool(inst and inst.status == "running" and inst.alive())

    def port_for(self, app_id: str) -> Optional[int]:
        inst = self.instances.get(app_id)
        return inst.port if inst and inst.status == "running" and inst.alive() else None

    def request_headers(self, app_id: str) -> Dict[str, str]:
        """Credentials AHub must attach when it talks to its managed backend."""
        inst = self.instances.get(app_id)
        if not inst or not inst.request_token or not inst.alive():
            return {}
        return {"X-AHub-MiniProgram-Token": inst.request_token}

    def logs(self, app_id: str, tail: int = 200) -> list:
        inst = self.instances.get(app_id)
        if not inst:
            return []
        return list(inst.logs)[-tail:]

    def status(self, app_id: str) -> Dict[str, Any]:
        inst = self.instances.get(app_id)
        if not inst:
            return {"appId": app_id, "status": "stopped", "port": None}
        alive = inst.alive()
        if not alive and inst.status in ("starting", "running"):
            inst.status = "error"
            inst.error = inst.error or self._exit_error(inst)
        return {
            "appId": app_id,
            "status": inst.status,
            "port": inst.port if alive and inst.status == "running" else None,
            "instanceId": inst.instance_id,
            "dataDir": inst.data_dir,
            "startedAt": int(inst.started_at * 1000),
            "error": inst.error,
        }

    @staticmethod
    def _exit_error(inst: BackendInstance) -> str:
        tail = " / ".join(list(inst.logs)[-5:])
        detail = f" 末尾日志: {tail}" if tail else ""
        return f"后端进程启动后退出，请检查 command。{detail}"

    def _record_launch_error(self, app_id: str, message: str) -> Dict[str, Any]:
        inst = BackendInstance(app_id, 0, None)
        inst.status = "error"
        inst.error = message
        self.instances[app_id] = inst
        return self.status(app_id)

    def _forget_startup_task(self, app_id: str, task: asyncio.Task) -> None:
        if self._startup_tasks.get(app_id) is task:
            self._startup_tasks.pop(app_id, None)

    async def start(self, app) -> Dict[str, Any]:
        """Start the backend for `app` (a MiniProgram). No-op for pure front-end apps."""
        from ahub.mini_program_manager import validate_backend_definition

        backend = getattr(app, "backend", None)
        if isinstance(backend, dict) and backend.get("command"):
            try:
                # This must stay directly adjacent to process creation. Route-level
                # checks are useful UX, but persisted manifests and in-process tool
                # callers can bypass routes entirely.
                require_capability("mini_program_backend")
            except CapabilityDenied:
                return self._record_launch_error(
                    app.id, "Hosted mode does not permit mini-program backend execution."
                )
        if not isinstance(backend, dict):
            return self._record_launch_error(
                app.id, "后端配置无效：" + "；".join(validate_backend_definition(backend))
            )
        backend_errors = validate_backend_definition(backend)
        if backend_errors:
            return self._record_launch_error(app.id, "后端配置无效：" + "；".join(backend_errors))

        command = backend.get("command")
        if not command:
            return {"appId": app.id, "status": "static", "port": None,
                    "message": "该小程序是纯前端，无需启动后端。"}

        startup_task = None
        async with self._lock:
            if self.is_running(app.id):
                return self.status(app.id)

            existing = self.instances.get(app.id)
            existing_task = self._startup_tasks.get(app.id)
            if (existing and existing.status == "starting" and existing.alive()
                    and existing_task and not existing_task.done()):
                startup_task = existing_task
            else:
                # Reserve a port while validating and preparing the launch;
                # release it only immediately before Popen so the allocation
                # to child-bind race is reduced to the unavoidable handoff.
                try:
                    argv = _normalize_argv(command)
                except (TypeError, ValueError) as e:
                    return self._record_launch_error(app.id, f"backend.command 无法解析：{e}")
                try:
                    port, reservation = _reserve_port()
                except OSError as e:
                    return self._record_launch_error(app.id, f"后端端口分配失败：{e}")
                env = dict(os.environ)
                app_data_dir = None
                if self.data_root:
                    app_data_dir = os.path.join(self.data_root, os.path.basename(app.id))
                    try:
                        os.makedirs(app_data_dir, exist_ok=True)
                    except OSError as e:
                        reservation.close()
                        return self._record_launch_error(app.id, f"后端数据目录创建失败：{e}")

                request_token = secrets.token_urlsafe(32)
                env["PORT"] = str(port)
                env["MP_APP_ID"] = app.id
                env["AHUB_MP_RUNTIME_TOKEN"] = request_token
                if app_data_dir:
                    env["AHUB_MP_DATA_DIR"] = app_data_dir
                    env["AHUB_MP_LEGACY_DATA_DIR"] = getattr(
                        app, "legacy_data_dir", None
                    ) or os.path.join(app.path, "data")
                # Expose the platform's default LLM to the mini-program backend so a
                # self-contained app (e.g. reading-companion's co-reading chat) can
                # produce model replies without shelling out to a CLI. Neutral
                # AHUB_LLM_* binding; empty if no default config exists.
                try:
                    from ahub.llm_config import get_llm_config_manager
                    _cfg = get_llm_config_manager().get_config(None)
                    if _cfg and getattr(_cfg, "api_key", None):
                        env["AHUB_LLM_PROVIDER"] = (_cfg.provider or "openai").lower()
                        env["AHUB_LLM_API_KEY"] = _cfg.api_key
                        env["AHUB_LLM_BASE_URL"] = _cfg.base_url or ""
                        env["AHUB_LLM_MODEL"] = _cfg.model or ""
                except Exception:
                    pass
                # A mini-program can wrap an existing local app by pointing cwd at
                # its real directory, keeping the source outside mini_programs.
                run_cwd = backend.get("cwd") or app.path
                # The child process owns the PORT contract and cannot inherit
                # this Python-only reservation, so release it at the last
                # possible moment before the bind performed by Popen's child.
                reservation.close()
                reservation = None
                try:
                    proc = subprocess.Popen(
                        argv,
                        cwd=run_cwd,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                    )
                except Exception as e:
                    return self._record_launch_error(app.id, f"后端进程启动失败：{e}")
                finally:
                    if reservation is not None:
                        reservation.close()

                inst = BackendInstance(
                    app.id,
                    port,
                    proc,
                    data_dir=app_data_dir,
                    request_token=request_token,
                )
                self.instances[app.id] = inst
                startup_task = asyncio.create_task(
                    self._finish_startup(inst, backend.get("healthPath")))
                self._startup_tasks[app.id] = startup_task
                startup_task.add_done_callback(
                    lambda task, app_id=app.id: self._forget_startup_task(app_id, task))

        # Shield the shared task so one disconnected caller cannot cancel startup
        # for every other caller waiting on the same application.
        return await asyncio.shield(startup_task)

    async def _finish_startup(self, inst: BackendInstance,
                              health_path: Optional[str]) -> Dict[str, Any]:
        ready = await self._await_ready(inst, health_path, self.startup_timeout)
        current = self.instances.get(inst.app_id)
        if current is not inst:
            return self.status(inst.app_id)
        if inst.status == "stopped":
            return self.status(inst.app_id)
        if ready and inst.alive():
            inst.status = "running"
            inst.error = None
            return self.status(inst.app_id)
        if not inst.alive():
            inst.status = "error"
            inst.error = inst.error or self._exit_error(inst)
            return self.status(inst.app_id)

        await self._terminate_instance(inst)
        inst.status = "error"
        inst.error = (
            f"后端进程在 {self.startup_timeout:g} 秒内未通过就绪检查 "
            f"'{health_path or '/'}'，已停止。"
        )
        return self.status(inst.app_id)

    async def _await_ready(self, inst: BackendInstance, health_path: Optional[str],
                           timeout: float = 8.0) -> bool:
        import httpx
        url = f"http://127.0.0.1:{inst.port}{health_path or '/'}"
        deadline = time.time() + timeout
        async with httpx.AsyncClient(trust_env=False) as client:
            while time.time() < deadline:
                if self.instances.get(inst.app_id) is not inst or not inst.alive():
                    return False  # process already gone
                if inst.status == "stopped":
                    return False
                try:
                    r = await client.get(url, timeout=1.0)
                    if r.status_code < 500:
                        return True
                except Exception:
                    pass
                await asyncio.sleep(0.3)
        return False

    @staticmethod
    async def _terminate_instance(inst: BackendInstance, timeout: float = 5.0) -> None:
        if not inst.alive():
            return
        try:
            inst.process.terminate()
        except ProcessLookupError:
            return
        try:
            await asyncio.to_thread(inst.process.wait, timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                inst.process.kill()
                await asyncio.to_thread(inst.process.wait, timeout=timeout)
            except ProcessLookupError:
                pass

    async def stop(self, app_id: str) -> Dict[str, Any]:
        async with self._lock:
            inst = self.instances.get(app_id)
            if inst:
                inst.status = "stopped"
        if inst and inst.alive():
            await self._terminate_instance(inst)
        return self.status(app_id)

    async def shutdown_all(self):
        for app_id in list(self.instances.keys()):
            try:
                await self.stop(app_id)
            except Exception:
                pass
        pending = [task for task in self._startup_tasks.values() if not task.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
