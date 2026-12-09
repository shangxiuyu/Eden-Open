// Ignore EPIPE errors on stdout/stderr to prevent Electron crash dialogs when parent process closes pipes
if (process.stdout && typeof process.stdout.on === 'function') {
  process.stdout.on('error', (err) => {
    if (err && err.code === 'EPIPE') return;
  });
}
if (process.stderr && typeof process.stderr.on === 'function') {
  process.stderr.on('error', (err) => {
    if (err && err.code === 'EPIPE') return;
  });
}

process.on('uncaughtException', (err) => {
  if (err && (err.code === 'EPIPE' || (typeof err.message === 'string' && err.message.includes('EPIPE')))) {
    return;
  }
  console.error('[Desktop] Uncaught Exception:', err);
});

const { app, BrowserWindow, BrowserView, Menu, session, shell, ipcMain, Notification, dialog, globalShortcut, screen, clipboard, systemPreferences } = require('electron');
const path = require('path');
const os = require('os');
const fs = require('fs');
const { spawn, spawnSync, execFile, execSync, execFileSync } = require('child_process');
const http = require('http');
// 网页 AI 对话采集：解析适配层（generic-first + 按站点覆盖，健壮）。parseAnswer / extractChatGPTAssistantFromMapping 供影子桥复用。
const { parseCapture, parseAnswer, extractChatGPTAssistantFromMapping } = require('./capture_adapters');
// 采集合并逻辑（纯函数，已单测）：网络优先 / DOM 兜底
const captureStore = require('./capture_store');
const { collectLoginShellModelEnv, resolveBackendRuntime } = require('./backend_runtime');
const { buildDesktopPath, resolveDesktopCloudUrl, resolveDesktopDatabasePath, resolveDesktopUpdateFeed, resolvePiNodeEnvironment } = require('./desktop_environment');
const { legacyDatabaseCandidates } = require('./legacy_data_migration');
const { allocateLoopbackPort, packagedAppMustOwnBackend } = require('./backend_port');
const { UPDATE_PREFS_FILENAME, createUpdateChecker } = require('./update_check');
const lifestyleCookieSync = require('./lifestyle_cookie_sync');
const chromeImport = require('./chrome_import');
const shadowRuntime = require('./shadow_runtime');
const { createSiteLearningsStore } = require('./site_learnings');

let mainWindow = null;
// Set once the app is ready; null before that, and on any launch where the
// update check never got constructed. Every reader must tolerate null.
let updateChecker = null;
let splashWindow = null;
let pyProcess = null;
let tunnelProcess = null;
let backendStartFailed = false;
let globalSelectionToolbarWindow = null;
let pendingGlobalSelection = null;
let globalSelectionToolbarTimer = null;
let globalSelectionWatcherAddon = null;
let lastAutomaticSelectionKey = null;
let backendPort = (!app.isPackaged && Number(process.env.EDEN_DEV_BACKEND_PORT)) || 8000;
// Assigned while native-view IPC is registered; child windows are created
// from the main-window scope and must be able to use the same injector.
let injectMiniProgramDrag = null;
app.setName('Eden');
// Keep the historical data directory so renaming the app does not reset chats,
// cookies, diagnostics, or web-agent partitions.
try {
  app.setPath(
    'userData',
    process.env.EDEN_USER_DATA_DIR || path.join(app.getPath('appData'), 'ahub-desktop')
  );
} catch (_) { }

const GLOBAL_SELECTION_SHORTCUT = 'CommandOrControl+Shift+E';
const GLOBAL_SELECTION_SETTING_FILE = path.join(app.getPath('userData'), 'global-selection.json');
const GLOBAL_SELECTION_MODES = new Set(['in-app', 'global', 'disabled']);
const GLOBAL_SELECTION_SETTINGS_VERSION = 2;
const GLOBAL_SELECTION_DEBUG_LOG_FILE = path.join(app.getPath('userData'), 'global-selection-debug.log');

const GOOGLE_ACCOUNT_STATUS_FILE = path.join(app.getPath('userData'), 'google-account.json');
const GOOGLE_ACCOUNT_STATUS_VERSION = 1;
const GOOGLE_ACCOUNT_STATUS_DEFAULT = {
  version: GOOGLE_ACCOUNT_STATUS_VERSION,
  connected: false,
  email: null,
  connectedAt: null,
  source: null,
  profileId: null,
  profileName: null,
  importedCount: null,
  importedDomains: null,
};

function readGoogleAccountStatus() {
  try {
    const raw = JSON.parse(fs.readFileSync(GOOGLE_ACCOUNT_STATUS_FILE, 'utf8'));
    if (raw.version !== GOOGLE_ACCOUNT_STATUS_VERSION) return { ...GOOGLE_ACCOUNT_STATUS_DEFAULT };
    return {
      version: GOOGLE_ACCOUNT_STATUS_VERSION,
      connected: !!raw.connected,
      email: typeof raw.email === 'string' ? raw.email : null,
      connectedAt: typeof raw.connectedAt === 'string' ? raw.connectedAt : null,
      source: typeof raw.source === 'string' ? raw.source : null,
      profileId: typeof raw.profileId === 'string' ? raw.profileId : null,
      profileName: typeof raw.profileName === 'string' ? raw.profileName : null,
      importedCount: typeof raw.importedCount === 'number' ? raw.importedCount : null,
      importedDomains: typeof raw.importedDomains === 'number' ? raw.importedDomains : null,
    };
  } catch (_) {
    return { ...GOOGLE_ACCOUNT_STATUS_DEFAULT };
  }
}

function writeGoogleAccountStatus(status) {
  const next = {
    version: GOOGLE_ACCOUNT_STATUS_VERSION,
    connected: !!status.connected,
    email: status.email || null,
    connectedAt: status.connectedAt || null,
    source: typeof status.source === 'string' ? status.source : null,
    profileId: typeof status.profileId === 'string' ? status.profileId : null,
    profileName: typeof status.profileName === 'string' ? status.profileName : null,
    importedCount: typeof status.importedCount === 'number' ? status.importedCount : null,
    importedDomains: typeof status.importedDomains === 'number' ? status.importedDomains : null,
  };
  try {
    fs.mkdirSync(path.dirname(GOOGLE_ACCOUNT_STATUS_FILE), { recursive: true });
    fs.writeFileSync(GOOGLE_ACCOUNT_STATUS_FILE, JSON.stringify(next), 'utf8');
  } catch (error) {
    console.warn('[Desktop] Failed to persist google account status:', error && error.message ? error.message : error);
  }
  if (mainWindow && !mainWindow.isDestroyed()) {
    try { mainWindow.webContents.send('google-account:status-changed', next); } catch (_) { }
  }
  return next;
}

function logGlobalSelectionDebug(message, details) {
  const line = `[${new Date().toISOString()}] ${message}${details ? ` ${JSON.stringify(details)}` : ''}\n`;
  console.log(`[GlobalSelection] ${line.trim()}`);
  try { fs.appendFileSync(GLOBAL_SELECTION_DEBUG_LOG_FILE, line, 'utf8'); } catch (_) { }
}

function readGlobalSelectionMode() {
  try {
    const raw = JSON.parse(fs.readFileSync(GLOBAL_SELECTION_SETTING_FILE, 'utf8'));
    if (raw.version !== GLOBAL_SELECTION_SETTINGS_VERSION) return 'in-app';
    return GLOBAL_SELECTION_MODES.has(raw.mode) ? raw.mode : 'in-app';
  } catch (_) {
    return 'in-app';
  }
}

let globalSelectionMode = readGlobalSelectionMode();

function openAccessibilitySettings() {
  if (process.platform !== 'darwin') return Promise.resolve({ ok: false, error: 'unsupported-platform' });
  try {
    // Ask macOS to register Eden in the Accessibility allow-list before opening the page.
    systemPreferences.isTrustedAccessibilityClient(true);
  } catch (error) {
    console.warn('[Desktop] Failed to request Accessibility permission:', error && error.message ? error.message : error);
  }
  return shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility')
    .then(() => ({ ok: true }))
    .catch((error) => ({ ok: false, error: error && error.message ? error.message : String(error) }));
}

function setGlobalSelectionMode(mode) {
  if (!GLOBAL_SELECTION_MODES.has(mode)) return false;
  const modeChanged = globalSelectionMode !== mode;
  globalSelectionMode = mode;
  try {
    fs.mkdirSync(path.dirname(GLOBAL_SELECTION_SETTING_FILE), { recursive: true });
    fs.writeFileSync(
      GLOBAL_SELECTION_SETTING_FILE,
      JSON.stringify({ version: GLOBAL_SELECTION_SETTINGS_VERSION, mode }),
      'utf8'
    );
  } catch (error) {
    console.warn('[Desktop] Failed to persist global selection setting:', error && error.message ? error.message : error);
  }
  if (app.isReady()) {
    registerGlobalSelectionShortcut();
    syncGlobalSelectionWatcher({ promptForInputMonitoring: modeChanged && mode === 'global' });
  }
  createApplicationMenu();
  if (modeChanged && mode === 'global' && app.isReady()) {
    void openAccessibilitySettings();
  }
  return true;
}
// Development mode starts the Python module from the repository root. Packaged
// builds use an embedded backend executable and intentionally have no source-root fallback.
function findProjectRootDir() {
  // 1. 开发模式下，__dirname 为 ahub-desktop 目录，其上一级为项目根目录
  let currentDir = path.join(__dirname, '..');
  if (fs.existsSync(path.join(currentDir, 'requirements.txt')) && fs.existsSync(path.join(currentDir, 'ahub'))) {
    return currentDir;
  }

  // 2. Development checkouts can still be discovered when Electron is launched
  // from a nested working directory.
  try {
    let checkDir = app.getAppPath();
    for (let i = 0; i < 12; i++) {
      if (fs.existsSync(path.join(checkDir, 'requirements.txt')) && fs.existsSync(path.join(checkDir, 'ahub'))) {
        console.log(`[Desktop] Found project root dynamically at: ${checkDir}`);
        return checkDir;
      }
      const parent = path.dirname(checkDir);
      if (parent === checkDir) break;
      checkDir = parent;
    }
  } catch (err) {
    console.error('[Desktop] Error scanning parents for project root:', err);
  }

  return null;
}

const ROOT_DIR = findProjectRootDir();

// 记住窗口大小与位置
let windowState = {
  width: 1200,
  height: 800,
  x: undefined,
  y: undefined
};
const LOGIN_WINDOW_SIZE = { width: 360, height: 490 };
let isLoginWindowMode = true;

function resolveMainPreloadPath() {
  const candidates = [
    path.join(__dirname, 'main_preload.js'),
    path.join(__dirname, 'ahub-desktop', 'main_preload.js'),
  ];
  return candidates.find((candidate) => fs.existsSync(candidate)) || candidates[0];
}

function updateSplashStatus(message, color = '#ef4444') {
  if (!splashWindow || splashWindow.isDestroyed()) return;
  const script = `
    const status = document.getElementById('status-text');
    const spinner = document.getElementById('spinner');
    if (status) status.textContent = ${JSON.stringify(message)};
    if (spinner) spinner.style.borderTopColor = ${JSON.stringify(color)};
  `;
  splashWindow.webContents.executeJavaScript(script).catch(() => { });
}

function reportBackendStartupFailure(message, detail) {
  backendStartFailed = true;
  console.error(`[Desktop] ${message}${detail ? ` ${detail}` : ''}`);
  updateSplashStatus(message);
}

function backendUrl(pathname = '/') {
  return `http://127.0.0.1:${backendPort}${pathname}`;
}

// Reverse-connect agents (DeepSeek Harness and other socket / `native_channel`
// agents) dial back into the gateway on their own and read AHUB_SERVER_URL
// rather than AHUB_BASE. Derive it from the same dynamic port, otherwise those
// agents fall back to a hard-coded ws://127.0.0.1:8000 and never connect.
function backendSocketUrl() {
  return `ws://127.0.0.1:${backendPort}/ws/agent/connect`;
}

// Eden installs its agent-skill into each external agent's global skill store,
// but an agent the user starts in their own terminal never inherits AHUB_BASE
// from this process — and a packaged build picks a free port at launch, so
// eden.py's :8000 default reaches nothing. Publish the live port where the
// skill can find it.
const BACKEND_DESCRIPTOR = path.join(os.homedir(), '.eden', 'runtime', 'backend.json');

function publishBackendDescriptor() {
  try {
    fs.mkdirSync(path.dirname(BACKEND_DESCRIPTOR), { recursive: true });
    fs.writeFileSync(
      BACKEND_DESCRIPTOR,
      JSON.stringify(
        { base: backendUrl(''), port: backendPort, pid: process.pid, updatedAt: new Date().toISOString() },
        null,
        2
      ) + '\n'
    );
  } catch (error) {
    console.error(`[Desktop] Could not publish backend descriptor: ${error && error.message}`);
  }
}

function retractBackendDescriptor() {
  try {
    const published = JSON.parse(fs.readFileSync(BACKEND_DESCRIPTOR, 'utf8'));
    // Another Eden may have started and overwritten this; leave its copy alone.
    if (published && published.pid !== process.pid) return;
    fs.rmSync(BACKEND_DESCRIPTOR, { force: true });
  } catch (_) { }
}

function frontendUrl(pathname = '/') {
  const devServerUrl = !app.isPackaged ? process.env.EDEN_DEV_SERVER_URL : "";
  if (!devServerUrl) return backendUrl(pathname);

  try {
    const baseUrl = new URL(devServerUrl);
    const isLoopbackHost = ["127.0.0.1", "localhost", "::1"].includes(baseUrl.hostname);
    if (baseUrl.protocol !== "http:" || !isLoopbackHost) {
      throw new Error("development server must use a loopback HTTP URL");
    }
    return new URL(pathname, baseUrl).toString();
  } catch (error) {
    console.warn("[Desktop] Ignoring invalid EDEN_DEV_SERVER_URL:", error && error.message);
    return backendUrl(pathname);
  }
}

// Spawn only a runtime that was validated by backend_runtime.js. Packaged apps
// can never fall back to a user-managed Python installation.
function startPythonBackend() {
  if (pyProcess) return true;
  if (!app.isPackaged && !ROOT_DIR) {
    reportBackendStartupFailure('未找到 Ahub 项目目录，无法启动本地后端。');
    return false;
  }

  const runtime = resolveBackendRuntime({
    isPackaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    existsSync: fs.existsSync,
  });
  if (!runtime.ok) {
    reportBackendStartupFailure(runtime.message, runtime.detail);
    return false;
  }

  // Packaged applications always use their stable user-data database. A local
  // development launch may opt into an isolated database for safe testing.
  const workingDirectory = app.getPath('userData');
  fs.mkdirSync(workingDirectory, { recursive: true });
  const databasePath = resolveDesktopDatabasePath({
    isPackaged: app.isPackaged,
    userDataPath: workingDirectory,
    developmentDatabasePath: process.env.AHUB_DESKTOP_DB_PATH,
  });
  fs.mkdirSync(path.dirname(databasePath), { recursive: true });
  const legacyDatabases = legacyDatabaseCandidates({
    rootDir: ROOT_DIR,
    appDataPath: app.getPath('appData'),
    homePath: app.getPath('home'),
    targetDatabasePath: databasePath,
  });
  const args = [
    ...runtime.args,
    ...(app.isPackaged ? ['--auto-migrate'] : []),
    '--host',
    '127.0.0.1',
    '--port',
    backendPort.toString(),
  ];
  console.log(`[Desktop] Starting owned backend with: ${runtime.executable}`);
  publishBackendDescriptor();

  const cloud = resolveDesktopCloudUrl({ isPackaged: app.isPackaged, env: process.env });
  const backendEnvironment = {
    ...collectLoginShellModelEnv({ platform: process.platform, env: process.env }),
    PYTHONPATH: [ROOT_DIR, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
    ...process.env,
    PYTHONUNBUFFERED: '1',
    AHUB_RUNTIME_MODE: 'local',
    AHUB_BIND_HOST: '127.0.0.1',
    // Child CLI agents inherit this through the backend process. The desktop
    // backend port is dynamic, so a hard-coded :8000 bridge would target the
    // wrong AHub instance.
    AHUB_BASE: backendUrl(),
    // Same dynamic-port reasoning as AHUB_BASE above, for agents that
    // reverse-connect instead of being driven over stdio.
    AHUB_SERVER_URL: backendSocketUrl(),
    // Eden's cloud hub, home of the official models (pinned for packaged builds
    // via desktop_environment.js). The /v1 suffix matters for the OpenAI client.
    EDEN_CLOUD_URL: cloud.url,
    // Keep the historical anonymous local mode as the fallback, while letting
    // the development launcher exercise the production tenant boundary.
    AHUB_AUTH_REQUIRED: process.env.AHUB_AUTH_REQUIRED || 'false',
    AHUB_DB_PATH: databasePath,
    AHUB_LEGACY_DB_PATHS: JSON.stringify(legacyDatabases),
    // Release builds carry a pinned Hermes + ACP runtime next to the backend.
    // An explicit operator override remains available for development/support.
    AHUB_HERMES_BIN: process.env.AHUB_HERMES_BIN || runtime.hermesExecutable || '',
    // Electron already ships a compatible Node engine. Expose it only to the
    // Pi child process, so Adam works without asking users to install Node.js.
    ...resolvePiNodeEnvironment({ executablePath: process.execPath, env: process.env }),
    EDEN_DEFAULT_WORKSPACE: process.env.EDEN_DEFAULT_WORKSPACE || path.join(app.getPath('home'), 'eden工作台'),
  };
  if (!cloud.envOverridesAllowed) {
    delete backendEnvironment.EDEN_CLOUD_GATEWAY_URL;
    delete backendEnvironment.EDEN_CLOUD_TOKEN;
  }

  const defaultWorkspaceDir = backendEnvironment.EDEN_DEFAULT_WORKSPACE;
  try {
    fs.mkdirSync(defaultWorkspaceDir, { recursive: true });
  } catch (_) { }

  if (!app.isPackaged) {
    const migration = spawnSync(runtime.executable, runtime.migrationArgs, {
      cwd: workingDirectory,
      env: backendEnvironment,
      encoding: 'utf8',
      stdio: 'pipe',
      timeout: 120000,
    });
    if (migration.error || migration.status !== 0) {
      const detail = String(
        migration.stderr || migration.stdout || (migration.error && migration.error.message) || 'unknown migration failure'
      ).trim();
      reportBackendStartupFailure('本地数据库升级失败，后端未启动。', detail);
      return false;
    }
    console.log(`[Desktop] Database migration ready: ${String(migration.stdout || '').trim()}`);
  }

  const stderrBuffer = [];
  const maxStderrLines = 20;
  const appendStderr = (line) => {
    if (!line) return;
    stderrBuffer.push(line);
    if (stderrBuffer.length > maxStderrLines) {
      stderrBuffer.shift();
    }
  };

  const child = spawn(runtime.executable, args, {
    cwd: defaultWorkspaceDir,
    env: backendEnvironment,
  });
  pyProcess = child;

  child.on('error', (err) => {
    if (pyProcess === child) pyProcess = null;
    reportBackendStartupFailure('本地后端无法启动，请检查桌面安装包。', err.message);
  });

  child.stdout.on('data', (data) => {
    console.log(`[Python Stdout]: ${data.toString().trim()}`);
  });

  child.stderr.on('data', (data) => {
    const text = data.toString().trim();
    console.error(`[Python Stderr]: ${text}`);
    appendStderr(text);
  });

  child.on('close', (code, signal) => {
    if (pyProcess === child) pyProcess = null;
    console.log(`[Desktop] Owned backend exited with code ${code}, signal ${signal || 'none'}.`);
    if (!isBackendReady) {
      const stderrText = stderrBuffer.join('\n');
      if (stderrText.includes('operation not permitted') || stderrText.includes('Permission denied')) {
        reportBackendStartupFailure(
          '本地后端被 macOS 网络权限阻止。',
          '请在「系统设置 → 网络 → 防火墙」中允许当前 Python 接受传入连接，或运行 bash restart_eden_backend.sh 从终端启动。'
        );
      } else {
        reportBackendStartupFailure('本地后端启动失败，请检查桌面安装包。');
      }
    }
  });
  return true;
}

// 创建精美的毛玻璃启动载入屏
function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 420,
    height: 480,
    frame: false,
    transparent: true,
    resizable: false,
    alwaysOnTop: true,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true
    }
  });

  splashWindow.loadFile(path.join(__dirname, 'splash.html'));

  splashWindow.on('closed', () => {
    splashWindow = null;
  });
}

// ====== 原生内嵌网页视图（BrowserView）：替代 <webview> 渲染 web agent（如 claude.ai/deepseek 官网） ======
// 体感对标原生浏览器标签页，规避 <webview> 标签的卡顿/层级问题。注意：BrowserView 不在 DOM 里，
// 由主进程按像素坐标贴在窗口上，位置由前端通过 IPC 持续同步。
let chatbotView = null;
let chatbotUrl = null;
let chatbotPartition = null;
const CHATBOT_MAIN_TAB_ID = 'main';
const chatbotChildTabs = new Map();
let activeChatbotTabId = CHATBOT_MAIN_TAB_ID;
let chatbotViewBounds = null;
let chatbotAttachedWindow = null;
let nextChatbotTabId = 1;
let pendingChatGPTShadowWindow = null;
let linkPreviewView = null;
let linkPreviewUrl = null;
let linkPreviewBounds = null;
let linkPreviewSessionReadyPromise = null;
let googleAuthWindow = null;
let googleAuthPartition = null;
// 「设置页 - 连接 Google 账号」发起的登录：与具体某个 web agent 无关，登录完成后
// 不应触发 chatbotView 的 reload（那是为 web agent 内发起的登录准备的副作用）。
let googleConnectModeActive = false;
// 当前 web agent 的归属信息（名字/头像），用于「右键收藏」时给收藏卡片标注来源
let chatbotMeta = { agentId: null, agentName: null, avatar: null };

// 「右键收藏」时在 BrowserView 页面上下文里执行：抓取选区文本 + 选区内图片，
// 图片在页面同源上下文 fetch → base64 data URL（这样才绕过 claude.ai 等的鉴权/防盗链，
// 收藏页在别的源也不会裂图；收藏是快照，图片随之落库）。带尺寸/数量上限防止 DB 膨胀。
// 传入 extraSrc：右键直接点在某张图片上时（无选区）也能收藏这张图。
function buildCaptureCode(extraSrc) {
  return `(async () => {
    const MAX_IMG = 9, MAX_BYTES = 2 * 1024 * 1024;
    const sel = window.getSelection();
    let text = (sel && sel.toString()) || '';
    const srcs = [];
    try {
      if (sel && sel.rangeCount > 0) {
        const box = document.createElement('div');
        for (let i = 0; i < sel.rangeCount; i++) box.appendChild(sel.getRangeAt(i).cloneContents());
        for (const im of box.querySelectorAll('img')) {
          const s = im.currentSrc || im.src;
          if (s) srcs.push(s);
        }
      }
    } catch (e) {}
    const extra = ${JSON.stringify(extraSrc || '')};
    if (extra) srcs.unshift(extra);
    const uniq = Array.from(new Set(srcs)).slice(0, MAX_IMG);
    const images = [];
    for (const s of uniq) {
      try {
        if (s.startsWith('data:')) { if (s.length <= MAX_BYTES * 1.4) images.push(s); continue; }
        const resp = await fetch(s);
        const blob = await resp.blob();
        if (!blob || blob.size > MAX_BYTES || !/^image\\//.test(blob.type || '')) continue;
        const dataUrl = await new Promise((res, rej) => {
          const fr = new FileReader();
          fr.onload = () => res(fr.result);
          fr.onerror = rej;
          fr.readAsDataURL(blob);
        });
        images.push(dataUrl);
      } catch (e) {}
    }
    return { text, images };
  })()`;
}
const CHROME_VERSION = process.versions.chrome || '120.0.0.0';
const CHATBOT_UA = `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${CHROME_VERSION} Safari/537.36`;
const LINK_PREVIEW_MOBILE_UA = `Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${CHROME_VERSION} Mobile Safari/537.36`;
const FIREFOX_AUTH_UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:133.0) Gecko/20100101 Firefox/133.0';
try { app.userAgentFallback = CHATBOT_UA; } catch (_) { }
// 网页 AI 官网默认字号偏大，整体等比缩放（像浏览器 Cmd-）让内容更紧凑。1=100%，0.9=90%。
const CHATBOT_ZOOM = 0.9;
// 链接预览是侧边弹窗，窄宽度下应像手机/窄屏浏览器一样触发网站响应式布局。
const LINK_PREVIEW_MOBILE_MAX_WIDTH = 820;
// 是否注入「自适应隐藏顶栏」脚本。默认 false：该启发式会误伤官网交互控件（图标忽隐忽现），BrowserView 让官网完整显示更稳。
const HIDE_SITE_HEADER = false;
const LEGACY_CHATBOT_PARTITION = 'persist:chatbot';
const configuredWebAgentPartitions = new Set();
const knownWebAgentPartitions = new Set([LEGACY_CHATBOT_PARTITION]);
const cookieFlushTimers = new Map();
const googleCookieSnapshot = new Map();
const suppressedGoogleCookieEvents = new Set();
const seededHostPartitions = new Set();
const LINK_PREVIEW_PARTITION = 'persist:link-preview-native';
const LOCAL_STORAGE_SEED_PRELOAD_ID = 'eden-local-storage-seed';
const LOCAL_STORAGE_SEED_PRELOAD_PATH = path.join(__dirname, 'local_storage_seed_preload.js');
const sessionToPartitionMap = new WeakMap();
let chromeLocalStorageCache = null;
let chromeLocalStorageSaveTimer = null;

function chromeLocalStorageFilePath() {
  return path.join(app.getPath('userData'), 'chrome-imported-local-storage.json');
}

function loadChromeLocalStorageState() {
  if (chromeLocalStorageCache) return chromeLocalStorageCache;
  let state = { version: 1, generation: 0, updatedAt: null, profileId: null, origins: {}, seededPartitions: {} };
  try {
    const filePath = chromeLocalStorageFilePath();
    if (fs.existsSync(filePath)) {
      const parsed = JSON.parse(fs.readFileSync(filePath, 'utf8'));
      if (parsed && typeof parsed === 'object') {
        state = {
          version: 1,
          generation: Number(parsed.generation || 0) || 0,
          updatedAt: parsed.updatedAt || null,
          profileId: parsed.profileId || null,
          origins: parsed.origins && typeof parsed.origins === 'object' ? parsed.origins : {},
          seededPartitions: parsed.seededPartitions && typeof parsed.seededPartitions === 'object' ? parsed.seededPartitions : {},
        };
      }
    }
  } catch (err) {
    console.warn('[Desktop] load chrome localStorage state failed:', err && err.message);
  }
  chromeLocalStorageCache = state;
  return chromeLocalStorageCache;
}

function writeChromeLocalStorageStateSync(state) {
  chromeLocalStorageCache = state;
  try {
    const filePath = chromeLocalStorageFilePath();
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(filePath, JSON.stringify(state), { encoding: 'utf8', mode: 0o600 });
  } catch (err) {
    console.warn('[Desktop] write chrome localStorage state failed:', err && err.message);
  }
}

function scheduleChromeLocalStorageStateSave() {
  if (chromeLocalStorageSaveTimer) clearTimeout(chromeLocalStorageSaveTimer);
  chromeLocalStorageSaveTimer = setTimeout(() => {
    chromeLocalStorageSaveTimer = null;
    if (chromeLocalStorageCache) {
      writeChromeLocalStorageStateSync(chromeLocalStorageCache);
    }
  }, 400);
}

function ensureLocalStorageSeedPreload(browserSession, partition) {
  if (!browserSession) return;
  if (partition) {
    sessionToPartitionMap.set(browserSession, partition);
  }
  if (typeof browserSession.registerPreloadScript !== 'function') return;
  try {
    const existing = typeof browserSession.getPreloadScripts === 'function'
      ? browserSession.getPreloadScripts()
      : [];
    if (Array.isArray(existing) && existing.some((item) => item && item.id === LOCAL_STORAGE_SEED_PRELOAD_ID)) {
      return;
    }
    browserSession.registerPreloadScript({
      id: LOCAL_STORAGE_SEED_PRELOAD_ID,
      type: 'frame',
      filePath: LOCAL_STORAGE_SEED_PRELOAD_PATH,
    });
  } catch (err) {
    console.warn('[Desktop] registerPreloadScript for localStorage failed:', partition, err && err.message);
  }
}

