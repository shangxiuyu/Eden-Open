"""Scan the user's CLI agents for their configured MCP (Model Context Protocol)
servers and attribute them to the AHub agents that can use them — the MCP twin of
`local_skills`.

Unlike skills (a folder on disk shared by symlink), an MCP server is an *entry in
each CLI tool's own config file*, and every tool uses a different format:

  - claude-code : ~/.claude.json            JSON  ->  mcpServers: {name: {...}}
  - codex       : ~/.codex/config.toml      TOML  ->  [mcp_servers.name]
  - gemini-cli  : ~/.gemini/settings.json   JSON  ->  mcpServers: {name: {...}}
  - opencode    : ~/.config/opencode/opencode.json  JSON -> mcp: {name: {...}}

So we normalise every server to a common record, and the write side (enable /
disable / share) translates back to each provider's native shape. enable/disable
is uniform: opencode has a native `enabled` flag we flip in place; the others have
no such flag, so a disabled server is *moved* into an AHub-side stash
(~/.ahub/mcp_disabled.json) and restored on re-enable — the native config stays
clean and every change is reversible. Every write backs the file up first.
"""

import os
import json
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib as _toml_read          # py3.11+
    def _load_toml(p: Path) -> dict:
        with open(p, "rb") as f:
            return _toml_read.load(f)
except ImportError:                       # pragma: no cover
    import toml as _toml_pkg
    def _load_toml(p: Path) -> dict:
        return _toml_pkg.load(str(p))

try:
    import toml as _toml_write            # read+write fallback (pip: toml)
    _HAS_TOML_WRITE = True
except ImportError:                       # pragma: no cover
    _HAS_TOML_WRITE = False

HOME = Path.home()
STASH_PATH = HOME / ".ahub" / "mcp_disabled.json"
BACKUP_DIR = HOME / ".ahub" / "backups"

# A provider is a CLI tool's MCP config store. Each is exactly one config file.
#   path : the config file
#   fmt  : "json" | "toml"
#   key  : the dotted key holding the server map ("mcpServers", "mcp_servers", "mcp")
PROVIDER_CONFIGS: Dict[str, Dict[str, Any]] = {
    "claude":   {"path": HOME / ".claude.json",                       "fmt": "json", "key": "mcpServers"},
    "codex":    {"path": HOME / ".codex" / "config.toml",             "fmt": "toml", "key": "mcp_servers"},
    "gemini":   {"path": HOME / ".gemini" / "settings.json",          "fmt": "json", "key": "mcpServers"},
    "opencode": {"path": HOME / ".config" / "opencode" / "opencode.json", "fmt": "json", "key": "mcp"},
    # kimi honours $KIMI_CODE_HOME over ~/.kimi-code for its data root.
    "kimi": {"path": Path(os.environ.get("KIMI_CODE_HOME") or (HOME / ".kimi-code")) / "mcp.json",
             "fmt": "json", "key": "mcpServers"},
    # pi coding agent honours ~/.pi/agent/mcp.json (or PI_CODING_AGENT_DIR)
    "pi": {"path": Path(os.environ.get("PI_CODING_AGENT_DIR") or (HOME / ".pi" / "agent")) / "mcp.json",
           "fmt": "json", "key": "mcpServers"},
}

# AHub agent type → its MCP provider. Live agents report their class name; the
# yaml `type` alias is kept too. One provider per agent (each CLI owns one file).
TYPE_TO_MCP_PROVIDER: Dict[str, str] = {
    "ClaudeWrapperAgent": "claude", "claude_wrapper": "claude",
    "CodexAdapter": "codex", "codex": "codex",
    "GeminiCLIAdapter": "gemini", "gemini_cli": "gemini",
    "OpenCodeAdapter": "opencode", "opencode": "opencode",
    "KimiAdapter": "kimi", "kimi": "kimi",
    "LocalAdamAdapter": "pi", "adam": "pi",
    "PiCodingAgent": "pi", "pi_coding": "pi", "pi_coding_agent": "pi",
    "pi_agent": "pi", "pi": "pi",
}


# --- low-level config IO ------------------------------------------------------

