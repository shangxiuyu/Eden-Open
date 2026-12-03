"""WorkBuddy desktop-bundled CLI discovery, credential bootstrap, and ACP launch."""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from ahub.cli_resolver import CliResolution, gui_safe_path

WORKBUDDY_COMMAND_ENV = "AHUB_WORKBUDDY_COMMAND"
WORKBUDDY_MACOS_APP_NAMES = ("WorkBuddy AI.app", "WorkBuddy.app")
WORKBUDDY_WINDOWS_DIR_NAMES = ("WorkBuddy AI", "WorkBuddy", "WorkBuddyAI")
WORKBUDDY_WINDOWS_EXE_NAMES = ("WorkBuddy AI.exe", "WorkBuddy.exe", "WorkBuddyAI.exe")
WORKBUDDY_LINUX_ROOTS = ("/opt/WorkBuddy", "/opt/WorkBuddy AI", "/opt/WorkBuddyAI")

# Runs inside WorkBuddy's own Electron binary (with ELECTRON_RUN_AS_NODE=1)
# right before loading its bundled `cli/bin/codebuddy`. On newer WorkBuddy
# releases (5.5+ / 5.8+) that store credentials encrypted via the native
# `electron_browser_workbuddy_storage` binding, this bridges the at-rest key
# over the sidecar socket; on older releases without that binding it exits
# immediately as a no-op so native config discovery continues normally.
WORKBUDDY_CREDENTIAL_PRELOAD = r"""
(() => {
  const env = process.env;
  const bootstrapEnvironment = [
    "CODEBUDDY_SIDECAR_CREDENTIAL_BOOTSTRAP_SOCKET",
    "CODEBUDDY_SIDECAR_READY_SOCKET",
    "CODEBUDDY_SIDECAR_READY_TOKEN",
    "CODEBUDDY_SIDECAR_READY_SESSION_ID",
  ];
  if (bootstrapEnvironment.some(name => env[name] !== undefined)) {
    if (!["WORKBUDDY_AT_REST_ENCRYPTION", ...bootstrapEnvironment].every(name => env[name]?.trim())) {
      throw Error("WorkBuddy credential bootstrap environment is incomplete");
    }
    return;
  }
  const policy = env.WORKBUDDY_AT_REST_ENCRYPTION?.trim();
  if (policy && policy !== "fields" && policy !== "required") return;

  let provider;
  try {
    provider = process._linkedBinding("electron_browser_workbuddy_storage");
  } catch {
    return;
  }
  const crypto = require("node:crypto");
  const net = require("node:net");
  const fs = require("node:fs");
  const path = require("node:path");
  let payload;
  try { payload = JSON.parse(provider.loggerGet()); }
  catch { throw Error("WorkBuddy credential key provider is unavailable"); }
  let secret = payload && payload.atRestSecretKey;
  const decoded = typeof secret === "string" ? Buffer.from(secret, "base64") : Buffer.alloc(0);
  const valid = payload && payload.version === 1 && decoded.length === 32 &&
    decoded.toString("base64") === secret && !decoded.every(byte => byte === 0);
  decoded.fill(0);
  if (!valid) throw Error("WorkBuddy credential key payload is unsupported");
  const key = crypto.createHash("sha256").update(secret, "utf8").digest();
  secret = undefined;
  payload = undefined;
  let legacyBootstrap = false;
  const cliEntry = process.argv[1];
  if (cliEntry) {
    try {
      const metadata = JSON.parse(
        fs.readFileSync(path.join(path.dirname(path.dirname(cliEntry)), "package.json"), "utf8"),
      );
      const match = /^(\d+)\.(\d+)\./.exec(String(metadata.version || ""));
      if (match) {
        const major = Number(match[1]);
        const minor = Number(match[2]);
        legacyBootstrap = major < 2 || (major === 2 && minor < 156);
      }
    } catch {}
  }
  const protectionMode = policy || (legacyBootstrap ? "required" : "fields");
  const bootstrapField = legacyBootstrap ? "mode" : "policy";
  const token = crypto.randomBytes(32).toString("base64url");
  const sessionId = crypto.randomUUID();
  let directory;
  let socketPath;
  if (process.platform === "win32") {
    socketPath = "\\\\.\\pipe\\wb-cred-" + crypto.randomBytes(16).toString("hex");
  } else {
    directory = fs.mkdtempSync("/tmp/wb-");
    fs.chmodSync(directory, 0o700);
    socketPath = path.join(directory, "c");
  }
  const cleanup = () => {
    clearTimeout(readyTimer);
    readyServer && readyServer.close();
    for (const connection of readyConnections) connection.destroy();
    if (directory) try { fs.rmSync(directory, {recursive:true,force:true}); } catch {}
  };
  const needsReady = process.argv.includes("--serve");
  let credentialReady = false;
  let runtimeReady = !needsReady;
  let readyTimer;
  let readyServer;
  const readyConnections = new Set();
  const cleanupWhenReady = () => {
    if (!credentialReady || !runtimeReady) return;
    cleanup();
    process.removeListener("exit", cleanup);
  };
  if (needsReady) {
    readyServer = net.createServer(connection => {
      readyConnections.add(connection);
      connection.once("close", () => readyConnections.delete(connection));
      connection.on("error", () => connection.destroy());
      let input = "";
      connection.on("data", chunk => {
        input += chunk;
        if (input.length > 4096) return connection.destroy();
        if (!input.includes("\n")) return;
        try {
          const request = JSON.parse(input.slice(0, input.indexOf("\n")));
          const params = request.params;
          if (request.jsonrpc !== "2.0" || request.method !== "session.ready" ||
              typeof request.id !== "string" || params?.protocolVersion !== 1 ||
              params.token !== token || params.sessionId !== sessionId || params.pid !== process.pid ||
              !Number.isInteger(params.port) || params.port < 1 || params.port > 65535) {
            connection.destroy();
            return;
          }
          runtimeReady = true;
          connection.end(JSON.stringify({jsonrpc:"2.0",id:request.id,result:{ok:true}}) + "\n", cleanupWhenReady);
        } catch { connection.destroy(); }
      });
    });
    readyServer.once("error", () => {
      process.stderr.write("WorkBuddy runtime readiness listener failed\n");
      process.exit(1);
    });
    readyServer.listen(socketPath + "-ready");
    readyTimer = setTimeout(() => {
      process.stderr.write("WorkBuddy runtime readiness timed out\n");
      process.exit(1);
    }, 15000);
  }
  process.once("exit", cleanup);
  Object.assign(env, {
    WORKBUDDY_AT_REST_ENCRYPTION: protectionMode,
    CODEBUDDY_SIDECAR_CREDENTIAL_BOOTSTRAP_SOCKET: socketPath,
    CODEBUDDY_SIDECAR_READY_SOCKET: socketPath + "-ready",
    CODEBUDDY_SIDECAR_READY_TOKEN: token,
    CODEBUDDY_SIDECAR_READY_SESSION_ID: sessionId,
  });
  const bootstrapPayload = {
    version:1,
    symmetricKey:{keyId:crypto.createHash("sha256").update(key).digest("hex").slice(0,16),keyBase64:key.toString("base64")},
    asymmetricUnavailable:"missing-key",
  };
  bootstrapPayload[bootstrapField] = protectionMode;
  let message = JSON.stringify({version:1,sessionId,token,pid:process.pid,bootstrap:bootstrapPayload}) + "\n";
  key.fill(0);
  let done = false;
  let socket;
  const finish = success => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    socket && socket.destroy();
    message = "";
    credentialReady = success;
    if (success) cleanupWhenReady();
    if (!success) {
      process.stderr.write("WorkBuddy credential bootstrap failed\n");
      process.exit(1);
    }
  };
  const timer = setTimeout(() => finish(false), 4500);
  const connect = () => {
    if (done) return;
    socket = net.createConnection(socketPath);
    let reply = "";
    socket.once("connect", () => socket.end(message, () => { message = ""; }));
    const acceptReply = raw => {
      const text = String(raw || "").trim();
      if (!text) return false;
      try {
        const result = JSON.parse(text);
        if (result && result.ok === true && (legacyBootstrap || result.policy === protectionMode)) {
          finish(true);
          return true;
        }
      } catch {}
      return false;
    };
    socket.on("data", chunk => {
      reply += chunk;
      if (reply.length > 1024) return finish(false);
      if (!reply.includes("\n")) return;
      if (!acceptReply(reply.slice(0, reply.indexOf("\n")))) finish(false);
    });
    socket.once("end", () => {
      if (!done && (!legacyBootstrap || !acceptReply(reply))) finish(false);
    });
    socket.once("error", error => {
      socket.destroy();
      if (error.code === "ENOENT" || error.code === "ECONNREFUSED") setTimeout(connect, 20);
      else finish(false);
    });
  };
  setImmediate(connect);
})();
""".strip()


