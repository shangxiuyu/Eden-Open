"""Central MCP registry + projection into managed CLI agents
(S3 of AGENT_INTEGRATION_DESIGN.md — inbound auto-config).

One place declares which MCP servers are enabled (ahub.yaml top-level
`mcp_servers:`); AHub auto-projects them into each managed CLI agent so the user
never hand-edits per-CLI MCP config files.

A spec is normalized to the standard `mcpServers` shape (shared by Claude /
Cursor / Gemini). Only the *delivery* differs per CLI:
  - claude-code : passed via `--mcp-config <file> --strict-mcp-config`   (done)
  - codex       : TODO — write `[mcp_servers.*]` into ~/.codex/config.toml
  - gemini      : TODO — merge `mcpServers` into ~/.gemini/settings.json

ahub.yaml schema:
    mcp_servers:
      - name: flomo
        # stdio server:
        command: npx
        args: ["-y", "@chatmcp/mcp-server-flomo"]
        env: { FLOMO_API_URL: "https://flomoapp.com/iwh/xxx/" }
        # or remote http server: url: "https://flomoapp.com/mcp"  headers: {...}
        # optional: agents: [claude-code]   # restrict; default = all CLI agents
"""

import json
import os
import re
import shlex
from pathlib import Path
from typing import Any, Dict, List, Optional


def _safe(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "-", name or "agent")


