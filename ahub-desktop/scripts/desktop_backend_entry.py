"""PyInstaller entry point for the self-contained Ahub desktop backend."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import runpy
import shutil
import sys
from pathlib import Path


HERMES_EXECUTABLE_NAMES = frozenset({"hermes", "hermes-agent"})
EDEN_EXECUTABLE_NAMES = frozenset({"eden", "eden-cli"})
CONNECTOR_MODULE = "ahub.connectors"
LIFESTYLE_RUNTIME_MODULE = "ahub.lifestyle_runtime"


def invoked_as_bundled_hermes(argv0: str | None = None) -> bool:
    executable = Path(argv0 or sys.argv[0]).stem.lower()
    return executable in HERMES_EXECUTABLE_NAMES


def invoked_as_bundled_eden(argv0: str | None = None) -> bool:
    executable = Path(argv0 or sys.argv[0]).stem.lower()
    return executable in EDEN_EXECUTABLE_NAMES


def _bundled_eden_script() -> Path:
    candidates = [
        bundled_root() / "ahub" / "agent_skills" / "eden-system" / "eden.py",
        Path.home() / ".agents" / "skills" / "eden-system" / "eden.py",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"Bundled eden.py not found in: {candidates}")


def run_bundled_eden(args: list[str] | None = None) -> None:
    """Execute the stdlib-only ``eden.py`` bridge without importing ``ahub`` or ``uvicorn``."""
    script = _bundled_eden_script()
    forwarded = list(sys.argv[1:] if args is None else args)
    old_argv = list(sys.argv)
    try:
        sys.argv = [str(script), *forwarded]
        runpy.run_path(str(script), run_name="__main__")
    finally:
        sys.argv = old_argv


def run_bundled_hermes() -> None:
    """Dispatch the sibling `hermes` executable into the bundled runtime."""
    from hermes_cli.main import main as hermes_main

    hermes_main()


def bundled_connector_args(argv: list[str] | None = None) -> list[str] | None:
    """Recognize the ``python -m ahub.connectors`` shape in a frozen runtime."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 2 and args[:2] == ["-m", CONNECTOR_MODULE]:
        return args[2:]
    return None


def run_bundled_connector(args: list[str]) -> None:
    """Dispatch a connector child without requiring an external Python."""
    from ahub.connectors.__main__ import main as connector_main

    sys.argv = [f"{sys.argv[0]} -m {CONNECTOR_MODULE}", *args]
    connector_main()


def bundled_lifestyle_runtime_args(argv: list[str] | None = None) -> list[str] | None:
    """Recognize the ``python -m ahub.lifestyle_runtime`` shape in a frozen runtime."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 2 and args[:2] == ["-m", LIFESTYLE_RUNTIME_MODULE]:
        return args[2:]
    return None


def run_bundled_lifestyle_runtime(args: list[str]) -> None:
    """Dispatch a bundled lifestyle MCP server or skill script without external Python."""
    from ahub.lifestyle_runtime import main as lifestyle_main

    raise SystemExit(lifestyle_main(args))


def bundled_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def ensure_user_config() -> None:
    eden_home = Path(os.environ.get("EDEN_HOME", Path.home() / ".eden"))
    eden_home.mkdir(parents=True, exist_ok=True)
    target = eden_home / "ahub.yaml"
    template = bundled_root() / "ahub.yaml"
    legacy_cwd_target = Path.cwd() / "ahub.yaml"

    if not target.exists():
        if legacy_cwd_target.exists():
            try:
                shutil.move(legacy_cwd_target, target)
            except Exception:
                if template.exists():
                    shutil.copy2(template, target)
        elif template.exists():
            shutil.copy2(template, target)
    elif legacy_cwd_target.exists():
        try:
            if legacy_cwd_target.stat().st_mtime > target.stat().st_mtime:
                shutil.copy2(legacy_cwd_target, target)
            legacy_cwd_target.unlink()
        except Exception:
            pass


def main() -> None:
    if invoked_as_bundled_hermes():
        run_bundled_hermes()
        return

    if invoked_as_bundled_eden():
        run_bundled_eden()
        return

    if len(sys.argv) > 1 and sys.argv[1] == "--as-hermes":
        sys.argv = [str(Path(sys.argv[0]).with_name("hermes")), *sys.argv[2:]]
        run_bundled_hermes()
        return

    if len(sys.argv) > 1 and sys.argv[1] == "--as-eden":
        run_bundled_eden(sys.argv[2:])
        return

    connector_args = bundled_connector_args()
    if connector_args is not None:
        run_bundled_connector(connector_args)
        return

    lifestyle_args = bundled_lifestyle_runtime_args()
    if lifestyle_args is not None:
        run_bundled_lifestyle_runtime(lifestyle_args)
        return

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--migrate-only", action="store_true")
    parser.add_argument("--auto-migrate", action="store_true")
    parser.add_argument("--smoke-check", action="store_true")
    args = parser.parse_args()

    if args.smoke_check:
        import ahub.server  # noqa: F401

        print(json.dumps({"status": "ok"}, sort_keys=True), flush=True)
        return

    ensure_user_config()
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    os.environ.setdefault("AHUB_RUNTIME_MODE", "local")
    os.environ.setdefault("AHUB_BIND_HOST", args.host)
    # The port is reserved at launch, so the backend cannot assume one: this is
    # how it learns the address to write into a CLI's provider config.
    os.environ.setdefault("AHUB_PORT", str(args.port))
    if args.migrate_only:
        from ahub.database_migrations import prepare_local_database

        result = asyncio.run(prepare_local_database())
        print(json.dumps(result, sort_keys=True), flush=True)
        return
    if args.auto_migrate:
        from ahub.database_migrations import prepare_local_database

        result = asyncio.run(prepare_local_database())
        print(json.dumps(result, sort_keys=True), flush=True)
    import uvicorn

    uvicorn.run("ahub.server:app", host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