@dataclass(frozen=True)
class WorkBuddyBundle:
    """Resolved WorkBuddy Electron runtime and its bundled CLI script."""

    executable: str
    cli_path: str

    @property
    def cli_dir(self) -> Path:
        return Path(self.cli_path).resolve().parent.parent

    @property
    def is_lite_only(self) -> bool:
        dist_dir = self.cli_dir / "dist"
        return (
            (dist_dir / "codebuddy-lite-wb.mjs").is_file()
            and not (dist_dir / "codebuddy.js").is_file()
            and not (dist_dir / "codebuddy-headless.js").is_file()
        )


@dataclass(frozen=True)
class WorkBuddyLaunchSpec:
    """Complete ACP subprocess argv and environment for WorkBuddy."""

    executable: str
    command: tuple[str, ...]
    env: dict[str, str]
    bundle: Optional[WorkBuddyBundle] = None
    lite_only: bool = False


def _default_is_executable(path: str, platform_name: str) -> bool:
    if not path:
        return False
    p = Path(path)
    if not p.is_file():
        return False
    if platform_name == "win32":
        return True
    return os.access(path, os.X_OK)


def _resources_dir_for_executable(executable: str, platform_name: str) -> Path:
    exe_path = Path(executable)
    if platform_name == "darwin":
        return exe_path.parent.parent / "Resources"
    return exe_path.parent / "resources"


