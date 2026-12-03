'use strict';

/**
 * Chrome Profile & Cookie One-Click Importer for Eden Desktop (macOS).
 *
 * Reads Google Chrome's local `Local State` profile metadata and encrypted `Cookies`
 * SQLite database via user-authorized macOS Keychain access (`Chrome Safe Storage`),
 * decrypts Chromium v10 (including DB v24+ host_key SHA-256 prefix) cookies, and
 * prepares Electron `session.cookies.set()` payloads routed to Eden's partitions.
 */

const fs = require('fs');
const path = require('path');
const os = require('os');
const crypto = require('crypto');
const { execFile } = require('child_process');
const { readChromiumLocalStorage } = require('./chrome_leveldb');

// Windows epoch (1601-01-01) to Unix epoch (1970-01-01) delta in seconds.
const CHROME_EPOCH_OFFSET_SECONDS = 11644473600;
const CHROME_MAC_SALT = 'saltysalt';
const CHROME_MAC_ITERATIONS = 1003;
const CHROME_MAC_KEY_LENGTH = 16;

const AI_AND_WORK_HOST_PATTERNS = [
  /(^|\.)google\.com$/i,
  /(^|\.)youtube\.com$/i,
  /(^|\.)googleusercontent\.com$/i,
  /(^|\.)claude\.ai$/i,
  /(^|\.)anthropic\.com$/i,
  /(^|\.)chatgpt\.com$/i,
  /(^|\.)openai\.com$/i,
  /(^|\.)deepseek\.com$/i,
  /(^|\.)kimi\.com$/i,
  /(^|\.)kimi\.moonshot\.cn$/i,
  /(^|\.)qianwen\.com$/i,
  /(^|\.)tongyi\.aliyun\.com$/i,
  /(^|\.)doubao\.com$/i,
  /(^|\.)yuanbao\.tencent\.com$/i,
  /(^|\.)xiaohongshu\.com$/i,
  /(^|\.)feishu\.cn$/i,
  /(^|\.)larksuite\.com$/i,
  /(^|\.)maic\.chat$/i,
  /(^|\.)openmaic\./i,
  /(^|\.)zhidemai\.com$/i,
  /(^|\.)github\.com$/i,
  /(^|\.)notion\.so$/i,
  /(^|\.)figma\.com$/i,
];

function execFileAsync(cmd, args, options = {}) {
  return new Promise((resolve, reject) => {
    execFile(cmd, args, { encoding: 'utf8', maxBuffer: 32 * 1024 * 1024, ...options }, (err, stdout, stderr) => {
      if (err) {
        err.stdout = stdout;
        err.stderr = stderr;
        reject(err);
        return;
      }
      resolve({ stdout, stderr });
    });
  });
}

function defaultChromeUserDataDir(platform = process.platform, homeDir = os.homedir(), env = process.env) {
  if (platform === 'darwin') {
    return path.join(homeDir, 'Library', 'Application Support', 'Google', 'Chrome');
  }
  if (platform === 'win32') {
    return path.join(env.LOCALAPPDATA || path.join(homeDir, 'AppData', 'Local'), 'Google', 'Chrome', 'User Data');
  }
  return path.join(homeDir, '.config', 'google-chrome');
}

function normalizeHost(hostKey) {
  return String(hostKey || '').trim().toLowerCase().replace(/^\.+/, '');
}

function isGoogleOrYouTubeHost(hostKey) {
  const host = normalizeHost(hostKey);
  return /(^|\.)google\.com$/i.test(host) || /(^|\.)youtube\.com$/i.test(host);
}

function shouldIncludeHostForScope(hostKey, scope = 'all') {
  const host = normalizeHost(hostKey);
  if (!host) return false;
  if (scope === 'google') return isGoogleOrYouTubeHost(host);
  if (scope === 'google-and-ai') {
    return AI_AND_WORK_HOST_PATTERNS.some((re) => re.test(host));
  }
  return true;
}

function shouldIncludeCookieForScope(cookie, scope = 'all') {
  return shouldIncludeHostForScope(cookie && (cookie.hostKey || cookie.domain), scope);
}

