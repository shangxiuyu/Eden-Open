import asyncio
import json
import os
import re
import shutil
import subprocess
import uuid
from typing import Any, Dict, List, Optional, Tuple

from .core import Agent, Message


_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".wmv", ".flv", ".webm", ".mkv", ".m4v"}
_AUDIO_EXTS = {".mp3", ".wav"}
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg"}


def resolve_pippit_cli() -> Optional[str]:
    """Find pippit-tool-cli even when a GUI-launched app has a thin PATH."""
    direct = shutil.which("pippit-tool-cli")
    if direct:
        return direct

    candidates: List[str] = []
    try:
        prefix = subprocess.check_output(["npm", "prefix", "-g"], text=True, timeout=5).strip()
        if prefix:
            candidates.append(os.path.join(prefix, "bin", "pippit-tool-cli"))
            candidates.append(os.path.join(prefix, "pippit-tool-cli"))
    except Exception:
        pass

    home = os.path.expanduser("~")
    candidates.extend([
        "/opt/homebrew/bin/pippit-tool-cli",
        "/usr/local/bin/pippit-tool-cli",
        os.path.join(home, ".npm-global", "bin", "pippit-tool-cli"),
        os.path.join(home, ".nvm", "current", "bin", "pippit-tool-cli"),
    ])
    for path in candidates:
        if path and os.path.exists(path) and os.access(path, os.X_OK):
            return path
    return None


