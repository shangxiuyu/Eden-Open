"use strict";

const path = require("path");
const { spawnSync } = require("child_process");

const REQUIRED_PYTHON_MODULES = [
  "fastapi",
  "sqlalchemy",
  "alembic",
  "uvicorn",
  "aiohttp",
  "PIL",
];
const BIND_PROBE_TIMEOUT_MS = 5000;
const MODEL_ENV_KEYS = [
  "OPENAI_API_KEY",
  "ANTHROPIC_API_KEY",
  "ANTHROPIC_AUTH_TOKEN",
  "DEEPSEEK_API_KEY",
  "GEMINI_API_KEY",
  "GOOGLE_API_KEY",
  "MOONSHOT_API_KEY",
  "KIMI_API_KEY",
  "DASHSCOPE_API_KEY",
  "QWEN_API_KEY",
  "MINIMAX_API_KEY",
  "OPENROUTER_API_KEY",
  "OPENAI_BASE_URL",
  "OPENAI_API_BASE",
  "ANTHROPIC_BASE_URL",
  "ANTHROPIC_MODEL",
  "DEEPSEEK_API_BASE",
  "GOOGLE_API_BASE",
  "GEMINI_API_BASE",
  "MOONSHOT_API_BASE",
  "KIMI_API_BASE",
  "DASHSCOPE_API_BASE",
  "QWEN_API_BASE",
  "MINIMAX_API_BASE",
  "OPENROUTER_API_BASE",
];

function unique(values) {
  return [...new Set(values.filter(Boolean))];
}

function pythonCandidates({ platform, env = process.env }) {
  const candidates = [env.AHUB_PYTHON];

  if (platform === "darwin") {
    candidates.push(
      "/opt/homebrew/bin/python3",
      "/usr/local/bin/python3",
      "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3",
      "/usr/bin/python3"
    );
  } else if (platform === "win32") {
    candidates.push("python.exe", "python");
  } else {
    candidates.push("/usr/bin/python3", "python3");
  }

  candidates.push("python3");
  return unique(candidates);
}

function probePythonRuntime(executable, run = spawnSync) {
  const probe = ["-c", `import ${REQUIRED_PYTHON_MODULES.join(", ")}`];
  const result = run(executable, probe, {
    encoding: "utf8",
    stdio: "pipe",
    timeout: 5000,
  });

  if (result && result.status === 0 && !result.error) {
    return { ok: true };
  }

  const detail = String(
    (result && (result.stderr || (result.error && result.error.message))) || "required modules are unavailable"
  ).trim();
  return { ok: false, detail };
}
/**
 * Some macOS Python distributions (e.g. python.org installer) are signed with
 * the hardened runtime but lack network entitlements. macOS firewall can block
 * them from binding sockets, producing EPERM. Test binding a random loopback
 * port before selecting an interpreter for the desktop backend.
 */
function probeNetworkBind(executable, run = spawnSync) {
  const probe = [
    "-c",
    "import socket, sys; s = socket.socket(); s.bind(('127.0.0.1', 0)); s.close(); sys.exit(0)",
  ];
  const result = run(executable, probe, {
    encoding: "utf8",
    stdio: "pipe",
    timeout: BIND_PROBE_TIMEOUT_MS,
  });

  if (result && result.status === 0 && !result.error) {
    return { ok: true };
  }

  const detail = String(
    (result && (result.stderr || (result.error && result.error.message))) || "bind probe failed"
  ).trim();
  return { ok: false, detail };
}

function parseEnvOutput(stdout) {
  const result = {};
  for (const line of String(stdout || "").split(/\r?\n/)) {
    if (!line) continue;
    const index = line.indexOf("=");
    if (index <= 0) continue;
    result[line.slice(0, index)] = line.slice(index + 1);
  }
  return result;
}

function collectLoginShellModelEnv({
  platform = process.platform,
  env = process.env,
  run = spawnSync,
} = {}) {
  if (platform !== "darwin") return {};
  const shell = env.SHELL || "/bin/zsh";
  const result = run(shell, ["-lic", "env"], {
    encoding: "utf8",
    stdio: "pipe",
    timeout: 5000,
    maxBuffer: 1024 * 1024,
  });
  if (!result || result.error || result.status !== 0) return {};
  const shellEnv = parseEnvOutput(result.stdout);
  const picked = {};
  for (const key of MODEL_ENV_KEYS) {
    if (!env[key] && shellEnv[key]) {
      picked[key] = shellEnv[key];
    }
  }
  return picked;
}


function resolveBackendRuntime({
  isPackaged,
  resourcesPath,
  platform = process.platform,
  env = process.env,
  existsSync,
  probeRuntime = probePythonRuntime,
  probeBind = probeNetworkBind,
}) {
  if (isPackaged) {
    const executableName = platform === "win32" ? "ahub-backend.exe" : "ahub-backend";
    const hermesExecutableName = platform === "win32" ? "hermes.exe" : "hermes";
    const executable = path.join(resourcesPath, "backend", "ahub-backend", executableName);
    if (!existsSync(executable)) {
      return {
        ok: false,
        code: "BUNDLED_RUNTIME_MISSING",
        message: "桌面端安装包缺少内置后端运行时，请重新安装完整版本。",
      };
    }
    const hermesExecutable = path.join(
      resourcesPath,
      "backend",
      "ahub-backend",
      hermesExecutableName
    );
    if (!existsSync(hermesExecutable)) {
      return {
        ok: false,
        code: "BUNDLED_HERMES_RUNTIME_MISSING",
        message: "桌面端安装包缺少内置 Hermes ACP 运行时，请重新安装完整版本。",
      };
    }
    return {
      ok: true,
      executable,
      hermesExecutable,
      args: [],
      migrationArgs: ["--migrate-only"],
    };
  }

  const failures = [];
  for (const executable of pythonCandidates({ platform, env })) {
    if (executable.includes(path.sep) && !existsSync(executable)) continue;
    const probe = probeRuntime(executable);
    if (probe.ok) {
      if (platform === "darwin") {
        const bind = probeBind(executable);
        if (!bind.ok) {
          failures.push(`${executable}: modules OK, but macOS blocked socket bind (${bind.detail}). Use Homebrew Python or allow network access in System Settings.`);
          continue;
        }
      }
      return {
        ok: true,
        executable,
        args: ["-m", "ahub.cli", "web"],
        migrationArgs: ["-m", "ahub.cli", "db", "prepare-local"],
      };
    }
    failures.push(`${executable}: ${probe.detail || "probe failed"}`);
  }

  return {
    ok: false,
    code: "PYTHON_RUNTIME_UNAVAILABLE",
    message: "未找到包含 Ahub 依赖且能绑定网络端口的 Python 运行时。macOS 用户建议使用 Homebrew 安装的 Python，或在系统设置中允许 Python 接受传入网络连接。",
    detail: failures.join(" | "),
  };
}

module.exports = {
  REQUIRED_PYTHON_MODULES,
  MODEL_ENV_KEYS,
  collectLoginShellModelEnv,
  probePythonRuntime,
  probeNetworkBind,
  pythonCandidates,
  resolveBackendRuntime,
};
