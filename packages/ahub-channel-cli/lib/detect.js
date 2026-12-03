import { access, readFile } from "node:fs/promises";
import { join } from "node:path";
import { spawn } from "node:child_process";

async function exists(path) {
  try {
    await access(path);
    return true;
  } catch {
    return false;
  }
}

async function commandExists(command, args = ["--help"]) {
  return new Promise((resolve) => {
    let settled = false;
    const child = spawn(command, args, { stdio: "ignore" });
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      child.kill("SIGTERM");
      resolve(false);
    }, 3000);
    child.on("error", () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(false);
    });
    child.on("exit", () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(true);
    });
  });
}

async function packageMentions(cwd, needle) {
  const pyproject = join(cwd, "pyproject.toml");
  const packageJson = join(cwd, "package.json");
  for (const file of [pyproject, packageJson]) {
    try {
      const text = await readFile(file, "utf8");
      if (text.toLowerCase().includes(needle)) return true;
    } catch {
      // ignore missing files
    }
  }
  return false;
}

export async function detectEnvironment(cwd) {
  const nanobotTree = await exists(join(cwd, "nanobot", "channels", "manager.py"));
  const nanobotModule =
    await commandExists("python3", ["-m", "nanobot", "agent", "--help"]) ||
    await commandExists("python", ["-m", "nanobot", "agent", "--help"]);
  const hermesCli = await commandExists("hermes", ["--help"]);
  const hermesProject = await exists(join(cwd, "gateway", "platform_registry.py"));
  const acp = hermesCli || await packageMentions(cwd, "acp");

  return {
    cwd,
    signals: {
      nanobotTree,
      nanobotModule,
      hermesCli,
      hermesProject,
      acp,
      stdio: true,
    },
  };
}
