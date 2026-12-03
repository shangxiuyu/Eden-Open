"""Backward-compatible shim → AHub Universal Agent Connector.

Historically this file *was* the nanobot bridge (spawn stdio subprocess +
parse stdout + speak AHub's /ws/agent/connect). That logic now lives, codec-
agnostic, in ``ahub.connectors`` (see AGENT_CONNECTOR_DESIGN.md). This shim
keeps the old CLI surface so existing ``ahub.yaml`` / ``builtin_agents.py``
invocations (``bridge_client.py --name X --command '...'``) keep working — it
just runs the connector with the ``stdio_line`` codec.

New integrations should call ``python -m ahub.connectors`` directly and choose
a codec (``--codec stdio_line|acp``).
"""

import argparse
import asyncio
import os
import sys

import site
_extra_sites = [os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))]
if hasattr(site, "getusersitepackages"):
    try:
        _us = site.getusersitepackages()
        if _us and os.path.isdir(_us):
            _extra_sites.append(_us)
    except Exception:
        pass
if hasattr(site, "getsitepackages"):
    try:
        for _sp in site.getsitepackages():
            if _sp and os.path.isdir(_sp):
                _extra_sites.append(_sp)
    except Exception:
        pass
for _p in _extra_sites:
    if _p not in sys.path:
        sys.path.insert(0, _p)

from ahub.connectors.codecs import build_codec
from ahub.connectors.connector import AhubConnector, log


def main():
    parser = argparse.ArgumentParser(description="AHub bridge (compat shim → connectors)")
    parser.add_argument("--name", required=True)
    parser.add_argument("--command", required=True)
    parser.add_argument("--server", default="ws://127.0.0.1:8000/ws/agent/connect")
    parser.add_argument("--id", dest="agent_id", default=None)
    parser.add_argument("--codec", default="stdio_line")
    # Legacy/no-op flags some callers pass (e.g. nanobot's agent.yaml).
    parser.add_argument("--parse-mode", dest="parse_mode", default=None)
    # Tolerate any other legacy flags without crashing.
    args, _unknown = parser.parse_known_args()

    codec = build_codec(args.codec, command=args.command)
    connector = AhubConnector(
        name=args.name, codec=codec, server_url=args.server,
        agent_id=args.agent_id)
    try:
        asyncio.run(connector.start())
    except KeyboardInterrupt:
        log("\n[*] Bridge stopped.")


if __name__ == "__main__":
    main()