function shouldIncludeOriginForScope(origin, scope = 'all') {
  try {
    const parsed = new URL(String(origin || ''));
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
    return shouldIncludeHostForScope(parsed.hostname, scope);
  } catch (_) {
    return false;
  }
}

/**
 * List Google Chrome profiles with associated Google email & Cookie DB status.
 */
function listChromeProfiles(options = {}) {
  const platform = options.platform || process.platform;
  const chromeDir = options.chromeDir || defaultChromeUserDataDir(platform, options.homeDir, options.env);
  if (platform !== 'darwin' && !options.allowNonDarwinForTest) {
    return {
      supported: false,
      reason: 'unsupported-platform',
      chromeDir,
      profiles: [],
    };
  }
  if (!chromeDir || !fs.existsSync(chromeDir)) {
    return {
      supported: true,
      reason: 'chrome-not-found',
      chromeDir,
      profiles: [],
    };
  }

  let infoCache = {};
  const localStatePath = path.join(chromeDir, 'Local State');
  try {
    const raw = JSON.parse(fs.readFileSync(localStatePath, 'utf8'));
    if (raw && raw.profile && raw.profile.info_cache && typeof raw.profile.info_cache === 'object') {
      infoCache = raw.profile.info_cache;
    }
  } catch (_) {}

  const candidateIds = new Set(Object.keys(infoCache));
  try {
    for (const entry of fs.readdirSync(chromeDir, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      if (entry.name === 'Default' || /^Profile \d+$/i.test(entry.name)) {
        candidateIds.add(entry.name);
      }
    }
  } catch (_) {}

  const profiles = [];
  for (const id of candidateIds) {
    const dirPath = path.join(chromeDir, id);
    const cookieDbPath = path.join(dirPath, 'Cookies');
    const localStorageDir = path.join(dirPath, 'Local Storage', 'leveldb');
    const hasCookies = fs.existsSync(cookieDbPath);
    const hasLocalStorage = fs.existsSync(localStorageDir);
    if (!hasCookies && !hasLocalStorage && !infoCache[id]) continue;

    const meta = infoCache[id] || {};
    const email = typeof meta.user_name === 'string' && meta.user_name.trim()
      ? meta.user_name.trim()
      : null;
    const gaiaName = typeof meta.gaia_name === 'string' && meta.gaia_name.trim()
      ? meta.gaia_name.trim()
      : (typeof meta.gaia_given_name === 'string' && meta.gaia_given_name.trim() ? meta.gaia_given_name.trim() : null);
    const name = typeof meta.name === 'string' && meta.name.trim()
      ? meta.name.trim()
      : id;
    const activeTime = Number(meta.active_time || 0) || 0;

    profiles.push({
      id,
      name,
      email,
      gaiaName,
      activeTime,
      hasCookies,
      cookieDbPath,
      hasLocalStorage,
      localStorageDir,
    });
  }

  profiles.sort((a, b) => {
    if (Boolean(a.email) !== Boolean(b.email)) return a.email ? -1 : 1;
    if (Boolean(a.hasCookies) !== Boolean(b.hasCookies)) return a.hasCookies ? -1 : 1;
    if (a.activeTime !== b.activeTime) return b.activeTime - a.activeTime;
    if (a.id === 'Default' && b.id !== 'Default') return -1;
    if (b.id === 'Default' && a.id !== 'Default') return 1;
    return a.id.localeCompare(b.id);
  });

  return {
    supported: true,
    chromeDir,
    profiles,
  };
}

/**
 * Read "Chrome Safe Storage" secret from macOS Keychain (triggers OS consent dialog if needed).
 */
async function getChromeSafeStoragePassword(options = {}) {
  const runner = options.execFile || execFileAsync;
  try {
    const { stdout } = await runner(
      '/usr/bin/security',
      ['find-generic-password', '-w', '-a', 'Chrome', '-s', 'Chrome Safe Storage'],
      { timeout: options.timeoutMs || 60000 }
    );
    const secret = String(stdout || '').replace(/\r?\n$/, '');
    if (!secret) {
      const err = new Error('Chrome Safe Storage password is empty');
      err.code = 'KEYCHAIN_EMPTY';
      throw err;
    }
    return secret;
  } catch (err) {
    if (err && err.code === 'KEYCHAIN_EMPTY') throw err;
    const stderr = String((err && err.stderr) || '');
    const msg = String((err && err.message) || '');
    const exitCode = err && err.code;
    if (
      exitCode === 128 ||
      /User interaction is not allowed|canceled|denied|errSecAuthFailed/i.test(`${stderr} ${msg}`)
    ) {
      const wrapped = new Error('未获得 macOS 钥匙串授权，请在系统弹窗中点击“允许”后再试');
      wrapped.code = 'KEYCHAIN_DENIED';
      throw wrapped;
    }
    if (exitCode === 44 || /could not be found|SecKeychainSearchCopyNext/i.test(`${stderr} ${msg}`)) {
      const wrapped = new Error('系统钥匙串中未找到 Chrome Safe Storage 密钥');
      wrapped.code = 'KEYCHAIN_NOT_FOUND';
      throw wrapped;
    }
    throw err;
  }
}

function deriveChromeMacKey(password) {
  return crypto.pbkdf2Sync(
    String(password),
    CHROME_MAC_SALT,
    CHROME_MAC_ITERATIONS,
    CHROME_MAC_KEY_LENGTH,
    'sha1'
  );
}

function isLikelyPlainText(text) {
  if (typeof text !== 'string') return false;
  if (text.includes('\uFFFD')) return false;
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    if ((code < 0x20 && code !== 0x09) || code === 0x7f) return false;
  }
  return true;
}