def _bundle_from_executable(
    executable: str,
    platform_name: str,
    is_executable: Callable[[str], bool],
) -> Optional[WorkBuddyBundle]:
    if platform_name == "win32" and not executable.lower().endswith(".exe"):
        return None
    if not is_executable(executable):
        return None
    resources_dir = _resources_dir_for_executable(executable, platform_name)
    cli_path = str(resources_dir / "app.asar.unpacked" / "cli" / "bin" / "codebuddy")
    if Path(cli_path).is_file() and (platform_name == "win32" or is_executable(cli_path)):
        return WorkBuddyBundle(executable=executable, cli_path=cli_path)
    return None


def _bundle_from_install_directory(
    directory: str,
    platform_name: str,
    is_executable: Callable[[str], bool],
) -> Optional[WorkBuddyBundle]:
    root = Path(directory)
    if platform_name == "darwin":
        candidates = [root / "Contents" / "MacOS" / "Electron"]
    elif platform_name == "win32":
        candidates = [root / name for name in WORKBUDDY_WINDOWS_EXE_NAMES]
    elif platform_name == "linux":
        candidates = [root / "workbuddy"]
    else:
        return None
    for candidate in candidates:
        bundle = _bundle_from_executable(str(candidate), platform_name, is_executable)
        if bundle is not None:
            return bundle
    return None


def _default_executable_candidates(
    env: Mapping[str, str],
    platform_name: str,
) -> list[str]:
    candidates: list[str] = []
    if platform_name == "darwin":
        home = Path(env.get("HOME") or str(Path.home()))
        for app_name in WORKBUDDY_MACOS_APP_NAMES:
            candidates.append(str(Path("/Applications") / app_name / "Contents" / "MacOS" / "Electron"))
            candidates.append(str(home / "Applications" / app_name / "Contents" / "MacOS" / "Electron"))
    elif platform_name == "win32":
        roots: list[Path] = []
        for base_var in ("LOCALAPPDATA", "ProgramFiles", "PROGRAMFILES"):
            base_val = env.get(base_var)
            if not base_val:
                continue
            base_path = Path(base_val)
            parent = base_path / "Programs" if base_var == "LOCALAPPDATA" else base_path
            for dir_name in WORKBUDDY_WINDOWS_DIR_NAMES:
                roots.append(parent / dir_name)
        for root in roots:
            for exe_name in WORKBUDDY_WINDOWS_EXE_NAMES:
                candidates.append(str(root / exe_name))
    elif platform_name == "linux":
        for root in WORKBUDDY_LINUX_ROOTS:
            candidates.append(str(Path(root) / "workbuddy"))
    return candidates


