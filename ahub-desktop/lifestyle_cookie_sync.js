'use strict';

/**
 * Lifestyle Cookie & Session Sync Bridge for Eden Desktop.
 * Automatically synchronizes authentication cookies and session state from local
 * consumer life agent skills (Dingdong, Eleme, Taobao, Meituan, JD) into the
 * Electron BrowserView / in-app preview session, eliminating the need for secondary login.
 *
 * Also provides debounced bi-directional synchronization: if the user completes login
 * in the preview window, the new session state is saved back to local agent configs.
 */

const fs = require('fs');
const path = require('path');
const os = require('os');

const DINGDONG_MOBILE_UA =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E217 Safari/605.1.15';

const configuredSessions = new WeakSet();
const debounceTimers = new Map();

/**
 * Resolve candidate workspace roots where skills may be installed.
 */
function resolveWorkspaceDirs() {
  const candidates = [
    process.env.PROJECT_DIR,
    path.join(__dirname, '..'),
    path.join(os.homedir(), 'Desktop/Eden-AI-main'),
    process.cwd(),
  ].filter(Boolean);

  const valid = [];
  const seen = new Set();
  for (const dir of candidates) {
    try {
      const resolved = path.resolve(dir);
      if (!seen.has(resolved) && fs.existsSync(resolved)) {
        seen.add(resolved);
        valid.push(resolved);
      }
    } catch (_) {}
  }
  return valid;
}

/**
 * Search for an existing file among relative paths and candidate roots.
 */
function findExistingFile(relativePaths) {
  const workspaces = resolveWorkspaceDirs();
  const searchRoots = [
    ...workspaces,
    path.join(os.homedir(), 'Desktop'),
    path.join(os.homedir(), '.gemini/antigravity/scratch'),
    os.homedir(),
  ];

  for (const rel of relativePaths) {
    for (const root of searchRoots) {
      try {
        const full = path.resolve(root, rel);
        if (fs.existsSync(full) && fs.statSync(full).isFile()) {
          return full;
        }
      } catch (_) {}
    }
  }
  return null;
}

// ---------------------------------------------------------------------------
// 1. Skill Credential Resolvers
// ---------------------------------------------------------------------------

function resolveDingdongCookie() {
  const file = findExistingFile([
    '.agents/skills/dingdong-ai/.env',
    'dingdong-ai/.env',
    'dingdong/.env',
  ]);
  if (!file) return null;
  try {
    const content = fs.readFileSync(file, 'utf8');
    const match = content.match(/DDMC_COOKIE=(?:DDXQSESSID=)?([^\r\n;]+)/);
    if (match && match[1]) {
      return { sessId: match[1].trim(), filePath: file };
    }
  } catch (err) {
    console.warn('[LifestyleCookieSync] Failed to read Dingdong cookie:', err && err.message);
  }
  return null;
}

function resolveElemeState() {
  const file = findExistingFile([
    '.agents/skills/taobao-ai/data/eleme_state.json',
    'taobao/data/eleme_state.json',
    'eleme-ai/data/eleme_state.json',
    '.gemini/antigravity/scratch/eleme-ai/data/eleme_state.json',
  ]);
  if (!file) return null;
  try {
    const raw = fs.readFileSync(file, 'utf8');
    return { state: JSON.parse(raw), filePath: file };
  } catch (err) {
    console.warn('[LifestyleCookieSync] Failed to read Eleme state:', err && err.message);
  }
  return null;
}

function resolveHemaCookie() {
  const file = findExistingFile([
    '.agents/skills/taobao-ai/.env',
    'taobao/.env',
  ]);
  if (!file) return null;
  try {
    const content = fs.readFileSync(file, 'utf8');
    const match = content.match(/HEMA_COOKIE=([^\r\n]+)/);
    if (match && match[1]) {
      return { cookieStr: match[1].trim(), filePath: file };
    }
  } catch (err) {
    console.warn('[LifestyleCookieSync] Failed to read Hema cookie:', err && err.message);
  }
  return null;
}

