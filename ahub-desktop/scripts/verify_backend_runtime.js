"use strict";

const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");

const executable = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  process.platform === "win32" ? "ahub-backend.exe" : "ahub-backend"
);
const hermesExecutable = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  process.platform === "win32" ? "hermes.exe" : "hermes"
);
const piAgentScript = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  "_internal",
  "ahub",
  "pi_runtime",
  "pi_agent.mjs"
);
const piCodingBridge = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  "_internal",
  "ahub",
  "pi_runtime",
  "pi_coding_bridge.mjs"
);
const piCodingCli = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  "_internal",
  "ahub",
  "pi_runtime",
  "node_modules",
  "@earendil-works",
  "pi-coding-agent",
  "dist",
  "cli.js"
);

const frontendIndex = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  "_internal",
  "ahub",
  "frontend",
  "dist",
  "index.html"
);

// The Eden Channel plugin ships with the app, not with DeepSeek Harness: the
// one-click installer overlays it onto the user's checkout. Without it the
// install would produce a Harness that cannot talk to Eden.
const deepseekHarnessPayload = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  "_internal",
  "ahub",
  "deepseek_harness_payload",
  "eden-channel",
  "src",
  "bin.ts"
);

if (!fs.existsSync(executable)) {
  console.error(
    "Missing bundled Ahub backend runtime. Run the release environment's " +
    "Python build command: python3 ahub-desktop/scripts/build_backend_runtime.py"
  );
  process.exit(1);
}

if (!fs.existsSync(hermesExecutable)) {
  console.error(
    "Missing bundled Hermes ACP runtime. Rebuild it with: " +
    "python3 ahub-desktop/scripts/build_backend_runtime.py"
  );
  process.exit(1);
}

if (!fs.existsSync(piAgentScript) || !fs.existsSync(piCodingBridge)) {
  console.error(
    "Missing bundled Pi bridge scripts. Rebuild with: " +
    "python3 scripts/build_backend_runtime.py"
  );
  process.exit(1);
}

if (process.env.EDEN_BUNDLE_PI_NODE_MODULES === "1" && !fs.existsSync(piCodingCli)) {
  console.error(
    "Missing bundled Pi Coding Agent runtime. Rebuild it with: " +
    "npm run prepare:backend-runtime"
  );
  process.exit(1);
}

if (!fs.existsSync(frontendIndex)) {
  console.error(
    "Missing bundled frontend production build (index.html). Copy it with: " +
    "cp -r ahub/frontend/dist ahub-desktop/backend-runtime/ahub-backend/_internal/ahub/frontend/"
  );
  process.exit(1);
}

if (!fs.existsSync(deepseekHarnessPayload)) {
  console.error(
    "Missing bundled DeepSeek Harness Eden Channel plugin. Rebuild it with: " +
    "python3 ahub-desktop/scripts/build_backend_runtime.py"
  );
  process.exit(1);
}

// When standalone Resources/bin/node is unbundled, packaged builds execute Pi and
// DeepSeek Harness using Electron's embedded Node (ELECTRON_RUN_AS_NODE=1).
// Verify whichever runtime ships meets the ^22.19.0 || >=24.0.0 floor.
const nodeRuntime = path.join(__dirname, "..", "bin", "node");
const electronBinary = path.join(
  __dirname,
  "..",
  "node_modules",
  ".bin",
  process.platform === "win32" ? "electron.cmd" : "electron"
);

function parseNodeVersion(binaryPath, extraEnv = {}) {
  try {
    const raw = execFileSync(binaryPath, ["--version"], {
      encoding: "utf8",
      env: { ...process.env, ...extraEnv },
    }).trim();
    const match = /^v(\d+)\.(\d+)/.exec(raw);
    return match ? [Number(match[1]), Number(match[2])] : null;
  } catch (error) {
    return null;
  }
}

const useBundledBinNode = process.env.EDEN_BUNDLE_NODE === "1" || fs.existsSync(nodeRuntime);
const nodeVersion = fs.existsSync(nodeRuntime)
  ? parseNodeVersion(nodeRuntime)
  : fs.existsSync(electronBinary)
    ? parseNodeVersion(electronBinary, { ELECTRON_RUN_AS_NODE: "1" })
    : null;
const nodeMeetsFloor =
  nodeVersion && (nodeVersion[0] >= 24 || (nodeVersion[0] === 22 && nodeVersion[1] >= 19));

if (!nodeMeetsFloor || (process.env.EDEN_BUNDLE_NODE === "1" && !fs.existsSync(nodeRuntime))) {
  console.error(
    `Runtime Node is ${nodeVersion ? `v${nodeVersion.join(".")}` : "missing or unrunnable"} ` +
    `(checked ${useBundledBinNode ? nodeRuntime : electronBinary}), ` +
    "but ahub/pi_runtime and DeepSeek Harness require ^22.19.0 || >=24.0.0."
  );
  process.exit(1);
}

const lifestyleSkillNames = [
  "taobao-ai",
  "dingdong-ai",
  "jd-ai",
  "meituan-ai",
  "keep-ai",
  "wechat-summary",
  "flyai",
];

for (const skillName of lifestyleSkillNames) {
  const skillDir = path.join(
    __dirname,
    "..",
    "backend-runtime",
    "ahub-backend",
    "_internal",
    "builtin_lifestyle_skills",
    skillName
  );
  if (!fs.existsSync(path.join(skillDir, "SKILL.md"))) {
    console.error(`Missing bundled lifestyle skill: ${skillName}`);
    process.exit(1);
  }
  if (fs.existsSync(path.join(skillDir, ".env")) || fs.existsSync(path.join(skillDir, "data"))) {
    console.error(`Bundled lifestyle skill ${skillName} leaked developer .env or data directory`);
    process.exit(1);
  }
}

const bundledTreeSkillDir = path.join(
  __dirname,
  "..",
  "backend-runtime",
  "ahub-backend",
  "_internal",
  "ahub",
  "agent_skills",
  "tree"
);
if (
  !fs.existsSync(path.join(bundledTreeSkillDir, "SKILL.md")) ||
  !fs.existsSync(path.join(bundledTreeSkillDir, "scripts", "tree"))
) {
  console.error("Missing bundled Tree skill under _internal/ahub/agent_skills/tree");
  process.exit(1);
}

const smokeHome = fs.mkdtempSync(path.join(require("os").tmpdir(), "eden-smoke-"));
let smokeResult = "";
try {
  smokeResult = execFileSync(executable, ["--smoke-check"], {
    encoding: "utf8",
    timeout: 60000,
    env: { ...process.env, EDEN_HOME: smokeHome },
  }).trim();
} finally {
  fs.rmSync(smokeHome, { recursive: true, force: true });
}
if (!smokeResult.includes('"status": "ok"')) {
  console.error(`Bundled backend smoke check failed: ${smokeResult}`);
  process.exit(1);
}
execFileSync(hermesExecutable, ["--version"], {
  encoding: "utf8",
  timeout: 30000,
});