class MCPRegistry:
    def __init__(self):
        self.specs: List[Dict[str, Any]] = []

    def load(self, servers: Optional[List[Dict[str, Any]]]):
        """(Re)load the registry from a list of ahub.yaml `mcp_servers` entries."""
        from .security import is_local_dev_mode
        if not is_local_dev_mode() and servers:
            print("[MCPRegistry] Hosted mode disables server-side MCP adapters")
            self.specs = []
            return
        self.specs = [self._normalize(s) for s in (servers or []) if isinstance(s, dict) and s.get("name")]
        if self.specs:
            names = [s["name"] for s in self.specs]
            print(f"[MCPRegistry] Loaded {len(self.specs)} MCP server(s): {names}")

    @staticmethod
    def _normalize(s: Dict[str, Any]) -> Dict[str, Any]:
        spec: Dict[str, Any] = {"name": s["name"]}
        if s.get("url"):
            spec["url"] = s["url"]
            transport = str(s.get("transport") or s.get("type") or "http").lower()
            if transport == "sse":
                spec["transport"] = "sse"
            if s.get("headers"):
                spec["headers"] = dict(s["headers"])
        else:
            spec["command"] = s.get("command")
            spec["args"] = list(s.get("args", []) or [])
            if s.get("env"):
                spec["env"] = dict(s["env"])
        if s.get("agents"):
            spec["agents"] = list(s["agents"])
        return spec

    def specs_for(self, agent_name: Optional[str]) -> List[Dict[str, Any]]:
        """Specs that apply to a given agent (honoring an optional `agents:` allowlist)."""
        out = []
        for s in self.specs:
            allowed = s.get("agents")
            if allowed and agent_name not in allowed:
                continue
            # ACP session configuration must be isolated from later registry
            # reloads and from a caller mutating nested env/header mappings.
            out.append({
                **s,
                **({"args": list(s["args"])} if "args" in s else {}),
                **({"env": dict(s["env"])} if "env" in s else {}),
                **({"headers": dict(s["headers"])} if "headers" in s else {}),
            })
        return out

    def acp_session_specs(self, agent_name: Optional[str]) -> List[Dict[str, Any]]:
        """Return normalized, session-scoped MCP declarations for ACP.

        ``AcpRuntimeTransport`` materializes these into the installed ACP
        package's schema at launch time. Keeping this registry package-agnostic
        makes discovery work even when the optional ACP client is absent.
        """
        return self.specs_for(agent_name)

    def to_mcp_servers_dict(self, agent_name: Optional[str] = None) -> Dict[str, Any]:
        """Standard `mcpServers` mapping (Claude/Cursor/Gemini compatible)."""
        servers: Dict[str, Any] = {}
        for s in self.specs_for(agent_name):
            if "url" in s:
                entry: Dict[str, Any] = {"type": "http", "url": s["url"]}
                if s.get("headers"):
                    entry["headers"] = s["headers"]
            else:
                entry = {"command": s.get("command"), "args": s.get("args", [])}
                if s.get("env"):
                    entry["env"] = s["env"]
            servers[s["name"]] = entry
        return servers

    # ---- per-CLI projection -----------------------------------------------------

    def config_file(self, agent_name: str) -> Optional[str]:
        """Write this agent's MCP servers to a JSON file and return its path.

        Returns None when the agent has no applicable servers (caller then adds
        no flags — zero behavior change for the default empty registry).
        """
        servers = self.to_mcp_servers_dict(agent_name)
        if not servers:
            return None
        d = Path.home() / ".ahub" / "mcp"
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{_safe(agent_name)}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": servers}, f, ensure_ascii=False, indent=2)
        return str(path)

    def claude_cli_flags(self, agent_name: str) -> str:
        """Flags to append to a claude-code `--print` command. '' when empty.

        Additive: `--mcp-config` *adds* AHub's registry servers on top of the
        servers claude-code already discovers from the user's global/IDE config
        (~/.claude.json, project .mcp.json, ...). We deliberately do NOT pass
        `--strict-mcp-config` (which would make claude use ONLY AHub's file and
        drop the user's inherited MCP servers). Revisit `--strict` for SaaS
        multi-tenant isolation, where a deterministic tool surface is wanted.
        """
        path = self.config_file(agent_name)
        if not path:
            return ""
        return f" --mcp-config {shlex.quote(path)}"

    def claude_terminal_args(self, agent_name: str) -> List[str]:
        """Same as claude_cli_flags but as a list, for terminal-mode argv (additive)."""
        path = self.config_file(agent_name)
        if not path:
            return []
        return ["--mcp-config", path]

    # ---- codex / gemini projection (merge into their native config file) --------
    #
    # Unlike claude (which takes an additive `--mcp-config` file per invocation),
    # codex/gemini only read fixed config files (~/.codex/config.toml,
    # ~/.gemini/settings.json). So we *merge* AHub's registry servers into those
    # files, reusing local_mcps' backup-on-write IO. It is additive + idempotent:
    #   - AHub-injected names are tracked in a sidecar; names no longer in the
    #     registry are removed on the next projection (toggling off works).
    #   - the user's own servers (same file, names AHub never injected) are never
    #     touched; a name collision with a user server is skipped, not clobbered.
    #   - only stdio servers are projected; url/http servers are skipped (logged).
    # Note: this is consistent with how `local_mcps` already manages these files;
    # the servers therefore appear in the user's codex/gemini everywhere, not just
    # inside AHub. (claude stays per-invocation/scoped via --mcp-config.)

    def _sidecar(self, provider: str) -> Path:
        return Path.home() / ".ahub" / "mcp" / f"injected_{provider}.json"

    def project_into_provider(self, provider: str, agent_name: str) -> bool:
        """Merge this agent's stdio MCP servers into a CLI provider's config file.
        Returns True iff the file was changed. Safe no-op when nothing applies and
        nothing was previously injected."""
        from . import local_mcps as lm
        if provider not in lm.PROVIDER_CONFIGS:
            return False

        desired: Dict[str, Any] = {}
        for s in self.specs_for(agent_name):
            if "url" in s and provider != "pi":
                print(f"[MCPRegistry] skip projecting http server '{s['name']}' to {provider} (stdio only).")
                continue
            if "url" in s and provider == "pi":
                entry: Dict[str, Any] = {"url": s["url"]}
                if s.get("headers"):
                    entry["headers"] = s["headers"]
                if s.get("type"):
                    entry["type"] = s["type"]
                desired[s["name"]] = lm._to_native(provider, entry)
                continue
            entry: Dict[str, Any] = {"command": s.get("command"), "args": s.get("args", [])}
            if s.get("env"):
                entry["env"] = s["env"]
            # Keep native config writes truthful. In particular OpenCode stores
            # the full argv in `command` and calls the environment field
            # `environment`; using the generic shape makes the server silently
            # ignore a projected MCP entry.
            desired[s["name"]] = lm._to_native(provider, entry)

        sidecar = self._sidecar(provider)
        try:
            prev = set(json.loads(sidecar.read_text(encoding="utf-8")))
        except Exception:
            prev = set()

        # Nothing to do and nothing to clean up -> don't even read/write the file.
        if not desired and not prev:
            return False

        full, server_map = lm._read_raw(provider)
        if full is None:
            full = {}
            server_map = {}
        new_map = dict(server_map)
        changed = False

        # 1. cleanup: drop AHub-owned names no longer desired.
        for nm in prev:
            if nm not in desired and nm in new_map:
                del new_map[nm]
                changed = True
        # 2. add/update desired; never clobber a user's own same-named server.
        for nm, entry in desired.items():
            if nm in new_map and nm not in prev:
                print(f"[MCPRegistry] '{nm}' already in {provider} config (user-owned); skipping to avoid clobber.")
                continue
            if new_map.get(nm) != entry:
                new_map[nm] = entry
                changed = True

        if not changed:
            # keep sidecar in sync even if file content already matched
            self._write_sidecar(sidecar, desired)
            return False

        cfg = lm.PROVIDER_CONFIGS[provider]
        full[cfg["key"]] = new_map
        ok = lm._write_raw(provider, full)
        if ok:
            self._write_sidecar(sidecar, desired)
        return ok

    @staticmethod
    def _write_sidecar(sidecar: Path, desired: Dict[str, Any]):
        try:
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(json.dumps(sorted(desired.keys()), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass


_registry = MCPRegistry()


def get_mcp_registry() -> MCPRegistry:
    return _registry