/**
 * Decrypt a Chromium macOS cookie row. Supports plaintext, `v10`/`v11`, and DB v24+ host_key SHA-256 prefix.
 */
function decryptChromeCookieValue({ value = '', encryptedHex = '', hostKey = '' }, key, dbVersion = 24) {
  if (!encryptedHex) {
    return typeof value === 'string' ? value : '';
  }
  const encrypted = Buffer.from(String(encryptedHex), 'hex');
  if (!encrypted.length) {
    return typeof value === 'string' ? value : '';
  }

  const prefix = encrypted.subarray(0, 3).toString('ascii');
  if (prefix !== 'v10' && prefix !== 'v11') {
    const rawText = encrypted.toString('utf8');
    return isLikelyPlainText(rawText) ? rawText : null;
  }

  if (!key || encrypted.length <= 3) return null;
  const ciphertext = encrypted.subarray(3);
  if (ciphertext.length === 0 || ciphertext.length % 16 !== 0) return null;

  let decrypted;
  try {
    const iv = Buffer.alloc(16, 0x20);
    const decipher = crypto.createDecipheriv('aes-128-cbc', key, iv);
    decrypted = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
  } catch (_) {
    return null;
  }

  // Chromium DB version >= 24 prepends 32-byte SHA-256(host_key) inside encrypted_value.
  if (decrypted.length >= 32) {
    const expectedHash = crypto.createHash('sha256').update(String(hostKey || '')).digest();
    if (expectedHash.equals(decrypted.subarray(0, 32))) {
      return decrypted.subarray(32).toString('utf8');
    }
  }

  if (Number(dbVersion || 0) < 24) {
    const text = decrypted.toString('utf8');
    return isLikelyPlainText(text) ? text : null;
  }

  const fallbackText = decrypted.toString('utf8');
  return isLikelyPlainText(fallbackText) ? fallbackText : null;
}

function mapChromeSameSite(sameSiteInt) {
  switch (Number(sameSiteInt)) {
    case 0:
      return 'no_restriction';
    case 1:
      return 'lax';
    case 2:
      return 'strict';
    default:
      return 'unspecified';
  }
}

function chromeExpiresToUnixSeconds(expiresUtc, hasExpires) {
  if (!hasExpires) return null;
  const num = Number(expiresUtc);
  if (!Number.isFinite(num) || num <= 0) return null;
  const unix = Math.floor(num / 1e6 - CHROME_EPOCH_OFFSET_SECONDS);
  return unix > 0 ? unix : null;
}

function buildCookieUrlFromChrome(hostKey, pathName, secure) {
  const host = normalizeHost(hostKey);
  if (!host) return null;
  const cleanPath = String(pathName || '/').startsWith('/') ? String(pathName || '/') : `/${pathName}`;
  return `${secure ? 'https' : 'http'}://${host}${cleanPath}`;
}

