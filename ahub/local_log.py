"""A local, on-disk log for the backend.

The cloud gateway can see that a device made N model calls; it cannot see which
part of the app made them, or why. Until this existed the backend wrote
everything to stdout, and a packaged Electron app does not keep stdout — so a
loop that spent an account's whole balance left no trace on the machine that ran
it. That is the gap this closes.

Two kinds of line land in the same file on purpose:

* the backend's own ``print()`` diagnostics, of which there are many and which
  are the detail that matters under pressure, and
* ``logging`` records, including one line per outbound model call carrying the
  agent and session that asked for it.

Message bodies are never written. A call is recorded by size, model, and who
asked — enough to see a loop and identify it, without copying the user's
conversations into a second file on their disk.
"""

import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

LOG_DIR_ENV = "AHUB_LOG_DIR"
LOG_DISABLE_ENV = "AHUB_LOG_DISABLE"
LOG_FILE_NAME = "ahub.log"

# The file is rolled once per launch rather than mid-write: a RotatingFileHandler
# would rename the file under the tee's open descriptor and the tee would keep
# writing to the rotated name. Rolling before anything is open cannot do that.
ROTATE_ABOVE_BYTES = 10 * 1024 * 1024
ROTATED_KEEP = 3

_TRUTHY = {"1", "true", "yes", "on"}

_state: dict = {"installed": False, "path": None}

_model_logger = logging.getLogger("ahub.modelcall")


def resolve_log_dir() -> Path:
    """Where this machine's Eden logs live.

    ``~/.eden/logs`` by default -- the hidden home Eden already keeps its runtime
    and cloud sandboxes in, so "where are your logs" has one answer on every
    platform instead of a path per OS. The environment overrides are what let a
    test run or a dev launcher write somewhere disposable rather than into the
    user's own log.
    """
    explicit = os.environ.get(LOG_DIR_ENV, "").strip()
    if explicit:
        return Path(explicit).expanduser()

    user_data = (
        os.environ.get("AHUB_USER_DATA_DIR", "").strip()
        or os.environ.get("EDEN_USER_DATA_DIR", "").strip()
    )
    if user_data:
        return Path(user_data).expanduser() / "logs"

    return Path.home() / ".eden" / "logs"


def _rotate(path: Path) -> None:
    """Roll ``ahub.log`` aside so one bad session cannot fill the disk."""
    try:
        if not path.exists() or path.stat().st_size <= ROTATE_ABOVE_BYTES:
            return
        for index in range(ROTATED_KEEP, 0, -1):
            source = path if index == 1 else path.with_name(f"{path.name}.{index - 1}")
            destination = path.with_name(f"{path.name}.{index}")
            if source.exists():
                destination.unlink(missing_ok=True)
                source.rename(destination)
    except OSError:
        # A log that cannot be rolled is still a log.
        pass


class _Tee:
    """Writes through to the real stream and to the log file.

    The write is not buffered: the desktop launcher watches this process's
    stdout, so a byte held back here is a hang there. ``__getattr__`` keeps
    ``fileno``, ``isatty``, ``encoding`` and ``buffer`` answering as the real
    stream does, so nothing inspecting stdout can tell the difference.
    """

    def __init__(self, stream, sink):
        self._stream = stream
        self._sink = sink

    def write(self, data):
        # The sink goes first: a failure to print must not cost us the log line.
        try:
            self._sink.write(data)
            self._sink.flush()
        except Exception:
            # A full or read-only disk must not take the app's stdout down with
            # it, and this cannot report itself through the stream that failed.
            pass
        try:
            return self._stream.write(data)
        except Exception:
            # When the controlling terminal closes (e.g. EIO, EPIPE), stdout/stderr
            # writes must not crash the entire web server or websocket request.
            return len(data) if isinstance(data, (str, bytes)) else 0

    def flush(self):
        try:
            self._sink.flush()
        except Exception:
            pass
        try:
            self._stream.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self._stream, name)


def setup_local_logging() -> Optional[Path]:
    """Install the file sink. Idempotent, and never fatal.

    Returns the log path, or ``None`` when logging is disabled or the directory
    cannot be written — a machine that refuses a log file should still run the app.
    """
    if _state["installed"]:
        return _state["path"]
    if os.environ.get(LOG_DISABLE_ENV, "").strip().lower() in _TRUTHY:
        return None

    try:
        log_dir = resolve_log_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / LOG_FILE_NAME
        _rotate(path)
        sink = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError as exc:
        print(f"[logging] no local log file: {exc}", flush=True)
        return None

    sink.write(
        f"=== ahub backend started {datetime.now().isoformat(timespec='seconds')}"
        f" pid={os.getpid()} <= {path} ===\n"
    )
    sink.flush()

    sys.stdout = _Tee(sys.stdout, sink)
    sys.stderr = _Tee(sys.stderr, sink)

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root = logging.getLogger()
    root.addHandler(handler)
    if root.level > logging.INFO or root.level == logging.NOTSET:
        root.setLevel(logging.INFO)

    _state.update(installed=True, path=path)
    print(f"[logging] writing to {path}", flush=True)
    return path


def _caller_context() -> str:
    """Who asked for the current call, as far as this process can tell.

    Read lazily and defensively: this runs on the model-call path, and a log
    line is never worth breaking a call for.
    """
    try:
        from ahub.core import (
            active_agent,
            active_mini_program_session_id,
            active_session_id,
        )
    except Exception:
        return ""

    parts = []
    agent = active_agent.get()
    name = getattr(agent, "name", None) or getattr(agent, "id", None)
    if name:
        parts.append(f"agent={name}")
    session = active_session_id.get()
    if session:
        parts.append(f"session={session}")
    mini_program = active_mini_program_session_id.get()
    if mini_program:
        parts.append(f"mini_program={mini_program}")
    return " ".join(parts)


def log_model_call(
    model: str,
    messages: Iterable[Any],
    *,
    outcome: str,
    elapsed: float,
    tools: Optional[Iterable[Any]] = None,
    usage: Optional[dict] = None,
) -> None:
    """Record one outbound model call by shape, never by content.

    A runaway loop is visible here as a rate: many lines, one agent, prompts of
    the same size. The gateway side sees the same burst but not the caller.
    """
    if not _state["installed"]:
        return

    messages = list(messages)
    chars = 0
    for message in messages:
        content = getattr(message, "content", None)
        if isinstance(content, str):
            chars += len(content)

    fields = [
        f"model={model}",
        f"chars={chars}",
        f"msgs={len(messages)}",
        f"tools={len(list(tools)) if tools else 0}",
    ]
    caller = _caller_context()
    if caller:
        fields.append(caller)
    fields.append(f"outcome={outcome}")
    fields.append(f"elapsed={elapsed:.2f}s")
    if usage:
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        if prompt_tokens is not None or completion_tokens is not None:
            fields.append(f"usage={prompt_tokens}/{completion_tokens}")

    _model_logger.info(" ".join(fields))
