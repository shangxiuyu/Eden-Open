"use strict";

const fs = require("fs");
const path = require("path");

function uniquePaths(paths) {
  const seen = new Set();
  return paths.filter((candidate) => {
    if (!candidate) return false;
    const normalized = path.resolve(candidate);
    if (seen.has(normalized)) return false;
    seen.add(normalized);
    return true;
  });
}

function downloadCheckoutDatabases(homePath, {
  existsSync = fs.existsSync,
  readdirSync = fs.readdirSync,
} = {}) {
  const downloadsPath = path.join(homePath, "Downloads");
  if (!existsSync(downloadsPath)) return [];

  try {
    return readdirSync(downloadsPath, { withFileTypes: true })
      .filter((entry) => entry.isDirectory() && /^(ahub|eden)([-_.].*)?$/i.test(entry.name))
      .map((entry) => path.join(downloadsPath, entry.name, "ahub.db"));
  } catch (_) {
    return [];
  }
}

function legacyDatabaseCandidates({
  rootDir,
  appDataPath,
  homePath,
  targetDatabasePath,
  existsSync = fs.existsSync,
  readdirSync = fs.readdirSync,
} = {}) {
  const candidates = [
    rootDir && path.join(rootDir, "ahub.db"),
    appDataPath && path.join(appDataPath, "AHub", "ahub.db"),
    appDataPath && path.join(appDataPath, "Eden", "ahub.db"),
    ...downloadCheckoutDatabases(homePath || "", { existsSync, readdirSync }),
  ];
  const target = targetDatabasePath ? path.resolve(targetDatabasePath) : "";

  return uniquePaths(candidates).filter((candidate) => {
    const resolved = path.resolve(candidate);
    return resolved !== target && existsSync(resolved);
  });
}

module.exports = {
  downloadCheckoutDatabases,
  legacyDatabaseCandidates,
};