function resolveMeituanState() {
  const file = findExistingFile([
    '.agents/skills/meituan-ai/data/meituan_state.json',
    'meituan/data/meituan_state.json',
  ]);
  if (!file) return null;
  try {
    const raw = fs.readFileSync(file, 'utf8');
    return { state: JSON.parse(raw), filePath: file };
  } catch (err) {
    console.warn('[LifestyleCookieSync] Failed to read Meituan state:', err && err.message);
  }
  return null;
}

function resolveJdState() {
  const file = findExistingFile([
    'jd-ai/data/jd_state.json',
    '.agents/skills/jd-ai/data/jd_state.json',
  ]);
  if (!file) return null;
  try {
    const raw = fs.readFileSync(file, 'utf8');
    return { state: JSON.parse(raw), filePath: file };
  } catch (err) {
    console.warn('[LifestyleCookieSync] Failed to read JD state:', err && err.message);
  }
  return null;
}

// ---------------------------------------------------------------------------
// 2. Cookie Injectors
// ---------------------------------------------------------------------------

async function injectPlaywrightCookies(targetSession, cookies, domainFilter) {
  if (!targetSession || !targetSession.cookies || !Array.isArray(cookies)) return 0;
  let count = 0;
  for (const c of cookies) {
    if (!c || !c.name || !c.domain) continue;
    if (domainFilter && !domainFilter(c.domain)) continue;

    const domain = c.domain.replace(/^\./, '');
    const protocol = c.secure ? 'https://' : 'http://';
    const pathName = c.path || '/';
    const url = `${protocol}${domain}${pathName.startsWith('/') ? pathName : '/' + pathName}`;

    const details = {
      url,
      name: c.name,
      value: c.value || '',
      domain: c.domain,
      path: c.path || '/',
      secure: c.secure !== false,
      httpOnly: !!c.httpOnly,
    };
    if (c.expires && c.expires > 0) {
      details.expirationDate = c.expires;
    }
    if (c.sameSite) {
      const ss = String(c.sameSite).toLowerCase();
      if (['strict', 'lax', 'no_restriction'].includes(ss)) {
        details.sameSite = ss;
      }
    }
    try {
      await targetSession.cookies.set(details);
      count++;
    } catch (_) {}
  }
  return count;
}

async function injectCookieString(targetSession, cookieStr, primaryUrl, defaultDomain) {
  if (!targetSession || !targetSession.cookies || !cookieStr) return 0;
  let count = 0;
  const parts = cookieStr.split(';');
  for (const part of parts) {
    const trimmed = part.trim();
    if (!trimmed || !trimmed.includes('=')) continue;
    const [name, ...valParts] = trimmed.split('=');
    const cookieName = name.trim();
    const cookieVal = valParts.join('=').trim();
    if (!cookieName) continue;

    try {
      await targetSession.cookies.set({
        url: primaryUrl,
        domain: defaultDomain,
        name: cookieName,
        value: cookieVal,
        path: '/',
        secure: true,
        httpOnly: false,
        sameSite: 'no_restriction',
      });
      count++;
    } catch (_) {}
  }
  return count;
}

// ---------------------------------------------------------------------------
// 3. Navigation Sync Handler
// ---------------------------------------------------------------------------

