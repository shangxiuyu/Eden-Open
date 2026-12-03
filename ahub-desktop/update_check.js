"use strict";

// Version discovery for the desktop shell. There is no in-place installer here
// (macOS would refuse an unsigned update), so this only ever answers one
// question -- "is there a newer build than the one running?" -- and hands the
// user a link. Nothing in this module may throw, reject, or block startup: a
// broken update channel has to be indistinguishable from no update at all.

const fs = require("fs");
const path = require("path");

const UPDATE_PREFS_FILENAME = "update-prefs.json";
const UPDATE_PREFS_VERSION = 1;
const REQUEST_TIMEOUT_MS = 5000;
// A captive portal or a mis-mounted static host can answer 200 with a whole
// HTML page. Refuse to buffer more than a manifest could plausibly need.
const MAX_MANIFEST_BYTES = 64 * 1024;
const MAX_NOTES_CHARS = 60;

function safeLog(log, message) {
  try {
    if (log && typeof log.log === "function") log.log(message);
  } catch (_) {
    // Logging must never be the thing that breaks a launch.
  }
}

// ---------------------------------------------------------------------------
// Version comparison
// ---------------------------------------------------------------------------

function versionSegments(value) {
  const core = String(value == null ? "" : value)
    .trim()
    .replace(/^[vV]/, "")
    .split(/[-+]/, 1)[0];
  if (!core) return [];
  return core.split(".").map((segment) => {
    const parsed = Number(segment);
    return Number.isInteger(parsed) && parsed >= 0 ? parsed : 0;
  });
}

// Numeric comparison, not lexical: "1.10.0" is newer than "1.9.0". Pre-release
// and build suffixes are discarded, so "1.0.1-beta" compares equal to "1.0.1" --
// correct for a channel that only ever publishes release DMGs. Total and
// non-throwing: anything unparseable is treated as zero.
function compareVersions(a, b) {
  const left = versionSegments(a);
  const right = versionSegments(b);
  const width = Math.max(left.length, right.length);
  for (let index = 0; index < width; index += 1) {
    const l = left[index] || 0;
    const r = right[index] || 0;
    if (l !== r) return l < r ? -1 : 1;
  }
  return 0;
}

// ---------------------------------------------------------------------------
// Manifest
// ---------------------------------------------------------------------------

function nonEmptyString(value) {
  return typeof value === "string" && value.trim() !== "";
}

// Returns a normalized manifest, or null for anything that is not one -- HTML
// from a directory listing, a truncated body, a JSON array, a missing version.
function parseUpdateManifest(text) {
  let parsed;
  try {
    parsed = JSON.parse(String(text == null ? "" : text));
  } catch (_) {
    return null;
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
  if (!nonEmptyString(parsed.version) || !nonEmptyString(parsed.url)) return null;

  const manifest = { version: parsed.version.trim(), url: parsed.url.trim() };

  if (parsed.size !== undefined) {
    if (!Number.isInteger(parsed.size) || parsed.size < 0) return null;
    manifest.size = parsed.size;
  }
  // Optional strings are rejected only for being the wrong type; an empty one is
  // simply absent, because the publisher has nothing to say.
  for (const key of ["sha256", "pubDate", "notes"]) {
    const value = parsed[key];
    if (value === undefined) continue;
    if (typeof value !== "string") return null;
    const trimmed = value.trim();
    if (trimmed) manifest[key] = trimmed;
  }
  return manifest;
}

function truncateNotes(notes, limit = MAX_NOTES_CHARS) {
  const text = String(notes == null ? "" : notes).trim();
  return text.length <= limit ? text : `${text.slice(0, limit - 1)}…`;
}

// `available` drives the menu entry; `notify` additionally accounts for having
// already told the user about this exact version.
function evaluateUpdate({ manifest, currentVersion, lastNotifiedVersion } = {}) {
  if (!manifest) return { available: false, notify: false };
  if (compareVersions(manifest.version, currentVersion) <= 0) {
    return { available: false, notify: false };
  }

  const decision = {
    available: true,
    notify: lastNotifiedVersion !== manifest.version,
    version: manifest.version,
    url: manifest.url,
  };
  if (manifest.size !== undefined) decision.size = manifest.size;
  if (manifest.sha256) decision.sha256 = manifest.sha256;
  if (manifest.notes) decision.notes = manifest.notes;
  return decision;
}

function resolveDownloadUrl(baseUrl, url) {
  try {
    const base = `${String(baseUrl || "").trim().replace(/\/+$/, "")}/`;
    return new URL(String(url || ""), base).toString();
  } catch (_) {
    return "";
  }
}

// ---------------------------------------------------------------------------
// Anti-nag preferences
// ---------------------------------------------------------------------------

function defaultUpdatePrefs() {
  return { version: UPDATE_PREFS_VERSION, lastNotifiedVersion: null };
}

function readUpdatePrefs(prefsPath) {
  try {
    const parsed = JSON.parse(fs.readFileSync(prefsPath, "utf8"));
    if (!parsed || typeof parsed !== "object" || parsed.version !== UPDATE_PREFS_VERSION) {
      return defaultUpdatePrefs();
    }
    return {
      version: UPDATE_PREFS_VERSION,
      lastNotifiedVersion: nonEmptyString(parsed.lastNotifiedVersion)
        ? parsed.lastNotifiedVersion.trim()
        : null,
    };
  } catch (_) {
    return defaultUpdatePrefs();
  }
}

function writeUpdatePrefs(prefsPath, prefs) {
  try {
    fs.mkdirSync(path.dirname(prefsPath), { recursive: true });
    fs.writeFileSync(prefsPath, JSON.stringify(prefs), "utf8");
    return true;
  } catch (error) {
    console.warn("[UpdateCheck] Failed to persist update preferences:", error);
    return false;
  }
}

// ---------------------------------------------------------------------------
// Transport
// ---------------------------------------------------------------------------

// `request` is a `http.get`-shaped function, injected so this can be exercised
// against a real server under `node --test` without Electron.
//
// Never rejects. Offline, 404, a redirect it will not follow, an HTML body, a
// truncated body, a server that never answers -- all resolve null.
function fetchManifest({ request, feedUrl, timeoutMs = REQUEST_TIMEOUT_MS } = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };

    if (typeof request !== "function" || !nonEmptyString(feedUrl)) {
      finish(null);
      return;
    }

    let req;
    try {
      req = request(feedUrl, (res) => {
        if (!res || res.statusCode !== 200) {
          if (req) req.destroy();
          finish(null);
          return;
        }

        let body = "";
        let bytes = 0;
        res.on("data", (chunk) => {
          bytes += chunk.length;
          if (bytes > MAX_MANIFEST_BYTES) {
            if (req) req.destroy();
            finish(null);
            return;
          }
          body += chunk;
        });
        res.on("end", () => finish(parseUpdateManifest(body)));
        res.on("error", () => finish(null));
      });
    } catch (_) {
      finish(null);
      return;
    }

    req.on("error", () => finish(null));
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      finish(null);
    });
  });
}

