'use strict';

// 在目标站点页面脚本执行之前，将从 Chrome 迁移的同 origin localStorage 键值写入当前分区，
// 确保像 DeepSeek（依赖 localStorage.userToken）等 SPA 应用首次打开或刷新即可免登。
(function seedChromeLocalStorageBeforePageScripts() {
  try {
    const loc = window.location;
    if (!loc || (loc.protocol !== 'http:' && loc.protocol !== 'https:')) return;
    const origin = loc.origin;
    if (!origin || origin === 'null') return;

    const { ipcRenderer } = require('electron');
    const entries = ipcRenderer.sendSync('chrome-import:get-origin-local-storage', origin);
    if (!entries || typeof entries !== 'object') return;

    const storage = window.localStorage;
    if (!storage) return;

    // 优先写入短小关键字段（如 token/jwt），再写大体积缓存字段，避免触及局部配额上限时丢失凭证
    const pairs = Object.entries(entries)
      .filter(([k, v]) => typeof k === 'string' && typeof v === 'string')
      .sort((a, b) => a[1].length - b[1].length);

    let wrote = 0;
    for (const [key, value] of pairs) {
      try {
        storage.setItem(key, value);
        wrote += 1;
      } catch (_) {}
    }

    if (wrote > 0) {
      ipcRenderer.sendSync('chrome-import:ack-origin-local-storage', origin);
    }
  } catch (_) {}
})();