def _read_raw(provider: str) -> Tuple[Optional[dict], Dict[str, Any]]:
    """Return (full_config_dict, server_map). server_map is the provider's native
    {name: serverDef} block (possibly empty). full dict is None if unreadable."""
    cfg = PROVIDER_CONFIGS.get(provider)
    if not cfg:
        return None, {}
    path: Path = cfg["path"]
    if not path.exists():
        return None, {}
    try:
        data = _load_toml(path) if cfg["fmt"] == "toml" else json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None, {}
    servers = data.get(cfg["key"]) if isinstance(data, dict) else None
    return data, (servers if isinstance(servers, dict) else {})


def _backup(path: Path) -> None:
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, BACKUP_DIR / f"{path.name}.{int(time.time())}.bak")
    except Exception:
        pass


def _write_raw(provider: str, data: dict) -> bool:
    """Persist the full config dict back to the provider file (backup first)."""
    cfg = PROVIDER_CONFIGS.get(provider)
    if not cfg:
        return False
    path: Path = cfg["path"]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            _backup(path)
        if cfg["fmt"] == "toml":
            if not _HAS_TOML_WRITE:
                return False
            with open(path, "w", encoding="utf-8") as f:
                _toml_write.dump(data, f)
        else:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


# --- stash (disabled servers for providers without a native flag) -------------