def resolve_workbuddy_bundle(
    *,
    configured_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
    is_executable: Optional[Callable[[str], bool]] = None,
    is_dir: Optional[Callable[[str], bool]] = None,
) -> tuple[Optional[str], Optional[WorkBuddyBundle], list[str]]:
    """Resolve WorkBuddy executable + bundled CLI, or an explicit compatible CLI.

    Returns ``(executable_path, bundle_or_none, checked_candidates)``.
    Never falls back to an unrelated global ``codebuddy`` or bare ``Electron``.
    """
    active_env = env or os.environ
    plat = platform_name or sys.platform
    exe_check = is_executable or (lambda cand: _default_is_executable(cand, plat))
    dir_check = is_dir or os.path.isdir
    checked: list[str] = []

    raw_configured = (
        configured_path
        if configured_path is not None
        else active_env.get(WORKBUDDY_COMMAND_ENV)
    )
    configured = str(raw_configured).strip() if raw_configured else ""
    if configured:
        expanded = os.path.expandvars(os.path.expanduser(configured))
        checked.append(expanded)
        if dir_check(expanded):
            bundle = _bundle_from_install_directory(expanded, plat, exe_check)
            if bundle is not None:
                return bundle.executable, bundle, checked
            return None, None, checked

        resolved_cmd = expanded
        if not os.path.isabs(expanded) and os.sep not in expanded:
            resolved_cmd = shutil.which(expanded, path=gui_safe_path(dict(active_env))) or expanded
            if resolved_cmd != expanded:
                checked.append(resolved_cmd)
        bundle = _bundle_from_executable(resolved_cmd, plat, exe_check)
        if bundle is not None:
            return bundle.executable, bundle, checked
        if exe_check(resolved_cmd):
            # Explicit standalone ACP-compatible CLI override.
            return resolved_cmd, None, checked
        return None, None, checked

    for candidate in _default_executable_candidates(active_env, plat):
        checked.append(candidate)
        bundle = _bundle_from_executable(candidate, plat, exe_check)
        if bundle is not None:
            return bundle.executable, bundle, checked

    return None, None, checked


def resolve_workbuddy_cli_resolution(
    configured_path: Optional[str] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
) -> CliResolution:
    """Return a ``CliResolution`` compatible with ``ahub.cli_runtime_registry``."""
    executable, _bundle, checked = resolve_workbuddy_bundle(
        configured_path=configured_path,
        env=env,
        platform_name=platform_name,
    )
    return CliResolution(name="workbuddy", path=executable, checked=checked)


def _select_workbuddy_config_dir(
    env: Mapping[str, str],
    platform_name: str,
) -> str:
    explicit = (env.get("WORKBUDDY_CONFIG_DIR") or "").strip()
    if explicit:
        return os.path.abspath(os.path.expandvars(os.path.expanduser(explicit)))
    home = Path(env.get("HOME") or env.get("USERPROFILE") or str(Path.home()))
    if platform_name == "linux":
        return str((home / ".workbuddy").resolve())
    # WorkBuddy Desktop stores state in ~/.workbuddy or ~/.workbuddy-ai depending
    # on installer generation; prefer whichever already exists on disk.
    for dir_name in (".workbuddy", ".workbuddy-ai"):
        candidate = home / dir_name
        if candidate.is_dir():
            return str(candidate.resolve())
    return str((home / ".workbuddy-ai").resolve())


def _safe_product_config_path(
    config_root: str,
    env: Mapping[str, str],
    platform_name: str,
) -> Optional[str]:
    if env.get("ACC_PRODUCT_CONFIG_PATH") is not None or any(
        env.get(name) is not None
        for name in ("ACC_PRODUCT_CONFIG_V3", "ACC_PRODUCT_CONFIG_V2", "ACC_PRODUCT_CONFIG")
    ):
        return None
    root_path = Path(config_root)
    cache_dir = root_path / "cache"
    candidate = cache_dir / "acc-product-config-v3.json"
    try:
        uid = os.getuid() if hasattr(os, "getuid") else None
        for directory in (root_path, cache_dir):
            st = os.lstat(directory)
            if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
                return None
            if platform_name != "win32":
                if (st.st_mode & 0o022) != 0:
                    return None
                if uid is not None and st.st_uid != uid:
                    return None
        st = os.lstat(candidate)
        if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode) or st.st_size <= 0:
            return None
        if platform_name != "win32":
            if (st.st_mode & 0o077) != 0:
                return None
            if uid is not None and st.st_uid != uid:
                return None
        return str(candidate)
    except OSError:
        return None