function sanitizePartitionKey(value) {
  return String(value || '')
    .toLowerCase()
    .replace(/@.*$/, '')
    .replace(/[^a-z0-9_.-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
}

function webAgentKeyFromHost(hostname) {
  const host = String(hostname || '').toLowerCase().replace(/^www\./, '');
  if (!host) return '';
  if (host.includes('qianwen.com') || host.includes('tongyi.aliyun.com')) return 'qwen';
  if (host.includes('doubao.com')) return 'doubao';
  if (host.includes('claude.ai')) return 'claude';
  if (host.includes('deepseek.com')) return 'deepseek';
  if (host.includes('chatgpt.com') || host.includes('openai.com')) return 'chatgpt';
  if (host.includes('gemini.google.com') || host === 'google.com' || host.endsWith('.google.com')) return 'gemini';
  if (host.includes('kimi.moonshot.cn') || host.includes('kimi.com')) return 'kimi';
  if (host.includes('yuanbao.tencent.com')) return 'yuanbao';
  if (host.includes('xiaohongshu.com')) return 'xiaohongshu';
  if (host.includes('maic.chat') || host.includes('openmaic')) return 'openmaic';
  if (host.includes('zhidemai.com')) return 'zhidemai';
  if (host.includes('feishu.cn') || host.includes('larksuite.com')) return 'feishu';
  return sanitizePartitionKey(host);
}

function webAgentPartitionFor(rawUrl, meta = {}) {
  // 小程序优先按 appId / agentId 强隔离，避免不同小程序共用服务器 IP/不同端口时发生视图与缓存碰撞
  if (meta && (meta.isMiniProgram || meta.appId)) {
    const mpId = sanitizePartitionKey(meta.appId || meta.agentId || '');
    if (mpId) return `persist:mp-${mpId}`;
  }
  let key = '';
  try {
    const parsed = new URL(rawUrl);
    key = webAgentKeyFromHost(parsed.hostname);
    if (parsed.port) {
      key = `${key}-${parsed.port}`;
    }
  } catch (_) { }
  if (!key) key = sanitizePartitionKey(meta.agentId || meta.site || meta.agentName);
  return key ? `persist:webagent-${key}` : LEGACY_CHATBOT_PARTITION;
}

function webAgentPartitionForSite(site) {
  const cfg = SHADOW_SITES[String(site || 'claude')] || SHADOW_SITES.claude;
  return webAgentPartitionFor(cfg.loadUrl, { site });
}

function scheduleCookieFlush(partition, browserSession) {
  if (!partition || !browserSession || !browserSession.cookies) return;
  const existing = cookieFlushTimers.get(partition);
  if (existing) clearTimeout(existing);
  const timer = setTimeout(() => {
    cookieFlushTimers.delete(partition);
    browserSession.cookies.flushStore()
      .catch((err) => console.warn('[Desktop] cookie flush failed:', partition, err && err.message));
  }, 800);
  cookieFlushTimers.set(partition, timer);
}

function normalizeCookieDomain(domain) {
  return String(domain || '').toLowerCase().replace(/^\./, '');
}

function isSharedGoogleCookie(cookie) {
  const domain = normalizeCookieDomain(cookie && cookie.domain);
  return /(^|\.)google\.com$/i.test(domain) || /(^|\.)youtube\.com$/i.test(domain);
}

function googleCookieId(cookie) {
  return [
    normalizeCookieDomain(cookie && cookie.domain),
    String((cookie && cookie.path) || '/'),
    String((cookie && cookie.name) || ''),
  ].join('|');
}

function googleCookieEventKey(partition, cookie, removed) {
  return [
    partition,
    removed ? 'remove' : 'set',
    googleCookieId(cookie),
    removed ? '' : String((cookie && cookie.value) || ''),
  ].join('|');
}

function cookieUrl(cookie) {
  const host = normalizeCookieDomain(cookie && cookie.domain) || 'google.com';
  const pathName = String((cookie && cookie.path) || '/');
  return `${cookie && cookie.secure === false ? 'http' : 'https'}://${host}${pathName.startsWith('/') ? pathName : `/${pathName}`}`;
}

function setSuppressedGoogleCookieEvent(partition, cookie, removed) {
  const key = googleCookieEventKey(partition, cookie, removed);
  suppressedGoogleCookieEvents.add(key);
  setTimeout(() => suppressedGoogleCookieEvents.delete(key), 5000);
}

function cookieSetDetails(cookie) {
  const details = {
    url: cookieUrl(cookie),
    name: cookie.name,
    value: cookie.value || '',
    path: cookie.path || '/',
    secure: cookie.secure !== false,
    httpOnly: !!cookie.httpOnly,
  };
  if (!cookie.hostOnly && cookie.domain) details.domain = cookie.domain;
  if (cookie.expirationDate) details.expirationDate = cookie.expirationDate;
  if (cookie.sameSite && cookie.sameSite !== 'unspecified') details.sameSite = cookie.sameSite;
  return details;
}

async function copyGoogleCookieToPartition(partition, cookie) {
  if (!partition || !cookie || !cookie.name || !isSharedGoogleCookie(cookie)) return;
  const targetSession = session.fromPartition(partition);
  setSuppressedGoogleCookieEvent(partition, cookie, false);
  await targetSession.cookies.set(cookieSetDetails(cookie));
  scheduleCookieFlush(partition, targetSession);
}

async function removeGoogleCookieFromPartition(partition, cookie) {
  if (!partition || !cookie || !cookie.name || !isSharedGoogleCookie(cookie)) return;
  const targetSession = session.fromPartition(partition);
  setSuppressedGoogleCookieEvent(partition, cookie, true);
  await targetSession.cookies.remove(cookieUrl(cookie), cookie.name);
  scheduleCookieFlush(partition, targetSession);
}

async function syncGoogleCookieChange(sourcePartition, cookie, removed) {
  if (!isSharedGoogleCookie(cookie)) return;
  const suppressedKey = googleCookieEventKey(sourcePartition, cookie, removed);
  if (suppressedGoogleCookieEvents.has(suppressedKey)) {
    suppressedGoogleCookieEvents.delete(suppressedKey);
    return;
  }

  const id = googleCookieId(cookie);
  if (removed) googleCookieSnapshot.delete(id);
  else googleCookieSnapshot.set(id, { ...cookie });

  const tasks = [];
  for (const targetPartition of knownWebAgentPartitions) {
    if (!targetPartition || targetPartition === sourcePartition) continue;
    tasks.push(removed
      ? removeGoogleCookieFromPartition(targetPartition, cookie)
      : copyGoogleCookieToPartition(targetPartition, cookie));
  }
  if (tasks.length) await Promise.allSettled(tasks);
}

async function refreshGoogleCookiesFromPartition(partition, browserSession = session.fromPartition(partition)) {
  if (!partition || !browserSession || !browserSession.cookies) return;
  try {
    const cookies = await browserSession.cookies.get({});
    for (const cookie of cookies) {
      if (isSharedGoogleCookie(cookie)) googleCookieSnapshot.set(googleCookieId(cookie), { ...cookie });
    }
  } catch (err) {
    console.warn('[Desktop] google cookie refresh failed:', partition, err && err.message);
  }
}

async function seedGoogleCookiesIntoPartition(partition) {
  if (!partition || googleCookieSnapshot.size === 0) return;
  await Promise.allSettled(Array.from(googleCookieSnapshot.values()).map((cookie) => copyGoogleCookieToPartition(partition, cookie)));
}

function discoverExistingWebAgentPartitions() {
  const partitions = [LEGACY_CHATBOT_PARTITION];
  try {
    const partitionDir = path.join(app.getPath('userData'), 'Partitions');
    for (const name of fs.readdirSync(partitionDir)) {
      if (/^(webagent-|chatbot$)/i.test(name)) partitions.push(`persist:${name}`);
    }
  } catch (_) { }
  return Array.from(new Set(partitions));
}

async function bootstrapGoogleCookieSharing() {
  const partitions = discoverExistingWebAgentPartitions();
  for (const partition of partitions) {
    knownWebAgentPartitions.add(partition);
    const sess = session.fromPartition(partition);
    ensureLocalStorageSeedPreload(sess, partition);
    await refreshGoogleCookiesFromPartition(partition, sess);
  }
  ensureLocalStorageSeedPreload(session.fromPartition(LINK_PREVIEW_PARTITION), LINK_PREVIEW_PARTITION);
  const tasks = [];
  for (const partition of partitions) {
    tasks.push(seedGoogleCookiesIntoPartition(partition));
  }
  tasks.push(seedGoogleCookiesIntoPartition(LINK_PREVIEW_PARTITION));
  await Promise.allSettled(tasks);
}

function registrableDomainGuess(hostname) {
  const host = String(hostname || '').toLowerCase().replace(/^www\./, '');
  const parts = host.split('.').filter(Boolean);
  if (parts.length <= 2) return host;
  const secondLast = parts[parts.length - 2];
  const last = parts[parts.length - 1];
  const isTwoPartTld = /^(co|com|org|net|edu|gov|ac)$/i.test(secondLast) && last.length === 2;
  const keep = isTwoPartTld && parts.length >= 3 ? 3 : 2;
  return parts.slice(-keep).join('.');
}

async function seedPartitionFromImportedCookies(partition, targetSession, rawUrl) {
  if (!partition || !targetSession || !rawUrl) return;
  if (partition === LEGACY_CHATBOT_PARTITION || partition === LINK_PREVIEW_PARTITION) return;
  let host = '';
  try {
    host = new URL(rawUrl).hostname.toLowerCase();
  } catch (_) {
    return;
  }
  if (!host) return;
  const cacheKey = `${partition}|${host}`;
  if (seededHostPartitions.has(cacheKey)) return;
  seededHostPartitions.add(cacheKey);

  try {
    const legacySession = session.fromPartition(LEGACY_CHATBOT_PARTITION);
    const rootDomain = registrableDomainGuess(host);
    const [byRoot, byHost, existing] = await Promise.all([
      rootDomain ? legacySession.cookies.get({ domain: rootDomain }) : Promise.resolve([]),
      host !== rootDomain ? legacySession.cookies.get({ domain: host }) : Promise.resolve([]),
      targetSession.cookies.get({ url: rawUrl }).catch(() => []),
    ]);

    const existingKeys = new Set(existing.map((c) => googleCookieId(c)));
    const candidateMap = new Map();
    for (const c of [...byRoot, ...byHost]) {
      if (!c || !c.name || isSharedGoogleCookie(c)) continue;
      const id = googleCookieId(c);
      if (existingKeys.has(id) || candidateMap.has(id)) continue;
      candidateMap.set(id, c);
    }
    if (candidateMap.size === 0) return;

    const list = Array.from(candidateMap.values());
    for (let i = 0; i < list.length; i += 40) {
      await Promise.allSettled(list.slice(i, i + 40).map((c) => targetSession.cookies.set(cookieSetDetails(c))));
    }
    scheduleCookieFlush(partition, targetSession);
  } catch (err) {
    console.warn('[Desktop] seed partition cookies failed:', partition, err && err.message);
  }
}

async function batchSetElectronCookies(browserSession, partitionLabel, cookies) {
  if (!browserSession || !browserSession.cookies || !Array.isArray(cookies) || !cookies.length) {
    return { succeeded: 0, failed: 0 };
  }
  let succeeded = 0;
  let failed = 0;
  for (let i = 0; i < cookies.length; i += 40) {
    const chunk = cookies.slice(i, i + 40);
    const results = await Promise.allSettled(
      chunk.map((cookie) => {
        const details = chromeImport.electronCookieDetails(cookie);
        if (!details) return Promise.reject(new Error('invalid-cookie'));
        if (partitionLabel && isSharedGoogleCookie(cookie)) {
          setSuppressedGoogleCookieEvent(partitionLabel, cookie, false);
        }
        return browserSession.cookies.set(details);
      })
    );
    for (const res of results) {
      if (res.status === 'fulfilled') succeeded += 1;
      else failed += 1;
    }
  }
  try {
    await browserSession.cookies.flushStore();
  } catch (err) {
    console.warn('[Desktop] cookie flushStore failed:', partitionLabel, err && err.message);
  }
  return { succeeded, failed };
}

async function importChromeProfileToEden({ profileId = 'Default', scope = 'all' } = {}) {
  const loaded = await chromeImport.loadChromeProfileData(profileId, { scope });
  const { profile, cookies, localStorage: importedLocalStorage } = loaded;

  const googleCookies = [];
  const partitionBuckets = new Map();
  const domainSet = new Set();

  for (const cookie of cookies) {
    const cleanHost = chromeImport.normalizeHost(cookie.hostKey || cookie.domain);
    if (cleanHost) domainSet.add(cleanHost);
    if (isSharedGoogleCookie(cookie)) {
      googleCookies.push(cookie);
      googleCookieSnapshot.set(googleCookieId(cookie), {
        domain: cookie.domain,
        hostOnly: cookie.hostOnly,
        name: cookie.name,
        value: cookie.value,
        path: cookie.path,
        secure: cookie.secure,
        httpOnly: cookie.httpOnly,
        expirationDate: cookie.expirationDate,
        sameSite: cookie.sameSite,
      });
    }
    const targetPartition = webAgentPartitionFor(`https://${cleanHost}`);
    if (targetPartition && targetPartition !== LEGACY_CHATBOT_PARTITION) {
      if (!partitionBuckets.has(targetPartition)) partitionBuckets.set(targetPartition, []);
      partitionBuckets.get(targetPartition).push(cookie);
    }
  }

  for (const origin of Object.keys((importedLocalStorage && importedLocalStorage.origins) || {})) {
    try {
      const host = new URL(origin).hostname.toLowerCase();
      if (host) domainSet.add(host);
    } catch (_) { }
  }

  // Persist Chrome localStorage snapshot so every partition lazily seeds matching origins BEFORE page scripts execute.
  const prevLocalStorageState = loadChromeLocalStorageState();
  const nextLocalStorageState = {
    version: 1,
    generation: (Number(prevLocalStorageState.generation || 0) || 0) + 1,
    updatedAt: new Date().toISOString(),
    profileId: profile.id,
    origins: (importedLocalStorage && importedLocalStorage.origins) || {},
    seededPartitions: {},
  };
  writeChromeLocalStorageStateSync(nextLocalStorageState);

  // 1. Always write the full imported set to LEGACY_CHATBOT_PARTITION (serves as Chromium-encrypted pool)
  //    and LINK_PREVIEW_PARTITION (so link previews work immediately across all imported sites).
  const legacySession = session.fromPartition(LEGACY_CHATBOT_PARTITION);
  const previewSession = session.fromPartition(LINK_PREVIEW_PARTITION);
  ensureLocalStorageSeedPreload(legacySession, LEGACY_CHATBOT_PARTITION);
  ensureLocalStorageSeedPreload(previewSession, LINK_PREVIEW_PARTITION);
  const [legacyRes] = await Promise.all([
    batchSetElectronCookies(legacySession, LEGACY_CHATBOT_PARTITION, cookies),
    batchSetElectronCookies(previewSession, LINK_PREVIEW_PARTITION, cookies),
  ]);

  // 2. Broadcast Google auth cookies across every known/existing web-agent partition.
  const existingPartitions = discoverExistingWebAgentPartitions();
  for (const p of existingPartitions) knownWebAgentPartitions.add(p);
  if (googleCookies.length) {
    await Promise.allSettled(
      Array.from(knownWebAgentPartitions).map((partition) =>
        partition === LEGACY_CHATBOT_PARTITION
          ? Promise.resolve()
          : batchSetElectronCookies(session.fromPartition(partition), partition, googleCookies)
      )
    );
  }

  // 3. Inject site cookies directly into active / existing / preset AI web-agent partitions.
  const presetSitePartitions = new Set([
    ...knownWebAgentPartitions,
    'persist:webagent-claude',
    'persist:webagent-chatgpt',
    'persist:webagent-gemini',
    'persist:webagent-deepseek',
    'persist:webagent-kimi',
    'persist:webagent-qwen',
    'persist:webagent-doubao',
    'persist:webagent-yuanbao',
    'persist:webagent-xiaohongshu',
    'persist:webagent-openmaic',
    'persist:webagent-zhidemai',
    'persist:webagent-feishu',
  ]);
  for (const partition of presetSitePartitions) {
    ensureLocalStorageSeedPreload(session.fromPartition(partition), partition);
  }
  const directTasks = [];
  for (const [partition, list] of partitionBuckets.entries()) {
    if (presetSitePartitions.has(partition)) {
      directTasks.push(batchSetElectronCookies(session.fromPartition(partition), partition, list));
    }
  }
  if (directTasks.length) await Promise.allSettled(directTasks);

  seededHostPartitions.clear();

  const localStorageOriginCount = (importedLocalStorage && importedLocalStorage.originCount) || 0;
  const localStorageEntryCount = (importedLocalStorage && importedLocalStorage.entryCount) || 0;

  const status = writeGoogleAccountStatus({
    connected: true,
    email: profile.email || profile.name || null,
    connectedAt: new Date().toISOString(),
    source: 'chrome',
    profileId: profile.id,
    profileName: profile.name,
    importedCount: legacyRes.succeeded,
    importedDomains: domainSet.size,
    localStorageOriginCount,
    localStorageEntryCount,
  });

  // Refresh active visible web view if currently mounted so logged-in session takes effect immediately.
  if (chatbotView && !chatbotView.webContents.isDestroyed()) {
    try { chatbotView.webContents.reloadIgnoringCache(); } catch (_) { }
  }

  return {
    ok: true,
    status,
    profile: {
      id: profile.id,
      name: profile.name,
      email: profile.email,
      gaiaName: profile.gaiaName,
    },
    importedCount: legacyRes.succeeded,
    failedCount: legacyRes.failed,
    googleCookieCount: googleCookies.length,
    importedDomains: domainSet.size,
    localStorageOriginCount,
    localStorageEntryCount,
    skippedExpired: loaded.skippedExpired,
    scope,
  };
}

function isGoogleAuthUrl(rawUrl) {
  try {
    const host = new URL(rawUrl).hostname.toLowerCase();
    return host === 'accounts.google.com' || host === 'accounts.youtube.com' || host === 'myaccount.google.com';
  } catch (_) {
    return false;
  }
}
function isOpenAIAuthUrl(rawUrl) {
  try {
    const host = new URL(rawUrl).hostname.toLowerCase();
    return host === 'auth.openai.com' || host === 'chatgpt.com' || host === 'chat.openai.com' || host.endsWith('.chatgpt.com') || host.endsWith('.openai.com');
  } catch (_) {
    return false;
  }
}
function isClaudeAuthUrl(rawUrl) {
  try {
    const host = new URL(rawUrl).hostname.toLowerCase();
    return host === 'claude.ai' || host.endsWith('.claude.ai') || host === 'anthropic.com' || host.endsWith('.anthropic.com');
  } catch (_) {
    return false;
  }
}
function isClaudeLoginUrl(rawUrl) {
  try {
    const url = new URL(rawUrl);
    const host = url.hostname.toLowerCase();
    if (!(host === 'claude.ai' || host.endsWith('.claude.ai'))) return false;
    return /^\/(login|auth)(\/|$)/i.test(url.pathname);
  } catch (_) {
    return false;
  }
}
function shouldUseAuthWindow(rawUrl) {
  try {
    const host = new URL(rawUrl).hostname.toLowerCase();
    return isGoogleAuthUrl(rawUrl) || host === 'auth.openai.com';
  } catch (_) {
    return false;
  }
}
function redactAuthUrl(rawUrl) {
  try {
    const url = new URL(rawUrl);
    return `${url.hostname}${url.pathname}`;
  } catch (_) {
    return String(rawUrl || '').split('?')[0].slice(0, 160);
  }
}
function authProviderName(rawUrl) {
  if (isGoogleAuthUrl(rawUrl)) return 'google';
  if (isOpenAIAuthUrl(rawUrl)) return 'openai';
  if (isClaudeAuthUrl(rawUrl)) return 'claude';
  return 'auth';
}
function authDiagFile() {
  try {
    const dir = path.join(app.getPath('userData'), 'diagnostics');
    fs.mkdirSync(dir, { recursive: true });
    return path.join(dir, 'auth-network.jsonl');
  } catch (_) {
    return null;
  }
}
function shouldLogAuthRequest(details, includeSuccess = false) {
  try {
    if (!details || !(isGoogleAuthUrl(details.url) || isOpenAIAuthUrl(details.url) || isClaudeAuthUrl(details.url))) return false;
    const method = String(details.method || 'GET').toUpperCase();
    const resourceType = String(details.resourceType || '');
    const pathName = new URL(details.url).pathname;
    const statusCode = Number(details.statusCode || 0);
    return includeSuccess ||
      method !== 'GET' ||
      resourceType === 'mainFrame' ||
      resourceType === 'xhr' ||
      resourceType === 'fetch' ||
      statusCode >= 400 ||
      /(login|auth|session|verify|verification|otp|code|email|challenge|csrf|turnstile)/i.test(pathName);
  } catch (_) {
    return false;
  }
}
function logAuthNetwork(event, details, extra = {}) {
  if (!shouldLogAuthRequest(details, event === 'redirect' || event === 'error')) return;
  const record = {
    ts: new Date().toISOString(),
    event,
    provider: authProviderName(details.url),
    partition: extra.partition || null,
    method: details.method || null,
    type: details.resourceType || null,
    status: details.statusCode || null,
    error: details.error || null,
    fromCache: details.fromCache || false,
    url: redactAuthUrl(details.url),
  };
  if (extra.redirectURL) record.redirectURL = redactAuthUrl(extra.redirectURL);
  const line = JSON.stringify(record);
  console.log('[Desktop][auth-net]', line);
  const file = authDiagFile();
  if (file) {
    try { fs.appendFileSync(file, line + '\n'); } catch (_) { }
  }
}

function reloadChatbotAfterAuth(defaultUrl) {
  if (!chatbotView || chatbotView.webContents.isDestroyed()) return;
  const currentUrl = chatbotUrl || defaultUrl;
  chatbotView.webContents.loadURL(currentUrl).catch((err) => console.warn('[Desktop] chatbot reload after auth failed:', err && err.message));
}

function closeAuthWindowAfterReturn(defaultUrl) {
  reloadChatbotAfterAuth(defaultUrl);
  setTimeout(() => {
    try {
      if (googleAuthWindow && !googleAuthWindow.isDestroyed()) googleAuthWindow.close();
    } catch (_) { }
  }, 500);
}

function isClaudeAuthenticatedUrl(targetUrl) {
  try {
    const url = new URL(targetUrl);
    const host = url.hostname.toLowerCase();
    if (!(host === 'claude.ai' || host.endsWith('.claude.ai'))) return false;
    const p = url.pathname;
    if (/^\/(login|auth)(\/|$)/i.test(p)) return false;
    if (/^\/api\/auth\//i.test(p)) return false;
    return /^\/($|new\b|chat\b|projects\b|recents\b|artifacts\b)/i.test(p);
  } catch (_) {
    return false;
  }
}

function handleAuthWindowReturn(targetUrl) {
  if (!targetUrl || !googleAuthWindow || googleAuthWindow.isDestroyed()) return false;
  let authReturnHost = '';
  try {
    authReturnHost = new URL(targetUrl).hostname.toLowerCase();
  } catch (_) {
    return false;
  }

  // 「连接 Google 账号」是独立于任何 web agent 的登录，落地 myaccount.google.com
  // 即视为登录成功；不走下面给具体 web agent 用的 reload-and-close 逻辑。
  if (googleConnectModeActive) {
    if (authReturnHost === 'myaccount.google.com') {
      finalizeGoogleConnect()
        .catch((err) => console.warn('[Desktop] finalize google connect failed:', err && err.message));
      return true;
    }
    return false;
  }

  if (isGoogleAuthUrl(targetUrl) || authReturnHost === 'auth.openai.com') return false;

  if (/^https:\/\/gemini\.google\.com\/($|app\b)/i.test(targetUrl)) {
    closeAuthWindowAfterReturn('https://gemini.google.com/app');
    return true;
  }
  if (/^https:\/\/(chatgpt\.com|chat\.openai\.com)\/($|c\/|\?)/i.test(targetUrl)) {
    closeAuthWindowAfterReturn('https://chatgpt.com/');
    return true;
  }
  if (isClaudeAuthenticatedUrl(targetUrl)) {
    closeAuthWindowAfterReturn('https://claude.ai/new');
    return true;
  }
  return false;
}

function setHeader(headers, name, value) {
  const existing = Object.keys(headers || {}).find((k) => k.toLowerCase() === name.toLowerCase());
  if (existing) delete headers[existing];
  headers[name] = value;
}
function stripClientHints(headers) {
  for (const key of Object.keys(headers || {})) {
    if (/^sec-ch-ua/i.test(key)) delete headers[key];
  }
}
function normalizeChromeClientHints(headers) {
  for (const key of Object.keys(headers || {})) {
    if (!/^sec-ch-ua($|-full-version-list$)/i.test(key)) continue;
    const value = String(headers[key] || '');
    if (!value || /"Google Chrome"/i.test(value)) continue;
    const chromium = value.match(/"Chromium"\s*;\s*v="([^"]+)"/i);
    if (chromium) headers[key] = `${value}, "Google Chrome";v="${chromium[1]}"`;
  }
}
function shouldClearBeforeGoogleAuth(rawUrl) {
  try {
    return false;
  } catch (_) {
    return false;
  }
}
function configureChatbotSession(chatbotSession, partition = LEGACY_CHATBOT_PARTITION) {
  if (!chatbotSession) return;
  knownWebAgentPartitions.add(partition);
  ensureLocalStorageSeedPreload(chatbotSession, partition);
  if (configuredWebAgentPartitions.has(partition)) {
    seedGoogleCookiesIntoPartition(partition).catch((err) => console.warn('[Desktop] google cookie seed failed:', partition, err && err.message));
    return;
  }
  configuredWebAgentPartitions.add(partition);
  chatbotSession.setUserAgent(CHATBOT_UA, 'zh-CN,zh,en');
  try {
    chatbotSession.cookies.on('changed', (_event, cookie, cause, removed) => {
      scheduleCookieFlush(partition, chatbotSession);
      // Chromium emits a removed=true "overwrite" event immediately before
      // replacing a cookie. Treating that as a real deletion can fan out and
      // erase Google login cookies from every web-agent partition.
      if (removed && /overwrite/i.test(String(cause || ''))) return;
      syncGoogleCookieChange(partition, cookie, !!removed)
        .catch((err) => console.warn('[Desktop] google cookie sync failed:', partition, err && err.message));
    });
  } catch (_) { }
  refreshGoogleCookiesFromPartition(partition, chatbotSession)
    .then(() => seedGoogleCookiesIntoPartition(partition))
    .catch((err) => console.warn('[Desktop] google cookie bootstrap failed:', partition, err && err.message));
  const filter = {
    urls: [
      'https://accounts.google.com/*',
      'https://accounts.youtube.com/*',
      'https://myaccount.google.com/*',
      'https://gemini.google.com/*',
      'https://*.google.com/*',
      'https://auth.openai.com/*',
      'https://chatgpt.com/*',
      'https://*.chatgpt.com/*',
      'https://openai.com/*',
      'https://*.openai.com/*',
      'https://claude.ai/*',
      'https://*.claude.ai/*',
      'https://anthropic.com/*',
      'https://*.anthropic.com/*',
    ],
  };
  chatbotSession.webRequest.onBeforeRequest(filter, (details, callback) => {
    try {
      if (
        chatbotView &&
        !chatbotView.webContents.isDestroyed() &&
        details.webContentsId === chatbotView.webContents.id &&
        details.resourceType === 'mainFrame' &&
        shouldUseAuthWindow(details.url)
      ) {
        openGoogleAuthWindow(details.url, partition).catch((err) => console.warn('[Desktop] auth window failed:', err && err.message));
        callback({ cancel: true });
        return;
      }
    } catch (_) { }
    callback({});
  });
  chatbotSession.webRequest.onBeforeSendHeaders(filter, (details, callback) => {
    const headers = { ...(details.requestHeaders || {}) };
    setHeader(headers, 'Accept-Language', 'zh-CN,zh;q=0.9,en;q=0.8');
    if (isGoogleAuthUrl(details.url)) {
      setHeader(headers, 'User-Agent', FIREFOX_AUTH_UA);
      stripClientHints(headers);
    } else {
      setHeader(headers, 'User-Agent', CHATBOT_UA);
      if (isOpenAIAuthUrl(details.url) || isClaudeAuthUrl(details.url)) normalizeChromeClientHints(headers);
    }
    callback({ requestHeaders: headers });
  });
  chatbotSession.webRequest.onBeforeRedirect(filter, (details) => {
    logAuthNetwork('redirect', details, { partition, redirectURL: details.redirectURL });
  });
  chatbotSession.webRequest.onCompleted(filter, (details) => {
    logAuthNetwork('completed', details, { partition });
    if (
      googleAuthWindow &&
      !googleAuthWindow.isDestroyed() &&
      details.webContentsId === googleAuthWindow.webContents.id &&
      details.resourceType === 'mainFrame' &&
      Number(details.statusCode || 0) >= 200 &&
      Number(details.statusCode || 0) < 300
    ) {
      handleAuthWindowReturn(details.url);
    }
  });
  chatbotSession.webRequest.onErrorOccurred(filter, (details) => {
    logAuthNetwork('error', details, { partition });
  });
}
async function clearGoogleAuthState(partition = LEGACY_CHATBOT_PARTITION) {
  const chatbotSession = session.fromPartition(partition);
  for (const origin of ['https://accounts.google.com', 'https://myaccount.google.com', 'https://gemini.google.com']) {
    try {
      await chatbotSession.clearStorageData({
        origin,
        storages: ['localstorage', 'indexdb', 'serviceworkers', 'cachestorage'],
      });
    } catch (_) { }
  }
  try {
    const cookies = await chatbotSession.cookies.get({});
    await Promise.all(cookies
      .filter((cookie) => /(^|\.)google\.com$/i.test(String(cookie.domain || '').replace(/^\./, '')) ||
        /(^|\.)gemini\.google\.com$/i.test(String(cookie.domain || '').replace(/^\./, '')))
      .map((cookie) => {
        const host = String(cookie.domain || '').replace(/^\./, '') || 'google.com';
        const url = `${cookie.secure === false ? 'http' : 'https'}://${host}${cookie.path || '/'}`;
        return chatbotSession.cookies.remove(url, cookie.name).catch(() => { });
      }));
  } catch (_) { }
}
async function openGoogleAuthWindow(rawUrl, partition = chatbotPartition || LEGACY_CHATBOT_PARTITION) {
  if (!rawUrl || !mainWindow || mainWindow.isDestroyed()) return;
  const hasLiveAuthWindow = googleAuthWindow && !googleAuthWindow.isDestroyed();
  if (hasLiveAuthWindow && googleAuthPartition !== partition) {
    try { googleAuthWindow.close(); } catch (_) { }
    googleAuthWindow = null;
  }
  if (!hasLiveAuthWindow && shouldClearBeforeGoogleAuth(rawUrl)) {
    await clearGoogleAuthState(partition);
  }
  if (googleAuthWindow && !googleAuthWindow.isDestroyed()) {
    try { googleAuthWindow.loadURL(rawUrl); googleAuthWindow.show(); googleAuthWindow.focus(); } catch (_) { }
    return;
  }
  const isGoogleAuth = isGoogleAuthUrl(rawUrl);
  const authWindowWebPreferences = {
    partition,
    nodeIntegration: false,
    contextIsolation: !isGoogleAuth,
    sandbox: !isGoogleAuth,
  };
  if (isGoogleAuth) {
    authWindowWebPreferences.preload = path.join(__dirname, 'auth_window_preload.js');
  }
  configureChatbotSession(session.fromPartition(partition), partition);
  googleAuthWindow = new BrowserWindow({
    width: 960,
    height: 760,
    parent: mainWindow,
    title: isGoogleAuth ? 'Google 登录' : (isClaudeAuthUrl(rawUrl) ? 'Claude 登录' : '登录'),
    titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default',
    webPreferences: authWindowWebPreferences,
  });
  googleAuthPartition = partition;
  try { googleAuthWindow.webContents.setUserAgent(isGoogleAuth ? FIREFOX_AUTH_UA : CHATBOT_UA); } catch (_) { }
  googleAuthWindow.on('closed', () => { googleAuthWindow = null; googleAuthPartition = null; googleConnectModeActive = false; });
  googleAuthWindow.webContents.on('did-navigate', (_event, targetUrl) => { handleAuthWindowReturn(targetUrl); });
  googleAuthWindow.webContents.on('did-navigate-in-page', (_event, targetUrl) => { handleAuthWindowReturn(targetUrl); });
  googleAuthWindow.loadURL(rawUrl).catch((err) => console.warn('[Desktop] auth loadURL failed:', err && err.message));
}

// 「设置页 - 连接 Google 账号」入口：复用上面的登录窗口机制，但登录目标固定用
// LEGACY_CHATBOT_PARTITION（已在启动时配置过、已接入跨分区 cookie 同步网络），
// 且不关联任何具体 web agent，因此登录完成不应 reload chatbotView。
async function openGoogleConnectWindow() {
  googleConnectModeActive = true;
  await openGoogleAuthWindow(
    'https://accounts.google.com/ServiceLogin?continue=https://myaccount.google.com/',
    LEGACY_CHATBOT_PARTITION
  );
}

async function finalizeGoogleConnect() {
  const authWindow = googleAuthWindow;
  let email = null;
  try {
    if (authWindow && !authWindow.isDestroyed()) {
      email = await authWindow.webContents.executeJavaScript(
        `(() => {
          try {
            const el = document.querySelector('[aria-label*="@"], [data-email]');
            const fromAttr = el && (el.getAttribute('data-email') || el.getAttribute('aria-label'));
            const match = String(fromAttr || document.body.innerText || '').match(/[\\w.+-]+@[\\w-]+\\.[\\w.-]+/);
            return match ? match[0] : null;
          } catch (_) { return null; }
        })()`,
        true
      );
    }
  } catch (err) {
    console.warn('[Desktop] google connect email probe failed:', err && err.message);
  }

  writeGoogleAccountStatus({
    connected: true,
    email: email || null,
    connectedAt: new Date().toISOString(),
    source: 'manual',
  });
  googleConnectModeActive = false;
  setTimeout(() => {
    try {
      if (googleAuthWindow && !googleAuthWindow.isDestroyed()) googleAuthWindow.close();
    } catch (_) { }
  }, 500);
}

// ====== 最小可验证版：网页 AI 对话本地采集（用户主动授权、仅本地、不传服务器）======
let captureKey = null; // 非 null = 正在采集

let siteLearningsStore = null;
function getSiteLearningsStore() {
  if (!siteLearningsStore) {
    siteLearningsStore = createSiteLearningsStore({
      userDir: path.join(app.getPath('userData'), 'site_learnings'),
      builtinDir: path.join(__dirname, 'site_learnings'),
    });
  }
  return siteLearningsStore;
}

function captureDir() {
  const dir = path.join(app.getPath('userData'), 'web_captures');
  try { fs.mkdirSync(dir, { recursive: true }); } catch (_) { }
  return dir;
}
function captureFile(key) {
  const safe = String(key || 'default').replace(/[^a-zA-Z0-9_.-]/g, '_').slice(0, 120);
  return path.join(captureDir(), safe + '.jsonl');
}
function captureReadRecords(key) {
  try {
    const raw = fs.readFileSync(captureFile(key), 'utf8');
    return raw.split('\n').filter(Boolean).map((l) => { try { return JSON.parse(l); } catch (_) { return null; } }).filter(Boolean);
  } catch (_) { return []; }
}

// ---- DOM 抓取采集的存储（按会话 upsert；格式 { <convId>: {url,title,updatedAt,messages:[{role,content}]} }） ----
function domCaptureFile(key) {
  const safe = String(key || 'default').replace(/[^a-zA-Z0-9_.-]/g, '_').slice(0, 120);
  return path.join(captureDir(), safe + '.dom.json');
}
function domReadConversations(key) {
  try {
    const data = scrubCaptureData(JSON.parse(fs.readFileSync(domCaptureFile(key), 'utf8')) || {});
    return captureStore.toSortedConversations(data);
  } catch (_) { return []; }
}
function domReadData(key) {
  try { return scrubCaptureData(JSON.parse(fs.readFileSync(domCaptureFile(key), 'utf8')) || {}); } catch (_) { return {}; }
}
// 单场对话读取：采集更新是逐场触发的，整库读一遍再挑一条太浪费。
// aliases 一并带上——合并会删掉落败的 cid，后端正靠它把两个 id 归成一场对话。
function domReadConversation(key, convId) {
  const data = domReadData(key);
  const conv = data[convId];
  if (!conv) return null;
  return { convId, ...conv };
}
function domWriteData(key, data) {
  try { fs.writeFileSync(domCaptureFile(key), JSON.stringify(data)); return true; } catch (_) { return false; }
}
function isStaleBadCapture(cid, conv) {
  const url = String((conv && conv.url) || cid || '');
  if (/\/conversation\/promptSug\b|\/conversation\/list\b|\/conversation\/v1\/detail\b/i.test(url)) return true;
  try {
    const u = new URL(url, 'https://_local_');
    if (u.hostname === 'yuanbao.tencent.com' && /^\/chat\/[^/]+\/?$/.test(u.pathname)) return true;
    const m = u.hostname === 'yuanbao.tencent.com' ? u.pathname.match(/^\/chat\/[^/]+\/([^/?#]+)/) : null;
    if (m && cid !== m[1]) return true;
  } catch (_) { }
  const messages = Array.isArray(conv && conv.messages) ? conv.messages : [];
  const joined = messages.map((m) => String((m && m.content) || '')).join('\n');
  if (/深度思考\s*工具/.test(joined)) return true;
  if (/Hi,\s*今天从哪里开始/.test(joined) && /下载元宝电脑版/.test(joined)) return true;
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(joined) && /"op"\s*:\s*"(set|append)"/.test(joined)) return true;
  if (/gemini\.google\.com\/app\b/i.test(url) && !messages.some((m) => m && m.role === 'user')) return true;
  return false;
}
function scrubCaptureData(data) {
  const out = {};
  for (const [cid, conv] of Object.entries(data || {})) {
    if (!isStaleBadCapture(cid, conv)) out[cid] = conv;
  }
  return out;
}
// 从会话 url 提取稳定会话 id（复用适配层的通用逻辑），拿不到就用去掉 query 的 url
function domConvId(url) {
  try {
    const u = new URL(url, 'https://_local_');
    const m = u.hostname === 'yuanbao.tencent.com' ? u.pathname.match(/^\/chat\/[^/]+\/([^/?#]+)/) : null;
    if (m) return m[1];
  } catch (_) { }
  try {
    const cid = require('./capture_adapters')._internals.genericConvId(url, '');
    if (cid) return cid;
  } catch (_) { }
  return String(url || '').replace(/[?#].*$/, '') || 'unknown';
}
function captureNotifyUpdate(cid) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    try { mainWindow.webContents.send('capture:update', { key: captureKey, convId: cid }); } catch (_) { }
  }
}
const MAX_RAW_DUMP_BODY_CHARS = 128 * 1024;
const MAX_RAW_DUMP_FILES = 60;
let _rawDumpCount = 0;

function pruneRawCaptureDumps(dir) {
  try {
    const entries = fs.readdirSync(dir)
      .filter((name) => name.startsWith('_raw_') && name.endsWith('.json'))
      .map((name) => {
        const full = path.join(dir, name);
        try { return { full, mtime: fs.statSync(full).mtimeMs }; } catch (_) { return null; }
      })
      .filter(Boolean)
      .sort((a, b) => b.mtime - a.mtime);
    for (let i = MAX_RAW_DUMP_FILES; i < entries.length; i++) {
      try { fs.unlinkSync(entries[i].full); } catch (_) { }
    }
  } catch (_) { }
}

function captureDumpRaw(payload, parsed) {
  const url = (payload && payload.url) || '';
  const host = (parsed && parsed.host) || '';
  if (!host) return;
  const NOISE_HOST = /(google-analytics|analytics\.google|googletagmanager|doubleclick|google\.com\/(g|measurement)|sentry|hmcdn|beacon|log\.|stats\.)/i;
  if (NOISE_HOST.test(String(url))) return;
  const dir = captureDir();
  const safeHost = String(host).replace(/[^a-zA-Z0-9_.-]/g, '_');
  const tail = String(url).replace(/[?#].*$/, '').split('/').filter(Boolean).slice(-2).join('_').replace(/[^a-zA-Z0-9_.-]/g, '_').slice(0, 48);
  const target = path.join(dir, `_raw_${safeHost}__${tail || 'root'}.json`);
  const bodyStr = JSON.stringify({
    url,
    method: (payload && payload.method) || '',
    requestBody: String((payload && payload.requestBody) || '').slice(0, MAX_RAW_DUMP_BODY_CHARS),
    responseText: String((payload && payload.responseText) || '').slice(0, MAX_RAW_DUMP_BODY_CHARS),
    parsed: {
      adapter: parsed && parsed.adapter,
      ok: !!(parsed && parsed.ok),
      promptLen: ((parsed && parsed.prompt) || '').length,
      answerLen: ((parsed && parsed.answer) || '').length,
      conversationId: (parsed && parsed.conversationId) || '',
    },
  }, null, 2);
  fs.promises.writeFile(target, bodyStr, 'utf8').then(() => {
    _rawDumpCount += 1;
    if (_rawDumpCount % 20 === 0) pruneRawCaptureDumps(dir);
  }).catch(() => { });
}

// DOM 抓取存储（兜底路线，网络优先不覆盖）——委托已单测的 captureStore.mergeDomConv
function domCaptureStore(conv) {
  if (!captureKey || !conv) return;
  const cid = domConvId(conv.url || conv.id || '');
  const data = domReadData(captureKey);
  const { data: next, changed } = captureStore.mergeDomConv(data, { cid, url: conv.url, title: conv.title, messages: conv.messages });
  if (!changed) return;
  // network 的会话 id 常来自请求体（如 DeepSeek 的 chat_session_id），跟这里 URL 兜底算出
  // 的 cid 不是同一空间 → 同一场对话可能落进两个 key，去重收编成一条再落盘。
  const { data: deduped, mergedInto } = captureStore.dedupeByContent(next, cid);
  domWriteData(captureKey, deduped);
  captureNotifyUpdate(mergedInto);
  console.log('[Desktop] capture:dom stored conv=' + String(mergedInto).slice(0, 24) + ' msgs=' + (deduped[mergedInto].messages || []).length);
}

// 网络拦截存储（首选路线）——委托 captureStore.mergeNetworkTurn。网络解析不出内容(如 Kimi gRPC 二进制)→ 交 DOM 兜底
function captureHandleNetworkTurn(payload) {
  if (!captureKey) return;
  const parsed = parseCapture(payload || {});
  captureDumpRaw(payload || {}, parsed || {});
  if (!parsed.ok) return;
  const cid = parsed.conversationId || domConvId((payload && payload.url) || '');
  const data = domReadData(captureKey);
  const { data: next } = captureStore.mergeNetworkTurn(data, { cid, url: (payload && payload.url) || '', prompt: parsed.prompt, answer: parsed.answer });
  const { data: deduped, mergedInto } = captureStore.dedupeByContent(next, cid);
  domWriteData(captureKey, deduped);
  captureNotifyUpdate(mergedInto);
  console.log('[Desktop] capture:network turn conv=' + String(mergedInto).slice(0, 20) + ' msgs=' + (deduped[mergedInto].messages || []).length + ' adapter=' + parsed.adapter);
}

function captureTargetWebContents() {
  const list = [];
  if (chatbotView && !chatbotView.webContents.isDestroyed()) {
    list.push(chatbotView.webContents);
  }
  for (const tab of chatbotChildTabs.values()) {
    if (tab && tab.view && tab.view.webContents && !tab.view.webContents.isDestroyed()) {
      list.push(tab.view.webContents);
    }
  }
  return list;
}

// 停止采集：仅置页面标志位（不挂/不卸任何调试器，非侵入）
function captureStop() {
  for (const wc of captureTargetWebContents()) {
    wc.executeJavaScript('window.__ahubCaptureOn=false').catch(() => { });
  }
  captureKey = null;
}

function captureEnableOnCurrentPage(reason, specificWc = null) {
  if (!captureKey) return;
  const targets = specificWc
    ? (specificWc.isDestroyed && specificWc.isDestroyed() ? [] : [specificWc])
    : captureTargetWebContents();
  for (const wc of targets) {
    wc.executeJavaScript('window.__ahubCaptureOn=true; ({patched: !!window.__ahubCapturePatched, on: window.__ahubCaptureOn, href: location.href, fetchStr: (""+window.fetch).slice(0,60)})')
      .then((st) => console.log('[Desktop] capture page state (' + (reason || 'enable') + '):', JSON.stringify(st)))
      .catch((e) => console.log('[Desktop] capture page-state probe failed:', e && e.message));
  }
}

// 用户主动开启：置页面 fetch 钩子的开关为 true。**不用 CDP**——CDP 挂调试器会惊动站点
// （Claude 交互组件被降级/不弹）。改由 chatbot_view_preload.js 里包一层 fetch tee 响应，非侵入。
function captureStart(key) {
  captureStop();
  captureKey = key || 'default';
  const targets = captureTargetWebContents();
  if (!targets.length) {
    console.log('[Desktop] web capture PENDING for key:', captureKey);
    return { ok: true, key: captureKey, pending: true };
  }
  captureEnableOnCurrentPage('start');
  console.log('[Desktop] web capture (page-hook) STARTED for key:', captureKey);
  return { ok: true, key: captureKey };
}

// ====== 影子 AI 桥（M0 原语 + M1 按房间隔离）：常驻隐藏 Claude 会话，注入 prompt 并取回回答 ======
// 按「房间(roomId) + 站点(site)」联合隔离会话：不同群各自独立的隐藏 claude.ai 窗口/对话线程，
// 避免用户把同一个 Claude web agent 拉进两个不相关的群时，上下文串到同一个 claude.ai 会话里；
// 同一个群里挂了不止一个网页 AI（比如同时拉了 DeepSeek 和 Claude）时，两者也各自开自己的隐藏
// 窗口，不会因为共用同一个 roomId 而被强行塞进同一个会话——之前这里只按 roomId 存，第二个
// 站点会直接复用第一个站点已经打开的窗口，导致消息被误发进第一个站点的对话、由它冒名回答。
// 代价：每个用过影子桥的「房间+站点」组合常驻一个隐藏 BrowserWindow，不主动回收（同 M0 的
// "常驻不销毁"取舍，房间数多起来的内存回收留给后续稳定性迭代）。
const shadowSessions = new Map(); // `${roomId}::${site}` -> { win, wc, ready, busy, pending, site, roomId, restoredConversation }
let persistedShadowConversations = null;

function shadowConversationKey(roomId, site) {
  return `${roomId}::${site || 'claude'}`;
}

function shadowConversationStorePath() {
  return path.join(app.getPath('userData'), 'shadow-conversations.json');
}

function loadShadowConversations() {
  if (persistedShadowConversations) return persistedShadowConversations;
  try {
    const parsed = JSON.parse(fs.readFileSync(shadowConversationStorePath(), 'utf8'));
    persistedShadowConversations = parsed && typeof parsed === 'object' ? parsed : {};
  } catch (_) {
    persistedShadowConversations = {};
  }
  return persistedShadowConversations;
}

function saveShadowConversations() {
  try {
    fs.writeFileSync(shadowConversationStorePath(), JSON.stringify(loadShadowConversations(), null, 2), 'utf8');
  } catch (e) {
    console.warn('[Desktop] Failed to persist shadow conversations:', e && e.message);
  }
}

function rememberShadowConversation(roomId, site, conversationId) {
  const siteCfg = shadowSiteConfig(site);
  if (!siteCfg || !siteCfg.conversationUrl || !roomId || !conversationId) return;
  const value = String(conversationId).trim();
  if (!/^[\w-]{6,}$/.test(value)) return;
  if (typeof siteCfg.isConversationId === 'function' && !siteCfg.isConversationId(value)) return;
  const conversations = loadShadowConversations();
  const key = shadowConversationKey(roomId, site);
  if (conversations[key] === value) return;
  conversations[key] = value;
  saveShadowConversations();
  console.log('[Desktop] remembered shadow conversation', site, roomId, value);
}

function shadowConversationIdFromUrl(site, rawUrl) {
  const url = String(rawUrl || '');
  if (!url) return '';
  const siteCfg = shadowSiteConfig(site);
  if (siteCfg && typeof siteCfg.conversationIdFromUrl === 'function') {
    try {
      const id = siteCfg.conversationIdFromUrl(url);
      if (id && (typeof siteCfg.isConversationId !== 'function' || siteCfg.isConversationId(id))) return id;
    } catch (_) { }
  }
  return domConvId(url);
}

function forgetShadowConversations(roomId) {
  if (!roomId) return;
  const conversations = loadShadowConversations();
  const prefix = `${roomId}::`;
  let changed = false;
  Object.keys(conversations).forEach((key) => {
    if (!key.startsWith(prefix)) return;
    delete conversations[key];
    changed = true;
  });
  if (changed) saveShadowConversations();
}

function shadowLaunchUrl(roomId, site, fallbackUrl) {
  const siteCfg = shadowSiteConfig(site);
  if (!siteCfg || !siteCfg.conversationUrl) return fallbackUrl;
  const conversations = loadShadowConversations();
  const key = shadowConversationKey(roomId, site);
  const conversationId = conversations[key];
  if (conversationId && typeof siteCfg.isConversationId === 'function' && !siteCfg.isConversationId(conversationId)) {
    delete conversations[key];
    saveShadowConversations();
    console.warn('[Desktop] dropped invalid shadow conversation id', site, roomId, conversationId);
    return fallbackUrl;
  }
  return conversationId ? siteCfg.conversationUrl(conversationId) : fallbackUrl;
}

// 每个站点的「加载哪个 URL」+「怎么往输入框写字/点发送」。读回答那半有两条独立路径兜底：
// ①网络拦截 parseCapture（capture_adapters.js，见 shadowOnPageData）②DOM 直接读渲染文字
// （dom_collect.js，见 shadowOnDomData）——后者跨传输方式通吃，像小红书点点这种答案走
// Service Worker、网络层完全拦不到的站点，全靠它兜底（已被 Context 采集功能验证过真实可用）。
// composer/发送按钮的选择器都是对着真实登录页面探出来的（见 SHADOW_WEB_AGENT_DESIGN.md），
// 页面改版会失效，届时重新探测更新这里即可。
// submit 模式：'click'（默认，injectJs 一条龙写字+找按钮+点）；'enter'（fillJs 只管写字，
// 发送靠 Node 侧 webContents.sendInputEvent 发一个真·可信按键——小红书的发送按钮无论合成
// 点击还是真实 OS 级点击都不响应，只有真实回车键能发出去，探测过程见对话记录）。
function genericChatInjectJs(text) {
  return `(async function(t){
    try{
      function visible(el){
        if(!el) return false;
        var r=el.getBoundingClientRect();
        return r.width>0 && r.height>0 && getComputedStyle(el).visibility!=='hidden' && getComputedStyle(el).display!=='none';
      }
      function disabled(el){
        var cls=''+(el.className||'');
        return !!el.disabled || el.getAttribute('aria-disabled')==='true' || el.getAttribute('disabled')!==null || /disabled|is-disabled|btn-disabled/i.test(cls);
      }
      function textOf(el){
        return ((el.getAttribute('aria-label')||'')+' '+(el.getAttribute('title')||'')+' '+(el.getAttribute('data-testid')||'')+' '+(el.textContent||'')).trim();
      }
      function editorText(el){
        return ((el && ('value' in el ? el.value : el.innerText || el.textContent)) || '').trim();
      }
      var editors=Array.from(document.querySelectorAll([
        'textarea',
        'div[contenteditable="true"]',
        '[role="textbox"][contenteditable="true"]',
        '[contenteditable="plaintext-only"]'
      ].join(','))).filter(visible);
      if(!editors.length) return {ok:false,err:'no-composer',url:location.href};
      editors.sort(function(a,b){
        function score(el){
          var r=el.getBoundingClientRect();
          var txt=textOf(el);
          var s=r.width*r.height;
          if(/message|chat|prompt|输入|提问|发送|问问|来说/i.test(txt)) s+=100000;
          if(r.top>window.innerHeight*0.45) s+=50000;
          return s;
        }
        return score(b)-score(a);
      });
      var ed=editors[0];
      ed.focus();
      if(ed.tagName==='TEXTAREA' || 'value' in ed){
        var proto=ed.tagName==='TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
        var desc=Object.getOwnPropertyDescriptor(proto,'value');
        if(desc && desc.set) desc.set.call(ed,t); else ed.value=t;
      }else{
        try{document.execCommand('selectAll',false,null);}catch(e){}
        var inserted=false; try{inserted=document.execCommand('insertText',false,t);}catch(e){}
        if(!inserted) ed.textContent=t;
      }
      ed.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:t}));
      ed.dispatchEvent(new Event('change',{bubbles:true}));
      await new Promise(function(r){setTimeout(r,220);});
      var edRect=ed.getBoundingClientRect();
      var buttons=Array.from(document.querySelectorAll('button,[role="button"],[aria-label],[data-testid]'))
        .filter(function(el){return visible(el)&&!disabled(el);});
      buttons.sort(function(a,b){
        function score(el){
          var r=el.getBoundingClientRect();
          var txt=textOf(el);
          var centerY=(r.top+r.bottom)/2;
          var centerX=(r.left+r.right)/2;
          var s=0;
          if(/send|submit|arrow|发送|提交|提问|开始|enter/i.test(txt)) s+=2000;
          if(el.querySelector('svg')) s+=150;
          if(centerY>=edRect.top-80 && centerY<=edRect.bottom+120) s+=600;
          if(centerX>=edRect.left && centerX<=edRect.right+160) s+=300;
          if(r.width<=80 && r.height<=80) s+=120;
          return s;
        }
        return score(b)-score(a);
      });
      var btn=buttons[0];
      if(!btn) return {ok:false,err:'no-send-button',url:location.href};
      btn.click();
      for(var i=0;i<18;i++){
        await new Promise(function(r){setTimeout(r,220);});
        var current=document.activeElement && (document.activeElement===ed ? ed : document.querySelector('textarea,div[contenteditable="true"],[role="textbox"][contenteditable="true"]'));
        if(!current || !editorText(current)) return {ok:true,via:'button',waited:i};
        if(!editorText(ed)) return {ok:true,via:'button',waited:i};
      }
      return {ok:false,err:'send-not-submitted',url:location.href,best:textOf(btn).slice(0,60)};
    }catch(e){return {ok:false,err:''+e.message,url:location.href};}
  })(${JSON.stringify(text)})`;
}

function standardComposerFillJs(text) {
  return `(function(t){
    try{
      function visible(el){
        if(!el) return false;
        var r=el.getBoundingClientRect();
        return r.width>0 && r.height>0 && getComputedStyle(el).visibility!=='hidden' && getComputedStyle(el).display!=='none';
      }
      function labelOf(el){
        return ((el.getAttribute('aria-label')||'')+' '+(el.getAttribute('placeholder')||'')+' '+(el.getAttribute('data-placeholder')||'')+' '+(el.textContent||'')).trim();
      }
      var editors=Array.from(document.querySelectorAll([
        'textarea',
        'div[contenteditable="true"]',
        '[role="textbox"][contenteditable="true"]',
        '[contenteditable="plaintext-only"]'
      ].join(','))).filter(visible);
      if(!editors.length) return {ok:false,err:'no-composer',url:location.href};
      editors.sort(function(a,b){
        function score(el){
          var r=el.getBoundingClientRect();
          var txt=labelOf(el);
          var s=r.width*r.height;
          if(/输入|问问|问我|有问题|尽管问|message|chat|prompt|来说|豆包|发消息|聊天|kimi/i.test(txt)) s+=100000;
          if(r.top>window.innerHeight*0.45) s+=50000;
          return s;
        }
        return score(b)-score(a);
      });
      var ed=editors[0];
      ed.scrollIntoView({block:'center',inline:'nearest'});
      ed.focus();
      if(ed.tagName==='TEXTAREA' || 'value' in ed){
        var proto=ed.tagName==='TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
        var desc=Object.getOwnPropertyDescriptor(proto,'value');
        if(desc && desc.set) desc.set.call(ed,t); else ed.value=t;
      }else{
        var sel=window.getSelection();
        if(sel){
          var range=document.createRange();
          range.selectNodeContents(ed);
          sel.removeAllRanges();
          sel.addRange(range);
        }
        try{document.execCommand('selectAll',false,null);}catch(e){}
        var inserted=false; try{inserted=document.execCommand('insertText',false,t);}catch(e){}
        if(!inserted){
          try{
            ed.focus();
            document.execCommand('selectAll',false,null);
            document.execCommand('delete',false,null);
            inserted=document.execCommand('insertText',false,t);
          }catch(e){}
        }
        if(!inserted) ed.textContent=t;
      }
      ed.dispatchEvent(new InputEvent('beforeinput',{bubbles:true,inputType:'insertText',data:t}));
      ed.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:t}));
      ed.dispatchEvent(new Event('change',{bubbles:true}));
      var r=ed.getBoundingClientRect();
      var current=(('value' in ed ? ed.value : ed.innerText || ed.textContent) || '').trim();
      if(!current) return {ok:false,err:'composer-empty-after-fill',url:location.href};
      return {
        ok:true,
        x:Math.round(r.left + Math.max(Math.min(r.width * 0.5, 320), 40)),
        y:Math.round(r.top + Math.max(Math.min(r.height * 0.5, 40), 12)),
        filled:current.slice(0,80),
        url:location.href
      };
    }catch(e){return {ok:false,err:''+e.message,url:location.href};}
  })(${JSON.stringify(text)})`;
}

const SHADOW_SITES = {
  claude: {
    loadUrl: 'https://claude.ai/new',
    conversationUrl: (id) => `https://claude.ai/chat/${encodeURIComponent(id)}`,
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/\/chat\/([\w-]{6,})/i);
      return m ? m[1] : '';
    },
    // ProseMirror 用 execCommand insertText，再轮询等「Send message」按钮变可用再点
    // （Claude 插字后 React 有一拍才启用发送按钮，同步点会点到 disabled，故需等待；合成回车 Claude 不认）
    injectJs: (text) => `(async function(t){
      try{
        var ed=document.querySelector('div[contenteditable="true"]')||document.querySelector('textarea');
        if(!ed) return {ok:false,err:'no-composer'};
        ed.focus();
        try{document.execCommand('selectAll',false,null);}catch(e){}
        var ins=false; try{ins=document.execCommand('insertText',false,t);}catch(e){}
        if(!ins){ if('value' in ed){ed.value=t;} else {ed.textContent=t;} }
        ed.dispatchEvent(new Event('input',{bubbles:true}));
        for(var i=0;i<25;i++){
          var btn=document.querySelector('button[aria-label="Send message"]')||document.querySelector('button[aria-label*="Send"]')||document.querySelector('button[data-testid*="send"]');
          if(btn && !btn.disabled){ btn.click(); return {ok:true,via:'button',waited:i}; }
          await new Promise(function(r){setTimeout(r,150);});
        }
        return {ok:false,err:'send-btn-not-enabled'};
      }catch(e){return {ok:false,err:''+e.message};}
    })(${JSON.stringify(text)})`,
  },
  chatgpt: {
    loadUrl: 'https://chatgpt.com/',
    conversationUrl: (id) => `https://chatgpt.com/c/${encodeURIComponent(id)}`,
    isConversationId: (id) => /^[0-9a-f]{8}-[0-9a-f]{4}-/i.test(String(id || '')),
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/\/c\/([\w-]{6,})/i);
      return m ? m[1] : '';
    },
    async beforeInject(wc) {
      const state = await inspectChatGPTShadowPage(wc);
      if (state && state.disabled) {
        return {
          ok: false,
          error: `[ChatGPT shadow diagnostic] stage=before-injection; hidden page is already on a disabled organization (url=${state.url || 'unknown'}, composer=${state.composer ? 'yes' : 'no'}).`,
          baselineAssistant: state.lastAssistant,
        };
      }
      return { ok: true, baselineAssistant: state && state.lastAssistant };
    },
    fatalAnswer(answer, stage) {
      if (!isChatGPTOrganizationDisabled(answer)) return null;
      if (stage === 'network') {
        return '[ChatGPT shadow diagnostic] stage=response; ChatGPT rejected the conversation with a disabled organization.';
      }
      return '[ChatGPT shadow diagnostic] stage=response; hidden ChatGPT page shows a disabled organization.';
    },
    isDomNoise: isChatGPTDomNoise,
    failurePrefix(stage) {
      return `[ChatGPT shadow diagnostic] stage=${stage || 'injection'}; `;
    },
    // ChatGPT has used both #prompt-textarea contenteditables and native
    // textareas. Support either shape, then wait for its React-controlled send
    // button to become enabled before clicking it.
    injectJs: (text) => `(async function(t){
      try{
        var ed=document.querySelector('#prompt-textarea')||document.querySelector('textarea')||document.querySelector('div[contenteditable="true"]');
        if(!ed) return {ok:false,err:'no-composer',url:location.href};
        ed.focus();
        if(ed.tagName==='TEXTAREA' || 'value' in ed){
          var setter=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;
          setter.call(ed,t);
        }else{
          try{document.execCommand('selectAll',false,null);}catch(e){}
          var inserted=false; try{inserted=document.execCommand('insertText',false,t);}catch(e){}
          if(!inserted) ed.textContent=t;
        }
        ed.dispatchEvent(new Event('input',{bubbles:true,inputType:'insertText',data:t}));
        function visible(el){
          if(!el) return false;
          var r=el.getBoundingClientRect();
          return r.width>0 && r.height>0 && getComputedStyle(el).visibility!=='hidden' && getComputedStyle(el).display!=='none';
        }
        function enabled(el){ return !el.disabled && el.getAttribute('aria-disabled')!=='true'; }
        function editorText(node){ return ((node && ('value' in node ? node.value : node.textContent)) || '').trim(); }
        for(var i=0;i<25;i++){
          var candidates=Array.from(document.querySelectorAll('button[data-testid="send-button"],button[aria-label="Send prompt"],button[aria-label*="Send"],button[aria-label*="发送"],form button[type="submit"]'));
          var btn=candidates.find(function(el){return visible(el)&&enabled(el);});
          if(btn){
            btn.click();
            for(var j=0;j<12;j++){
              await new Promise(function(r){setTimeout(r,200);});
              ed=document.querySelector('#prompt-textarea')||document.querySelector('textarea')||document.querySelector('div[contenteditable="true"]');
              if(!ed || !editorText(ed)) return {ok:true,via:'button',waited:i,submitted:true};
            }
            return {ok:false,err:'send-not-submitted',stage:'injection',url:location.href};
          }
          await new Promise(function(r){setTimeout(r,150);});
        }
        return {ok:false,err:'send-btn-not-enabled',stage:'injection',url:location.href};
      }catch(e){return {ok:false,err:''+e.message};}
    })(${JSON.stringify(text)})`,
  },
  deepseek: {
    loadUrl: 'https://chat.deepseek.com',
    conversationUrl: (id) => `https://chat.deepseek.com/a/chat/s/${encodeURIComponent(id)}`,
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/\/a\/chat\/s\/([\w-]{6,})/i);
      return m ? m[1] : '';
    },
    // composer 是普通 <textarea>（非 contenteditable），必须走原生 value setter + dispatch
    // input 才能骗过 React 的受控组件（直接赋值 .value 不会触发 onChange）。发送按钮不是
    // <button> 而是 div[role="button"].ds-button--circle，disabled 态靠 className 里带不带
    // "ds-button--disabled" 判断（没有 disabled 属性/aria-disabled）。DeepSeek 页面会调整按钮结构，
    // 所以点完必须确认输入框真的清空，否则把本次注入判失败交给外层重试。
    injectJs: (text) => `(async function(t){
      try{
        var ta=document.querySelector('textarea');
        if(!ta) return {ok:false,err:'no-composer',url:location.href};
        var setter=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;
        ta.focus();
        setter.call(ta, t);
        ta.dispatchEvent(new Event('input',{bubbles:true}));
        await new Promise(function(r){setTimeout(r,180);});
        function visible(el){
          if(!el) return false;
          var r=el.getBoundingClientRect();
          return r.width>0 && r.height>0 && getComputedStyle(el).visibility!=='hidden' && getComputedStyle(el).display!=='none';
        }
        function disabled(el){
          var cls=''+(el.className||'');
          return !!el.disabled || el.getAttribute('aria-disabled')==='true' || cls.indexOf('ds-button--disabled')!==-1 || cls.indexOf('disabled')!==-1;
        }
        function textOf(el){
          return ((el.getAttribute('aria-label')||'')+' '+(el.getAttribute('title')||'')+' '+(el.textContent||'')).trim();
        }
        var taRect=ta.getBoundingClientRect();
        var buttons=Array.from(document.querySelectorAll('button,[role="button"]')).filter(function(el){return visible(el)&&!disabled(el);});
        buttons.sort(function(a,b){
          function score(el){
            var cls=''+(el.className||'');
            var txt=textOf(el);
            var r=el.getBoundingClientRect();
            var nearY=Math.max(0, 400-Math.abs((r.top+r.bottom)/2-(taRect.top+taRect.bottom)/2));
            var s=nearY;
            if(/发送|提交|send|submit/i.test(txt)) s+=1200;
            if(cls.indexOf('ds-button--circle')!==-1) s+=300;
            if(el.querySelector('svg')) s+=80;
            if(r.left>taRect.left) s+=60;
            return s;
          }
          return score(b)-score(a);
        });
        var btn=buttons[0];
        if(!btn) return {ok:false,err:'no-send-button',buttonCount:0,url:location.href};
        btn.click();
        for(var i=0;i<15;i++){
          await new Promise(function(r){setTimeout(r,200);});
          ta=document.querySelector('textarea');
          if(!ta || ta.value.trim()==='') return {ok:true,via:'button',waited:i,buttonCount:buttons.length};
        }
        return {ok:false,err:'send-not-submitted',buttonCount:buttons.length,best:textOf(btn).slice(0,40),url:location.href};
      }catch(e){return {ok:false,err:''+e.message};}
    })(${JSON.stringify(text)})`,
  },
  gemini: {
    loadUrl: 'https://gemini.google.com/app',
    conversationUrl: (id) => `https://gemini.google.com/app/${encodeURIComponent(id)}`,
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/\/app\/([\w-]{6,})/i);
      return m ? m[1] : '';
    },
    injectJs: genericChatInjectJs,
  },
  qwen: {
    loadUrl: 'https://www.qianwen.com/',
    conversationUrl: (id) => `https://www.qianwen.com/chat/${encodeURIComponent(id)}`,
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/[?&](?:sessionId|conversationId|chatId)=([\w-]{6,})/i)
        || String(url || '').match(/\/(?:chat|conversation)\/([\w-]{6,})/i);
      return m ? m[1] : '';
    },
    submit: 'enter',
    fillJs: standardComposerFillJs,
  },
  kimi: {
    loadUrl: 'https://www.kimi.com/',
    conversationUrl: (id) => `https://www.kimi.com/chat/${encodeURIComponent(id)}`,
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/\/chat\/([\w-]{6,})/i);
      return m ? m[1] : '';
    },
    submit: 'enter',
    fillJs: standardComposerFillJs,
  },
  yuanbao: {
    agentId: 'naQivTmsDa',
    loadUrl: 'https://yuanbao.tencent.com/',
    conversationUrl: (id) => `https://yuanbao.tencent.com/chat/naQivTmsDa/${encodeURIComponent(id)}`,
    isConversationId: (id) => {
      const value = String(id || '').trim();
      return /^[\w-]{6,}$/.test(value) && value !== 'naQivTmsDa';
    },
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/\/chat\/[^/]+\/([\w-]{6,})/i)
        || String(url || '').match(/\/chat\/([\w-]{6,})/i)
        || String(url || '').match(/[?&](?:chatId|conversationId)=([\w-]{6,})/i);
      if (m && m[1] !== 'naQivTmsDa') return m[1];
      return '';
    },
    fatalAnswer(answer, stage) {
      if (/处理中断/.test(String(answer || ''))) {
        return '元宝提示：处理中断（请确认元宝网页端连接是否正常）';
      }
      return null;
    },
    isDomNoise(text) {
      const t = String(text || '').trim();
      return /^(?:技能\s*)?专家模式/i.test(t) || /(?:深度研究\s+专业写作|PPT\s*生成.*AI\s*生图)/i.test(t);
    },
    submit: 'enter',
    fillJs: standardComposerFillJs,
  },
  doubao: {
    loadUrl: 'https://www.doubao.com/chat/',
    conversationUrl: (id) => `https://www.doubao.com/chat/${encodeURIComponent(id)}`,
    conversationIdFromUrl: (url) => {
      const m = String(url || '').match(/\/chat\/([\w-]{6,})/i)
        || String(url || '').match(/[?&](?:conversation_id|conversationId|chatId)=([\w-]{6,})/i);
      return m ? m[1] : '';
    },
    submit: 'enter',
    fillJs: standardComposerFillJs,
  },
  xiaohongshu: {
    loadUrl: 'https://www.xiaohongshu.com/ai_chat',
    submit: 'enter',
    // composer 也是普通 <textarea>，但页面上还有一个次要搜索框(也是 textarea)，主聊天输入框
    // 是文档序里的第一个。同样要走原生 value setter 才能骗过 React 受控组件。
    // 顺带返回输入框的一个安全点击坐标（左上角往里缩一点，不管内容多长这个点必定还在框内），
    // 供 shadowInject 在发 Enter 前先合成一次鼠标点击——纯 .focus() 在隐藏窗口里不总能被当成
    // 「真实」焦点转移，真机验证过，先点一下再回车成功率明显更稳。
    fillJs: (text) => `(function(t){
      try{
        var ta=document.querySelectorAll('textarea')[0];
        if(!ta) return {ok:false,err:'no-composer'};
        var setter=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;
        ta.focus();
        setter.call(ta, t);
        ta.dispatchEvent(new Event('input',{bubbles:true}));
        var r=ta.getBoundingClientRect();
        return {ok:true, x: Math.round(r.x+Math.min(r.width-4,20)), y: Math.round(r.y+12)};
      }catch(e){return {ok:false,err:''+e.message};}
    })(${JSON.stringify(text)})`,
  },
};