// ---------------------------------------------------------------------------
// Wiring
// ---------------------------------------------------------------------------

// `result` is started immediately and never rejects, so main.js can kick this off
// alongside backend boot and await it only once the UI is actually up. Fetching
// early keeps the round trip hidden behind a backend launch that can take 100s.
function createUpdateChecker({
  request,
  feed,
  currentVersion,
  prefsPath,
  timeoutMs = REQUEST_TIMEOUT_MS,
  log = console,
  notify,
} = {}) {
  const feedUrl = feed && feed.feedUrl;
  const downloadsBaseUrl = feed && feed.downloadsBaseUrl;

  let decision = null;
  let presented = false;

  const result = fetchManifest({ request, feedUrl, timeoutMs })
    .then((manifest) => {
      const prefs = readUpdatePrefs(prefsPath);
      decision = evaluateUpdate({
        manifest,
        currentVersion,
        lastNotifiedVersion: prefs.lastNotifiedVersion,
      });
      if (decision.available) {
        decision.downloadUrl = resolveDownloadUrl(downloadsBaseUrl, decision.url);
      }
      // Log the manifest separately from the verdict: "offline" and "already
      // current" both end up as result=up-to-date, and a report of "I never get
      // update prompts" has to be diagnosable from this line alone.
      safeLog(
        log,
        `[UpdateCheck] feed=${feedUrl} current=${currentVersion} ` +
          `manifest=${manifest ? manifest.version : "none"} ` +
          `result=${decision.available ? decision.version : "up-to-date"}`
      );
      return decision;
    })
    .catch((error) => {
      safeLog(log, `[UpdateCheck] unexpected failure: ${error && error.message}`);
      return null;
    });

  function hasUpdate() {
    return Boolean(decision && decision.available);
  }

  function downloadUrl() {
    return hasUpdate() ? decision.downloadUrl || "" : "";
  }

  function updateVersion() {
    return hasUpdate() ? decision.version : "";
  }

  function noteText() {
    return hasUpdate() && decision.notes ? truncateNotes(decision.notes) : "";
  }

  // Idempotent, and safe to call from both backend-ready branches. Awaits the
  // fetch so a slow network cannot race an already-reachable backend.
  async function presentIfUpdateAvailable() {
    if (presented) return false;
    let settled;
    try {
      settled = await result;
    } catch (_) {
      return false;
    }
    if (presented || !settled || !settled.available || !settled.notify) return false;
    presented = true;

    // Persist BEFORE showing. A crash between the two costs one missed prompt;
    // the reverse would re-prompt on every launch.
    writeUpdatePrefs(prefsPath, {
      version: UPDATE_PREFS_VERSION,
      lastNotifiedVersion: settled.version,
    });
    if (typeof notify === "function") notify(settled);
    return true;
  }

  return {
    result,
    decision: () => decision,
    downloadUrl,
    hasUpdate,
    noteText,
    presentIfUpdateAvailable,
    updateVersion,
  };
}

module.exports = {
  MAX_MANIFEST_BYTES,
  MAX_NOTES_CHARS,
  REQUEST_TIMEOUT_MS,
  UPDATE_PREFS_FILENAME,
  UPDATE_PREFS_VERSION,
  compareVersions,
  createUpdateChecker,
  defaultUpdatePrefs,
  evaluateUpdate,
  fetchManifest,
  parseUpdateManifest,
  readUpdatePrefs,
  resolveDownloadUrl,
  truncateNotes,
  writeUpdatePrefs,
};