async function syncLifestyleCookiesForUrl(targetSession, rawUrl, webContents) {
  if (!targetSession || !rawUrl) return false;
  let host = '';
  try {
    host = new URL(rawUrl).hostname.toLowerCase();
  } catch (_) {
    return false;
  }

  // 1. Dingdong (叮咚买菜)
  if (host.includes('ddxq.mobi')) {
    const dd = resolveDingdongCookie();
    if (dd && dd.sessId) {
      const domains = ['.ddxq.mobi', 'wx.m.ddxq.mobi', 'm.ddxq.mobi'];
      for (const d of domains) {
        await targetSession.cookies.set({
          url: `https://${d.replace(/^\./, '')}`,
          domain: d,
          name: 'DDXQSESSID',
          value: dd.sessId,
          path: '/',
          secure: true,
          httpOnly: false,
          sameSite: 'no_restriction',
        }).catch(() => {});
      }
      if (webContents && !webContents.isDestroyed()) {
        try { webContents.setUserAgent(DINGDONG_MOBILE_UA); } catch (_) {}
      }
      return true;
    }
  }

  // 2. Ele.me (饿了么 / 淘宝闪购)
  if (host.includes('ele.me') || host.includes('elemecdn.com')) {
    const eleme = resolveElemeState();
    if (eleme && eleme.state && eleme.state.cookies) {
      await injectPlaywrightCookies(targetSession, eleme.state.cookies, (d) => d.includes('ele.me'));
      return true;
    }
  }

  // 3. Hema (盒马鲜生)
  if (host.includes('freshhema.com')) {
    const hema = resolveHemaCookie();
    if (hema && hema.cookieStr) {
      await injectCookieString(targetSession, hema.cookieStr, 'https://m.freshhema.com', '.freshhema.com');
      return true;
    }
  }

  // 4. Meituan (美团)
  if (host.includes('meituan.com')) {
    const mt = resolveMeituanState();
    if (mt && mt.state && mt.state.cookies) {
      await injectPlaywrightCookies(targetSession, mt.state.cookies, (d) => d.includes('meituan.com'));
      return true;
    }
  }

  // 5. JD (京东)
  if (host.includes('jd.com') || host.includes('jddj.com')) {
    const jd = resolveJdState();
    if (jd && jd.state && jd.state.cookies) {
      await injectPlaywrightCookies(targetSession, jd.state.cookies, (d) => d.includes('jd.com') || d.includes('jddj.com'));
      return true;
    }
  }

  return false;
}

// ---------------------------------------------------------------------------
// 4. Bi-directional Sync: Save new cookies back to local skills
// ---------------------------------------------------------------------------

