"""Run nanobot through the AHub Channel SDK.

This is an AHub-side launcher for the existing nanobot headless CLI. It uses
``ahub_channel.AHubChannel`` for the platform connection, then forwards inbound
turns into nanobot via the proven stdio_line codec.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SDK_DIR = ROOT / "packages" / "ahub-channel-sdk"
for _path in (ROOT, SDK_DIR):
    _s = str(_path)
    if _s not in sys.path:
        sys.path.insert(0, _s)

from ahub_channel import AHubChannel, Inbound
from ahub.connectors.codecs.base import AgentChunk
from ahub.connectors.codecs.stdio_line import StdioLineCodec


def _log(message: str) -> None:
    print(f"[nanobot_channel] {message}", file=sys.stderr, flush=True)


async def run(args: argparse.Namespace) -> None:
    codec = StdioLineCodec(command=args.command, cwd=args.cwd, env=None)
    await codec.start()

    async def on_message(msg: Inbound):
        last_text = ""
        last_reasoning = ""

        async def emit(chunk: AgentChunk) -> None:
            nonlocal last_text, last_reasoning
            if chunk.text:
                last_text = chunk.text
            if chunk.reasoning:
                last_reasoning = chunk.reasoning

        await codec.send(msg.session_id, msg.content, emit)
        if last_text:
            return last_text
        if last_reasoning:
            return last_reasoning
        return "(nanobot produced no reply)"

    channel = AHubChannel(
        name=args.name,
        agent_id=args.agent_id,
        on_message=on_message,
        server_url=args.server,
        room_id=args.room_id,
        token=args.token or None,
        runtime={
            "kind": "nanobot",
            "adapter": "stdio_bridge",
        },
        capabilities={
            "native_agent": True,
            "tools": True,
            "memory": True,
            "streaming": False,
            "proactive_push": False,
        },
        metadata={
            "launcher": "ahub.sdk.nanobot_channel_runner",
            "nanobotCommand": args.command,
        },
        log=_log,
    )
    try:
        await channel.run()
    finally:
        await codec.stop()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Connect nanobot to AHub through ahub-channel-sdk."
    )
    parser.add_argument("--name", default="nanobot")
    parser.add_argument("--agent-id", default="nanobot-fixed-id")
    parser.add_argument("--server", default="ws://127.0.0.1:8000/ws/agent/connect")
    parser.add_argument("--room-id", default="default")
    parser.add_argument("--token", default=os.environ.get("AHUB_AGENT_TOKEN", ""))
    parser.add_argument(
        "--command",
        default="/usr/local/bin/python3 -m nanobot agent --headless",
        help="Headless nanobot command to run per AHub session.",
    )
    parser.add_argument("--cwd", default=None)
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        _log("stopped")


if __name__ == "__main__":
    main()