function shadowSiteConfig(site) {
  return SHADOW_SITES[String(site || 'claude')] || SHADOW_SITES.claude;
}

async function shadowBeforeInjection(session) {
  const siteCfg = shadowSiteConfig(session && session.site);
  if (siteCfg && typeof siteCfg.beforeInject === 'function') {
    return await siteCfg.beforeInject(session && session.wc, session);
  }
  return { ok: true, baselineAssistant: '' };
}

function shadowFatalResponse(site, answer, stage) {
  const siteCfg = shadowSiteConfig(site);
  if (siteCfg && typeof siteCfg.fatalAnswer === 'function') {
    return siteCfg.fatalAnswer(answer, stage);
  }
  return null;
}

function shadowDomNoise(site, answer) {
  const siteCfg = shadowSiteConfig(site);
  return !!(siteCfg && typeof siteCfg.isDomNoise === 'function' && siteCfg.isDomNoise(answer));
}

function shadowFailurePrefix(site, stage) {
  const siteCfg = shadowSiteConfig(site);
  if (siteCfg && typeof siteCfg.failurePrefix === 'function') return siteCfg.failurePrefix(stage);
  return '影子注入失败: ';
}

function shadowSessionKey(roomId, site) {
  return `${roomId}::${site || 'claude'}`;
}

