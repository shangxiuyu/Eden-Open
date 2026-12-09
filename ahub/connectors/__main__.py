"""CLI entry for the Eden universal agent connector.

Examples:
  # nanobot (line-oriented stdio REPL)
  python -m ahub.connectors --name nanobot --agent-id nanobot-fixed-id \\
    --codec stdio_line \\
    --command "/usr/local/bin/python3 -m nanobot agent --headless"

  # hermes (standard ACP)
  python -m ahub.connectors --name hermes --agent-id hermes@eden.ai \\
    --codec acp --command "hermes acp"
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from urllib.parse import urlsplit, urlunsplit

from ahub.connectors.codecs import CODEC_NAMES, build_codec
from ahub.connectors.connector import AhubConnector, log


def _ahub_base_from_server_url(server_url: str) -> str:
    """Derive the plain HTTP base Eden REST calls use (e.g. by eden.py's `mp`
    bridge) from the reverse-connect WebSocket URL, e.g.
    'ws://127.0.0.1:8000/ws/agent/connect' -> 'http://127.0.0.1:8000'."""
    parts = urlsplit(server_url)
    scheme = "https" if parts.scheme == "wss" else "http"
    return urlunsplit((scheme, parts.netloc, "", "", ""))


def default_server_url(env: dict[str, str] | None = None) -> str:
    """Resolve the connector endpoint from the desktop backend's dynamic URL."""
    source = os.environ if env is None else env
    base = (source.get("AHUB_BASE") or "").strip()
    if not base:
        return "ws://127.0.0.1:8000/ws/agent/connect"
    parts = urlsplit(base)
    if not parts.netloc:
        return "ws://127.0.0.1:8000/ws/agent/connect"
    scheme = "wss" if parts.scheme == "https" else "ws"
    return urlunsplit((scheme, parts.netloc, "/ws/agent/connect", "", ""))


def infer_runtime(codec_name: str, command: str) -> dict:
    cmd = (command or "").lower()
    if codec_name == "acp" and "hermes" in cmd and " acp" in f" {cmd}":
        return {"kind": "hermes", "adapter": "acp_bridge"}
    if codec_name == "acp" and "workbuddy" in cmd:
        return {"kind": "workbuddy", "adapter": "acp_bridge"}
    if codec_name == "acp" and ("deepseek-harness" in cmd or "dsh" in cmd):
        return {"kind": "deepseek-harness", "adapter": "acp_bridge"}
    if codec_name == "acp" and ("antigravity" in cmd or "/agy" in cmd or cmd.startswith("agy")):
        return {"kind": "antigravity", "adapter": "acp_bridge"}
    if codec_name == "acp" and ("minimax-code" in cmd or "/mcode" in cmd or cmd.startswith("mcode")):
        return {"kind": "minimax-code", "adapter": "acp_bridge"}
    adapter = "stdio_bridge" if codec_name == "stdio_line" else f"{codec_name}_bridge"
    return {"kind": "custom", "adapter": adapter}


def main() -> None:
    parser = argparse.ArgumentParser(description="Eden Universal Agent Connector")
    parser.add_argument("--name", required=True, help="Agent display name")
    parser.add_argument("--command", required=True,
                        help="Command to run/reach the agent")
    parser.add_argument("--codec", default="stdio_line", choices=CODEC_NAMES,
                        help="How to talk to the agent (default: stdio_line)")
    parser.add_argument("--server",
                        default=default_server_url(),
                        help="Eden reverse-connect endpoint")
    parser.add_argument("--agent-id", dest="agent_id", default=None,
                        help="Fixed agent id (matches a shadow agent for takeover)")
    parser.add_argument("--cwd", default=None, help="Working dir for the agent")
    parser.add_argument("--room-id", dest="room_id", default="default")
    parser.add_argument("--runtime-kind", dest="runtime_kind", default=None,
                        help="Native runtime kind to declare to Eden")
    parser.add_argument("--runtime-adapter", dest="runtime_adapter", default=None,
                        help="Runtime adapter to declare to Eden")
    parser.add_argument("--runtime-id", default=None,
                        help="Registered runtime id used for codec lifecycle")
    parser.add_argument("--runtime-path", default=None,
                        help="Resolved executable path for the registered runtime")
    parser.add_argument("--runtime-extra-arg", action="append", default=[],
                        help="Extra argv item passed after the registered runtime ACP command")
    args = parser.parse_args()

    runtime = infer_runtime(args.codec, args.command)
    if args.runtime_kind:
        runtime["kind"] = args.runtime_kind
    if args.runtime_adapter:
        runtime["adapter"] = args.runtime_adapter

    # The spawned agent process (e.g. `hermes acp`) needs these to use the
    # eden-system bridge script (eden.py) — it identifies itself via
    # AHUB_AGENT_ID and reaches Eden's REST API via AHUB_BASE. Without this,
    # a connector-launched agent's own subprocess never sees them (its env is
    # otherwise just a copy of the connector's own environment).
    codec_env = {}
    if args.agent_id:
        codec_env["AHUB_AGENT_ID"] = args.agent_id
    codec_env["AHUB_BASE"] = _ahub_base_from_server_url(args.server)
    if "HERMES_ACCEPT_HOOKS" in os.environ:
        codec_env["HERMES_ACCEPT_HOOKS"] = os.environ["HERMES_ACCEPT_HOOKS"]

    codec = build_codec(
        args.codec,
        command=args.command,
        cwd=args.cwd,
        env=codec_env,
        runtime_id=args.runtime_id,
        runtime_path=args.runtime_path,
        runtime_extra_args=args.runtime_extra_arg,
        agent_name=args.name,
    )
    connector = AhubConnector(
        name=args.name, codec=codec, server_url=args.server,
        agent_id=args.agent_id, room_id=args.room_id, runtime=runtime,
    )
    try:
        asyncio.run(connector.start())
    except KeyboardInterrupt:
        log("\n[*] Connector stopped.")


if __name__ == "__main__":
    main()