class PippitAgent(Agent):
    """AHub adapter for Pippit / 小云雀 CLI task workflows.

    The upstream package is a command/task runner, not a long-lived chat
    process. This adapter turns a user prompt into generate-video + polling.
    """

    def __init__(
        self,
        name: str = "小云雀",
        agent_id: Optional[str] = None,
        api_key: Optional[str] = None,
        api_key_env: Optional[str] = None,
        api_config: Optional[Dict[str, Any]] = None,
        avatar: str = "🎬",
        description: str = "小云雀/Pippit 视频创作 Agent",
    ):
        super().__init__(name, agent_id, avatar, description)
        self.type = "pippit"
        self.api_key = api_key
        self.api_key_env = api_key_env or "XYQ_ACCESS_KEY"
        self.api_config = api_config or {}
        self.model = self.api_config.get("model") or "seedance2.0_direct"
        self.duration = int(self.api_config.get("duration") or 5)
        self.ratio = self.api_config.get("ratio") or "9:16"
        self.resolution = self.api_config.get("resolution") or "720p"
        self.poll_interval = int(self.api_config.get("poll_interval") or 10)
        self.max_polls = int(self.api_config.get("max_polls") or 60)
        self.metadata = {
            "provider": "pippit",
            "model": self.model,
            "ratio": self.ratio,
            "resolution": self.resolution,
            "installCommand": "npm install -g @pippit-dev/cli",
        }

    @property
    def status(self) -> str:
        return "idle" if resolve_pippit_cli() else "not_installed"

    def _env(self) -> Dict[str, str]:
        env = os.environ.copy()
        key = self.api_key or env.get(self.api_key_env) or env.get("XYQ_ACCESS_KEY")
        if key:
            env["XYQ_ACCESS_KEY"] = key
        base_url = self.api_config.get("base_url") or env.get("XYQ_OPENAPI_BASE") or env.get("XYQ_BASE_URL")
        if base_url:
            env["XYQ_OPENAPI_BASE"] = base_url
            env["XYQ_BASE_URL"] = base_url
        return env

    def _attachment_args(self, metadata: Dict[str, Any]) -> Tuple[List[str], List[str]]:
        args: List[str] = []
        notes: List[str] = []
        for att in (metadata or {}).get("attachments") or []:
            path = att.get("path")
            if not path or not os.path.exists(path):
                continue
            name = att.get("name") or os.path.basename(path)
            mime = att.get("mime") or ""
            ext = os.path.splitext(name)[1].lower()
            if mime.startswith("image/") or ext in _IMAGE_EXTS:
                args.extend(["--image", path])
                notes.append(f"图片参考：{name}")
            elif mime.startswith("video/") or ext in _VIDEO_EXTS:
                args.extend(["--video", path])
                notes.append(f"视频参考：{name}")
            elif mime.startswith("audio/") or ext in _AUDIO_EXTS:
                args.extend(["--audio", path])
                notes.append(f"音频参考：{name}")
        return args, notes

    def _output_dir(self, room_id: str) -> str:
        base = self.api_config.get("download_dir")
        if not base:
            base = os.path.join(os.getcwd(), "pippit_output")
        path = os.path.join(os.path.expanduser(base), room_id or "default")
        os.makedirs(path, exist_ok=True)
        return path

    def _extract_json(self, text: str) -> Dict[str, Any]:
        text = (text or "").strip()
        if not text:
            return {}
        try:
            return json.loads(text)
        except Exception:
            match = re.search(r"(\{.*\})", text, re.S)
            if match:
                try:
                    return json.loads(match.group(1))
                except Exception:
                    return {"raw": text}
        return {"raw": text}

    async def _run(self, args: List[str], env: Dict[str, str], cwd: str, timeout: int = 600) -> Dict[str, Any]:
        from ahub.security import require_capability
        require_capability("local_process")
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            cwd=cwd,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return {"ok": False, "error": "命令执行超时"}

        out = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace").strip()
        payload = self._extract_json(out)
        if proc.returncode != 0:
            return {"ok": False, "error": err or out or f"exit code {proc.returncode}", "payload": payload}
        return {"ok": True, "payload": payload, "stdout": out, "stderr": err}

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id or is_streaming:
            return

        room_id = message.session_id or (self.current_room.id if self.current_room else "default")
        response_id = str(uuid.uuid4())

        async def emit(text: str, streaming: bool = True):
            await self.send(text, is_streaming=streaming, message_id=response_id, session_id=room_id)

        cli = resolve_pippit_cli()
        if not cli:
            await emit(
                "小云雀 CLI 还没有安装或 Eden 没找到命令。请在 Agent 卡片上点击安装，或手动执行：`npm install -g @pippit-dev/cli`。",
                streaming=False,
            )
            return

        env = self._env()
        if not env.get("XYQ_ACCESS_KEY"):
            await emit("小云雀需要配置 `XYQ_ACCESS_KEY`。请在创建 Agent 时填写 Access Key，或在环境变量中设置。", streaming=False)
            return

        cwd = self.current_room.working_dir if self.current_room and self.current_room.working_dir else os.getcwd()
        attachment_args, attachment_notes = self._attachment_args(message.metadata)
        output_dir = self._output_dir(room_id)

        cmd = [
            cli,
            "generate-video",
            "--prompt",
            message.content,
            "--duration",
            str(self.duration),
            "--ratio",
            self.ratio,
            "--model",
            self.model,
            "--resolution",
            self.resolution,
            *attachment_args,
        ]

        note = f"正在提交小云雀生视频任务：{self.ratio} / {self.resolution} / {self.duration}s"
        if attachment_notes:
            note += "\n" + "\n".join(attachment_notes)
        await emit(note)

        submit = await self._run(cmd, env, cwd)
        if not submit.get("ok"):
            await emit(f"小云雀任务提交失败：\n{submit.get('error')}", streaming=False)
            return

        payload = submit.get("payload") or {}
        thread_id = payload.get("thread_id") or payload.get("threadId")
        run_id = payload.get("run_id") or payload.get("runId")
        web_link = payload.get("web_thread_link") or payload.get("webThreadLink")
        if not thread_id or not run_id:
            await emit(f"任务已提交，但没有识别到 thread_id/run_id：\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```", streaming=False)
            return

        link_text = f"\n网页任务：{web_link}" if web_link else ""
        await emit(f"任务已提交，开始查询进度。\nthread_id: `{thread_id}`\nrun_id: `{run_id}`{link_text}")

        last_payload: Dict[str, Any] = {}
        for idx in range(self.max_polls):
            await asyncio.sleep(self.poll_interval if idx else 2)
            query = await self._run(
                [
                    cli,
                    "query-result",
                    "--thread-id",
                    str(thread_id),
                    "--run-id",
                    str(run_id),
                    "--download-dir",
                    output_dir,
                ],
                env,
                cwd,
                timeout=300,
            )
            if not query.get("ok"):
                await emit(f"查询进度失败：{query.get('error')}", streaming=False)
                return
            last_payload = query.get("payload") or {}
            if last_payload.get("completed") is True:
                videos = last_payload.get("videos") or []
                error_message = last_payload.get("error_message") or last_payload.get("error")
                if error_message:
                    await emit(f"小云雀任务结束，但生成失败：{error_message}", streaming=False)
                    return
                lines = ["小云雀任务完成。"]
                if web_link:
                    lines.append(f"网页任务：{web_link}")
                for item in videos:
                    if isinstance(item, dict):
                        if item.get("output_path"):
                            lines.append(f"本地文件：`{item['output_path']}`")
                        if item.get("download_url"):
                            lines.append(f"下载链接：{item['download_url']}")
                if not videos:
                    lines.append(f"结果：\n```json\n{json.dumps(last_payload, ensure_ascii=False, indent=2)}\n```")
                await emit("\n".join(lines), streaming=False)
                return
            if idx == 0 or (idx + 1) % 3 == 0:
                await emit(f"仍在生成中，已查询 {idx + 1} 次...")

        await emit(
            "小云雀任务还在生成中，稍后可继续查询：\n"
            f"`pippit-tool-cli query-result --thread-id {thread_id} --run-id {run_id} --download-dir {output_dir}`\n"
            f"最后一次返回：\n```json\n{json.dumps(last_payload, ensure_ascii=False, indent=2)}\n```",
            streaming=False,
        )