function getShadowSession(roomId, site) {
  const resolvedSite = site || 'claude';
  const key = shadowSessionKey(roomId, resolvedSite);
  let s = shadowSessions.get(key);
  if (!s) {
    s = {
      win: null,
      wc: null,
      ready: false,
      busy: false,
      handoffActive: false,
      lastUsedAt: Date.now(),
      pending: null,
      site: resolvedSite,
      roomId,
      restoredConversation: false,
    };
    shadowSessions.set(key, s);
  }
  return s;
}

function emitShadowStatus(payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    try { mainWindow.webContents.send('shadow:status', payload); } catch (_) { }
  }
}

function showShadowWindowForUser(session, reason, url) {
  if (!session || !session.win || session.win.isDestroyed()) return false;
  try {
    const label = reason === 'challenge' ? '安全验证' : (reason === 'login' ? '登录授权' : '接管查看');
    session.win.setTitle(`Eden 影子${label} — ${session.site}（完成后自动继续）`);
    session.win.show();
    session.win.focus();
    console.log('[Desktop] shadow window shown for handoff:', session.roomId, session.site, reason || '', url || '');
    return true;
  } catch (_) {
    return false;
  }
}

function hideShadowWindowForUser(session) {
  if (!session || !session.win || session.win.isDestroyed()) return false;
  try {
    session.win.hide();
    session.win.setTitle('');
    return true;
  } catch (_) {
    return false;
  }
}

function evictIdleShadowSessions() {
  const evictKeys = shadowRuntime.collectIdleShadowSessions(shadowSessions);
  for (const key of evictKeys) {
    const victim = shadowSessions.get(key);
    if (!victim) continue;
    if (victim.win && !victim.win.isDestroyed()) {
      try { victim.win.destroy(); } catch (_) { }
    }
    shadowSessions.delete(key);
    console.log('[Desktop] evicted idle shadow session:', key);
  }
}

function findShadowSessionByWebContents(wc) {
  for (const s of shadowSessions.values()) {
    if (s.wc === wc) return { roomId: s.roomId, site: s.site, session: s };
  }
  return null;
}

function isChatGPTPageUrl(rawUrl) {
  try {
    const host = new URL(rawUrl).hostname.toLowerCase();
    return host === 'chatgpt.com' || host === 'chat.openai.com' || host.endsWith('.chatgpt.com');
  } catch (_) {
    return false;
  }
}

function isChatGPTOrganizationDisabled(text) {
  return /this organization has been disabled/i.test(String(text || ''));
}