def workbuddy_environment(
    base_env: Optional[Mapping[str, str]] = None,
    *,
    platform_name: Optional[str] = None,
) -> dict[str, str]:
    """Build isolated WorkBuddy environment variables matching CodexHost."""
    plat = platform_name or sys.platform
    env = dict(base_env or os.environ)
    config_root = _select_workbuddy_config_dir(env, plat)
    env["CODEBUDDY_CONFIG_DIR"] = config_root
    env["WORKBUDDY_CONFIG_DIR"] = config_root
    env.setdefault("DISABLE_AUTOUPDATER", "1")
    return env


def build_workbuddy_acp_launch(
    *,
    configured_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    extra_args: Sequence[str] = (),
    platform_name: Optional[str] = None,
    is_executable: Optional[Callable[[str], bool]] = None,
    is_dir: Optional[Callable[[str], bool]] = None,
) -> WorkBuddyLaunchSpec:
    """Build the exact ACP subprocess argv & env for WorkBuddy."""
    plat = platform_name or sys.platform
    base_env = dict(env or os.environ)
    executable, bundle, checked = resolve_workbuddy_bundle(
        configured_path=configured_path,
        env=base_env,
        platform_name=plat,
        is_executable=is_executable,
        is_dir=is_dir,
    )
    if not executable:
        checked_str = ", ".join(checked[-5:]) or "standard install directories"
        raise FileNotFoundError(
            f"WorkBuddy desktop app or bundled CLI was not found (checked: {checked_str})"
        )

    child_env = workbuddy_environment(base_env, platform_name=plat)
    acp_args: list[str] = ["--acp", *[str(a) for a in extra_args if str(a)]]

    if bundle is None:
        return WorkBuddyLaunchSpec(
            executable=executable,
            command=(executable, *acp_args),
            env=child_env,
            bundle=None,
            lite_only=False,
        )

    lite_only = bundle.is_lite_only
    serve = lite_only and "--acp" in acp_args and "--serve" not in acp_args

    product_cfg = _safe_product_config_path(child_env["WORKBUDDY_CONFIG_DIR"], child_env, plat)
    if product_cfg:
        child_env["ACC_PRODUCT_CONFIG_PATH"] = product_cfg
    if lite_only:
        child_env["CODEBUDDY_FORCE_LITE_WB_BUNDLE"] = "1"
    if serve:
        gateway_pw = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
        child_env["CODEBUDDY_GATEWAY_AUTH"] = "password"
        child_env["CODEBUDDY_GATEWAY_PASSWORD"] = gateway_pw
        child_env["CODEBUDDY_GATEWAY_BASE_PATH"] = ""
    child_env["ELECTRON_RUN_AS_NODE"] = "1"

    command: list[str] = [
        executable,
        "--eval",
        f"{WORKBUDDY_CREDENTIAL_PRELOAD}\nrequire(process.argv[1]);",
        bundle.cli_path,
        *acp_args,
    ]
    if serve:
        command.extend(["--serve", "--host", "127.0.0.1", "--port", "0", "--auth", "password"])

    return WorkBuddyLaunchSpec(
        executable=executable,
        command=tuple(command),
        env=child_env,
        bundle=bundle,
        lite_only=lite_only,
    )


def probe_workbuddy_version(
    configured_path: Optional[str] = None,
    *,
    timeout_seconds: float = 5.0,
    env: Optional[Mapping[str, str]] = None,
) -> tuple[bool, Optional[str]]:
    """Run ``--version`` safely against WorkBuddy's bundled CLI without opening GUI."""
    executable, bundle, _checked = resolve_workbuddy_bundle(
        configured_path=configured_path,
        env=env,
    )
    if not executable:
        return False, "WorkBuddy executable was not found"

    probe_env = workbuddy_environment(env)
    if bundle is not None:
        probe_env["ELECTRON_RUN_AS_NODE"] = "1"
        cmd = [executable, bundle.cli_path, "--version"]
    else:
        cmd = [executable, "--version"]

    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_seconds,
            env=probe_env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Version probe timed out after {timeout_seconds:g}s"
    except OSError as exc:
        return False, str(exc)

    output = (res.stdout or "").strip()
    if res.returncode == 0 and output:
        return True, output[:500]

    # Fallback: read desktop app version if --version failed or printed empty
    if bundle is not None:
        app_pkg = Path(bundle.executable).parent.parent / "Resources" / "app" / "package.json"
        if app_pkg.is_file():
            try:
                data = json.loads(app_pkg.read_text(encoding="utf-8"))
                ver = data.get("version")
                if ver:
                    return True, str(ver)
            except Exception:
                pass
    return res.returncode == 0, output[:500] or f"Probe exited with {res.returncode}"