function electronCookieDetails(cookie) {
  const isHostPrefixed = String(cookie.name || '').startsWith('__Host-');
  const secure = isHostPrefixed ? true : (cookie.sameSite === 'no_restriction' ? true : Boolean(cookie.secure));
  const pathName = isHostPrefixed ? '/' : (cookie.path || '/');
  const hostOnly = isHostPrefixed ? true : Boolean(cookie.hostOnly);
  const url = buildCookieUrlFromChrome(cookie.hostKey || cookie.domain, pathName, secure);
  if (!url) return null;

  const details = {
    url,
    name: cookie.name,
    value: cookie.value || '',
    path: pathName,
    secure,
    httpOnly: Boolean(cookie.httpOnly),
  };
  if (!hostOnly && cookie.domain) {
    details.domain = cookie.domain;
  }
  if (cookie.expirationDate) {
    details.expirationDate = cookie.expirationDate;
  }
  if (cookie.sameSite && cookie.sameSite !== 'unspecified') {
    details.sameSite = cookie.sameSite;
  }
  return details;
}

/**
 * Safely copy Chrome's Cookies DB (+ WAL/SHM) to a temp dir and decrypt all valid cookies.
 */
async function readChromeCookiesFromDb(cookieDbPath, key, options = {}) {
  if (!cookieDbPath || !fs.existsSync(cookieDbPath)) {
    const err = new Error('Chrome Cookies 数据库不存在');
    err.code = 'COOKIE_DB_NOT_FOUND';
    throw err;
  }

  const sqliteBin = options.sqliteBin || '/usr/bin/sqlite3';
  const runner = options.execFile || execFileAsync;
  const nowSec = typeof options.nowSec === 'number' ? options.nowSec : Math.floor(Date.now() / 1000);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'eden-chrome-cookies-'));
  const tmpDb = path.join(tmpDir, 'Cookies');

  try {
    fs.copyFileSync(cookieDbPath, tmpDb);
    for (const suffix of ['-wal', '-shm']) {
      const src = `${cookieDbPath}${suffix}`;
      if (fs.existsSync(src)) {
        try { fs.copyFileSync(src, `${tmpDb}${suffix}`); } catch (_) {}
      }
    }

    let dbVersion = 24;
    try {
      const metaRes = await runner(sqliteBin, ['-readonly', '-json', tmpDb, "SELECT value FROM meta WHERE key='version' LIMIT 1;"]);
      const metaRows = JSON.parse(metaRes.stdout || '[]');
      if (Array.isArray(metaRows) && metaRows[0] && metaRows[0].value != null) {
        dbVersion = Number(metaRows[0].value) || 24;
      }
    } catch (_) {}

    const rowsRes = await runner(sqliteBin, [
      '-readonly',
      '-json',
      tmpDb,
      'SELECT host_key, name, value, hex(encrypted_value) AS encrypted_hex, path, expires_utc, is_secure, is_httponly, has_expires, samesite FROM cookies;',
    ]);
    const rows = JSON.parse(rowsRes.stdout || '[]');
    const cookies = [];
    let skippedExpired = 0;
    let failedDecrypt = 0;

    for (const row of rows) {
      const hostKey = String(row.host_key || '').trim();
      const name = String(row.name || '');
      if (!hostKey || !name) continue;

      const hasExpires = Boolean(Number(row.has_expires));
      const expirationDate = chromeExpiresToUnixSeconds(row.expires_utc, hasExpires);
      if (hasExpires && (!expirationDate || expirationDate <= nowSec)) {
        skippedExpired += 1;
        continue;
      }

      const decrypted = decryptChromeCookieValue(
        { value: row.value, encryptedHex: row.encrypted_hex, hostKey },
        key,
        dbVersion
      );
      if (decrypted === null) {
        failedDecrypt += 1;
        continue;
      }

      cookies.push({
        hostKey,
        domain: hostKey,
        hostOnly: !hostKey.startsWith('.'),
        name,
        value: decrypted,
        path: row.path || '/',
        secure: Boolean(Number(row.is_secure)),
        httpOnly: Boolean(Number(row.is_httponly)),
        expirationDate,
        sameSite: mapChromeSameSite(row.samesite),
      });
    }

    return {
      dbVersion,
      totalRows: rows.length,
      cookies,
      skippedExpired,
      failedDecrypt,
    };
  } finally {
    try { fs.rmSync(tmpDir, { recursive: true, force: true }); } catch (_) {}
  }
}