async function captureShadowAssistantImages(wc) {
  if (!wc || wc.isDestroyed()) return [];
  // Web-agent image URLs can be authenticated, short-lived, or blob URLs. Read
  // them inside the authenticated hidden page and return portable snapshots so
  // the group transcript can keep rendering them after the source URL expires.
  const capture = wc.executeJavaScript(`(async function(){
    await new Promise(function(resolve){setTimeout(resolve,350);});
    var candidates=Array.from(document.querySelectorAll('[data-message-author-role="assistant"],[data-content-search-unit-key$=":assistant"],[data-chatgpt-search-unit-key$=":assistant"],[data-testid*="assistant"],[data-testid*="message"],[class*="assistant-message"],[class*="message-row"],[class*="message"]'));
    function isAssistant(node){
      var role=(node.getAttribute('data-message-author-role')||node.getAttribute('data-role')||'').toLowerCase();
      var unitKey=(node.getAttribute('data-content-search-unit-key')||node.getAttribute('data-chatgpt-search-unit-key')||'').toLowerCase();
      var sig=((node.className||'')+' '+(node.getAttribute('data-testid')||'')).toLowerCase();
      return role==='assistant'||unitKey.endsWith(':assistant')||/assistant|claude-message|ai-message|model-response|answer|reply/.test(sig);
    }
    var turns=candidates.filter(isAssistant);
    // Never walk backwards to an older turn: that would attach the previous
    // answer's image to a later text-only response.
    var turn=turns.length ? turns[turns.length-1] : null;
    var imageNodes=turn ? Array.from(turn.querySelectorAll('img')) : [];
    // Some sites do not mark their assistant container at all. As a generic
    // fallback, prefer large rendered images (generated images) over avatars
    // and toolbar icons, keeping the latest few in document order.
    if(!imageNodes.length){
      imageNodes=Array.from(document.images).filter(function(img){
        var rect=img.getBoundingClientRect();
        return (img.naturalWidth>=200 || rect.width>=160 || rect.height>=160);
      }).slice(-4);
    }
    var srcs=imageNodes.map(function(img){return img.currentSrc||img.src||'';})
      .filter(Boolean).filter(function(src){return /^(blob:|data:image\/|https?:\/\/)/i.test(src);});
    srcs=Array.from(new Set(srcs)).slice(0,4);
    var images=[];
    var MAX_BYTES=4*1024*1024;
    for(var i=0;i<srcs.length;i++){
      try{
        var src=srcs[i];
        if(/^data:image\//i.test(src)){
          if(src.length<=MAX_BYTES*1.4) images.push(src);
          continue;
        }
        var response=await fetch(src,{credentials:'include'});
        var blob=await response.blob();
        if(!blob || blob.size>MAX_BYTES || !/^image\//i.test(blob.type||'')) continue;
        var dataUrl=await new Promise(function(resolve,reject){
          var reader=new FileReader(); reader.onload=function(){resolve(reader.result);}; reader.onerror=reject; reader.readAsDataURL(blob);
        });
        if(typeof dataUrl==='string') images.push(dataUrl);
      }catch(_){ }
    }
    return images;
  })()`, true).catch(() => []);
  const timeout = new Promise((resolve) => setTimeout(() => resolve([]), 12000));
  const images = await Promise.race([capture, timeout]);
  return Array.isArray(images) ? images.filter((image) => typeof image === 'string' && /^data:image\//i.test(image)) : [];
}

function cleanShadowAnswerText(site, raw) {
  let text = String(raw || '').trim();
  if (site === 'yuanbao') {
    text = text.replace(/^(?:(?:深度思考\s*)?(?:已处理|已完成|处理完成|正在思考))\s*\n*/gi, '');
    text = text.replace(/\n*\s*随时随地[，,\s]*想问就问[\s\S]*立即下载.*$/gi, '');
    text = text.replace(/\n*\s*(?:立即下载|下载)\s*App.*$/gi, '');
    text = text.replace(/\n*\s*下载元宝电脑版.*$/gi, '');
    const bulletLineRegex = /^[ \t\u00a0\u200b\u3000]*[·•●・‧∙⋅⸱\u00b7\u2022\u2027\u2219\u22c5\u2e31\u30fb\u25cf\u25cb][ \t\u00a0\u200b\u3000]*\n+[ \t\u00a0\u200b\u3000]*/gm;
    text = text.replace(bulletLineRegex, '- ');
    const bulletInlineRegex = /^[ \t\u00a0\u200b\u3000]*[·•●・‧∙⋅⸱\u00b7\u2022\u2027\u2219\u22c5\u2e31\u30fb\u25cf\u25cb][ \t\u00a0\u200b\u3000]*/gm;
    text = text.replace(bulletInlineRegex, '- ');
    const lines = text.split('\n');
    const formatted = [];
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const nextLine = lines[i + 1] || '';
      const trimmed = line.trim();
      const isNextList = /^[ \t]*[-*•]\s+|^[ \t]*\d+\.\s+/.test(nextLine);
      if (
        isNextList &&
        trimmed.length > 0 &&
        trimmed.length <= 30 &&
        !/^[#*\->`]/.test(trimmed) &&
        !/[：:。？！?!]$/.test(trimmed) &&
        !/^\*\*.+\*\*$/.test(trimmed)
      ) {
        formatted.push('\n**' + trimmed + '**');
      } else {
        formatted.push(line);
      }
    }
    text = formatted.join('\n');
    text = text.replace(/\n{3,}/g, '\n\n');
  }
  return text.trim();
}

async function resolveShadowAnswer(session, pending, answer) {
  const images = await captureShadowAssistantImages(session && session.wc);
  const cleaned = cleanShadowAnswerText(session && session.site, answer);
  pending.resolve({ ok: true, answer: cleaned, images });
}

async function inspectChatGPTShadowPage(wc) {
  try {
    return await wc.executeJavaScript(`(function(){
      var body=(document.body&&document.body.innerText)||'';
      var composer=document.querySelector('#prompt-textarea')||document.querySelector('textarea')||document.querySelector('div[contenteditable="true"]');
      var lastAssistant='';
      var assistantNodes=document.querySelectorAll('[data-message-author-role="assistant"],[data-content-search-unit-key$=":assistant"],[data-chatgpt-search-unit-key$=":assistant"]');
      if(assistantNodes.length){
        lastAssistant=(assistantNodes[assistantNodes.length-1].innerText||'').replace(/^(?:ChatGPT\s*说|ChatGPT\s*said)\s*[:：]\s*/i,'').trim();
      }
      return {
        url:location.href,
        disabled:/this organization has been disabled/i.test(body),
        composer:!!composer,
        lastAssistant:lastAssistant.slice(0,240)
      };
    })()`);
  } catch (_) {
    return { url: '', disabled: false, composer: false, lastAssistant: '' };
  }
}

async function readVisibleChatGPTSessionStorage() {
  if (!chatbotView || chatbotView.webContents.isDestroyed()) return null;
  if (chatbotPartition !== webAgentPartitionForSite('chatgpt')) return null;
  if (!isChatGPTPageUrl(chatbotView.webContents.getURL())) return null;
  try {
    return await chatbotView.webContents.executeJavaScript(`(function(){
      var values={};
      for(var i=0;i<sessionStorage.length;i++){
        var key=sessionStorage.key(i);
        if(key) values[key]=sessionStorage.getItem(key);
      }
      return values;
    })()`);
  } catch (_) {
    return null;
  }
}

async function restoreChatGPTSessionStorage(wc, values) {
  if (!values || typeof values !== 'object' || Object.keys(values).length === 0) return false;
  const script = `(function(values){
    try{
      var existingKeys=[];
      for(var i=0;i<sessionStorage.length;i++){
        var key=sessionStorage.key(i);
        if(key) existingKeys.push(key);
      }
      existingKeys.forEach(function(key){
        if(!Object.prototype.hasOwnProperty.call(values,key)) sessionStorage.removeItem(key);
      });
      Object.keys(values).forEach(function(key){sessionStorage.setItem(key,values[key]);});
      return true;
    }catch(e){return false;}
  })(${JSON.stringify(values)})`;
  try {
    return !!(await wc.executeJavaScript(script));
  } catch (_) {
    return false;
  }
}

async function openChatGPTShadowFromVisiblePage(url) {
  if (!chatbotView || chatbotView.webContents.isDestroyed()) return null;
  if (chatbotPartition !== webAgentPartitionForSite('chatgpt')) return null;
  if (!isChatGPTPageUrl(chatbotView.webContents.getURL())) return null;
  const child = await new Promise((resolve) => {
    const pending = {
      resolve: (window) => {
        clearTimeout(timer);
        resolve(window);
      },
    };
    const timer = setTimeout(() => {
      if (pendingChatGPTShadowWindow === pending) {
        pendingChatGPTShadowWindow = null;
      }
      resolve(null);
    }, 8000);
    pendingChatGPTShadowWindow = pending;
    chatbotView.webContents.executeJavaScript(
      `!!window.open(${JSON.stringify(url)}, '_blank')`,
      true,
    ).then((opened) => {
      if (!opened && pendingChatGPTShadowWindow) {
        clearTimeout(timer);
        pendingChatGPTShadowWindow = null;
        resolve(null);
      }
    }).catch(() => {
      clearTimeout(timer);
      if (pendingChatGPTShadowWindow) pendingChatGPTShadowWindow = null;
      resolve(null);
    });
  });
  return child;
}

async function ensureShadowWindow(roomId, site) {
  const s = getShadowSession(roomId, site);
  s.lastUsedAt = Date.now();
  if (s.win && !s.win.isDestroyed() && s.wc && !s.wc.isDestroyed() && !s.wc.isCrashed()) return;
  if (s.win && !s.win.isDestroyed()) {
    try { s.win.destroy(); } catch (_) { }
    s.win = null;
    s.wc = null;
    s.ready = false;
  }
  evictIdleShadowSessions();
  const siteCfg = shadowSiteConfig(s.site);
  const launchUrl = shadowLaunchUrl(roomId, s.site, siteCfg.loadUrl);
  const partition = webAgentPartitionForSite(s.site);
  const shadowSession = session.fromPartition(partition);
  configureChatbotSession(shadowSession, partition);
  await seedPartitionFromImportedCookies(partition, shadowSession, launchUrl);
  s.ready = false;
  s.restoredConversation = !!(siteCfg.conversationUrl && launchUrl !== siteCfg.loadUrl);
  let adoptedVisibleSession = false;
  if (s.site === 'chatgpt') {
    s.win = await openChatGPTShadowFromVisiblePage(launchUrl);
    adoptedVisibleSession = !!s.win;
  }
  if (!s.win) {
    s.win = new BrowserWindow({
      width: 1200, height: 900, show: false, // 隐藏常驻，需要验证时可临时展示接管
      webPreferences: {
        partition,                           // 复用同站点可见视图的登录态
        contextIsolation: false, nodeIntegration: false, sandbox: false,
        backgroundThrottling: false,         // 隐藏也不降频，保证流式/定时器正常
        preload: path.join(__dirname, 'chatbot_view_preload.js'),
      },
    });
  }
  s.wc = s.win.webContents;
  s.wc.setUserAgent(CHATBOT_UA);
  s.win.on('closed', () => {
    if (s.pending) {
      const p = s.pending;
      s.pending = null;
      clearShadowPendingTimers(p);
      p.resolve({ ok: false, error: '影子窗口已关闭' });
    }
    s.win = null; s.wc = null; s.ready = false;
  });
  s.wc.on('render-process-gone', (_e, details) => {
    console.warn('[Desktop] shadow renderer crashed:', s.roomId, s.site, details && details.reason);
    if (s.pending) {
      const p = s.pending;
      s.pending = null;
      clearShadowPendingTimers(p);
      p.resolve({ ok: false, error: `影子页面进程异常退出 (${(details && details.reason) || 'crashed'})` });
    }
    try { if (s.win && !s.win.isDestroyed()) s.win.destroy(); } catch (_) { }
    s.win = null; s.wc = null; s.ready = false;
  });
  const onShadowNavigated = (_event, targetUrl) => {
    const convId = shadowConversationIdFromUrl(s.site, targetUrl);
    if (convId) rememberShadowConversation(roomId, s.site, convId);
  };
  s.wc.on('did-navigate-in-page', onShadowNavigated);
  s.wc.on('did-navigate', onShadowNavigated);
  s.wc.on('did-finish-load', () => {
    if (s.wc && !s.wc.isDestroyed()) {
      s.wc.executeJavaScript('window.__ahubCaptureOn=true').catch(() => { });
    }
  });
  await new Promise((resolve) => {
    let sessionStorageRestored = s.site !== 'chatgpt' || adoptedVisibleSession;
    const onLoad = async () => {
      // Electron partitions share cookies and localStorage, but sessionStorage is
      // per WebContents. ChatGPT can keep the active workspace there, so copy
      // it from the verified visible ChatGPT page before the hidden page starts.
      if (!sessionStorageRestored) {
        sessionStorageRestored = true;
        const values = await readVisibleChatGPTSessionStorage();
        if (await restoreChatGPTSessionStorage(s.wc, values)) {
          s.wc.once('did-finish-load', onLoad);
          s.wc.reload();
          return;
        }
      }
      s.wc.executeJavaScript('window.__ahubCaptureOn=true').catch(() => { });
      s.ready = true;
      console.log('[Desktop] shadow window loaded', s.site, 'for room', roomId);
      resolve();
    };
    s.wc.once('did-finish-load', onLoad);
    if (!adoptedVisibleSession) {
      s.wc.loadURL(launchUrl).catch(() => { s.ready = true; resolve(); });
    }
  });
}

function shadowCheckSubmittedJs(initialUrl, textLen) {
  return `(async function(startUrl, origLen){
    function check() {
      var currentUrl = location.href;
      // 1. URL 发生了有效跳转（例如进入了具体的会话路径，如 /chat/<id>）
      if (currentUrl !== startUrl && !currentUrl.endsWith('/') && (currentUrl.includes('/chat') || currentUrl.includes('/c/') || currentUrl.includes('sessionId') || currentUrl.includes('conversationId'))) {
        return { submitted: true, reason: 'url-navigated', url: currentUrl };
      }
      var ta = document.querySelector('textarea, div[contenteditable="true"], [role="textbox"][contenteditable="true"]');
      if (!ta) return { submitted: true, reason: 'composer-absent', url: currentUrl };
      var val = ('value' in ta ? ta.value : (ta.textContent || ta.innerText || '')).trim();
      // 2. 输入框完全清空
      if (val === '') return { submitted: true, reason: 'composer-cleared', url: currentUrl };
      // 3. 输入框内容被大幅削减（例如长文本发送后被清空）
      if (origLen > 20 && val.length < origLen * 0.25) return { submitted: true, reason: 'composer-shrunk', url: currentUrl };
      // 4. 输入框进入不可编辑状态（发送中）
      if (ta.disabled || ta.readOnly || ta.getAttribute('aria-disabled') === 'true') {
        return { submitted: true, reason: 'composer-disabled', url: currentUrl };
      }
      // 5. 页面上出现了“停止”按钮，表明后台已经开始回答
      var stopBtn = document.querySelector('[data-testid*="stop"], [class*="stop-btn"], [class*="stopBtn"], button[aria-label*="停止"], [role="button"][aria-label*="停止"], button[title*="停止"]');
      if (stopBtn) return { submitted: true, reason: 'stop-btn-visible', url: currentUrl };
      // 6. 页面出现生成/加载状态指示器
      var spin = document.querySelector('.ant-spin, [class*="generating"], [class*="thinking"], [class*="loading-indicator"]');
      if (spin) return { submitted: true, reason: 'generating-indicator', url: currentUrl };
      return null;
    }
    for (var i = 0; i < 15; i++) {
      var r = check();
      if (r) return r;
      await new Promise(function(res){ setTimeout(res, 150); });
    }
    return { submitted: false, url: location.href };
  })(${JSON.stringify(initialUrl || '')}, ${JSON.stringify(textLen || 0)})`;
}

async function shadowInject(roomId, site, text) {
  const s = getShadowSession(roomId, site);
  const siteCfg = shadowSiteConfig(s.site);
  if (siteCfg.submit === 'enter') {
    const fillResult = await s.wc.executeJavaScript(siteCfg.fillJs(text));
    if (!fillResult || !fillResult.ok) return fillResult || { ok: false, err: 'fill-failed' };
    await new Promise((r) => setTimeout(r, 120)); // 给受控组件一个事件循环窗口同步内部状态
    if (fillResult.x != null && fillResult.y != null) {
      // 纯 .focus() 在隐藏窗口(show:false)里不总能被当成「真实」焦点转移——先合成一次
      // 鼠标点击落在输入框内，更贴近真实操作序列。
      s.wc.sendInputEvent({ type: 'mouseDown', x: fillResult.x, y: fillResult.y, button: 'left', clickCount: 1 });
      s.wc.sendInputEvent({ type: 'mouseUp', x: fillResult.x, y: fillResult.y, button: 'left', clickCount: 1 });
      await new Promise((r) => setTimeout(r, 60));
    }
    // 确保输入框严格获得焦点，并关闭可能阻断回车的弹窗浮层
    await s.wc.executeJavaScript(`(function(){
      window.__ahubKeyDiag = null;
      var ta=document.querySelector('textarea, div[contenteditable="true"], [role="textbox"][contenteditable="true"]');
      if(!ta) return;
      ta.focus();
      if(document.activeElement !== ta){
        var menu = document.querySelector('.kimi-menu-item, [role="menu"], [class*="menu-item"], [class*="popup"]');
        if(menu){
          ta.dispatchEvent(new KeyboardEvent('keydown', { key:'Escape', code:'Escape', keyCode:27, which:27, bubbles:true }));
        }
        ta.focus();
      }
      ta.addEventListener('keydown', function(e){
        window.__ahubKeyDiag = { key:e.key, code:e.code, keyCode:e.keyCode, which:e.which, isTrusted:e.isTrusted, shiftKey:e.shiftKey, defaultPrevented:e.defaultPrevented };
      }, { once: true, capture: true });
    })()`).catch(() => { });
    const startUrl = s.wc.getURL ? s.wc.getURL() : '';
    s.wc.sendInputEvent({ type: 'keyDown', keyCode: 'Enter' });
    s.wc.sendInputEvent({ type: 'char', keyCode: 'Enter' });
    s.wc.sendInputEvent({ type: 'keyUp', keyCode: 'Enter' });
    const keyDiag = await s.wc.executeJavaScript('window.__ahubKeyDiag').catch(() => null);
    console.log('[Desktop] shadow enter keydown-seen-by-page', roomId, JSON.stringify(keyDiag));

    let checkResult = await s.wc.executeJavaScript(shadowCheckSubmittedJs(startUrl, text.length)).catch(() => null);
    let submitted = !!(checkResult && checkResult.submitted);
    let via = 'enter';

    if (!submitted) {
      // 若回车未触发发送，尝试点击发送按钮兜底
      const clicked = await s.wc.executeJavaScript(`(function(){
        function visible(el){
          if(!el) return false;
          var r=el.getBoundingClientRect();
          return r.width>0 && r.height>0 && getComputedStyle(el).visibility!=='hidden' && getComputedStyle(el).display!=='none';
        }
        function disabled(el){
          return !!el.disabled || el.getAttribute('aria-disabled')==='true' || (el.className && String(el.className).indexOf('disabled')!==-1);
        }
        var ta = document.querySelector('textarea, div[contenteditable="true"], [role="textbox"][contenteditable="true"]');
        var taRect = ta ? ta.getBoundingClientRect() : null;
        var buttons = Array.from(document.querySelectorAll('button, [role="button"], [data-testid*="send"], [class*="send-btn"], [class*="sendBtn"]')).filter(function(b){ return visible(b) && !disabled(b); });
        buttons.sort(function(a, b){
          function score(btn){
            var txt = ((btn.getAttribute('aria-label')||'')+' '+(btn.getAttribute('title')||'')+' '+(btn.getAttribute('data-testid')||'')+' '+(btn.className||'')+' '+(btn.textContent||'')).trim();
            var r = btn.getBoundingClientRect();
            var s = 0;
            if(/发送|send|submit|operateBtn|arrow/i.test(txt)) s += 5000;
            if(btn.querySelector('svg')) s += 500;
            if(taRect){
              if(r.top >= taRect.top - 20 && r.bottom <= taRect.bottom + 80 && r.right >= taRect.right - 140) s += 2500;
            }
            if(/更多|menu|icon|setting|clear/i.test(txt)) s -= 4000;
            return s;
          }
          return score(b) - score(a);
        });
        if(buttons.length && buttons[0]){
          var b = buttons[0];
          // 仅触发一次标准事件序列：mousedown -> mouseup -> click，严禁重复派发第二个 click 事件
          try {
            b.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
            b.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window }));
          } catch(e) {}
          b.click();
          return true;
        }
        return false;
      })()`).catch(() => false);
      if (clicked) {
        checkResult = await s.wc.executeJavaScript(shadowCheckSubmittedJs(startUrl, text.length)).catch(() => null);
        submitted = !!(checkResult && checkResult.submitted);
        via = 'button';
      }
    }
    if (!submitted) {
      // CDP 真实底层点击 + 回车兜底（并即用即卸，不长期挂载 debugger）
      const cdpRes = await shadowRuntime.cdpFallbackSubmit(s.wc, text, fillResult, { insertText: false });
      console.log('[Desktop] shadow cdpFallbackSubmit result', roomId, s.site, JSON.stringify(cdpRes));
      if (cdpRes && cdpRes.ok) {
        checkResult = await s.wc.executeJavaScript(shadowCheckSubmittedJs(startUrl, text.length)).catch(() => null);
        submitted = !!(checkResult && checkResult.submitted);
        via = 'cdp-enter';
      }
    }
    if (!submitted) {
      const diag = await s.wc.executeJavaScript(`(function(){
        var ta=document.querySelector('textarea, div[contenteditable="true"], [role="textbox"][contenteditable="true"]');
        var ae=document.activeElement;
        var val=('value' in ta ? ta.value : (ta ? (ta.textContent || ta.innerText || '') : ''));
        return {
          url: location.href,
          taStillThere: !!ta,
          taValueLen: val ? val.length : -1,
          activeTag: ae ? ae.tagName : null,
          activeIsTa: ae === ta,
          activeCls: ae ? (''+(ae.className||'')).slice(0,60) : null,
        };
      })()`).catch((e) => ({ diagErr: '' + (e && e.message) }));
      console.log('[Desktop] shadow enter-not-submitted diag', roomId, JSON.stringify(diag));
      return { ok: false, err: 'enter-not-submitted' };
    }
    // 提交成功后立即检查并持久化最新的会话 ID
    const latestUrl = (checkResult && checkResult.url) || (s.wc.getURL ? s.wc.getURL() : '');
    const convId = shadowConversationIdFromUrl(s.site, latestUrl);
    if (convId) rememberShadowConversation(roomId, s.site, convId);

    return { ok: true, via, reason: checkResult && checkResult.reason };
  }
  const startUrl = s.wc.getURL ? s.wc.getURL() : '';
  const domRes = await s.wc.executeJavaScript(siteCfg.injectJs(text));
  if (domRes && domRes.ok) return domRes;
  if (domRes && (domRes.err === 'send-not-submitted' || domRes.err === 'send-btn-not-enabled')) {
    const cdpRes = await shadowRuntime.cdpFallbackSubmit(s.wc, text, null, { insertText: false });
    if (cdpRes && cdpRes.ok) {
      const checkResult = await s.wc.executeJavaScript(shadowCheckSubmittedJs(startUrl, text.length)).catch(() => null);
      if (checkResult && checkResult.submitted) {
        return { ok: true, via: 'cdp-enter', reason: checkResult.reason };
      }
    }
  }
  return domRes;
}
async function shadowInjectWithRetry(roomId, site, text, tries) {
  for (let i = 0; i < tries; i++) {
    const r = await shadowInject(roomId, site, text).catch((e) => ({ ok: false, err: '' + (e && e.message) }));
    console.log('[Desktop] shadow inject attempt', roomId, site, i, JSON.stringify(r));
    if (r && r.ok) return r;
    if (i < tries - 1) await new Promise((res) => setTimeout(res, 750));
  }
  return { ok: false, err: 'inject-failed' };
}

// 探针：注入文本但不发送，dump 输入框/按钮真实结构，用于对齐新站点的选择器（沿用 Claude 版探针的通用逻辑）
async function shadowProbe(roomId, text, site) {
  const s = getShadowSession(roomId, site);
  if (!(s.win && !s.win.isDestroyed())) {
    await ensureShadowWindow(roomId, site);
    await shadowRuntime.waitForShadowReady(s.wc, s.site, { timeoutMs: 10000 });
  }
  const js = `(function(t){
    var ed=document.querySelector('div[contenteditable="true"]')||document.querySelector('textarea');
    var info={url:location.href, composer: ed?(ed.tagName+(ed.getAttribute('contenteditable')?'[ce]':'')):null};
    if(ed){ ed.focus(); try{document.execCommand('selectAll',false,null);}catch(e){} try{document.execCommand('insertText',false,t);}catch(e){}
      info.afterInsert=(ed.value!==undefined&&ed.value!==null?ed.value:(ed.textContent||'')).slice(0,60); }
    info.buttons=Array.from(document.querySelectorAll('button')).map(function(b){return {al:b.getAttribute('aria-label'),tid:b.getAttribute('data-testid'),disabled:b.disabled,txt:(b.textContent||'').trim().slice(0,16),svg:!!b.querySelector('svg')};}).filter(function(b){return b.al||b.tid||b.svg;}).slice(-18);
    return info;
  })(${JSON.stringify(text)})`;
  return s.wc.executeJavaScript(js).catch((e) => ({ err: '' + (e && e.message) }));
}

function clearShadowPendingTimers(pending) {
  if (!pending) return;
  if (pending.timer) clearTimeout(pending.timer);
  if (pending.settleTimer) clearTimeout(pending.settleTimer);
  if (pending.pollTimer) {
    clearInterval(pending.pollTimer);
    pending.pollTimer = null;
  }
}

function resolveValidShadowConversationId(roomId, site, wc) {
  const siteCfg = shadowSiteConfig(site);
  const fromUrl = wc && !wc.isDestroyed() ? shadowConversationIdFromUrl(site, wc.getURL()) : '';
  if (fromUrl) return fromUrl;
  const saved = loadShadowConversations()[shadowConversationKey(roomId, site)] || '';
  if (saved && (!siteCfg || typeof siteCfg.isConversationId !== 'function' || siteCfg.isConversationId(saved))) {
    return saved;
  }
  return '';
}

async function evalChatGPTAuthedJson(wc, apiPath) {
  if (!wc || wc.isDestroyed() || !apiPath) return null;
  const script = `(async function(path){
    try{
      var tok=window.__edenCgAccessToken||'';
      var exp=window.__edenCgAccessTokenExp||0;
      if(!tok||Date.now()>exp){
        var sr=await fetch('/api/auth/session',{credentials:'include'});
        if(sr&&sr.ok){
          var sj=await sr.json().catch(function(){return null;});
          if(sj&&sj.accessToken){
            tok=sj.accessToken;
            window.__edenCgAccessToken=tok;
            window.__edenCgAccessTokenExp=Date.now()+180000;
          }
        }
      }
      if(!tok) return {ok:false,reason:'no-token'};
      var cr=await fetch(path,{
        credentials:'include',
        headers:{'Authorization':'Bearer '+tok}
      });
      if(!cr.ok){
        if(cr.status===401||cr.status===403) window.__edenCgAccessTokenExp=0;
        return {ok:false,status:cr.status};
      }
      var data=await cr.json().catch(function(){return null;});
      return data ? {ok:true,data:data} : {ok:false,reason:'bad-json'};
    }catch(e){
      return {ok:false,reason:String(e&&e.message||e)};
    }
  })(${JSON.stringify(String(apiPath))})`;
  try {
    return await wc.executeJavaScript(script);
  } catch (_) {
    return null;
  }
}

async function prepareChatGPTSessionBaseline(session) {
  const convId = resolveValidShadowConversationId(session.roomId, 'chatgpt', session.wc);
  if (convId) {
    const res = await evalChatGPTAuthedJson(session.wc, `/backend-api/conversation/${encodeURIComponent(convId)}`);
    const last = res && res.ok ? extractChatGPTAssistantFromMapping(res.data) : null;
    return {
      convId,
      baselineMessageId: (last && last.id) || '',
      baselineText: (last && last.text) || '',
      baselineTopConvId: '',
    };
  }
  const list = await evalChatGPTAuthedJson(session.wc, '/backend-api/conversations?offset=0&limit=1');
  const topItem = list && list.ok && list.data && Array.isArray(list.data.items) ? list.data.items[0] : null;
  return {
    convId: '',
    baselineMessageId: '',
    baselineText: '',
    baselineTopConvId: topItem && topItem.id ? String(topItem.id) : '',
  };
}

function startChatGPTShadowApiPoller(session, pending, baseline) {
  if (!session || !pending || pending.pollTimer) return;
  const startedAt = Date.now();
  let inflight = false;
  pending.pollTimer = setInterval(async () => {
    if (inflight) return;
    if (session.pending !== pending || !session.wc || session.wc.isDestroyed()) {
      clearShadowPendingTimers(pending);
      return;
    }
    inflight = true;
    try {
      let convId = resolveValidShadowConversationId(session.roomId, 'chatgpt', session.wc) || (baseline && baseline.convId) || '';
      if (!convId && Date.now() - startedAt > 4500) {
        const list = await evalChatGPTAuthedJson(session.wc, '/backend-api/conversations?offset=0&limit=1');
        const topItem = list && list.ok && list.data && Array.isArray(list.data.items) ? list.data.items[0] : null;
        const topId = topItem && topItem.id ? String(topItem.id) : '';
        if (topId && topId !== (baseline && baseline.baselineTopConvId) && shadowSiteConfig('chatgpt').isConversationId(topId)) {
          convId = topId;
        }
      }
      if (!convId || session.pending !== pending) return;
      const res = await evalChatGPTAuthedJson(session.wc, `/backend-api/conversation/${encodeURIComponent(convId)}`);
      if (session.pending !== pending || !res || !res.ok) return;
      const latest = extractChatGPTAssistantFromMapping(res.data, baseline && baseline.baselineMessageId);
      if (!latest || !latest.finished || !latest.text) return;
      if (pending.baselineAssistant && latest.text === pending.baselineAssistant) return;
      rememberShadowConversation(session.roomId, 'chatgpt', convId);
      session.pending = null;
      clearShadowPendingTimers(pending);
      const fatal = shadowFatalResponse('chatgpt', latest.text, 'network');
      if (fatal) {
        pending.resolve({ ok: false, error: fatal });
        return;
      }
      console.log('[Desktop] shadow chatgpt-api settled', session.roomId, convId, latest.id, latest.text.length);
      void resolveShadowAnswer(session, pending, latest.text);
    } finally {
      inflight = false;
    }
  }, 1800);
}

// shadowView 的响应回来 → 用 parseCapture 按站点适配解析（同一套 ADAPTERS 也是「读」的采集功能在用，见
// capture_adapters.js），只在真的解析出 answer 时才结算 pending；不再只死认 URL 里有没有 "completion"
// （元宝等站点的接口路径里并没有这个词，靠通用的 /completion|chat/i 猜也不准，parseCapture 的
// 每站 isChat() 才是准的）。
function shadowOnPageData(payload, session) {
  if (!session || !session.pending) return;
  const parsed = parseCapture(payload || {});
  if (parsed.conversationId) {
    rememberShadowConversation(session.roomId, session.site, parsed.conversationId);
  }
  if (!parsed.ok || !parsed.answer) return;
  if (!String(parsed.answer).replace(/[:：\-\*\s#•.。…]+/g, '')) return;
  const p = session.pending; session.pending = null;
  clearShadowPendingTimers(p);
  const fatal = shadowFatalResponse(p.site, parsed.answer, 'network');
  if (fatal) {
    p.resolve({ ok: false, error: fatal });
    return;
  }
  void resolveShadowAnswer(session, p, parsed.answer);
}

// DOM 兜底路（chatbot_view_preload 里每 2s 轮询 dom_collect.js 发一次 capture:dom，内容变了才发）。
// 跨传输方式通吃：像小红书点点这种答案走 Service Worker、网络拦截完全够不着的站点，全靠这条。
// 没有显式的"说完了"信号，只能用"内容连续 settleMs 没再变"当近似判定——每来一次新内容就重置
// 计时器，安静下来才真正结算，避免流式过程中掐一半当成最终答案。
const SHADOW_DOM_SETTLE_MS = 2500;
// 点点这类站点在真正开始生成前会先展示一段瞬时状态占位符（比如「问题分析中」，工具调用/
// 联网搜索期间可能维持不变很久）。这段文字如果恰好在 settle 窗口内没再变，会被误判成
// 「说完了」提前结算——真正的回复后面到了也没人接（session.pending 已被清空）。用一份
// 已知占位符黑名单 + 极短文本兜底过滤：命中就当作还没到终态，这次轮询直接跳过（既不推进
// 也不重置计时器），等下一次轮询里真正的内容出现再走正常结算流程。
const SHADOW_LOADING_PLACEHOLDER_RE = /^(问题分析中|正在(分析|思考|搜索|生成|加载)|思考中|搜索中|生成中|加载中|analyzing|thinking|searching|loading)[.。…]*$/i;
function isShadowLoadingPlaceholder(text) {
  const t = (text || '').trim();
  if (!t) return true;
  if (t.length < 6) return true; // 太短，大概率是状态占位符而不是真实回复
  return SHADOW_LOADING_PLACEHOLDER_RE.test(t);
}

function isChatGPTDomNoise(text) {
  // A generic DOM collector used to misclassify a ChatGPT conversation title
  // (for example "ChatGPT 说：") as an assistant turn before the real reply
  // arrived. Never settle a shadow request on that label alone.
  return /^(?:chatgpt|openai)\s*(?:说|says?)?\s*[:：]?$/i.test(String(text || '').trim());
}
// 把 answer 里「已知注入原文」之前(含)的部分裁掉，只留裁剪点之后的真正新回复。
// 不能直接 lastIndexOf 精确子串匹配：dom_collect.js 的 normalizeWhitespace 会折叠
// 连续空白/换行，我们注入的多行群聊 banner 经过这道折叠后，字面量往往跟原始注入串对
// 不上。改成按「去掉所有空白后的字符序列」定位锚点，再把命中长度映射回原始字符串的
// 下标做真正裁剪——只要非空白字符的相对顺序没变，不管中间空白怎么折叠都能找到。
function stripInjectedPrefix(answer, injected) {
  if (!injected) return answer;
  const stripWs = (s) => s.replace(/\s+/g, '');
  const targetStripped = stripWs(injected);
  if (!targetStripped) return answer;
  const answerStripped = stripWs(answer);
  const idxStripped = answerStripped.lastIndexOf(targetStripped);
  if (idxStripped === -1) return answer; // 找不到锚点：保底不裁剪
  const targetEndStripped = idxStripped + targetStripped.length;
  let nonWsCount = 0;
  for (let i = 0; i < answer.length; i++) {
    if (!/\s/.test(answer[i])) {
      nonWsCount++;
      if (nonWsCount === targetEndStripped) return answer.slice(i + 1).trim();
    }
  }
  return answer; // 理论上不会走到这（说明 stripped 版本比原始还长），保底不裁剪
}
function scheduleDomSettle(session, pending, convUrl, delayMs) {
  if (!session || session.pending !== pending) return;
  if (pending.settleTimer) clearTimeout(pending.settleTimer);
  pending.settleTimer = setTimeout(() => {
    if (session.pending !== pending) return; // 已被网络路径结算，或已超时/换了新请求
    session.pending = null;
    clearShadowPendingTimers(pending);
    const url = String(convUrl || (session.wc && session.wc.getURL ? session.wc.getURL() : '') || '');
    const conversationId = shadowConversationIdFromUrl(session.site, url);
    if (conversationId) rememberShadowConversation(session.roomId, session.site, conversationId);
    void resolveShadowAnswer(session, pending, pending.lastDomAnswer);
  }, delayMs);
}

function shadowOnNetState(state, session) {
  if (!session) return;
  const nextInFlight = Boolean(state && state.inFlight);
  const prevInFlight = Boolean(session.inFlightNet);
  session.inFlightNet = nextInFlight;
  if (prevInFlight && !nextInFlight && session.pending && session.pending.lastDomAnswer) {
    scheduleDomSettle(session, session.pending, session.pending.lastDomUrl, shadowRuntime.SHADOW_DOM_SETTLE_IDLE_MS);
  }
}

function shadowOnDomData(conv, session) {
  if (!session || !session.pending) return;
  const messages = (conv && conv.messages) || [];
  const last = messages[messages.length - 1];
  const hasImages = !!(last && Array.isArray(last.images) && last.images.length);
  if (!last || last.role !== 'assistant' || (!last.content && !hasImages)) return;
  const p = session.pending;
  const decision = shadowRuntime.evaluateDomSettleDecision({
    rawContent: last.content,
    hasImages,
    injectedText: p.injectedText,
    baselineAssistant: p.baselineAssistant,
    isGenerating: !!(conv && conv.generating),
    inFlightNet: Boolean(session.inFlightNet),
    isLoadingPlaceholderFn: isShadowLoadingPlaceholder,
    isDomNoiseFn: shadowDomNoise,
    fatalAnswerFn: shadowFatalResponse,
    stripInjectedPrefixFn: stripInjectedPrefix,
    site: p.site,
  });
  if (decision.action === 'ignore') return;
  if (decision.action === 'fatal') {
    session.pending = null;
    clearShadowPendingTimers(p);
    p.resolve({ ok: false, error: decision.error });
    return;
  }
  p.lastDomAnswer = decision.answer;
  p.lastDomUrl = String((conv && (conv.url || conv.id)) || '');
  scheduleDomSettle(session, p, p.lastDomUrl, decision.settleMs || shadowRuntime.SHADOW_DOM_SETTLE_IDLE_MS);
}

async function runShadowHumanHandoff(session, reason) {
  return shadowRuntime.handoffShadowForHuman(session, reason, {
    timeoutMs: 90000,
    showWindow: showShadowWindowForUser,
    hideWindow: hideShadowWindowForUser,
    onStatus: emitShadowStatus,
  });
}

async function shadowAsk(roomId, site, text, deltaText) {
  if (!roomId) return { ok: false, error: '缺少房间 ID' };
  if (!text) return { ok: false, error: '空问题' };
  const s = getShadowSession(roomId, site);
  if (s.busy) return { ok: false, error: '影子忙，请稍后（同一房间会话串行）' };
  s.busy = true;
  s.inFlightNet = false;
  s.lastUsedAt = Date.now();
  try {
    const siteCfg = shadowSiteConfig(s.site);
    const fresh = !(s.win && !s.win.isDestroyed());
    await ensureShadowWindow(roomId, site);
    // 条件就绪等待：页面输入框一出现立刻放行，遇到登录/验证码门禁则原地拉起人机接管
    const readyState = await shadowRuntime.waitForShadowReady(s.wc, s.site, {
      timeoutMs: fresh ? 12000 : 3500,
    });
    if (readyState.status === 'gate') {
      if (readyState.recoverable === false) {
        return { ok: false, error: `${shadowFailurePrefix(site, 'before-injection')}账号或组织不可用 (${readyState.reason})` };
      }
      const handoff = await runShadowHumanHandoff(s, readyState.reason);
      if (!handoff.ok) return { ok: false, error: handoff.error };
    }
    // fresh(本轮窗口是刚(重)建的)且没有恢复官方 conversation → 目标站点这个会话还是一张白纸，
    // 得发完整的群协议 banner+历史；否则该站点自己原生就记得之前每一轮，只需要发这轮真正的新消息。
    const effectiveText = (fresh && !s.restoredConversation) ? text : ((deltaText || text));
    const preflight = await shadowBeforeInjection(s);
    if (preflight && preflight.ok === false) return { ok: false, error: preflight.error || '影子页面不可用' };
    const chatgptBaseline = site === 'chatgpt' ? await prepareChatGPTSessionBaseline(s) : null;
    let pendingRef = null;
    const armPendingTimeout = (ref, resolve, timeoutMs) => {
      if (!ref) return;
      if (ref.timer) clearTimeout(ref.timer);
      ref.timer = setTimeout(() => {
        if (s.pending === ref) {
          clearShadowPendingTimers(ref);
          s.pending = null;
        }
        resolve({ ok: false, error: `timeout(${Math.round(timeoutMs / 1000)}s)` });
      }, timeoutMs);
    };
    let resolvePendingAnswer = null;
    const answerPromise = new Promise((resolve) => {
      resolvePendingAnswer = resolve;
      const ref = {
        resolve,
        timer: null,
        site,
        injectedText: effectiveText,
        baselineAssistant: (preflight && preflight.baselineAssistant) || (chatgptBaseline && chatgptBaseline.baselineText) || '',
      };
      s.pending = ref;
      armPendingTimeout(ref, resolve, 90000);
    });
    pendingRef = s.pending;
    if (siteCfg && typeof siteCfg.askViaPageApi === 'function') {
      console.log('[Desktop] shadow using page-api', roomId, site, effectiveText.length);
      const apiResult = await Promise.race([
        siteCfg.askViaPageApi(s.wc, effectiveText, s),
        new Promise((resolve) => setTimeout(() => resolve({ ok: false, err: 'page-api-timeout' }), 85000)),
      ]);
      console.log('[Desktop] shadow page-api result', roomId, site, JSON.stringify({
        ok: !!(apiResult && apiResult.ok),
        err: apiResult && apiResult.err,
        status: apiResult && apiResult.status,
        answerLen: String(apiResult && apiResult.answer || '').length,
        rawLen: apiResult && apiResult.rawLen,
        usedThinkingFallback: !!(apiResult && apiResult.usedThinkingFallback),
        eventTypes: apiResult && apiResult.eventTypes,
        conversationId: apiResult && apiResult.conversationId,
      }));
      if (apiResult && apiResult.ok) {
        if (apiResult.conversationId) rememberShadowConversation(roomId, site, apiResult.conversationId);
        const apiAnswer = String(apiResult.answer || '').trim();
        if (apiAnswer || (Array.isArray(apiResult.images) && apiResult.images.length > 0)) {
          if (s.pending === pendingRef) {
            clearShadowPendingTimers(pendingRef);
            s.pending = null;
          }
          return {
            ok: true,
            answer: apiAnswer,
            images: Array.isArray(apiResult.images) ? apiResult.images : [],
          };
        }
        console.log('[Desktop] shadow page-api empty answer; waiting for DOM/capture fallback', roomId, site);
        return await answerPromise;
      }
      const apiErrDetail = apiResult
        ? (apiResult.body ? (apiResult.err + ': ' + apiResult.body) : (apiResult.err || apiResult.status || 'unknown'))
        : 'null';
      console.warn(`[Desktop] shadow page-api failed for ${site} (${apiErrDetail}), falling back to DOM injection`, roomId);
      // Page API 失败或超时退回 DOM 注入时重置 90s 等待计时器，避免被前序 85s 耗尽只剩 5s
      if (s.pending === pendingRef && resolvePendingAnswer) {
        armPendingTimeout(pendingRef, resolvePendingAnswer, 90000);
      }
    }
    let inj = await shadowInjectWithRetry(roomId, site, effectiveText, 4);
    if (!inj.ok) {
      // 注入失败时再检查一次是否因为中途跳转了登录/验证门禁，若是则拉起人工接管并原地重试一次
      const gateProbe = await shadowRuntime.probeShadowPageState(s.wc, s.site);
      if (gateProbe.classified && gateProbe.classified.status === 'gate' && gateProbe.classified.recoverable !== false) {
        const handoff = await runShadowHumanHandoff(s, gateProbe.classified.reason);
        if (handoff.ok) {
          inj = await shadowInjectWithRetry(roomId, site, effectiveText, 3);
        }
      }
    }
    if (!inj.ok) {
      if (s.pending === pendingRef) {
        clearShadowPendingTimers(pendingRef);
        s.pending = null;
      }
      const prefix = shadowFailurePrefix(site, inj.stage || 'injection');
      return { ok: false, error: prefix + (inj.err || 'inject-failed') };
    }
    if (site === 'chatgpt' && s.pending === pendingRef) {
      startChatGPTShadowApiPoller(s, pendingRef, chatgptBaseline);
    }
    return await answerPromise;
  } catch (e) {
    return { ok: false, error: '' + (e && e.message) };
  } finally {
    if (pendingRef && s.pending === pendingRef) {
      clearShadowPendingTimers(pendingRef);
      s.pending = null;
    }
    s.busy = false;
    s.lastUsedAt = Date.now();
  }
}

// 注入到被嵌网页里的「自适应隐藏顶栏」脚本（与旧 <webview> 路径 injectHideHeader 一致，让官网无缝融入）
const HIDE_HEADER_CODE = `
(function() {
  function removeHeaders() {
    try {
      const hostname = window.location.hostname;
      const styleId = 'ahub-injected-style-bv';
      if (!document.getElementById(styleId)) {
        const style = document.createElement('style');
        style.id = styleId;
        style.textContent = 'header,nav,.ant-layout-header,[class*="ant-layout-header"],.claude-header,[class*="ClaudeHeader"],.qwen-header,.tongyi-header{display:none !important;}';
        document.documentElement.appendChild(style);
      }
      const selectors = ['header','nav','[role="banner"]','body > div','body > div > div','body > div > div > div','#root > div','#root > div > div','#root > div > div > div','#__next > div','#__next > div > div','#__next > div > div > div','[class*="header" i]','[class*="topbar" i]','[class*="top-bar" i]'];
      document.querySelectorAll(selectors.join(', ')).forEach(el => {
        if (el.id === styleId || el.tagName === 'SCRIPT' || el.tagName === 'STYLE') return;
        if (el === document.body || el === document.documentElement) return;
        const rect = el.getBoundingClientRect();
        if (rect.top >= -5 && rect.top <= 15 && rect.width > window.innerWidth * 0.8 && rect.height >= 30 && rect.height <= 95) {
          if (el.querySelector('textarea, [contenteditable="true"]')) return;
          if ((el.textContent || '').trim().length > 500) return;
          if (el.style.display !== 'none') el.style.setProperty('display', 'none', 'important');
        }
      });
      if (hostname.includes('tongyi') || hostname.includes('qianwen') || hostname.includes('alicdn')) {
        ['.ant-layout-header','[class*="header-container" i]','[class*="header" i]','header'].forEach(sel => {
          document.querySelectorAll(sel).forEach(el => {
            const rect = el.getBoundingClientRect();
            if (rect.top >= -5 && rect.top <= 20 && rect.height > 30 && rect.height < 95 && rect.width > window.innerWidth * 0.7) {
              if (el.style.display !== 'none' && !el.querySelector('textarea, [contenteditable="true"]')) el.style.setProperty('display', 'none', 'important');
            }
          });
        });
      }
    } catch (e) { console.error('[Ahub-BV] hide header error:', e); }
  }
  removeHeaders();
  [100,300,600,1200,2500].forEach(t => setTimeout(removeHeaders, t));
  if (!window.__ahubBvObserver) {
    window.__ahubBvObserver = true;
    new MutationObserver(removeHeaders).observe(document.body, { childList: true, subtree: true });
  }
})();
`;

function roundBounds(b) {
  return {
    x: Math.round(b.x || 0),
    y: Math.round(b.y || 0),
    width: Math.max(0, Math.round(b.width || 0)),
    height: Math.max(0, Math.round(b.height || 0)),
  };
}

function detachChatbotView() {
  captureStop(); // 离开 web agent 时停止采集，避免采到残留/错误视图
  const childTabs = Array.from(chatbotChildTabs.values());
  chatbotChildTabs.clear();
  const win = chatbotAttachedWindow || mainWindow;
  if (win && !win.isDestroyed()) {
    if (chatbotView) {
      try { win.removeBrowserView(chatbotView); } catch (_) { }
    }
    for (const tab of childTabs) {
      try { win.removeBrowserView(tab.view); } catch (_) { }
    }
  }
  for (const tab of childTabs) {
    try { tab.view.webContents.destroy(); } catch (_) { }
  }
  activeChatbotTabId = CHATBOT_MAIN_TAB_ID;
  chatbotViewBounds = null;
  chatbotAttachedWindow = null;
}

function getChatbotTabView(tabId) {
  if (tabId === CHATBOT_MAIN_TAB_ID) return chatbotView;
  return chatbotChildTabs.get(tabId)?.view || null;
}

function chatbotTabsSnapshot() {
  const tabs = [];
  if (chatbotView && !chatbotView.webContents.isDestroyed()) {
    tabs.push({
      id: CHATBOT_MAIN_TAB_ID,
      title: chatbotView.webContents.getTitle() || chatbotMeta.agentName || 'Web AI',
      url: chatbotView.webContents.getURL() || chatbotUrl || '',
      closable: false,
    });
  }
  for (const [id, tab] of chatbotChildTabs.entries()) {
    if (tab.view.webContents.isDestroyed()) continue;
    tabs.push({
      id,
      title: tab.view.webContents.getTitle() || tab.title || '新标签页',
      url: tab.view.webContents.getURL() || tab.url || '',
      closable: true,
    });
  }
  return { tabs, activeTabId: activeChatbotTabId };
}

function emitChatbotTabs(targetWindow = chatbotAttachedWindow || mainWindow) {
  const snapshot = chatbotTabsSnapshot();
  if (targetWindow && !targetWindow.isDestroyed()) {
    targetWindow.webContents.send('native-view:tabs', snapshot);
  }
  return snapshot;
}

function showChatbotTab(tabId, targetWindow = chatbotAttachedWindow || mainWindow) {
  try {
    if (!targetWindow || targetWindow.isDestroyed()) return emitChatbotTabs(targetWindow);
    const nextView = getChatbotTabView(tabId);
    if (!nextView || nextView.webContents.isDestroyed()) return emitChatbotTabs(targetWindow);

    if (chatbotAttachedWindow && !chatbotAttachedWindow.isDestroyed() && chatbotAttachedWindow !== targetWindow) {
      if (chatbotView) {
        try { chatbotAttachedWindow.removeBrowserView(chatbotView); } catch (_) { }
      }
      for (const tab of chatbotChildTabs.values()) {
        try { chatbotAttachedWindow.removeBrowserView(tab.view); } catch (_) { }
      }
    }
    chatbotAttachedWindow = targetWindow;

    if (chatbotView) {
      try { targetWindow.removeBrowserView(chatbotView); } catch (_) { }
    }
    for (const tab of chatbotChildTabs.values()) {
      try { targetWindow.removeBrowserView(tab.view); } catch (_) { }
    }
    try {
      targetWindow.addBrowserView(nextView);
    } catch (e) {
      console.warn('[Desktop] addBrowserView failed:', e && e.message);
    }
    if (chatbotViewBounds) {
      try { nextView.setBounds(chatbotViewBounds); } catch (_) { }
    }
    if (typeof targetWindow.setTopBrowserView === 'function') {
      try { targetWindow.setTopBrowserView(nextView); } catch (_) { }
    }
    try { nextView.webContents.focus(); } catch (_) { }
    activeChatbotTabId = tabId;
    return emitChatbotTabs(targetWindow);
  } catch (err) {
    console.warn('[Desktop] showChatbotTab error:', err && err.message);
    return emitChatbotTabs(targetWindow);
  }
}

function closeChatbotTab(tabId) {
  if (tabId === CHATBOT_MAIN_TAB_ID) return emitChatbotTabs();
  const tab = chatbotChildTabs.get(tabId);
  if (!tab) return emitChatbotTabs();
  const wasActive = activeChatbotTabId === tabId;
  const win = chatbotAttachedWindow || mainWindow;
  try {
    if (win && !win.isDestroyed()) win.removeBrowserView(tab.view);
  } catch (_) { }
  chatbotChildTabs.delete(tabId);
  try { tab.view.webContents.destroy(); } catch (_) { }
  if (wasActive) return showChatbotTab(CHATBOT_MAIN_TAB_ID, win);
  return emitChatbotTabs(win);
}

function clearChatbotChildTabs() {
  for (const id of Array.from(chatbotChildTabs.keys())) closeChatbotTab(id);
  activeChatbotTabId = CHATBOT_MAIN_TAB_ID;
}

function configureChatbotChildTab(tabId, tab) {
  const wc = tab.view.webContents;
  try { wc.setUserAgent(CHATBOT_UA); } catch (_) { }
  const applyZoom = () => { try { wc.setZoomFactor(CHATBOT_ZOOM); } catch (_) { } };
  const rearmChildCapture = () => captureEnableOnCurrentPage('child-tab-navigation', wc);
  wc.on('dom-ready', applyZoom);
  wc.on('dom-ready', rearmChildCapture);
  wc.on('did-finish-load', applyZoom);
  wc.on('did-finish-load', rearmChildCapture);
  wc.on('page-title-updated', (_event, title) => {
    tab.title = title || tab.title;
    emitChatbotTabs();
  });
  wc.on('did-navigate', (_event, url) => {
    tab.url = url || tab.url;
    emitChatbotTabs();
  });
  wc.on('did-navigate-in-page', (_event, url) => {
    tab.url = url || tab.url;
    emitChatbotTabs();
  });
  wc.on('destroyed', () => {
    if (!chatbotChildTabs.has(tabId)) return;
    chatbotChildTabs.delete(tabId);
    if (activeChatbotTabId === tabId) showChatbotTab(CHATBOT_MAIN_TAB_ID);
    else emitChatbotTabs();
  });
  wc.on('will-navigate', (event, targetUrl) => {
    if (!shouldUseAuthWindow(targetUrl)) return;
    event.preventDefault();
    openGoogleAuthWindow(targetUrl, chatbotPartition).catch((err) => console.warn('[Desktop] auth window failed:', err && err.message));
  });
  installChatbotTabWindowHandler(wc);
}

function createChatbotChildTab(url, browserViewOptions) {
  if (!chatbotPartition) return null;
  const tabId = `tab-${nextChatbotTabId++}`;
  // Electron attaches private opener metadata to this exact options object.
  // Passing a clone or creating the view before createWindow runs is rejected.
  const view = new BrowserView(browserViewOptions);
  view.setBackgroundColor('#ffffff');
  const tab = { view, url: url || '', title: '新标签页' };
  chatbotChildTabs.set(tabId, tab);
  configureChatbotChildTab(tabId, tab);
  showChatbotTab(tabId);
  return { id: tabId, view };
}

function chatbotTabWindowResponse(url) {
  return {
    action: 'allow',
    overrideBrowserWindowOptions: {
      webPreferences: {
        partition: chatbotPartition,
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    },
    createWindow: (options) => {
      const tab = createChatbotChildTab(url, options);
      if (!tab) throw new Error('Web AI tab partition is unavailable');
      return tab.view.webContents;
    },
  };
}

function installChatbotTabWindowHandler(webContents) {
  webContents.setWindowOpenHandler(({ url }) => {
    if (shouldUseAuthWindow(url)) {
      openGoogleAuthWindow(url, chatbotPartition).catch((err) => console.warn('[Desktop] auth window failed:', err && err.message));
      return { action: 'deny' };
    }
    if (url === 'about:blank' || /^https?:\/\//i.test(url)) {
      return chatbotTabWindowResponse(url);
    }
    if (/^(mailto|tel):/i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
}

function isSafePreviewUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch (_) {
    return false;
  }
}

function isCurrentLinkPreviewView(view) {
  return Boolean(view && linkPreviewView === view && view.webContents && !view.webContents.isDestroyed());
}

function emitLinkPreviewEvent(type, extra = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const wc = linkPreviewView && linkPreviewView.webContents;
  const alive = Boolean(wc && !wc.isDestroyed());
  const navHistory = alive && wc.navigationHistory ? wc.navigationHistory : null;
  const payload = {
    type,
    url: extra.url || (alive ? wc.getURL() : linkPreviewUrl) || '',
    title: extra.title || (alive ? wc.getTitle() : '') || '',
    canGoBack: !!(alive && (navHistory ? navHistory.canGoBack() : wc.canGoBack())),
    canGoForward: !!(alive && (navHistory ? navHistory.canGoForward() : wc.canGoForward())),
    ...extra,
  };
  mainWindow.webContents.send('link-preview:event', payload);
}

function shouldUseMobileLinkPreview(bounds) {
  const width = Number(bounds && bounds.width) || 0;
  return width > 0 && width <= LINK_PREVIEW_MOBILE_MAX_WIDTH;
}

function applyLinkPreviewViewport(view, bounds, { reloadOnModeChange = true } = {}) {
  if (!view || !view.webContents || view.webContents.isDestroyed()) return;
  const wc = view.webContents;
  const useMobile = shouldUseMobileLinkPreview(bounds);
  const nextMode = useMobile ? 'mobile' : 'desktop';
  const width = Math.max(320, Math.round((bounds && bounds.width) || 390));
  const height = Math.max(480, Math.round((bounds && bounds.height) || 800));
  const nextKey = useMobile ? `${nextMode}:${width}x${height}` : nextMode;
  const prevMode = wc.__edenLinkPreviewMode || '';
  const modeChanged = prevMode !== nextMode;
  if (wc.__edenLinkPreviewViewportKey === nextKey) return;

  wc.__edenLinkPreviewMode = nextMode;
  wc.__edenLinkPreviewViewportKey = nextKey;
  try {
    const activeUrl = wc.getURL() || linkPreviewUrl || '';
    if (activeUrl.includes('ddxq.mobi')) {
      wc.setUserAgent(lifestyleCookieSync.DINGDONG_MOBILE_UA);
    } else if (useMobile) {
      wc.setUserAgent(LINK_PREVIEW_MOBILE_UA);
    } else {
      wc.setUserAgent(CHATBOT_UA);
    }
  } catch (err) {
    console.warn('[Desktop] link preview viewport switch failed:', err && err.message ? err.message : err);
  }

  if (reloadOnModeChange && modeChanged) {
    try {
      const current = wc.getURL();
      if (current && /^https?:\/\//i.test(current)) wc.reload();
    } catch (_) { }
  }
}

function prepareLinkPreviewSession(previewSession) {
  if (!linkPreviewSessionReadyPromise) {
    linkPreviewSessionReadyPromise = Promise.allSettled([
      previewSession.clearCache(),
      previewSession.clearStorageData({
        storages: ['serviceworkers', 'cachestorage'],
      }),
    ]).catch(() => { });
  }
  return linkPreviewSessionReadyPromise;
}

function ensureLinkPreviewView() {
  if (isCurrentLinkPreviewView(linkPreviewView)) return linkPreviewView;

  const previewPartition = 'persist:link-preview-native';
  const previewSession = session.fromPartition(previewPartition);
  ensureLocalStorageSeedPreload(previewSession, previewPartition);
  try { previewSession.setUserAgent(CHATBOT_UA, 'zh-CN,zh,en'); } catch (_) { }
  lifestyleCookieSync.setupLifestyleCookieListener(previewSession);

  const view = new BrowserView({
    webPreferences: {
      partition: previewPartition,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  linkPreviewView = view;
  view.setBackgroundColor('#ffffff');
  try { view.webContents.setUserAgent(CHATBOT_UA); } catch (_) { }

  view.webContents.setWindowOpenHandler(({ url: targetUrl }) => {
    if (/^https?:\/\//i.test(targetUrl)) {
      shell.openExternal(targetUrl);
      return { action: 'deny' };
    }
    return { action: 'allow' };
  });
  view.webContents.on('did-start-loading', () => {
    if (!isCurrentLinkPreviewView(view)) return;
    emitLinkPreviewEvent('loading');
  });
  view.webContents.on('did-stop-loading', () => {
    if (!isCurrentLinkPreviewView(view)) return;
    emitLinkPreviewEvent('loaded');
  });
  view.webContents.on('did-navigate', (_event, targetUrl) => {
    if (!isCurrentLinkPreviewView(view)) return;
    emitLinkPreviewEvent('navigate', { url: targetUrl });
  });
  view.webContents.on('did-navigate-in-page', (_event, targetUrl) => {
    if (!isCurrentLinkPreviewView(view)) return;
    emitLinkPreviewEvent('navigate', { url: targetUrl });
  });
  view.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (!isCurrentLinkPreviewView(view)) return;
    if (isMainFrame === false || errorCode === -3) return;
    emitLinkPreviewEvent('error', {
      url: validatedURL || linkPreviewUrl || '',
      errorCode,
      errorDescription,
    });
  });
  view.webContents.on('render-process-gone', (_event, details) => {
    if (!isCurrentLinkPreviewView(view)) return;
    emitLinkPreviewEvent('gone', { reason: details && details.reason });
  });
  view.webContents.on('page-title-updated', (_event, pageTitle) => {
    if (!isCurrentLinkPreviewView(view)) return;
    emitLinkPreviewEvent('title', { title: pageTitle || '' });
  });
  view.webContents.on('context-menu', (_event, params) => {
    if (!isCurrentLinkPreviewView(view)) return;
    const text = (params.selectionText || '').trim();
    if (!text) return;
    _event.preventDefault();
    const payload = {
      text,
      url: params.pageURL || linkPreviewUrl || '',
      title: view.webContents.getTitle() || '',
    };
    const menu = Menu.buildFromTemplate([
      {
        label: '复制',
        click: () => {
          if (isCurrentLinkPreviewView(view)) view.webContents.copy();
        },
      },
      {
        label: '引用',
        click: () => emitLinkPreviewEvent('selection-action', { ...payload, action: 'quote' }),
      },
      {
        label: '收藏',
        click: () => emitLinkPreviewEvent('selection-action', { ...payload, action: 'favorite' }),
      },
    ]);
    menu.popup({ window: mainWindow });
  });

  return view;
}

function detachLinkPreviewView() {
  if (!linkPreviewView) return;
  const viewToDestroy = linkPreviewView;
  linkPreviewView = null;
  linkPreviewUrl = null;
  linkPreviewBounds = null;
  try {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.removeBrowserView(viewToDestroy);
  } catch (_) { }
  try {
    if (viewToDestroy.webContents && !viewToDestroy.webContents.isDestroyed()) {
      viewToDestroy.webContents.destroy();
    }
  } catch (_) { }
}

const MACOS_SELECTED_TEXT_SCRIPT = `
const systemEvents = Application('System Events');
const frontmostProcesses = systemEvents.applicationProcesses.whose({ frontmost: true })();
if (frontmostProcesses.length === 0) {
  '';
} else {
  const frontmostProcess = frontmostProcesses[0];
  let selectedText = '';
  try {
    const focusedElement = frontmostProcess.attributes.byName('AXFocusedUIElement').value();
    const value = focusedElement.attributes.byName('AXSelectedText').value();
    selectedText = value == null ? '' : String(value);
  } catch (_) {}
  frontmostProcess.name() + String.fromCharCode(30) + selectedText;
}`;

function readMacOSSelectedText() {
  return new Promise((resolve) => {
    execFile(
      '/usr/bin/osascript',
      ['-l', 'JavaScript', '-e', MACOS_SELECTED_TEXT_SCRIPT],
      { timeout: 2500, maxBuffer: 1024 * 1024 },
      (error, stdout) => {
        if (error || !stdout) {
          resolve(null);
          return;
        }
        try {
          const delimiter = stdout.indexOf(String.fromCharCode(30));
          const sourceApp = delimiter >= 0 ? stdout.slice(0, delimiter).trim() : '';
          const text = (delimiter >= 0 ? stdout.slice(delimiter + 1) : stdout).trim();
          if (!text) {
            resolve(null);
            return;
          }
          resolve({
            text,
            sourceApp: sourceApp || '其他应用',
          });
        } catch (_) {
          resolve(null);
        }
      }
    );
  });
}

function ensureGlobalSelectionToolbar() {
  if (globalSelectionToolbarWindow && !globalSelectionToolbarWindow.isDestroyed()) {
    return globalSelectionToolbarWindow;
  }

  globalSelectionToolbarWindow = new BrowserWindow({
    width: 278,
    height: 52,
    show: false,
    frame: false,
    transparent: true,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    hasShadow: true,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: false,
      preload: path.join(__dirname, 'global_selection_preload.js'),
    },
  });
  globalSelectionToolbarWindow.setAlwaysOnTop(true, 'floating');
  globalSelectionToolbarWindow.loadFile(path.join(__dirname, 'global_selection_toolbar.html'));
  globalSelectionToolbarWindow.on('closed', () => {
    globalSelectionToolbarWindow = null;
  });
  return globalSelectionToolbarWindow;
}

function showGlobalSelectionToolbar(selection) {
  pendingGlobalSelection = selection;
  if (globalSelectionToolbarTimer) clearTimeout(globalSelectionToolbarTimer);
  const toolbar = ensureGlobalSelectionToolbar();
  const point = selection.point && Number.isFinite(selection.point.x) && Number.isFinite(selection.point.y)
    ? selection.point
    : screen.getCursorScreenPoint();
  const display = screen.getDisplayNearestPoint(point);
  const area = display.workArea;
  const bounds = toolbar.getBounds();
  const x = Math.max(area.x + 8, Math.min(point.x - 24, area.x + area.width - bounds.width - 8));
  const y = Math.max(area.y + 8, Math.min(point.y + 16, area.y + area.height - bounds.height - 8));
  toolbar.setPosition(x, y);
  if (!toolbar.__ahubSelectionLoadHooked) {
    toolbar.__ahubSelectionLoadHooked = true;
    toolbar.webContents.on('did-finish-load', () => {
      if (pendingGlobalSelection && !toolbar.isDestroyed()) {
        toolbar.webContents.send('global-selection:payload', pendingGlobalSelection);
      }
    });
  }
  if (!toolbar.webContents.isLoading()) {
    toolbar.webContents.send('global-selection:payload', selection);
  }
  toolbar.showInactive();
  globalSelectionToolbarTimer = setTimeout(() => {
    if (toolbar && !toolbar.isDestroyed()) toolbar.hide();
    pendingGlobalSelection = null;
  }, 8000);
}

function stopGlobalSelectionWatcher() {
  try { globalSelectionWatcherAddon?.stop?.(); } catch (error) {
    console.warn('[Desktop] Failed to stop global selection watcher:', error && error.message ? error.message : error);
  }
  globalSelectionWatcherAddon = null;
  lastAutomaticSelectionKey = null;
}

function syncGlobalSelectionWatcher(options = {}) {
  stopGlobalSelectionWatcher();
  logGlobalSelectionDebug('sync-requested', {
    platform: process.platform,
    appReady: app.isReady(),
    mode: globalSelectionMode,
  });
  if (process.platform !== 'darwin' || !app.isReady() || globalSelectionMode !== 'global') return;
  const accessibilityTrusted = systemPreferences.isTrustedAccessibilityClient(false);
  logGlobalSelectionDebug('accessibility-check', { accessibilityTrusted });
  if (!accessibilityTrusted) return;

  const addonPath = app.isPackaged
    ? path.join(process.resourcesPath, 'bin', 'eden-selection-watcher.node')
    : path.join(__dirname, 'bin', 'eden-selection-watcher.node');
  if (!fs.existsSync(addonPath)) {
    console.warn(`[Desktop] Global selection addon is missing: ${addonPath}`);
    return;
  }
  try {
    const addon = require(addonPath);
    const status = addon.getStatus?.() || {};
    logGlobalSelectionDebug('starting-native-watcher', status);
    if (!status.inputMonitoringTrusted) {
      if (options.promptForInputMonitoring) {
        addon.requestInputMonitoring?.();
      } else {
        logGlobalSelectionDebug('input-monitoring-not-trusted');
        return;
      }
    }
    const started = addon.start((event) => {
      logGlobalSelectionDebug('selection-received', { sourceApp: event?.sourceApp, textLength: String(event?.text || '').length });
      if (globalSelectionMode !== 'global') return;
      const sourceApp = String(event?.sourceApp || '').trim();
      const text = String(event?.text || '').trim();
      if (!text || !sourceApp || sourceApp.toLowerCase().includes('eden')) return;
      const selectionKey = `${sourceApp}\u0000${text}`;
      if (selectionKey === lastAutomaticSelectionKey) return;
      lastAutomaticSelectionKey = selectionKey;
      logGlobalSelectionDebug('showing-toolbar', { sourceApp, textLength: text.length });
      showGlobalSelectionToolbar({ text, sourceApp, point: { x: Number(event.x), y: Number(event.y) } });
    });
    globalSelectionWatcherAddon = addon;
    logGlobalSelectionDebug('native-watcher-start-result', { started, status: addon.getStatus?.() || {} });
    if (!started) new Notification({ title: '全局划选未授权', body: '请在系统设置中允许 Eden 使用辅助功能和输入监控。' }).show();
  } catch (error) {
    console.warn('[Desktop] Failed to load global selection addon:', error && error.message ? error.message : error);
  }
}

async function captureGlobalSelection() {
  if (globalSelectionMode !== 'global') return;
  if (process.platform !== 'darwin') {
    new Notification({ title: '全局划选工具栏仅支持 macOS', body: '请在 Eden 内使用现有的划选收藏。' }).show();
    return;
  }
  if (!systemPreferences.isTrustedAccessibilityClient(false)) {
    new Notification({ title: '需要辅助功能权限', body: '请在系统设置中允许 Eden 控制电脑后，再次使用全局划选。' }).show();
    return;
  }
  const selection = await readMacOSSelectedText();
  if (!selection) {
    new Notification({ title: '没有可用选区', body: '先在任意应用中划选文字，再按 Command+Shift+E。' }).show();
    return;
  }
  showGlobalSelectionToolbar(selection);
}

function registerGlobalSelectionShortcut() {
  globalShortcut.unregister(GLOBAL_SELECTION_SHORTCUT);
  if (globalSelectionMode !== 'global') return;
  const registered = globalShortcut.register(GLOBAL_SELECTION_SHORTCUT, captureGlobalSelection);
  if (!registered) {
    console.warn(`[Desktop] Failed to register global selection shortcut: ${GLOBAL_SELECTION_SHORTCUT}`);
  }
}

function registerNativeViewIPC() {
  ipcMain.handle('global-selection:get-mode', () => globalSelectionMode);

  ipcMain.handle('global-selection:set-mode', (_event, { mode } = {}) => {
    if (typeof mode !== 'string' || !setGlobalSelectionMode(mode)) {
      return { ok: false, mode: globalSelectionMode };
    }
    return { ok: true, mode: globalSelectionMode };
  });

  ipcMain.handle('desktop:open-accessibility-settings', async () => {
    return openAccessibilitySettings();
  });

  ipcMain.handle('google-account:get-status', () => readGoogleAccountStatus());

  ipcMain.handle('google-account:connect', async () => {
    if (!mainWindow || mainWindow.isDestroyed()) return { ok: false, error: 'no-main-window' };
    try {
      await openGoogleConnectWindow();
      return { ok: true };
    } catch (err) {
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('google-account:disconnect', () => {
    // 只清「已连接」状态标记；已同步到各 web agent 分区的 Google 登录 cookie 不动，
    // 避免用户在聊天里用的各个 web AI 被连带登出。
    const status = writeGoogleAccountStatus({ connected: false, email: null, connectedAt: null });
    return { ok: true, status };
  });

  ipcMain.handle('chrome-import:list-profiles', () => {
    try {
      const discovery = chromeImport.listChromeProfiles();
      return { ok: true, ...discovery };
    } catch (err) {
      return {
        ok: false,
        supported: process.platform === 'darwin',
        profiles: [],
        error: err && err.message ? err.message : String(err),
      };
    }
  });

  ipcMain.handle('chrome-import:import-profile', async (_e, { profileId = 'Default', scope = 'all' } = {}) => {
    try {
      return await importChromeProfileToEden({ profileId, scope });
    } catch (err) {
      return {
        ok: false,
        code: err && err.code ? err.code : 'IMPORT_FAILED',
        error: err && err.message ? err.message : String(err),
      };
    }
  });

  ipcMain.on('chrome-import:get-origin-local-storage', (event, rawOrigin) => {
    try {
      const origin = String(rawOrigin || '').trim();
      if (!origin) {
        event.returnValue = null;
        return;
      }
      const state = loadChromeLocalStorageState();
      const entries = state.origins && state.origins[origin];
      if (!entries || typeof entries !== 'object') {
        event.returnValue = null;
        return;
      }
      const sess = event.sender && event.sender.session;
      const partition = (sess && sessionToPartitionMap.get(sess)) || 'default';
      const seededList = Array.isArray(state.seededPartitions && state.seededPartitions[partition])
        ? state.seededPartitions[partition]
        : [];
      if (seededList.includes(origin)) {
        event.returnValue = null;
        return;
      }
      event.returnValue = entries;
    } catch (_) {
      event.returnValue = null;
    }
  });

  ipcMain.on('chrome-import:ack-origin-local-storage', (event, rawOrigin) => {
    try {
      const origin = String(rawOrigin || '').trim();
      if (origin) {
        const state = loadChromeLocalStorageState();
        const sess = event.sender && event.sender.session;
        const partition = (sess && sessionToPartitionMap.get(sess)) || 'default';
        if (!state.seededPartitions || typeof state.seededPartitions !== 'object') {
          state.seededPartitions = {};
        }
        if (!Array.isArray(state.seededPartitions[partition])) {
          state.seededPartitions[partition] = [];
        }
        if (!state.seededPartitions[partition].includes(origin)) {
          state.seededPartitions[partition].push(origin);
          scheduleChromeLocalStorageStateSave();
        }
      }
      event.returnValue = true;
    } catch (_) {
      event.returnValue = false;
    }
  });

  ipcMain.on('global-selection:action', (_event, action) => {
    if (!pendingGlobalSelection || (action !== 'copy' && action !== 'favorite')) return;
    const selection = pendingGlobalSelection;
    pendingGlobalSelection = null;
    if (globalSelectionToolbarTimer) clearTimeout(globalSelectionToolbarTimer);
    if (globalSelectionToolbarWindow && !globalSelectionToolbarWindow.isDestroyed()) {
      globalSelectionToolbarWindow.hide();
    }
    if (action === 'copy') {
      clipboard.writeText(selection.text);
      new Notification({ title: '已复制', body: '选中的文字已复制到剪贴板。' }).show();
      return;
    }
    if (action === 'favorite' && mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('global-selection:favorite', selection);
    }
  });

  ipcMain.on('global-selection:save-result', (_event, { ok, message } = {}) => {
    try {
      if (Notification.isSupported()) {
        new Notification({
          title: ok ? '已收藏到 Eden' : '收藏失败',
          body: message || '',
        }).show();
      }
    } catch (_) { }
  });

  ipcMain.handle('native-dialog:select-directory', async (_e, { current } = {}) => {
    if (!mainWindow) return { path: null, canceled: true };

    const options = {
      title: '选择本地工作文件夹',
      buttonLabel: '选择文件夹',
      properties: ['openDirectory', 'createDirectory'],
    };
    if (current && fs.existsSync(current) && fs.statSync(current).isDirectory()) {
      options.defaultPath = current;
    }

    try {
      const result = await dialog.showOpenDialog(mainWindow, options);
      return {
        path: result.canceled ? null : (result.filePaths && result.filePaths[0]) || null,
        canceled: result.canceled,
      };
    } catch (err) {
      console.error('[Desktop] native directory picker failed:', err && err.message ? err.message : err);
      return { path: null, canceled: true, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('desktop:open-external', async (_e, { url } = {}) => {
    if (!isSafePreviewUrl(url)) return { ok: false, error: 'invalid-url' };
    try {
      await shell.openExternal(url);
      return { ok: true };
    } catch (err) {
      console.error('[Desktop] open external failed:', err && err.message ? err.message : err);
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  function injectMiniProgramDragImpl(targetWebContents) {
    if (process.platform !== 'darwin' || !targetWebContents) return;

    const dragCss = `
    /* Eden: 顶部导航条支持窗口拖拽 */
    header,
    nav:first-of-type,
    [role="banner"],
    .suite-header,
    .suite-head-content,
    .lark-header,
    .feishu-header,
    .lark-header-layout,
    .universe-header,
    [data-elem-id="header"],
    .top-nav,
    .topbar,
    .navbar,
    .eden-drag-region {
      -webkit-app-region: drag !important;
    }

    /* 确保内部所有按钮、输入框、链接等交互元素均保持正常点击 */
    header button, header a, header input, header select, header textarea, header [role="button"], header [tabindex], header svg, header img,
    nav button, nav a, nav input, nav select, nav textarea, nav [role="button"], nav [tabindex], nav svg, nav img,
    [role="banner"] button, [role="banner"] a, [role="banner"] input, [role="banner"] select, [role="banner"] textarea, [role="banner"] [role="button"], [role="banner"] [tabindex], [role="banner"] svg, [role="banner"] img,
    .suite-header button, .suite-header a, .suite-header input, .suite-header select, .suite-header textarea, .suite-header [role="button"], .suite-header [tabindex], .suite-header svg, .suite-header img,
    .suite-head-content button, .suite-head-content a, .suite-head-content input, .suite-head-content select, .suite-head-content textarea, .suite-head-content [role="button"], .suite-head-content [tabindex], .suite-head-content svg, .suite-head-content img,
    .lark-header button, .lark-header a, .lark-header input, .lark-header select, .lark-header textarea, .lark-header [role="button"], .lark-header [tabindex], .lark-header svg, .lark-header img,
    .feishu-header button, .feishu-header a, .feishu-header input, .feishu-header select, .feishu-header textarea, .feishu-header [role="button"], .feishu-header [tabindex], .feishu-header svg, .feishu-header img,
    .universe-header button, .universe-header a, .universe-header input, .universe-header select, .universe-header textarea, .universe-header [role="button"], .universe-header [tabindex], .universe-header svg, .universe-header img,
    [data-elem-id="header"] button, [data-elem-id="header"] a, [data-elem-id="header"] input, [data-elem-id="header"] select, [data-elem-id="header"] textarea, [data-elem-id="header"] [role="button"], [data-elem-id="header"] [tabindex], [data-elem-id="header"] svg, [data-elem-id="header"] img,
    button,
    a,
    input,
    textarea,
    select,
    option,
    [role="button"],
    [role="tab"],
    [role="menuitem"],
    [role="link"],
    [role="searchbox"],
    [role="combobox"],
    [tabindex]:not([tabindex="-1"]),
    [onclick],
    .semi-button,
    .ud__button,
    .universe-icon,
    .suite-avatar,
    .suite-icon,
    .lark-avatar,
    img,
    svg,
    video,
    canvas,
    .eden-no-drag {
      -webkit-app-region: no-drag !important;
    }
  `;

    const dragScript = `
    (function() {
      if (window.__edenDragInjected) return;
      window.__edenDragInjected = true;

      function applyTopDrag() {
        try {
          const selectors = [
            'header',
            '[role="banner"]',
            '.suite-header',
            '.suite-head-content',
            '.lark-header',
            '.feishu-header',
            '.lark-header-layout',
            '.universe-header',
            '[data-elem-id="header"]',
            '.top-nav',
            '.topbar',
            '.navbar'
          ];
          let matched = false;
          for (const sel of selectors) {
            const els = document.querySelectorAll(sel);
            els.forEach(el => {
              const rect = el.getBoundingClientRect();
              if (rect.top <= 20 && rect.height >= 24 && rect.height <= 100) {
                el.style.setProperty('-webkit-app-region', 'drag', 'important');
                el.classList.add('eden-drag-region');
                matched = true;
                el.querySelectorAll('button, a, input, select, textarea, [role="button"], [tabindex], svg, img, [onclick]').forEach(child => {
                  child.style.setProperty('-webkit-app-region', 'no-drag', 'important');
                  child.classList.add('eden-no-drag');
                });
              }
            });
          }

          if (!matched) {
            const candidates = document.querySelectorAll('body > div, body > header, body > section, #root > div, #app > div, [id*="layout"] > div');
            for (const el of candidates) {
              const rect = el.getBoundingClientRect();
              if (rect.top <= 10 && rect.height >= 28 && rect.height <= 80 && rect.width >= window.innerWidth * 0.5) {
                el.style.setProperty('-webkit-app-region', 'drag', 'important');
                el.classList.add('eden-drag-region');
                el.querySelectorAll('button, a, input, select, textarea, [role="button"], [tabindex], svg, img, [onclick]').forEach(child => {
                  child.style.setProperty('-webkit-app-region', 'no-drag', 'important');
                  child.classList.add('eden-no-drag');
                });
                break;
              }
            }
          }
        } catch (_) {}
      }

      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', applyTopDrag);
      } else {
        applyTopDrag();
      }
      window.addEventListener('load', applyTopDrag);

      try {
        let debounceTimer;
        const observer = new MutationObserver(() => {
          clearTimeout(debounceTimer);
          debounceTimer = setTimeout(applyTopDrag, 250);
        });
        if (document.body) {
          observer.observe(document.body, { childList: true, subtree: true });
        }
      } catch (_) {}
    })();
  `;

    const inject = async () => {
      try {
        await targetWebContents.insertCSS(dragCss);
      } catch (_) { }
      try {
        await targetWebContents.executeJavaScript(dragScript);
      } catch (_) { }
    };

    targetWebContents.on('dom-ready', inject);
    targetWebContents.on('did-finish-load', inject);
    targetWebContents.on('did-navigate', inject);
    targetWebContents.on('did-navigate-in-page', inject);
  }

  injectMiniProgramDrag = injectMiniProgramDragImpl;

  ipcMain.handle('desktop:open-mini-program', async (_e, { appId, url, title } = {}) => {
    if (!url) return { ok: false, error: 'url required' };
    try {
      const partition = webAgentPartitionFor(url, { agentId: appId });
      const mpSession = session.fromPartition(partition);
      configureChatbotSession(mpSession, partition);
      await seedPartitionFromImportedCookies(partition, mpSession, url);
      const win = new BrowserWindow({
        width: 1160,
        height: 800,
        minWidth: 480,
        minHeight: 580,
        backgroundColor: '#ffffff',
        title: title || '小程序',
        titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default',
        trafficLightPosition: { x: 14, y: 12 },
        webPreferences: {
          partition,
          nodeIntegration: false,
          contextIsolation: true,
          sandbox: false,
        },
      });
      win.webContents.setUserAgent(CHATBOT_UA);
      injectMiniProgramDrag(win.webContents);
      win.loadURL(url).catch((err) => console.warn('[Desktop] mini program window loadURL failed:', err && err.message));
      return { ok: true };
    } catch (err) {
      console.error('[Desktop] open-mini-program failed:', err && err.message ? err.message : err);
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('link-preview:attach', async (_e, { url, bounds }) => {
    if (!mainWindow || !isSafePreviewUrl(url)) return;
    const view = ensureLinkPreviewView();
    const attached = mainWindow.getBrowserViews().includes(view);
    if (!attached) mainWindow.addBrowserView(view);
    if (typeof mainWindow.setTopBrowserView === 'function') {
      try { mainWindow.setTopBrowserView(view); } catch (_) { }
    }
    if (bounds) {
      linkPreviewBounds = roundBounds(bounds);
      applyLinkPreviewViewport(view, linkPreviewBounds, { reloadOnModeChange: false });
      try { view.setBounds(linkPreviewBounds); } catch (_) { }
    }
    if (url && url !== linkPreviewUrl) {
      linkPreviewUrl = url;
      const previewSession = session.fromPartition('persist:link-preview-native');
      await prepareLinkPreviewSession(previewSession);
      if (!isCurrentLinkPreviewView(view) || linkPreviewUrl !== url) return;
      try {
        await lifestyleCookieSync.syncLifestyleCookiesForUrl(previewSession, url, view.webContents);
      } catch (err) {
        console.warn('[Desktop] syncLifestyleCookiesForUrl failed:', err && err.message ? err.message : err);
      }
      if (!isCurrentLinkPreviewView(view) || linkPreviewUrl !== url) return;
      view.webContents.loadURL(url).catch((err) => {
        if (!isCurrentLinkPreviewView(view) || linkPreviewUrl !== url) return;
        if (err && (err.code === 'ERR_ABORTED' || err.errno === -3)) return;
        emitLinkPreviewEvent('error', {
          url,
          errorDescription: err && err.message ? err.message : String(err),
        });
      });
    } else {
      emitLinkPreviewEvent('attached');
    }
  });

  ipcMain.on('link-preview:set-bounds', (_e, bounds) => {
    if (!linkPreviewView || !bounds) return;
    linkPreviewBounds = roundBounds(bounds);
    applyLinkPreviewViewport(linkPreviewView, linkPreviewBounds);
    try { linkPreviewView.setBounds(linkPreviewBounds); } catch (_) { }
  });

  ipcMain.on('link-preview:detach', () => {
    detachLinkPreviewView();
  });

  ipcMain.on('link-preview:go-back', () => {
    try {
      if (linkPreviewView && linkPreviewView.webContents.canGoBack()) linkPreviewView.webContents.goBack();
    } catch (_) { }
  });

  ipcMain.on('link-preview:go-forward', () => {
    try {
      if (linkPreviewView && linkPreviewView.webContents.canGoForward()) linkPreviewView.webContents.goForward();
    } catch (_) { }
  });

  ipcMain.on('link-preview:reload', async () => {
    try {
      if (linkPreviewView) {
        const currentUrl = linkPreviewView.webContents.getURL() || linkPreviewUrl;
        if (currentUrl) {
          const previewSession = session.fromPartition('persist:link-preview-native');
          await lifestyleCookieSync.syncLifestyleCookiesForUrl(previewSession, currentUrl, linkPreviewView.webContents).catch(() => { });
        }
        linkPreviewView.webContents.reload();
      }
    } catch (_) { }
  });

  ipcMain.handle('native-view:attach', async (_e, { url, bounds, meta }) => {
    const targetWindow = (_e && _e.sender ? BrowserWindow.fromWebContents(_e.sender) : null) || mainWindow;
    if (!targetWindow || targetWindow.isDestroyed()) return;
    if (meta) chatbotMeta = { agentId: meta.agentId || null, agentName: meta.agentName || null, avatar: meta.avatar || null };
    const nextPartition = webAgentPartitionFor(url, meta || chatbotMeta);
    if (chatbotView && chatbotPartition && chatbotPartition !== nextPartition) {
      captureStop();
      clearChatbotChildTabs();
      const prevWin = chatbotAttachedWindow || targetWindow;
      if (prevWin && !prevWin.isDestroyed()) {
        try { prevWin.removeBrowserView(chatbotView); } catch (_) { }
      }
      try { chatbotView.webContents.destroy(); } catch (_) { }
      chatbotView = null;
      chatbotUrl = null;
      chatbotPartition = null;
    }
    if (!chatbotView) {
      configureChatbotSession(session.fromPartition(nextPartition), nextPartition);
      chatbotPartition = nextPartition;
      chatbotView = new BrowserView({
        webPreferences: {
          partition: nextPartition,
          // contextIsolation:false 让 preload 的改动作用于页面主世界；nodeIntegration 保持 false 守住安全边界；
          // sandbox:false 确保 preload 能拿到 ipcRenderer 且真正 patch 页面 window.fetch（沙箱下会失效）
          contextIsolation: false,
          nodeIntegration: false,
          sandbox: false,
          preload: path.join(__dirname, 'chatbot_view_preload.js'),
        }
      });
      chatbotView.setBackgroundColor('#ffffff');
      chatbotView.webContents.setUserAgent(CHATBOT_UA);
      // 整体缩放让官网字号更紧凑（不碰站点 DOM，稳）。导航后 zoom 会被重置，故每次加载完重设。
      const applyZoom = () => { try { chatbotView.webContents.setZoomFactor(CHATBOT_ZOOM); } catch (_) { } };
      chatbotView.webContents.on('dom-ready', applyZoom);
      chatbotView.webContents.on('did-finish-load', () => {
        applyZoom();
        try {
          console.log('[Desktop] Native view loaded successfully:', chatbotView.webContents.getTitle(), chatbotView.webContents.getURL());
        } catch (_) { }
      });
      const rearmCapture = () => captureEnableOnCurrentPage('navigation');
      chatbotView.webContents.on('dom-ready', rearmCapture);
      chatbotView.webContents.on('did-finish-load', rearmCapture);
      chatbotView.webContents.on('page-title-updated', () => emitChatbotTabs());
      chatbotView.webContents.on('did-navigate', () => emitChatbotTabs());
      chatbotView.webContents.on('did-navigate-in-page', () => emitChatbotTabs());
      // 注：不再注入暴力「自适应隐藏顶栏」脚本。它用 MutationObserver 按物理特征 display:none，
      // 会误伤官网顶部工具条里的交互控件（如 claude.ai 侧栏开关），导致图标随页面重渲染忽隐忽现。
      // BrowserView 定位是「像真浏览器标签页」，让官网完整显示即可。若日后要精简头部，应针对具体站点做稳定 CSS，而非全局启发式。
      if (HIDE_SITE_HEADER) {
        const inject = () => chatbotView.webContents.executeJavaScript(HIDE_HEADER_CODE).catch(() => { });
        chatbotView.webContents.on('dom-ready', inject);
        chatbotView.webContents.on('did-stop-loading', inject);
      }
      chatbotView.webContents.on('before-input-event', (event, input) => {
        if (input.type === 'keyDown') {
          const isMac = process.platform === 'darwin';
          const isReload = (isMac && input.meta && !input.alt && input.key.toLowerCase() === 'r')
            || (!isMac && input.control && !input.alt && input.key.toLowerCase() === 'r')
            || input.key === 'F5';
          if (isReload) {
            event.preventDefault();
            chatbotView.webContents.reloadIgnoringCache();
          }
        }
      });
      // Google 登录使用同一个 web agent 分区里的干净窗口，登录态才能回到 Gemini 主页面。
      // 这个窗口不挂 Eden 的采集 preload，尽量接近 Codex 内置浏览器那种正常浏览器环境。
      chatbotView.webContents.setWindowOpenHandler(({ url: u }) => {
        if (pendingChatGPTShadowWindow && isChatGPTPageUrl(u)) {
          return {
            action: 'allow',
            overrideBrowserWindowOptions: {
              show: false,
              webPreferences: {
                contextIsolation: false,
                nodeIntegration: false,
                sandbox: false,
                backgroundThrottling: false,
                preload: path.join(__dirname, 'chatbot_view_preload.js'),
              },
            },
          };
        }
        if (shouldUseAuthWindow(u)) {
          openGoogleAuthWindow(u, chatbotPartition).catch((err) => console.warn('[Desktop] auth window failed:', err && err.message));
          return { action: 'deny' };
        }
        if (u === 'about:blank' || /^https?:\/\//i.test(u)) {
          return chatbotTabWindowResponse(u);
        }
        if (/^(mailto|tel):/i.test(u)) shell.openExternal(u);
        return { action: 'deny' };
      });
      chatbotView.webContents.on('did-create-window', (childWindow, details) => {
        if (!pendingChatGPTShadowWindow) return;
        const childUrl = details && details.url;
        if (childUrl && childUrl !== 'about:blank' && !isChatGPTPageUrl(childUrl)) return;
        const pending = pendingChatGPTShadowWindow;
        pendingChatGPTShadowWindow = null;
        try { childWindow.hide(); } catch (_) { }
        pending.resolve(childWindow);
      });
      chatbotView.webContents.on('will-navigate', (event, targetUrl) => {
        if (shouldUseAuthWindow(targetUrl)) {
          event.preventDefault();
          openGoogleAuthWindow(targetUrl, chatbotPartition).catch((err) => console.warn('[Desktop] auth window failed:', err && err.message));
        }
      });

      // ====== 右键菜单：选中网页 AI 里的文字 → 「收藏到 Eden」======
      // BrowserView 默认没有右键菜单。这里按选区/可编辑态构建原生菜单：
      // 收藏动作不在主进程直连后端（BrowserView 分区没有登录 token），
      // 而是把选区文本 + 当前 agent 归属发给主窗口 React，由其带 JWT 调 /api/favorites。
      chatbotView.webContents.on('context-menu', (_evt, params) => {
        const sel = (params.selectionText || '').trim();
        const onImage = params.mediaType === 'image' && params.srcURL;
        const template = [];
        // 收藏动作：在页面上下文抓「选区文本 + 选区/右键命中的图片(转 base64 快照)」，
        // 再发给主窗口 React 带 JWT 落库。抓取失败则退回纯文本，保证收藏不至于失败。
        const doFavorite = async () => {
          let payload = { text: sel, images: [] };
          try {
            payload = await chatbotView.webContents.executeJavaScript(
              buildCaptureCode(onImage ? params.srcURL : ''), true);
          } catch (e) {
            console.warn('[Desktop] favorite capture failed:', e && e.message);
          }
          if (mainWindow && !mainWindow.isDestroyed()) {
            mainWindow.webContents.send('web-ai:save-favorite', {
              content: (payload && payload.text) || sel,
              images: (payload && payload.images) || [],
              url: chatbotUrl,
              agentId: chatbotMeta.agentId,
              agentName: chatbotMeta.agentName,
              avatar: chatbotMeta.avatar,
            });
          }
        };
        if (sel || onImage) {
          template.push({ label: sel ? '收藏到 Eden' : '收藏图片到 Eden', click: doFavorite });
          template.push({ type: 'separator' });
          if (sel) template.push({ label: '复制', role: 'copy' });
          if (onImage) template.push({ label: '复制图片', role: 'copyImage' });
        }
        if (params.isEditable) {
          if (sel) template.push({ label: '剪切', role: 'cut' });
          template.push({ label: '粘贴', role: 'paste' });
          template.push({ label: '全选', role: 'selectAll' });
        }
        if (template.length) {
          Menu.buildFromTemplate(template).popup({ window: targetWindow });
        }
      });
    }
    if (bounds) chatbotViewBounds = roundBounds(bounds);
    const actualUrl = (() => {
      try { return chatbotView.webContents.getURL(); } catch (_) { return ''; }
    })();
    const mustResetFromAuth = actualUrl && shouldUseAuthWindow(actualUrl);
    const isMiniProgram = Boolean(meta && (meta.isMiniProgram || meta.appId));
    // 房间是频繁进出切换的，而这个视图在离开时只被摘下来、页面本身留在内存里。
    // 所以这里只该在「换了一个站点」时重新加载：以前比的是 origin+pathname，
    // 于是用户在站内逛到的深链接一回到房间就被判定为「目标不同」，直接被拽回落地页。
    const originOf = (raw) => {
      try {
        return new URL(raw).origin;
      } catch (_) {
        return String(raw || '');
      }
    };
    const isTargetDifferentSite = actualUrl && url && originOf(actualUrl) !== originOf(url);
    if (url && (url !== chatbotUrl || mustResetFromAuth || isTargetDifferentSite)) {
      if (chatbotUrl && url !== chatbotUrl) clearChatbotChildTabs();
      chatbotUrl = url;
      const agentSession = session.fromPartition(nextPartition);
      await seedPartitionFromImportedCookies(nextPartition, agentSession, url);
      lifestyleCookieSync.setupLifestyleCookieListener(agentSession);
      lifestyleCookieSync.syncLifestyleCookiesForUrl(agentSession, url, chatbotView.webContents).catch(() => { });
      chatbotView.webContents.loadURL(url).catch((err) => console.warn('[Desktop] chatbot view loadURL failed:', err && err.message));
    } else if (isMiniProgram || (meta && meta.reloadOnAttach)) {
      try {
        chatbotView.webContents.reloadIgnoringCache();
      } catch (err) {
        console.warn('[Desktop] mini-program reload on attach failed:', err && err.message);
      }
    } else {
      captureEnableOnCurrentPage('attach');
    }
    return showChatbotTab(activeChatbotTabId, targetWindow);
  });

  ipcMain.on('native-view:set-bounds', (_e, bounds) => {
    const targetWindow = (_e && _e.sender ? BrowserWindow.fromWebContents(_e.sender) : null) || chatbotAttachedWindow || mainWindow;
    if (targetWindow && targetWindow !== chatbotAttachedWindow) {
      chatbotAttachedWindow = targetWindow;
    }
    const activeView = getChatbotTabView(activeChatbotTabId);
    if (activeView && bounds) {
      chatbotViewBounds = roundBounds(bounds);
      if (targetWindow && !targetWindow.isDestroyed()) {
        const isVisible = bounds.x >= -5000 && bounds.y >= -5000 && bounds.width > 0 && bounds.height > 0;
        const attachedViews = typeof targetWindow.getBrowserViews === 'function' ? targetWindow.getBrowserViews() : [];
        if (isVisible && !attachedViews.includes(activeView)) {
          try {
            targetWindow.addBrowserView(activeView);
            if (typeof targetWindow.setTopBrowserView === 'function') {
              targetWindow.setTopBrowserView(activeView);
            }
          } catch (_) { }
        }
      }
      try { activeView.setBounds(chatbotViewBounds); } catch (_) { }
    }
  });

  ipcMain.handle('native-view:activate-tab', (_e, { tabId } = {}) => showChatbotTab(String(tabId || '')));

  ipcMain.handle('native-view:close-tab', (_e, { tabId } = {}) => closeChatbotTab(String(tabId || '')));

  ipcMain.on('native-view:reload', (_e, { ignoreCache = true } = {}) => {
    const activeView = getChatbotTabView(activeChatbotTabId);
    if (activeView && !activeView.webContents.isDestroyed()) {
      if (ignoreCache) {
        activeView.webContents.reloadIgnoringCache();
      } else {
        activeView.webContents.reload();
      }
    }
  });

  ipcMain.on('native-view:detach', () => {
    detachChatbotView();
  });

  // ---- 网页 AI「右键收藏」结果回执：弹系统通知（DOM toast 会被 BrowserView 挡住）----
  ipcMain.on('web-ai:notify', (_e, { ok, message }) => {
    try {
      if (Notification.isSupported()) {
        new Notification({ title: ok ? '已收藏到 Eden' : '收藏失败', body: message || '' }).show();
      }
    } catch (_) { }
  });

  // ---- 本地采集 IPC（用户主动触发）----
  ipcMain.handle('capture:start', (_e, { key }) => captureStart(key));
  ipcMain.handle('capture:stop', () => {
    const k = captureKey;
    captureStop();
    console.log('[Desktop] web capture STOPPED for key:', k);
    return { ok: true };
  });
  ipcMain.handle('capture:status', () => ({ enabled: !!captureKey, key: captureKey }));
  // Seed 采集读取：DOM 抓取的会话（新格式）
  ipcMain.handle('capture:get', (_e, { key }) => ({ conversations: domReadConversations(key), records: captureReadRecords(key) }));
  // 单场对话：供渲染进程把变化的那一场推给后端 Seed
  ipcMain.handle('capture:conversation', (_e, { key, convId }) => ({ conversation: domReadConversation(key, convId) }));
  // DOM 抓取采集：来自可见视图 → 存 Context；影子窗口的忽略（影子有自己的通道）
  // DOM 轮询快照：影子窗口(按 e.sender 反查是哪个房间) → 结算该房间的影子问答(跨传输通吃兜底，
  // 见 shadowOnDomData)；可见视图 → 正常存进用户的 Context 采集库。
  ipcMain.on('capture:dom', (e, conv) => {
    try {
      const found = findShadowSessionByWebContents(e.sender);
      if (found) { shadowOnDomData(conv || {}, found.session); return; }
      domCaptureStore(conv || {});
    } catch (_) { }
  });
  // 网络钩子：影子窗口(按 e.sender 反查是哪个房间) → 结算该房间的影子问答；可见视图 → 网络采集(首选，Context 混合存储)
  ipcMain.on('capture:page', (e, payload) => {
    try {
      const found = findShadowSessionByWebContents(e.sender);
      if (found) { shadowOnPageData(payload || {}, found.session); return; }
      captureHandleNetworkTurn(payload || {});
    } catch (_) { }
  });
  ipcMain.on('capture:net-state', (e, state) => {
    try {
      const found = findShadowSessionByWebContents(e.sender);
      if (found) shadowOnNetState(state || {}, found.session);
    } catch (_) { }
  });
  // 诊断：preload 是否成功安装 fetch 钩子
  ipcMain.on('capture:debug', (_e, d) => console.log('[Desktop] capture:debug', JSON.stringify(d)));
  // DOM 探针：dump 当前 web agent 页面的真实 data-testid + message 类名，用于对齐采集选择器
  ipcMain.handle('capture:probe-dom', () => {
    if (!chatbotView || chatbotView.webContents.isDestroyed()) return { error: '当前没有打开网页 AI' };
    const PROBE = `(function(){
      try{
        var out={ url: location.href, host: location.hostname, title: document.title };
        var tid={}; document.querySelectorAll('[data-testid]').forEach(function(el){var t=el.getAttribute('data-testid'); tid[t]=(tid[t]||0)+1;});
        out.testids = Object.keys(tid).map(function(k){return [k,tid[k]];}).sort(function(a,b){return b[1]-a[1];}).slice(0,40);
        var patt=/(message|chat|markdown|bubble|turn|answer|response|prose|md-|ds-|query|reply|conversation)/i;
        var samples=[], seen={};
        var all=document.querySelectorAll('div,article,section,main *');
        for(var i=0;i<all.length && samples.length<30;i++){
          var el=all[i];
          var cls=(el.className&&el.className.toString)?el.className.toString():'';
          if(!patt.test(cls)) continue;
          var key=cls.slice(0,50); if(seen[key]) continue; seen[key]=1;
          var txt=((el.innerText||'').trim()).slice(0,40);
          samples.push({tag:el.tagName.toLowerCase(), cls:cls.slice(0,100), testid:el.getAttribute('data-testid')||'', role:el.getAttribute('data-message-author-role')||el.getAttribute('role')||'', textLen:(el.innerText||'').trim().length, text:txt});
        }
        out.samples=samples;
        // 自定义标签(如 Gemini 的 user-query/model-response)
        var customTags={}; document.querySelectorAll('*').forEach(function(el){var t=el.tagName.toLowerCase(); if(t.indexOf('-')>0) customTags[t]=(customTags[t]||0)+1;});
        out.customTags = Object.keys(customTags).map(function(k){return [k,customTags[k]];}).sort(function(a,b){return b[1]-a[1];}).slice(0,20);
        return out;
      }catch(e){return {error:''+e.message};}
    })()`;
    return chatbotView.webContents.executeJavaScript(PROBE).catch((e) => ({ error: '' + (e && e.message) }));
  });
  // 陌生网页 AI 自动适配：优先读取本地 site_learnings/<host>/manifest.json 缓存，
  // 未命中再请后端 LLM 推断并持久化到本地小抄本目录，方便后续离线复用与查看。
  ipcMain.handle('webagent:learn-adapter', async (_e, { host, skeleton }) => {
    const store = getSiteLearningsStore();
    const localHit = store.loadForHost(host);
    if (localHit) return localHit;
    try {
      const resp = await fetch(backendUrl('/api/webagent/adapter/infer'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ host, skeleton }),
      });
      const data = await resp.json();
      if (data && data.ok && Array.isArray(data.selectors) && data.selectors.length) {
        try { store.saveForHost(host, data, skeleton); } catch (_) { }
      }
      return data;
    } catch (e) {
      return { ok: false, error: '' + (e && e.message) };
    }
  });
  ipcMain.handle('capture:list-learnings', () => ({ learnings: getSiteLearningsStore().listLearnings() }));
  // 影子 AI 桥：问一次网页 AI 并取回回答（M0，先在 devtools 里测）
  ipcMain.handle('shadow:ask', (_e, { roomId, site, text, deltaText }) => shadowAsk(roomId, site, text || '', deltaText || ''));
  ipcMain.handle('shadow:show-session', (_e, { roomId, site }) => {
    const s = shadowSessions.get(shadowSessionKey(roomId, site || 'claude'));
    if (!s || !s.win || s.win.isDestroyed()) return { ok: false, error: '当前没有活跃的影子会话窗口' };
    return { ok: showShadowWindowForUser(s, 'inspect') };
  });
  ipcMain.handle('shadow:hide-session', (_e, { roomId, site }) => {
    const s = shadowSessions.get(shadowSessionKey(roomId, site || 'claude'));
    if (!s || !s.win || s.win.isDestroyed()) return { ok: false };
    return { ok: hideShadowWindowForUser(s) };
  });
  ipcMain.handle('shadow:list-sessions', () => {
    const list = [];
    for (const [key, s] of shadowSessions.entries()) {
      const alive = !!(s.win && !s.win.isDestroyed());
      list.push({
        key,
        roomId: s.roomId,
        site: s.site,
        alive,
        visible: !!(alive && s.win.isVisible()),
        busy: !!s.busy,
        handoffActive: !!s.handoffActive,
        lastUsedAt: s.lastUsedAt || 0,
        url: (s.wc && !s.wc.isDestroyed()) ? s.wc.getURL() : '',
      });
    }
    return { sessions: list };
  });
  // 探针：dump 影子 Claude 的输入框/按钮真实结构，用于对齐选择器
  ipcMain.handle('shadow:probe', (_e, { roomId, text, site }) => shadowProbe(roomId, text || '你好', site));
  // Eden 房间被删除 → 关掉对应的隐藏 claude.ai 窗口，避免常驻内存泄漏（见 WebAgent.close_session）
  ipcMain.on('shadow:close-session', (_e, { roomId }) => {
    // A room can have more than one site's shadow session open (see shadowSessionKey) —
    // close every one of them, not just whichever happened to be stored under the bare
    // roomId back when sessions were keyed that way.
    for (const [key, s] of shadowSessions) {
      if (s.roomId !== roomId) continue;
      if (s.win && !s.win.isDestroyed()) {
        try { s.win.destroy(); } catch (_) { }
      }
      shadowSessions.delete(key);
      console.log('[Desktop] shadow session closed for room', roomId, 'site', s.site);
    }
    // A deleted AHub room must not be able to reopen its previous ChatGPT
    // thread when a future room happens to reuse the same room id.
    forgetShadowConversations(roomId);
  });
  ipcMain.handle('capture:clear', (_e, { key }) => {
    try { fs.unlinkSync(domCaptureFile(key)); } catch (_) { }
    try { fs.unlinkSync(captureFile(key)); } catch (_) { }
    return { ok: true };
  });
}

// 创建主应用窗口
function createMainWindow() {
  const mainPreloadPath = resolveMainPreloadPath();
  function getPrimaryCenteredBounds(size = LOGIN_WINDOW_SIZE) {
    const display = screen.getPrimaryDisplay();
    const area = display.workArea || display.bounds;
    const width = Math.round(Number(size.width) || LOGIN_WINDOW_SIZE.width);
    const height = Math.round(Number(size.height) || LOGIN_WINDOW_SIZE.height);
    return {
      width,
      height,
      x: Math.round(area.x + (area.width - width) / 2),
      y: Math.round(area.y + (area.height - height) / 2),
    };
  }

  const initialWindowBounds = isLoginWindowMode
    ? getPrimaryCenteredBounds(LOGIN_WINDOW_SIZE)
    : windowState;
  mainWindow = new BrowserWindow({
    width: initialWindowBounds.width,
    height: initialWindowBounds.height,
    x: initialWindowBounds.x,
    y: initialWindowBounds.y,
    useContentSize: true,
    resizable: !isLoginWindowMode,
    show: false, // 初始不显示，等待后端就绪
    backgroundColor: isLoginWindowMode ? '#ffffff' : '#0f172a',
    transparent: false,
    titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default', // macOS 完美融入红绿灯
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      webviewTag: true,
      backgroundThrottling: false, // 保证主窗口最小化或处于后台时，群聊同步与后台 AI 派发定时器不被系统降频冻结
      disableHtmlFullscreenWindowResize: true, // 防止网页视频/HTML全屏触发macOS原生Spaces桌面切换导致窗口动画撕裂卡死
      // 主窗口 preload：暴露 window.ahubNativeView，供前端驱动原生 BrowserView 内嵌网页
      preload: mainPreloadPath
    }
  });

  // 兜底：若页面使用 <webview partition="persist:...">，同样接入会话与 localStorage 迁移 preload
  mainWindow.webContents.on('will-attach-webview', (_event, webPreferences) => {
    try {
      const part = webPreferences && webPreferences.partition;
      if (part) {
        configureChatbotSession(session.fromPartition(part), part);
      }
    } catch (_) { }
  });

  // 绕过微信公众号与微信图片 CDN 防盗链 Referer 检测
  try {
    session.defaultSession.webRequest.onBeforeSendHeaders(
      { urls: ['*://*.qpic.cn/*', '*://*.weixin.qq.com/*'] },
      (details, callback) => {
        const headers = { ...(details.requestHeaders || {}) };
        delete headers['Referer'];
        delete headers['referer'];
        callback({ requestHeaders: headers });
      }
    );
  } catch (err) {
    console.warn('[Desktop] failed to register wechat image referer bypass:', err);
  }

  function getCenteredLoginWindowBounds(size = LOGIN_WINDOW_SIZE) {
    return getPrimaryCenteredBounds(size);
  }

  function applyLoginWindowBounds(size = LOGIN_WINDOW_SIZE) {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    mainWindow.setBounds(getCenteredLoginWindowBounds(size), false);
  }

  if (isLoginWindowMode) {
    applyLoginWindowBounds(LOGIN_WINDOW_SIZE);
    if (process.platform === 'darwin' && typeof mainWindow.setWindowButtonVisibility === 'function') {
      mainWindow.setWindowButtonVisibility(false);
    }
  }

  function applyMainWindowModeForPath(pathname, options = {}) {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    const isLoginPath = pathname === '/login' || pathname.endsWith('splash.html') || pathname.includes('splash.html');
    const requestedSize = options.size && Number.isFinite(options.size.width) && Number.isFinite(options.size.height)
      ? options.size
      : LOGIN_WINDOW_SIZE;

    isLoginWindowMode = isLoginPath;
    try {
      if (process.platform === 'darwin' && typeof mainWindow.setWindowButtonVisibility === 'function') {
        mainWindow.setWindowButtonVisibility(!isLoginPath);
      }
      if (isLoginPath) {
        mainWindow.setResizable(false);
        mainWindow.setBackgroundColor('#ffffff');
        applyLoginWindowBounds(requestedSize);
      } else {
        mainWindow.setResizable(true);
        mainWindow.setBackgroundColor('#0f172a');
        mainWindow.setContentSize(windowState.width, windowState.height);
        if (typeof windowState.x === 'number' && typeof windowState.y === 'number') {
          mainWindow.setPosition(windowState.x, windowState.y);
        } else {
          mainWindow.center();
        }
      }
    } catch (err) {
      console.warn('[Desktop] Failed to apply window mode:', err && err.message);
    }
  }

  function syncMainWindowModeToRendererRoute() {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    mainWindow.webContents.executeJavaScript('window.location.pathname', true)
      .then((pathname) => applyMainWindowModeForPath(pathname))
      .catch(() => { });
  }

  ipcMain.removeAllListeners('desktop:route-changed');
  ipcMain.on('desktop:route-changed', (event, payload = {}) => {
    if (!mainWindow || mainWindow.isDestroyed() || event.sender !== mainWindow.webContents) return;
    applyMainWindowModeForPath(String(payload.pathname || ''));
  });
  ipcMain.removeAllListeners('desktop:set-login-window-mode');
  ipcMain.on('desktop:set-login-window-mode', (event, payload = {}) => {
    if (!mainWindow || mainWindow.isDestroyed() || event.sender !== mainWindow.webContents) return;
    applyMainWindowModeForPath(payload.enabled ? '/login' : '/chatroom', { size: payload.size });
  });

  ipcMain.removeAllListeners('desktop:notify-message');
  ipcMain.on('desktop:notify-message', (_event, payload = {}) => {
    if (!Notification.isSupported()) return;
    const { title = 'Eden', body = '', sessionId } = payload;
    try {
      const notif = new Notification({
        title,
        body,
        silent: false,
      });

      notif.on('click', () => {
        if (mainWindow && !mainWindow.isDestroyed()) {
          if (mainWindow.isMinimized()) mainWindow.restore();
          mainWindow.show();
          mainWindow.focus();
          if (sessionId) {
            mainWindow.webContents.send('desktop:notification-clicked', { sessionId });
          }
        }
      });

      notif.show();

      if (process.platform === 'darwin' && app.dock && typeof app.dock.bounce === 'function') {
        app.dock.bounce('informational');
      }
    } catch (err) {
      console.warn('[Desktop] Failed to show system notification:', err);
    }
  });

  // 主窗口重载（devtools reload / 强制刷新）时清掉残留的 BrowserView，避免悬空覆盖；前端重新挂载会再 attach
  const dismissSplashAndShowMain = (reason = '') => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      console.log(`[Desktop] Closing splashWindow (${reason})`);
      splashWindow.close();
      splashWindow = null;
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (isLoginWindowMode) {
        applyLoginWindowBounds(LOGIN_WINDOW_SIZE);
      }
      if (!mainWindow.isVisible()) {
        console.log(`[Desktop] Showing mainWindow (${reason})`);
        mainWindow.show();
        if (isLoginWindowMode) {
          for (const delay of [0, 50, 150, 350]) {
            setTimeout(() => {
              if (isLoginWindowMode && mainWindow && !mainWindow.isDestroyed()) {
                applyLoginWindowBounds(LOGIN_WINDOW_SIZE);
              }
            }, delay);
          }
        }
        if (process.env.EDEN_OPEN_DEVTOOLS === '1' || process.env.AHUB_OPEN_DEVTOOLS === '1') {
          mainWindow.webContents.openDevTools();
        }
        mainWindow.focus();
      }
    }
  };

  mainWindow.once('ready-to-show', () => {
    dismissSplashAndShowMain('ready-to-show');
  });

  // 安全兜底：如果 3 秒后 Splash 仍未关闭，强制切换展示
  setTimeout(() => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      console.warn('[Desktop] Splash window safety timeout triggered, forcing transition');
      dismissSplashAndShowMain('safety-timeout');
    }
  }, 3000);

  mainWindow.webContents.on('did-start-loading', () => {
    detachChatbotView();
    detachLinkPreviewView();
  });
  mainWindow.webContents.on('did-finish-load', () => {
    syncMainWindowModeToRendererRoute();
    dismissSplashAndShowMain('did-finish-load');
  });
  mainWindow.webContents.on('did-fail-load', (event, errorCode, errorDescription, validatedURL) => {
    console.warn('[Desktop] mainWindow did-fail-load:', errorCode, errorDescription, validatedURL);
    if (devServerUrl && validatedURL && validatedURL.startsWith(devServerUrl)) {
      console.warn('[Desktop] Dev server unreachable, falling back to local backend build...');
      mainWindow.loadURL(backendUrl('/chatroom'));
      return;
    }
    dismissSplashAndShowMain('did-fail-load');
  });
  mainWindow.webContents.on('did-navigate-in-page', () => {
    syncMainWindowModeToRendererRoute();
  });

  // 记录窗口尺寸状态
  mainWindow.on('resize', () => {
    if (isLoginWindowMode) return;
    const bounds = mainWindow.getBounds();
    windowState.width = bounds.width;
    windowState.height = bounds.height;
  });

  mainWindow.on('move', () => {
    if (isLoginWindowMode) return;
    const bounds = mainWindow.getBounds();
    windowState.x = bounds.x;
    windowState.y = bounds.y;
  });

  // 强制清除 Session 物理缓存，根除 Electron 本地顽固 HTTP 缓存引发的静态资源过期卡死问题
  mainWindow.webContents.session.clearCache().catch(err => {
    console.warn('[Desktop] Failed to clear session cache:', err);
  });

  // 外部链接走系统默认浏览器，而不是在 Eden 内开新窗口/跳转。
  const isExternalHttp = (url) => {
    if (!/^https?:\/\//i.test(url)) return false;
    try {
      const targetUrl = new URL(url);
      const currentOrigin = new URL(frontendUrl()).origin;
      if (targetUrl.origin === currentOrigin) return false;
      // 放行同为本地 loopback 的小程序与内部页面
      if (['127.0.0.1', 'localhost', '::1'].includes(targetUrl.hostname)) {
        if (targetUrl.pathname.startsWith('/mp-runner/') || targetUrl.pathname.startsWith('/mp/')) {
          return false;
        }
      }
      return true;
    } catch {
      return false;
    }
  };

  // 1. target="_blank" / window.open 触发的新窗口：外链交给默认浏览器，拒绝在 App 内开窗
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isExternalHttp(url)) {
      shell.openExternal(url);
      return { action: 'deny' };
    }
    // 拦截内部协议（如 eden://）、空白页及非 HTTP/HTTPS 协议，防止创建无效的空白 BrowserWindow
    if (!url || url === 'about:blank' || url.startsWith('eden://') || !/^https?:\/\//i.test(url)) {
      return { action: 'deny' };
    }
    return {
      action: 'allow',
      overrideBrowserWindowOptions: {
        width: 1080,
        height: 760,
        minWidth: 420,
        minHeight: 560,
        backgroundColor: '#00000000',
        titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default',
        trafficLightPosition: { x: 12, y: 10 },
        webPreferences: {
          nodeIntegration: false,
          contextIsolation: true,
          webviewTag: true,
          preload: mainPreloadPath,
        },
      },
    };
  });

  mainWindow.webContents.on('did-create-window', (childWindow) => {
    if (childWindow && !childWindow.isDestroyed()) {
      injectMiniProgramDrag(childWindow.webContents);
    }
  });

  mainWindow.webContents.on('will-navigate', (e, url) => {
    if (isExternalHttp(url)) {
      e.preventDefault();
      shell.openExternal(url);
    }
  });

  const devServerUrl = !app.isPackaged ? process.env.EDEN_DEV_SERVER_URL : "";
  if (devServerUrl || isBackendReady) {
    const targetUrl = frontendUrl('/chatroom');
    console.log('[Desktop] mainWindow loading URL:', targetUrl);
    mainWindow.loadURL(targetUrl);
  } else {
    console.log('[Desktop] Loading local splash into mainWindow while backend is waking...');
    mainWindow.loadFile(path.join(__dirname, 'splash.html'));
  }

  mainWindow.on('closed', () => {
    detachChatbotView();
    detachLinkPreviewView();
    mainWindow = null;
  });

  // 创建一个极简且精致的菜单（支持复制粘贴、全屏等基本桌面操作）
  createApplicationMenu();
}

// 轮询检测 Python 服务是否完全就绪
let isBackendReady = false;

function isLocalBackendReachable(timeoutMs = 2000) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (ready) => {
      if (settled) return;
      settled = true;
      resolve(ready);
    };
    const req = http.get(backendUrl('/api/auth/system-identity'), (res) => {
      res.resume();
      finish(true);
    });
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      finish(false);
    });
    req.on('error', () => {
      // Fallback: test root
      const fallbackReq = http.get(backendUrl('/'), (res) => {
        res.resume();
        finish(true);
      });
      fallbackReq.setTimeout(timeoutMs, () => {
        fallbackReq.destroy();
        finish(false);
      });
      fallbackReq.on('error', () => finish(false));
    });
  });
}

function ensureCloudTunnelRunning() {
  if (tunnelProcess && !tunnelProcess.killed) return;
  const runtime = resolveBackendRuntime({
    isPackaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    existsSync: fs.existsSync,
  });
  if (!runtime || !runtime.ok) return;

  const env = {
    ...collectLoginShellModelEnv({ platform: process.platform, env: process.env }),
    PYTHONPATH: [ROOT_DIR, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
    ...process.env,
    PYTHONUNBUFFERED: '1',
    AHUB_PORT: backendPort.toString(),
  };

  const args = ['-m', 'ahub.cloud_tunnel'];
  console.log(`[Desktop] Spawning mobile reverse tunnel client with ${runtime.executable}...`);
  try {
    tunnelProcess = spawn(runtime.executable, args, {
      cwd: ROOT_DIR,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
    });

    tunnelProcess.stdout.on('data', (d) => {
      const msg = d.toString().trim();
      if (msg) console.log(`[CloudTunnel] ${msg}`);
    });
    tunnelProcess.stderr.on('data', (d) => {
      const msg = d.toString().trim();
      if (msg) console.warn(`[CloudTunnel err] ${msg}`);
    });

    tunnelProcess.on('exit', (code, sig) => {
      console.log(`[CloudTunnel] Process exited (code=${code}, sig=${sig}).`);
      tunnelProcess = null;
      if (isBackendReady && !isCleaningUp) {
        setTimeout(ensureCloudTunnelRunning, 3000);
      }
    });
  } catch (err) {
    console.error('[Desktop] Failed to start cloud tunnel:', err);
  }
}

async function startOrReuseBackend() {
  if (packagedAppMustOwnBackend(app.isPackaged)) {
    try {
      backendPort = await allocateLoopbackPort();
      console.log(`[Desktop] Reserved dedicated backend port ${backendPort}.`);
    } catch (error) {
      reportBackendStartupFailure('无法分配本地后端端口。', error && error.message);
      return;
    }
    if (startPythonBackend()) {
      pollBackendAndLaunch();
    }
    return;
  }

  if (await isLocalBackendReachable()) {
    isBackendReady = true;
    console.log('[Desktop] Reusing an already reachable local backend.');
    ensureCloudTunnelRunning();
    if (!mainWindow || mainWindow.isDestroyed()) {
      createMainWindow();
    } else {
      mainWindow.webContents.send('desktop:backend-ready', { port: backendPort });
      try {
        const currentUrl = mainWindow.webContents.getURL();
        if (!currentUrl || currentUrl.includes('splash.html')) {
          mainWindow.loadURL(frontendUrl('/chatroom'));
        }
      } catch (_) { }
    }
    // 幂等：内部有 presented 标志 + prefs 判定，两个分支都走到也只会提示一次。
    if (updateChecker) void updateChecker.presentIfUpdateAvailable();
    return;
  }
  if (startPythonBackend()) {
    pollBackendAndLaunch();
  }
}

function pollBackendAndLaunch(retryCount = 0) {
  if (isBackendReady || backendStartFailed) return;

  const maxRetries = 600; // 600 * 200ms = 120 秒最大启动等待时间

  if (retryCount >= maxRetries) {
    if (isBackendReady || backendStartFailed) return;
    console.error('[Desktop] Failed to connect to Python backend. Timeout.');
    const errorScript = `
      if (document.getElementById('status-text')) {
        document.getElementById('status-text').innerHTML = '<span style="color: #ef4444;">启动超时，请退出并重试！</span>';
      }
      if (document.getElementById('spinner')) {
        document.getElementById('spinner').style.borderTopColor = '#ef4444';
      }
    `;
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.webContents.executeJavaScript(errorScript).catch(() => { });
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      try {
        if ((mainWindow.webContents.getURL() || '').includes('splash.html')) {
          mainWindow.webContents.executeJavaScript(errorScript).catch(() => { });
        }
      } catch (_) { }
    }
    return;
  }

  const req = http.get(backendUrl(), (res) => {
    if (isBackendReady || backendStartFailed) return;
    isBackendReady = true; // 锁定状态

    console.log(`[Desktop] Connected to Python backend! (Status: ${res.statusCode})`);
    ensureCloudTunnelRunning();
    if (!mainWindow || mainWindow.isDestroyed()) {
      createMainWindow();
    } else {
      mainWindow.webContents.send('desktop:backend-ready', { port: backendPort });
      try {
        const currentUrl = mainWindow.webContents.getURL();
        if (!currentUrl || currentUrl.includes('splash.html')) {
          mainWindow.loadURL(frontendUrl('/chatroom'));
        }
      } catch (_) { }
    }
    // 此刻窗口已经离开 splash，再提示；`isBackendReady` 置真正是 createMainWindow
    // 在 /chatroom 与 splash.html 之间二选一的依据。
    if (updateChecker) void updateChecker.presentIfUpdateAvailable();
  });

  req.on('error', (err) => {
    if (isBackendReady || backendStartFailed) return;
    // 后端还未起来，继续轮询（前 2 秒高频 50ms，减少唤醒延迟）
    setTimeout(() => {
      pollBackendAndLaunch(retryCount + 1);
    }, retryCount < 40 ? 50 : 200);
  });

  req.end();
}

// ---------------------------------------------------------------------------
// 更新提示：拉版本清单，有新版就通知用户去下载
// ---------------------------------------------------------------------------

// 有意偏离 desktop:notify-message 那套样板的两点：
//  - 不调用 app.dock.bounce：那个惯用法表达「有时效的新消息」，更新提示不急，
//    而且它触发时 Dock 正在为启动做动画。
//  - 点击只开浏览器，不先 restore/focus 主窗口：浏览器马上要抢焦点。
function showUpdateAvailableNotification(decision) {
  if (!Notification.isSupported()) return;
  try {
    const version = (decision && decision.version) || '';
    const notes = updateChecker ? updateChecker.noteText() : '';
    const notif = new Notification({
      title: 'Eden 有新版本',
      body: notes ? `v${version} 已发布：${notes}` : `v${version} 已发布，点击前往下载。`,
      silent: false,
    });

    notif.on('click', () => {
      const url = updateChecker ? updateChecker.downloadUrl() : '';
      if (!url) return;
      shell.openExternal(url).catch((err) => {
        console.warn('[UpdateCheck] Failed to open download page:', err && err.message);
      });
    });

    notif.show();
  } catch (err) {
    console.warn('[UpdateCheck] Failed to show update notification:', err);
  }
}

// 立即发起抓取，但绝不在启动路径上 await：几百毫秒的网络往返完全藏在后端启动后面。
function getDesktopUpdateSnapshot() {
  return {
    hasUpdate: Boolean(updateChecker && updateChecker.hasUpdate()),
    currentVersion: app.getVersion(),
    version: updateChecker ? updateChecker.updateVersion() : null,
    downloadUrl: updateChecker ? updateChecker.downloadUrl() : '',
    notes: updateChecker ? updateChecker.noteText() : '',
  };
}

let updateIpcRegistered = false;
function registerDesktopUpdateIpc() {
  if (updateIpcRegistered) return;
  updateIpcRegistered = true;
  ipcMain.handle('desktop:get-update-info', async () => getDesktopUpdateSnapshot());
  ipcMain.handle('desktop:open-update-download', async () => {
    const snapshot = getDesktopUpdateSnapshot();
    if (!snapshot.downloadUrl) {
      return { ok: false, error: 'missing_download_url' };
    }
    try {
      await shell.openExternal(snapshot.downloadUrl);
      return { ok: true, url: snapshot.downloadUrl };
    } catch (err) {
      return { ok: false, error: err && err.message ? err.message : 'open_failed' };
    }
  });
}

function startUpdateCheck() {
  registerDesktopUpdateIpc();
  try {
    updateChecker = createUpdateChecker({
      request: (url, callback) => http.get(url, callback),
      feed: resolveDesktopUpdateFeed({ isPackaged: app.isPackaged, env: process.env }),
      currentVersion: app.getVersion(),
      prefsPath: path.join(app.getPath('userData'), UPDATE_PREFS_FILENAME),
      log: console,
      notify: showUpdateAvailableNotification,
    });
  } catch (err) {
    // 更新检查坏掉不能影响启动，退化成「没有更新」。
    console.warn('[UpdateCheck] Failed to start update check:', err);
    return;
  }

  // 菜单在这之前就建好了（setGlobalSelectionMode / createMainWindow 各建一次），
  // 那时决策还不存在。决策落地后重建一次，让「下载新版本」那一项出现。
  void updateChecker.result.then(() => {
    try {
      createApplicationMenu();
    } catch (err) {
      console.warn('[UpdateCheck] Failed to rebuild application menu:', err && err.message);
    }
    const snapshot = getDesktopUpdateSnapshot();
    if (snapshot.hasUpdate && mainWindow && !mainWindow.isDestroyed()) {
      try {
        mainWindow.webContents.send('desktop:update-available', snapshot);
      } catch (err) {
        console.warn('[UpdateCheck] Failed to notify renderer:', err && err.message);
      }
    }
  });
}

// 构建精致的原生应用菜单
function createApplicationMenu() {
  const template = [
    {
      label: 'Eden',
      submenu: [
        { label: '关于 Eden', role: 'about' },
        {
          // 系统通知会被吞（勿扰模式、用户关掉了 Eden 的通知），菜单是兜底入口。
          // 决策落地前 updateChecker 为 null，此项 disabled 而非缺失，位置稳定。
          label: updateChecker && updateChecker.hasUpdate()
            ? `下载新版本 v${updateChecker.updateVersion()}…`
            : '下载新版本…',
          enabled: Boolean(updateChecker && updateChecker.hasUpdate()),
          click: () => {
            const url = updateChecker ? updateChecker.downloadUrl() : '';
            if (!url) return;
            shell.openExternal(url).catch((err) => {
              console.warn('[UpdateCheck] Failed to open download page:', err && err.message);
            });
          },
        },
        { type: 'separator' },
        { label: '服务', role: 'services' },
        { type: 'separator' },
        { label: '隐藏 Eden', role: 'hide' },
        { label: '隐藏其他', role: 'hideOthers' },
        { label: '显示全部', role: 'unhide' },
        { type: 'separator' },
        {
          label: '全局划选工具栏',
          submenu: [
            {
              label: '仅 Eden 内使用',
              type: 'radio',
              checked: globalSelectionMode === 'in-app',
              click: () => setGlobalSelectionMode('in-app'),
            },
            {
              label: '全局开启',
              type: 'radio',
              checked: globalSelectionMode === 'global',
              click: () => setGlobalSelectionMode('global'),
            },
            {
              label: '全局禁用',
              type: 'radio',
              checked: globalSelectionMode === 'disabled',
              click: () => setGlobalSelectionMode('disabled'),
            },
            { type: 'separator' },
            { label: '选中文字自动弹出（快捷键 Command+Shift+E）', enabled: false },
          ],
        },
        { type: 'separator' },
        { label: '退出 Eden', role: 'quit' }
      ]
    },
    {
      label: '编辑',
      submenu: [
        { label: '撤销', role: 'undo' },
        { label: '重做', role: 'redo' },
        { type: 'separator' },
        { label: '剪切', role: 'cut' },
        { label: '复制', role: 'copy' },
        { label: '粘贴', role: 'paste' },
        { label: '全选', role: 'selectAll' }
      ]
    },
    {
      label: '视图',
      submenu: [
        { label: '重新加载', role: 'reload' },
        { label: '强制重新加载', role: 'forceReload' },
        { label: '开发者工具', role: 'toggleDevTools' },
        { type: 'separator' },
        { label: '实际大小', role: 'resetZoom' },
        { label: '放大', role: 'zoomIn' },
        { label: '缩小', role: 'zoomOut' },
        { type: 'separator' },
        { label: '全屏切换', role: 'togglefullscreen' }
      ]
    },
    {
      label: '窗口',
      submenu: [
        { label: '最小化', role: 'minimize' },
        { label: '缩放', role: 'zoom' },
        { type: 'separator' },
        { label: '前置全部窗口', role: 'front' }
      ]
    }
  ];

  const menu = Menu.buildFromTemplate(template);
  Menu.setApplicationMenu(menu);
}

// GUI applications must not source the user's shell profile. Profiles can
// execute arbitrary commands and make desktop startup depend on stale tooling.
function fixMacPath() {
  if (process.platform !== 'darwin') return;
  process.env.PATH = buildDesktopPath(process.env.PATH);
  console.log('[Desktop] Applied controlled macOS PATH.');
}

// 应用生命周期控制
app.commandLine.appendSwitch('disable-blink-features', 'AutomationControlled');

// 单实例锁：防止崩溃/强杀后残留进程与新启动的进程并发读写同一份
// 旧版 persist:chatbot 登录态存储仍做兼容配置；新版 Web Agent 会按站点使用 persist:webagent-*。
const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    // 用户想再开一个时，把已存在的窗口拉到前台，而不是真开第二份实例
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    // 0. 优先修复 macOS 双击启动环境变量丢失 Bug
    fixMacPath();

    // 0.5. 统一净化 chatbot 专用分区的 User-Agent，解决 Cloudflare Turnstile 验证拦截问题
    const chatbotSession = session.fromPartition(LEGACY_CHATBOT_PARTITION);
    configureChatbotSession(chatbotSession, LEGACY_CHATBOT_PARTITION);
    bootstrapGoogleCookieSharing()
      .catch((err) => console.warn('[Desktop] google cookie sharing bootstrap failed:', err && err.message));

    // 0.6. 注册原生内嵌网页视图（BrowserView）的 IPC 控制通道
    registerNativeViewIPC();
    registerGlobalSelectionShortcut();
    syncGlobalSelectionWatcher();

    // 1. 直接创建统一主窗口（单窗口启动体验，直达浅色登录卡片）
    createMainWindow();

    // 2. Reuse a healthy local backend when present; otherwise launch and own one.
    void startOrReuseBackend();

    // 3. 版本检查与后端启动并行；结果只在 UI 就绪后才用。
    startUpdateCheck();

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        createMainWindow();
      } else if (mainWindow && !mainWindow.isDestroyed()) {
        if (mainWindow.isMinimized()) mainWindow.restore();
        mainWindow.show();
        mainWindow.focus();
      }
    });
  });
}

// 退出时彻底强力杀灭所有的 Python 进程树，防止残留
let isCleaningUp = false;
let cleanupComplete = false;

function runProcessCleanupCommand(command, args) {
  try {
    execFileSync(command, args, { stdio: 'ignore' });
    return true;
  } catch (err) {
    // Missing children or an already-stopped process is fine during app quit.
    if (err && err.code !== 1) {
      console.warn(`[Desktop] Process cleanup command failed: ${command}`, err.message || err);
    }
    return false;
  }
}

function stopProcessTree(pid) {
  const pidArg = String(pid || '');
  if (!/^\d+$/.test(pidArg)) return false;

  // macOS GUI apps have a tiny PATH, so use absolute system tool paths here.
  runProcessCleanupCommand('/usr/bin/pkill', ['-TERM', '-P', pidArg]);
  runProcessCleanupCommand('/bin/kill', ['-TERM', pidArg]);
  runProcessCleanupCommand('/usr/bin/pkill', ['-KILL', '-P', pidArg]);
  return runProcessCleanupCommand('/bin/kill', ['-KILL', pidArg]);
}

function closeAllAppWindows() {
  for (const win of BrowserWindow.getAllWindows()) {
    try {
      if (!win || win.isDestroyed()) continue;
      try { win.webContents.closeDevTools(); } catch (_) { }
      win.hide();
      win.destroy();
    } catch (err) {
      console.warn('[Desktop] Window cleanup failed:', err && err.message ? err.message : err);
    }
  }
  mainWindow = null;
  splashWindow = null;
  googleAuthWindow = null;
}

function cleanupAndQuit() {
  if (isCleaningUp) {
    app.exit(0);
    return;
  }
  isCleaningUp = true;

  console.log('[Desktop] Cleaning up background processes...');
  retractBackendDescriptor();
  if (pyProcess && pyProcess.pid) {
    stopProcessTree(pyProcess.pid);
    console.log('[Desktop] Python backend cleanup attempted.');
    pyProcess = null;
  }
  if (tunnelProcess && tunnelProcess.pid) {
    stopProcessTree(tunnelProcess.pid);
    console.log('[Desktop] Cloud tunnel cleanup attempted.');
    tunnelProcess = null;
  }
  cleanupComplete = true;
  closeAllAppWindows();
  app.exit(0);
}

app.on('window-all-closed', () => {
  // 无论平台，关闭所有窗口时都彻底清理并退出程序，彻底根绝 macOS 进程残留导致 IndexedDB 锁死的 Bug
  cleanupAndQuit();
});

// 在 macOS 上，彻底 Quit 时触发清理
app.on('will-quit', (e) => {
  globalShortcut.unregister(GLOBAL_SELECTION_SHORTCUT);
  stopGlobalSelectionWatcher();
  // 如果还有后台进程没有杀，我们要挂起 quit，杀完再退
  if (!cleanupComplete && pyProcess && pyProcess.pid) {
    e.preventDefault();
    cleanupAndQuit();
  }
});
