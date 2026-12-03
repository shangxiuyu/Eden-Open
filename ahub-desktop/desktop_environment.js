const fs = require("fs");
const path = require("path");

const DEFAULT_PATH_ENTRIES = [
  "/opt/homebrew/bin",
  "/opt/homebrew/sbin",
  "/usr/local/bin",
  "/usr/local/sbin",
  "/usr/bin",
  "/bin",
  "/usr/sbin",
  "/sbin",
];

function buildDesktopPath(currentPath = "", delimiter = path.delimiter) {
  const inherited = String(currentPath)
    .split(delimiter)
    .filter((entry) => entry && !entry.includes("/.openclaw/"));
  return [...new Set([...DEFAULT_PATH_ENTRIES, ...inherited])].join(delimiter);
}

function resolveDesktopDatabasePath({ isPackaged, userDataPath, developmentDatabasePath } = {}) {
  const defaultPath = path.join(userDataPath, "ahub.db");
  if (isPackaged || !developmentDatabasePath) return defaultPath;
  return path.resolve(developmentDatabasePath);
}

// Eden's production hub: the only hub a packaged build may talk to.
const PINNED_CLOUD_URL = "http://47.93.187.177:3405/v1";

// Which cloud hub this process may talk to. A packaged app is a shipped product
// talking to one account system, so its hub is not a launch-time preference --
// an ambient EDEN_CLOUD_URL repoints it at whatever hub happens to be near, and
// the device then presents a token the other hub can never redeem. Nothing in
// the exchange can tell it that, so it looks like a bad model key forever.
// Overriding stays possible for support, but only when asked for by name.
function resolveDesktopCloudUrl({ isPackaged, env = {} } = {}) {
  const configured = String(env.EDEN_CLOUD_URL || "").trim();
  const overridesAllowed = !isPackaged || String(env.EDEN_ALLOW_HUB_OVERRIDE || "").trim() === "1";
  if (overridesAllowed && configured) {
    return {
      url: configured,
      source: isPackaged ? "override" : "development",
      envOverridesAllowed: true,
    };
  }
  return { url: PINNED_CLOUD_URL, source: "pinned", envOverridesAllowed: overridesAllowed };
}

// The static download mount shares an origin with the hub but not its /v1 API
// prefix: the gateway serves /downloads from a StaticFiles mount, not a route.
function downloadsBaseUrl(hubUrl) {
  return String(hubUrl || "").trim().replace(/\/+$/, "").replace(/\/v1$/, "");
}

// Where the "is there a newer build?" manifest lives, relative to the static mount.
const UPDATE_MANIFEST_PATH = "/downloads/latest.json";

// The update channel follows the same hub the app already talks to, so a build
// can only be told to update by the hub it trusts. Repointing it is the same
// named, deliberate act as repointing the hub itself.
function resolveDesktopUpdateFeed({ isPackaged, env = {} } = {}) {
  const cloud = resolveDesktopCloudUrl({ isPackaged, env });
  const base = downloadsBaseUrl(cloud.url);
  const override = String(env.EDEN_UPDATE_FEED_URL || "").trim();

  if (!override || !cloud.envOverridesAllowed) {
    return {
      feedUrl: `${base}${UPDATE_MANIFEST_PATH}`,
      downloadsBaseUrl: base,
      source: cloud.source,
    };
  }

  // A relative download url in the manifest belongs to whichever origin served
  // that manifest, not to the hub -- otherwise a redirected channel would hand
  // the user a link back to production.
  let origin = base;
  try {
    origin = new URL(override).origin;
  } catch (_) {
    // Unparseable override: keep the hub-derived base rather than throwing.
  }
  return { feedUrl: override, downloadsBaseUrl: origin, source: "override" };
}

function findBundledCliNode(executablePath, { existsSync = fs.existsSync, platform = process.platform } = {}) {
  if (!executablePath) return null;
  const isWin = platform === "win32";
  const binaryName = isWin ? "node.exe" : "node";
  const appDir = path.dirname(executablePath);
  const candidates = [
    path.resolve(appDir, "..", "Resources", "bin", binaryName),
    path.resolve(appDir, "resources", "bin", binaryName),
    path.resolve(appDir, "bin", binaryName),
  ];
  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      return candidate;
    }
  }
  return null;
}

