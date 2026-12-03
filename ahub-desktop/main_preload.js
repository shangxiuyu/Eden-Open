// 主窗口 preload：把"原生内嵌网页视图(BrowserView)"的控制能力安全暴露给 React 渲染进程。
// 这个 preload 运行在主窗口（Eden 前端）里，仅作为 React → 主进程 的 IPC 桥，
// 用于让前端告诉主进程「在这块矩形里渲染哪个 URL / 改位置 / 移除」。
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('ahubNativeView', {
  // 创建/复用一个 BrowserView，加载 url，并定位到 bounds（CSS 像素，相对窗口内容区左上角）
  // meta（可选）：{ agentId, agentName, avatar }，供 BrowserView 右键「收藏到 Eden」标注来源
  attach: (url, bounds, meta) => ipcRenderer.invoke('native-view:attach', { url, bounds, meta }),
  // 仅更新位置/大小（窗口缩放、侧栏收起、布局变化时高频调用）
  setBounds: (bounds) => ipcRenderer.send('native-view:set-bounds', bounds),
  activateTab: (tabId) => ipcRenderer.invoke('native-view:activate-tab', { tabId }),
  closeTab: (tabId) => ipcRenderer.invoke('native-view:close-tab', { tabId }),
  reload: (ignoreCache = true) => ipcRenderer.send('native-view:reload', { ignoreCache }),
  onTabsChanged: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('native-view:tabs', h);
    return () => ipcRenderer.removeListener('native-view:tabs', h);
  },
  // 从窗口移除该视图（离开 web agent / 组件卸载时）
  detach: () => ipcRenderer.send('native-view:detach'),
});

contextBridge.exposeInMainWorld('ahubLinkPreview', {
  attach: (url, bounds) => ipcRenderer.invoke('link-preview:attach', { url, bounds }),
  setBounds: (bounds) => ipcRenderer.send('link-preview:set-bounds', bounds),
  detach: () => ipcRenderer.send('link-preview:detach'),
  goBack: () => ipcRenderer.send('link-preview:go-back'),
  goForward: () => ipcRenderer.send('link-preview:go-forward'),
  reload: () => ipcRenderer.send('link-preview:reload'),
  onEvent: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('link-preview:event', h);
    return () => ipcRenderer.removeListener('link-preview:event', h);
  },
});

contextBridge.exposeInMainWorld('ahubDesktop', {
  selectDirectory: (current) => ipcRenderer.invoke('native-dialog:select-directory', { current }),
  openExternal: (url) => ipcRenderer.invoke('desktop:open-external', { url }),
  setRoute: (pathname) => ipcRenderer.send('desktop:route-changed', { pathname }),
  setLoginWindowMode: (enabled, size) => ipcRenderer.send('desktop:set-login-window-mode', { enabled, size }),
  onGlobalSelectionFavorite: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('global-selection:favorite', h);
    return () => ipcRenderer.removeListener('global-selection:favorite', h);
  },
  notifyGlobalSelection: (ok, message) => ipcRenderer.send('global-selection:save-result', { ok, message }),
  getGlobalSelectionMode: () => ipcRenderer.invoke('global-selection:get-mode'),
  setGlobalSelectionMode: (mode) => ipcRenderer.invoke('global-selection:set-mode', { mode }),
  openAccessibilitySettings: () => ipcRenderer.invoke('desktop:open-accessibility-settings'),
  getGoogleAccountStatus: () => ipcRenderer.invoke('google-account:get-status'),
  connectGoogleAccount: () => ipcRenderer.invoke('google-account:connect'),
  disconnectGoogleAccount: () => ipcRenderer.invoke('google-account:disconnect'),
  listChromeProfiles: () => ipcRenderer.invoke('chrome-import:list-profiles'),
  importChromeProfile: (options) => ipcRenderer.invoke('chrome-import:import-profile', options),
  onGoogleAccountStatusChanged: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('google-account:status-changed', h);
    return () => ipcRenderer.removeListener('google-account:status-changed', h);
  },
  openMiniProgram: (appId, url, title) => ipcRenderer.invoke('desktop:open-mini-program', { appId, url, title }),
  notifyMessage: (payload) => ipcRenderer.send('desktop:notify-message', payload),
  onNotificationClick: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('desktop:notification-clicked', h);
    return () => ipcRenderer.removeListener('desktop:notification-clicked', h);
  },
  onBackendReady: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('desktop:backend-ready', h);
    return () => ipcRenderer.removeListener('desktop:backend-ready', h);
  },
  getUpdateInfo: () => ipcRenderer.invoke('desktop:get-update-info'),
  openUpdateDownload: () => ipcRenderer.invoke('desktop:open-update-download'),
  onUpdateAvailable: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('desktop:update-available', h);
    return () => ipcRenderer.removeListener('desktop:update-available', h);
  },
});