def _load_stash() -> Dict[str, Dict[str, Any]]:
    try:
        return json.loads(STASH_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_stash(stash: Dict[str, Dict[str, Any]]) -> None:
    try:
        STASH_PATH.parent.mkdir(parents=True, exist_ok=True)
        STASH_PATH.write_text(json.dumps(stash, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# --- normalisation ------------------------------------------------------------

def _normalize(provider: str, name: str, raw: Dict[str, Any], enabled: bool) -> Dict[str, Any]:
    """Coerce a provider-native server def into the common record shape."""
    raw = raw or {}
    command = raw.get("command")
    args = raw.get("args") or []
    # opencode keeps the whole argv in `command` (a list) and uses `environment`.
    if isinstance(command, list):
        argv = [str(c) for c in command]
        command, args = (argv[0] if argv else ""), argv[1:]
    env = raw.get("env") or raw.get("environment") or {}
    url = raw.get("url")
    rtype = (raw.get("type") or "").lower()
    if url or rtype in ("http", "sse", "remote", "http-stream"):
        transport = "sse" if rtype == "sse" else "http"
    else:
        transport = "stdio"
    return {
        "id": f"{provider}:{name}",
        "name": name,
        "provider": provider,
        "transport": transport,
        "command": command or "",
        "args": [str(a) for a in args],
        "env": {str(k): str(v) for k, v in env.items()} if isinstance(env, dict) else {},
        "url": url,
        "enabled": enabled,
    }


def _opencode_enabled(raw: Dict[str, Any]) -> bool:
    return raw.get("enabled", True) is not False


def scan_by_provider() -> Dict[str, List[Dict[str, Any]]]:
    """Scan every provider's config, returning {provider: [record, ...]} including
    disabled servers (from the stash, or opencode's native flag)."""
    stash = _load_stash()
    result: Dict[str, List[Dict[str, Any]]] = {}
    for provider in PROVIDER_CONFIGS:
        _, servers = _read_raw(provider)
        recs: List[Dict[str, Any]] = []
        for name, raw in servers.items():
            if not isinstance(raw, dict):
                continue
            enabled = _opencode_enabled(raw) if provider == "opencode" else True
            recs.append(_normalize(provider, name, raw, enabled))
        # Disabled (stashed) servers for non-opencode providers.
        if provider != "opencode":
            for name, raw in (stash.get(provider) or {}).items():
                recs.append(_normalize(provider, name, raw, False))
        recs.sort(key=lambda r: r["name"].lower())
        result[provider] = recs
    return result


def build_mcp_groups(agents: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Group scanned MCP servers against the AHub agent roster (mirror of
    local_skills.build_skill_groups). `kind`:
      - "mcps":  has configured MCP servers
      - "cli":   MCP-capable CLI agent, none configured → "暂无 MCP"
      - "model": pure model/web endpoint → "不支持 MCP"
    """
    scan = scan_by_provider()
    groups: List[Dict[str, Any]] = []
    flat: List[Dict[str, Any]] = []
    for ag in agents:
        a_type = ag.get("type") or ""
        name = ag.get("name") or ag.get("id") or "?"
        provider = TYPE_TO_MCP_PROVIDER.get(a_type)
        recs = list(scan.get(provider, [])) if provider else []
        tagged = [{**r, "agent": ag.get("id") or name, "agentLabel": name} for r in recs]

        if tagged:
            kind = "mcps"
        elif provider:
            kind = "cli"
        else:
            kind = "model"

        groups.append({
            "id": ag.get("id") or name,
            "name": name,
            "avatar": ag.get("avatar") or "",
            "type": a_type,
            "provider": provider,
            "kind": kind,
            "supportsMcp": bool(provider),
            "count": len(tagged),
            "enabledCount": sum(1 for r in tagged if r["enabled"]),
            "mcps": tagged,
        })
        flat.extend(tagged)

    tier = {"mcps": 0, "cli": 1, "model": 2}
    groups.sort(key=lambda g: tier.get(g["kind"], 3))
    return {
        "agents": groups,
        "mcps": flat,
        "total": len(flat),
        "agentCount": len(groups),
        "mcpAgentCount": sum(1 for g in groups if g["kind"] == "mcps"),
    }


def read_mcp_detail(provider: str, name: str) -> Dict[str, Any]:
    """Full record for one server (enabled or stashed). env values are returned
    raw here; the API layer masks them."""
    _, servers = _read_raw(provider)
    raw = servers.get(name) if isinstance(servers, dict) else None
    if isinstance(raw, dict):
        enabled = _opencode_enabled(raw) if provider == "opencode" else True
        rec = _normalize(provider, name, raw, enabled)
    else:
        raw = (_load_stash().get(provider) or {}).get(name)
        if not isinstance(raw, dict):
            return {"error": "未找到该 MCP 服务"}
        rec = _normalize(provider, name, raw, False)
    rec["configPath"] = str(PROVIDER_CONFIGS[provider]["path"])
    return rec


# --- write: enable / disable --------------------------------------------------

def set_enabled(provider: str, name: str, enabled: bool) -> Dict[str, Any]:
    """Enable or disable a server. opencode flips its native `enabled`; others
    move the def between the live config and the AHub stash."""
    cfg = PROVIDER_CONFIGS.get(provider)
    if not cfg:
        return {"success": False, "error": "未知 provider"}

    if provider == "opencode":
        data, servers = _read_raw(provider)
        if data is None or name not in servers:
            return {"success": False, "error": "未找到该 MCP 服务"}
        servers[name]["enabled"] = bool(enabled)
        data[cfg["key"]] = servers
        return {"success": True} if _write_raw(provider, data) else {"success": False, "error": "写入失败"}

    # stash-based providers
    stash = _load_stash()
    prov_stash = stash.setdefault(provider, {})
    data, servers = _read_raw(provider)

    if enabled:
        raw = prov_stash.pop(name, None)
        if raw is None:
            return {"success": True, "noop": True}        # already enabled
        if data is None:
            data = {}
        live = data.get(cfg["key"]) or {}
        live[name] = raw
        data[cfg["key"]] = live
        if not _write_raw(provider, data):
            prov_stash[name] = raw                          # rollback stash
            return {"success": False, "error": "写入失败"}
        _save_stash(stash)
        return {"success": True}

    # disable
    if data is None or name not in servers:
        return {"success": True, "noop": True}              # not in live config
    raw = servers.pop(name)
    data[cfg["key"]] = servers
    if not _write_raw(provider, data):
        return {"success": False, "error": "写入失败"}
    prov_stash[name] = raw
    _save_stash(stash)
    return {"success": True}


# --- write: remove entirely ---------------------------------------------------

def remove_mcp(provider: str, name: str) -> Dict[str, Any]:
    """Delete a server outright from this provider — drop it from both the live
    config and the AHub stash. Unlike set_enabled(False) (which only stashes it
    so it can be re-enabled), this leaves no trace and cannot be undone."""
    cfg = PROVIDER_CONFIGS.get(provider)
    if not cfg:
        return {"success": False, "error": "未知 provider"}

    removed = False
    data, servers = _read_raw(provider)
    if data is not None and name in servers:
        servers.pop(name)
        data[cfg["key"]] = servers
        if not _write_raw(provider, data):
            return {"success": False, "error": "写入失败"}
        removed = True

    # also drop any stashed (disabled) copy
    stash = _load_stash()
    prov_stash = stash.get(provider) or {}
    if name in prov_stash:
        prov_stash.pop(name)
        stash[provider] = prov_stash
        _save_stash(stash)
        removed = True

    if not removed:
        return {"success": True, "noop": True}
    return {"success": True}


# --- write: share to another provider ----------------------------------------

def _to_native(provider: str, rec: Dict[str, Any]) -> Dict[str, Any]:
    """Translate a normalized record into `provider`'s native server def."""
    env = rec.get("env") or {}
    if provider == "opencode":
        argv = [rec.get("command", "")] + list(rec.get("args") or [])
        out: Dict[str, Any] = {"type": "local", "command": [a for a in argv if a], "enabled": True}
        if env:
            out["environment"] = env
        return out
    if rec.get("url"):
        out: Dict[str, Any] = {"url": rec["url"], "type": rec.get("transport", "http")}
        if rec.get("headers"):
            out["headers"] = dict(rec["headers"])
        return out
    out = {"command": rec.get("command", ""), "args": list(rec.get("args") or [])}
    if env:
        out["env"] = env
    return out


def share_targets(agents: List[Dict[str, Any]], src_provider: str, name: str) -> List[Dict[str, Any]]:
    """Agents this server can be copied to (those with a different MCP provider),
    flagging ones that already have a same-named server."""
    out: List[Dict[str, Any]] = []
    seen_providers = set()
    for ag in agents:
        provider = TYPE_TO_MCP_PROVIDER.get(ag.get("type") or "")
        if not provider or provider == src_provider or provider in seen_providers:
            continue
        seen_providers.add(provider)
        _, servers = _read_raw(provider)
        has_it = name in servers or name in (_load_stash().get(provider) or {})
        out.append({"id": ag.get("id"), "name": ag.get("name"), "avatar": ag.get("avatar") or "",
                    "type": ag.get("type"), "provider": provider, "hasIt": has_it})
    return out


def share_mcp(src_provider: str, name: str, dst_provider: str) -> Dict[str, Any]:
    """Copy a server definition from one provider's config into another's,
    translating the format. No-op if the target already has that name."""
    if dst_provider not in PROVIDER_CONFIGS:
        return {"success": False, "error": "未知目标 provider"}
    detail = read_mcp_detail(src_provider, name)
    if detail.get("error"):
        return {"success": False, "error": detail["error"]}

    data, servers = _read_raw(dst_provider)
    if name in servers:
        return {"success": False, "error": "目标已存在同名 MCP 服务"}
    if data is None:
        data = {}
    key = PROVIDER_CONFIGS[dst_provider]["key"]
    live = data.get(key) or {}
    live[name] = _to_native(dst_provider, detail)
    data[key] = live
    return {"success": True} if _write_raw(dst_provider, data) else {"success": False, "error": "写入失败"}


# --- live tool probing (best-effort, on-demand) -------------------------------

# Spawning an MCP server to list its tools is slow, so successful probes are
# cached for a few minutes keyed by the exact command. The MCP cards probe every
# server eagerly; without this cache each list render / rescan would respawn them.
_TOOLS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_TOOLS_TTL = 300.0


async def probe_tools(provider: str, name: str, timeout: float = 12.0,
                      refresh: bool = False) -> Dict[str, Any]:
    """Connect to a stdio MCP server and list its tools. Best-effort: returns
    {tools:[...]} or {error: ...}. Only stdio transport is supported; spawning the
    server can be slow, so successful results are cached (pass refresh=True to
    force a re-probe)."""
    rec = read_mcp_detail(provider, name)
    if rec.get("error"):
        return {"error": rec["error"]}
    if rec["transport"] != "stdio" or not rec["command"]:
        return {"error": "仅支持 stdio 传输的工具探测"}

    cache_key = f"{provider}:{name}:{rec['command']} {' '.join(rec['args'])}"
    if not refresh:
        hit = _TOOLS_CACHE.get(cache_key)
        if hit and (time.time() - hit[0]) < _TOOLS_TTL:
            return hit[1]
    try:
        import asyncio
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError:
        return {"error": "未安装 mcp SDK"}

    async def _run() -> Dict[str, Any]:
        params = StdioServerParameters(
            command=rec["command"], args=rec["args"],
            env={**os.environ, **rec["env"]},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                resp = await session.list_tools()
                return {"tools": [
                    {"name": t.name, "description": (t.description or "").strip()}
                    for t in resp.tools
                ]}
    try:
        import asyncio
        result = await asyncio.wait_for(_run(), timeout=timeout)
    except asyncio.TimeoutError:
        return {"error": f"探测超时（{int(timeout)}s）"}
    except Exception as e:
        return {"error": f"连接失败：{e}"}
    _TOOLS_CACHE[cache_key] = (time.time(), result)   # cache successes only
    return result