function findSystemNodeBinary({ existsSync = fs.existsSync, platform = process.platform } = {}) {
  const candidates = platform === "win32"
    ? [
        process.env.ProgramFiles && path.join(process.env.ProgramFiles, "nodejs", "node.exe"),
        process.env["ProgramFiles(x86)"] && path.join(process.env["ProgramFiles(x86)"], "nodejs", "node.exe"),
      ]
    : [
        "/opt/homebrew/bin/node",
        "/usr/local/bin/node",
        "/usr/bin/node",
      ];
  for (const candidate of candidates) {
    if (candidate && existsSync(candidate)) {
      return candidate;
    }
  }
  return null;
}

function findMacElectronHelper(executablePath, { existsSync = fs.existsSync } = {}) {
  if (!executablePath) return null;
  const frameworksDir = path.resolve(path.dirname(executablePath), "..", "Frameworks");
  const helperCandidates = [
    path.join(frameworksDir, "Eden Helper.app", "Contents", "MacOS", "Eden Helper"),
    path.join(frameworksDir, "Electron Helper.app", "Contents", "MacOS", "Electron Helper"),
  ];
  for (const candidate of helperCandidates) {
    if (existsSync(candidate)) {
      return candidate;
    }
  }
  return null;
}

function resolvePiNodeEnvironment({
  executablePath,
  env = {},
  platform = process.platform,
  existsSync = fs.existsSync,
} = {}) {
  const configuredPath = String(env.AHUB_PI_NODE_PATH || "").trim();
  if (configuredPath) {
    const result = { AHUB_PI_NODE_PATH: configuredPath };
    if (String(env.AHUB_PI_NODE_RUN_AS_NODE || "").trim() === "1") {
      result.AHUB_PI_NODE_RUN_AS_NODE = "1";
    }
    return result;
  }

  // 1. Development launches run through npm, which exposes the real Node binary.
  const npmNodePath = String(env.npm_node_execpath || "").trim();
  if (npmNodePath && npmNodePath !== executablePath) {
    return { AHUB_PI_NODE_PATH: npmNodePath };
  }

  // 2. Pure standalone CLI node bundled inside Resources/bin/node (Industry standard, e.g. VS Code).
  // Strictly headless, zero WindowServer registration, 100% immune to Dock flicker.
  const bundledCliNode = findBundledCliNode(executablePath, { existsSync, platform });
  if (bundledCliNode) {
    return { AHUB_PI_NODE_PATH: bundledCliNode };
  }

  // 3. System-installed real Node binary (Homebrew / usr / ProgramFiles).
  const systemNode = findSystemNodeBinary({ existsSync, platform });
  if (systemNode) {
    return { AHUB_PI_NODE_PATH: systemNode };
  }

  // 4. For packaged macOS builds without standalone or system Node:
  // Fall back to Electron Helper with LSUIElement: true.
  if (platform === "darwin" && executablePath) {
    const helperPath = findMacElectronHelper(executablePath, { existsSync });
    if (helperPath) {
      return {
        AHUB_PI_NODE_PATH: helperPath,
        AHUB_PI_NODE_RUN_AS_NODE: "1",
      };
    }
  }

  // 5. Ultimate fallback.
  return {
    AHUB_PI_NODE_PATH: executablePath,
    AHUB_PI_NODE_RUN_AS_NODE: "1",
  };
}

module.exports = {
  DEFAULT_PATH_ENTRIES,
  PINNED_CLOUD_URL,
  UPDATE_MANIFEST_PATH,
  buildDesktopPath,
  downloadsBaseUrl,
  resolveDesktopCloudUrl,
  resolveDesktopDatabasePath,
  resolveDesktopUpdateFeed,
  resolvePiNodeEnvironment,
};