// ====== 最小可验证版：网页 AI 对话本地采集（用户主动授权、仅本地存储、不传服务器）======
// 采集当前 BrowserView 官网（如 claude.ai）里可见的会话文本，落到本地文件；前端可开关 + 查看。
contextBridge.exposeInMainWorld('ahubCapture', {
  // 开始采集：key 用于按 agent/站点分桶存储
  start: (key) => ipcRenderer.invoke('capture:start', { key }),
  // 停止采集
  stop: () => ipcRenderer.invoke('capture:stop'),
  // 查询是否正在采集
  status: () => ipcRenderer.invoke('capture:status'),
  // 拉取本地已采集的记录
  get: (key) => ipcRenderer.invoke('capture:get', { key }),
  // 拉取单场对话（含 aliases），供渲染进程把它推给后端 Seed
  getConversation: (key, convId) => ipcRenderer.invoke('capture:conversation', { key, convId }),
  // 清空某 key 的本地记录
  clear: (key) => ipcRenderer.invoke('capture:clear', { key }),
  // 订阅采集更新（主进程每存一次对话就推一次）
  onUpdate: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('capture:update', h);
    return () => ipcRenderer.removeListener('capture:update', h);
  },
  // DOM 探针：dump 当前网页 AI 的真实 testid/类名，用于对齐采集选择器
  probeDom: () => ipcRenderer.invoke('capture:probe-dom'),
  // 列出本地持久化沉淀的站点采集小抄本
  listLearnings: () => ipcRenderer.invoke('capture:list-learnings'),
});

// ====== 网页 AI 收藏：主进程在 BrowserView 右键「收藏到 Eden」时把选区推给渲染进程 ======
// 渲染进程（React）订阅后，用自身已鉴权的 fetch 调 /api/favorites 落库。
contextBridge.exposeInMainWorld('ahubWebAI', {
  onSaveFavorite: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('web-ai:save-favorite', h);
    return () => ipcRenderer.removeListener('web-ai:save-favorite', h);
  },
  // 收藏结果回执：因 BrowserView 盖在 DOM 之上，DOM toast 会被网页挡住，
  // 故让主进程弹系统级通知作为反馈。
  notify: (ok, message) => ipcRenderer.send('web-ai:notify', { ok, message }),
});

// ====== 影子 AI 桥：window.ahubShadow.ask(roomId, site, '...') 按房间隔离会话，site 决定去哪个网站（claude/deepseek/...）======
contextBridge.exposeInMainWorld('ahubShadow', {
  ask: (roomId, site, text, deltaText) => ipcRenderer.invoke('shadow:ask', { roomId, site, text, deltaText }),
  probe: (roomId, site, text) => ipcRenderer.invoke('shadow:probe', { roomId, site, text }),
  // 房间被删除时调用：关掉该房间对应的隐藏窗口，避免常驻内存泄漏
  closeSession: (roomId) => ipcRenderer.send('shadow:close-session', { roomId }),
  // 人机接管/查看：把指定影子窗口推到前台或收起，并查询当前活跃影子会话
  showSession: (roomId, site) => ipcRenderer.invoke('shadow:show-session', { roomId, site }),
  hideSession: (roomId, site) => ipcRenderer.invoke('shadow:hide-session', { roomId, site }),
  listSessions: () => ipcRenderer.invoke('shadow:list-sessions'),
  onStatus: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('shadow:status', h);
    return () => ipcRenderer.removeListener('shadow:status', h);
  },
  // 订阅采集更新（主进程每采到一条新快照就推一次）
  onUpdate: (cb) => {
    const h = (_e, payload) => { try { cb(payload); } catch (_) {} };
    ipcRenderer.on('capture:update', h);
    return () => ipcRenderer.removeListener('capture:update', h);
  },
});