async function loadChromeProfileCookies(profileId = 'Default', options = {}) {
  const discovery = listChromeProfiles(options);
  if (!discovery.supported) {
    const err = new Error('当前仅 macOS 支持从 Google Chrome 一键导入');
    err.code = 'UNSUPPORTED_PLATFORM';
    throw err;
  }
  const profile = discovery.profiles.find((item) => item.id === profileId);
  if (!profile) {
    const err = new Error(`未找到 Chrome 配置文件: ${profileId}`);
    err.code = 'PROFILE_NOT_FOUND';
    throw err;
  }
  if (!profile.hasCookies) {
    const err = new Error(`该 Chrome 配置 (${profile.name}) 暂无可导入的 Cookie`);
    err.code = 'COOKIE_DB_NOT_FOUND';
    throw err;
  }

  const password = await getChromeSafeStoragePassword(options);
  const key = deriveChromeMacKey(password);
  const readResult = await readChromeCookiesFromDb(profile.cookieDbPath, key, options);
  const scope = options.scope || 'all';
  const filteredCookies = readResult.cookies.filter((cookie) => shouldIncludeCookieForScope(cookie, scope));

  return {
    profile,
    scope,
    dbVersion: readResult.dbVersion,
    totalRows: readResult.totalRows,
    skippedExpired: readResult.skippedExpired,
    failedDecrypt: readResult.failedDecrypt,
    cookies: filteredCookies,
  };
}

function readChromeLocalStorageForProfile(profile, options = {}) {
  if (!profile || !profile.localStorageDir || !fs.existsSync(profile.localStorageDir)) {
    return {
      origins: {},
      originCount: 0,
      entryCount: 0,
      ldbFilesRead: 0,
      logFilesRead: 0,
    };
  }
  const scope = options.scope || 'all';
  const raw = readChromiumLocalStorage(profile.localStorageDir, options);
  const filtered = {};
  let entryCount = 0;
  for (const [origin, entries] of Object.entries(raw.origins || {})) {
    if (!shouldIncludeOriginForScope(origin, scope)) continue;
    if (!entries || typeof entries !== 'object') continue;
    const keys = Object.keys(entries);
    if (!keys.length) continue;
    filtered[origin] = entries;
    entryCount += keys.length;
  }
  return {
    origins: filtered,
    originCount: Object.keys(filtered).length,
    entryCount,
    ldbFilesRead: raw.ldbFilesRead,
    logFilesRead: raw.logFilesRead,
  };
}

async function loadChromeProfileData(profileId = 'Default', options = {}) {
  const cookieRes = await loadChromeProfileCookies(profileId, options);
  let localStorage = {
    origins: {},
    originCount: 0,
    entryCount: 0,
    ldbFilesRead: 0,
    logFilesRead: 0,
  };
  try {
    localStorage = readChromeLocalStorageForProfile(cookieRes.profile, options);
  } catch (err) {
    if (typeof options.onLocalStorageWarn === 'function') {
      options.onLocalStorageWarn(err);
    }
  }
  return {
    ...cookieRes,
    localStorage,
  };
}

module.exports = {
  CHROME_EPOCH_OFFSET_SECONDS,
  defaultChromeUserDataDir,
  normalizeHost,
  isGoogleOrYouTubeHost,
  shouldIncludeHostForScope,
  shouldIncludeCookieForScope,
  shouldIncludeOriginForScope,
  listChromeProfiles,
  getChromeSafeStoragePassword,
  deriveChromeMacKey,
  decryptChromeCookieValue,
  mapChromeSameSite,
  chromeExpiresToUnixSeconds,
  electronCookieDetails,
  readChromeCookiesFromDb,
  readChromeLocalStorageForProfile,
  loadChromeProfileCookies,
  loadChromeProfileData,
};