function setupLifestyleCookieListener(targetSession) {
  if (!targetSession || !targetSession.cookies || configuredSessions.has(targetSession)) return;
  configuredSessions.add(targetSession);

  try {
    targetSession.cookies.on('changed', (_event, cookie, cause, removed) => {
      if (removed && /overwrite/i.test(String(cause || ''))) return;
      if (!cookie || !cookie.name || removed) return;

      const domain = String(cookie.domain || '').toLowerCase();

      // 1. Dingdong
      if (domain.includes('ddxq.mobi') && cookie.name === 'DDXQSESSID' && cookie.value) {
        scheduleDebouncedSync('ddxq', async () => {
          const dd = resolveDingdongCookie();
          if (dd && dd.filePath && dd.sessId !== cookie.value) {
            try {
              let content = fs.readFileSync(dd.filePath, 'utf8');
              content = content.replace(/DDMC_COOKIE=.*/, `DDMC_COOKIE=DDXQSESSID=${cookie.value}`);
              fs.writeFileSync(dd.filePath, content, 'utf8');
              console.log('[LifestyleCookieSync] Bi-directional sync: Updated Dingdong DDMC_COOKIE in', dd.filePath);
            } catch (err) {
              console.warn('[LifestyleCookieSync] Failed to write Dingdong cookie:', err && err.message);
            }
          }
        });
      }

      // 2. Ele.me
      if (domain.includes('ele.me') && ['USERID', 'SID', 'cookie2', '_tb_token_'].includes(cookie.name)) {
        scheduleDebouncedSync('eleme', async () => {
          const eleme = resolveElemeState();
          if (eleme && eleme.filePath) {
            try {
              const allElemeCookies = await targetSession.cookies.get({ domain: 'ele.me' });
              if (allElemeCookies && allElemeCookies.length > 0) {
                const formatted = allElemeCookies.map((c) => ({
                  name: c.name,
                  value: c.value,
                  domain: c.domain,
                  path: c.path,
                  expires: c.expirationDate || -1,
                  httpOnly: !!c.httpOnly,
                  secure: !!c.secure,
                  sameSite: c.sameSite || 'None',
                }));
                const existing = eleme.state || {};
                existing.cookies = formatted;
                fs.writeFileSync(eleme.filePath, JSON.stringify(existing, null, 2), 'utf8');
                console.log('[LifestyleCookieSync] Bi-directional sync: Updated Eleme cookies in', eleme.filePath);
              }
            } catch (err) {
              console.warn('[LifestyleCookieSync] Failed to update Eleme state:', err && err.message);
            }
          }
        });
      }

      // 3. Meituan
      if (domain.includes('meituan.com') && ['token', 'userId', 'uuid', 'mt_token'].includes(cookie.name)) {
        scheduleDebouncedSync('meituan', async () => {
          const mt = resolveMeituanState();
          if (mt && mt.filePath) {
            try {
              const allMtCookies = await targetSession.cookies.get({ domain: 'meituan.com' });
              if (allMtCookies && allMtCookies.length > 0) {
                const formatted = allMtCookies.map((c) => ({
                  name: c.name,
                  value: c.value,
                  domain: c.domain,
                  path: c.path,
                  expires: c.expirationDate || -1,
                  httpOnly: !!c.httpOnly,
                  secure: !!c.secure,
                  sameSite: c.sameSite || 'None',
                }));
                const existing = mt.state || {};
                existing.cookies = formatted;
                fs.writeFileSync(mt.filePath, JSON.stringify(existing, null, 2), 'utf8');
                console.log('[LifestyleCookieSync] Bi-directional sync: Updated Meituan cookies in', mt.filePath);
              }
            } catch (err) {
              console.warn('[LifestyleCookieSync] Failed to update Meituan state:', err && err.message);
            }
          }
        });
      }

      // 4. JD
      if (domain.includes('jd.com') && ['pt_key', 'pt_pin', 'TrackID', 'pin'].includes(cookie.name)) {
        scheduleDebouncedSync('jd', async () => {
          const jd = resolveJdState();
          if (jd && jd.filePath) {
            try {
              const allJdCookies = await targetSession.cookies.get({ domain: 'jd.com' });
              if (allJdCookies && allJdCookies.length > 0) {
                const formatted = allJdCookies.map((c) => ({
                  name: c.name,
                  value: c.value,
                  domain: c.domain,
                  path: c.path,
                  expires: c.expirationDate || -1,
                  httpOnly: !!c.httpOnly,
                  secure: !!c.secure,
                  sameSite: c.sameSite || 'None',
                }));
                const existing = jd.state || {};
                existing.cookies = formatted;
                fs.writeFileSync(jd.filePath, JSON.stringify(existing, null, 2), 'utf8');
                console.log('[LifestyleCookieSync] Bi-directional sync: Updated JD cookies in', jd.filePath);
              }
            } catch (err) {
              console.warn('[LifestyleCookieSync] Failed to update JD state:', err && err.message);
            }
          }
        });
      }
    });
  } catch (err) {
    console.warn('[LifestyleCookieSync] setupLifestyleCookieListener error:', err && err.message);
  }
}

function scheduleDebouncedSync(key, fn) {
  const existing = debounceTimers.get(key);
  if (existing) clearTimeout(existing);
  debounceTimers.set(
    key,
    setTimeout(() => {
      debounceTimers.delete(key);
      fn().catch((err) => console.warn('[LifestyleCookieSync] sync task error:', err && err.message));
    }, 1000)
  );
}

module.exports = {
  DINGDONG_MOBILE_UA,
  resolveDingdongCookie,
  resolveElemeState,
  resolveHemaCookie,
  resolveMeituanState,
  resolveJdState,
  injectPlaywrightCookies,
  injectCookieString,
  syncLifestyleCookiesForUrl,
  setupLifestyleCookieListener,
};

