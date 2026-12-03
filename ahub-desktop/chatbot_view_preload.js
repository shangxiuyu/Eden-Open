// BrowserView（被嵌官网）专用 preload：在第三方页面主世界里抹掉自动化指纹，降低风控验证码频率。
// 配合 webPreferences.contextIsolation:false，此处对 navigator 的改动才会作用于页面本身。
// 注意：nodeIntegration 仍为 false，页面拿不到 Node，安全边界保留。
try {
  // 1. 抹掉 navigator.webdriver（自动化客户端最经典的特征）
  Object.defineProperty(navigator, 'webdriver', { get: () => false });
} catch (e) { }

try {
  // 2. 补齐语言指纹，避免"空 languages"这类异常信号
  if (!navigator.languages || navigator.languages.length === 0) {
    Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
  }
} catch (e) { }

// ====== 页面级对话采集：包一层 window.fetch，tee 响应流发给主进程 ======
// 相比 CDP：不挂调试器 → 不惊动站点（Claude 交互组件不被降级）；页面自解码 UTF-8 → 无 CP1252 乱码。
// 仅当主进程置 window.__ahubCaptureOn=true（用户点了「开始采集」）时才 tee，否则零读取。
(function () {
  try {
    const { ipcRenderer } = require('electron');
    if (window.__ahubCapturePatched) return;
    window.__ahubCapturePatched = true;
    window.__ahubCaptureOn = false;

    const CHAT_RE = /(ai_chat|chat|completion|conversation|messages?|generate|stream|prompt|dialog|talk|assistant|aigc)/i;
    const CHAT_CONTROL_PATH_RE = /\/(?:mark_conv_read|break_stream_msg|send_rate_limit|conversation_info|implicit_message_feedback|settings|create_pow_challenge|session_create|conversation\/create|promptSug|sidebar|prepare|finalize|feedback)\b/i;
    // 只测路径+query，不测整个 URL——很多站点域名本身就带「chat」（longcat.chat、chat.deepseek.com 等），
    // 测整串会把该域名下所有不相关接口（session-list/task-check 这类轮询/状态查询）都误判成"像对话"，
    // 通用解析器再从它们的 {"code":0,"message":"success"} 里瞎抠一个字段出来，脏数据混进对话记录。
    function pathAndQuery(u) {
      try {
        const parsed = new URL(u);
        return parsed.pathname + parsed.search;
      } catch (e) { return String(u || ''); }
    }
    function urlLooksLikeChat(u) {
      return CHAT_RE.test(pathAndQuery(u));
    }
    function urlIsChatCandidate(u) {
      const pq = pathAndQuery(u);
      return CHAT_RE.test(pq) && !CHAT_CONTROL_PATH_RE.test(pq);
    }

    let inFlightChatCount = 0;
    window.__ahubInFlightChatCount = 0;
    function emitNetState(url) {
      try {
        ipcRenderer.send('capture:net-state', {
          inFlight: inFlightChatCount > 0,
          count: inFlightChatCount,
          url: String(url || ''),
        });
      } catch (_) { }
    }
    function beginChatInFlight(url) {
      let ended = false;
      inFlightChatCount += 1;
      window.__ahubInFlightChatCount = inFlightChatCount;
      if (inFlightChatCount === 1) emitNetState(url);
      const safetyTimer = setTimeout(() => end(), 95000);
      function end() {
        if (ended) return;
        ended = true;
        clearTimeout(safetyTimer);
        inFlightChatCount = Math.max(0, inFlightChatCount - 1);
        window.__ahubInFlightChatCount = inFlightChatCount;
        if (inFlightChatCount === 0) emitNetState(url);
      }
      return end;
    }
    const origFetch = window.fetch;

    async function readAll(resp) {
      try {
        if (resp.body && resp.body.getReader) {
          const reader = resp.body.getReader();
          const dec = new TextDecoder('utf-8');
          let out = '';
          for (; ;) {
            const { done, value } = await reader.read();
            if (done) break;
            out += dec.decode(value, { stream: true });
          }
          out += dec.decode();
          return out;
        }
        return await resp.text();
      } catch (e) { return ''; }
    }

    async function extractFetchRequestBody(input, init) {
      try {
        const body = init && init.body !== undefined ? init.body : undefined;
        if (typeof body === 'string') return body;
        if (body instanceof URLSearchParams) return body.toString();
        if (body && ArrayBuffer.isView(body)) {
          return new TextDecoder('utf-8').decode(body);
        }
        if (body instanceof ArrayBuffer) {
          return new TextDecoder('utf-8').decode(new Uint8Array(body));
        }
        if (typeof Request !== 'undefined' && input instanceof Request && input.body) {
          return await input.clone().text().catch(() => '');
        }
      } catch (_) {}
      return '';
    }

    function extractSyncBody(body) {
      try {
        if (typeof body === 'string') return body;
        if (body instanceof URLSearchParams) return body.toString();
        if (body && ArrayBuffer.isView(body)) return new TextDecoder('utf-8').decode(body);
        if (body instanceof ArrayBuffer) return new TextDecoder('utf-8').decode(new Uint8Array(body));
      } catch (_) {}
      return '';
    }

    window.fetch = function (input, init) {
      let clonedReq = null;
      try {
        if (window.__ahubCaptureOn && typeof Request !== 'undefined' && input instanceof Request && (!init || init.body === undefined) && input.body) {
          clonedReq = input.clone();
        }
      } catch (_) {}
      let endInFlight = null;
      let fetchUrl = '';
      let isPostCapture = false;
      try {
        if (window.__ahubCaptureOn) {
          fetchUrl = typeof input === 'string' ? input : (input && input.url) || '';
          try { fetchUrl = new URL(fetchUrl, location.href).href; } catch (e) { }
          const method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
          if (method === 'POST') {
            isPostCapture = true;
            if (urlIsChatCandidate(fetchUrl)) endInFlight = beginChatInFlight(fetchUrl);
          }
        }
      } catch (e) { }
      const p = origFetch.apply(this, arguments);
      try {
        if (isPostCapture && window.__ahubCaptureOn) {
          const reqBodyPromise = extractFetchRequestBody(clonedReq || input, init);
          p.then((resp) => {
            try {
              const ct = (resp.headers && resp.headers.get && resp.headers.get('content-type')) || '';
              // 放宽：URL 像对话，或响应是流式(event-stream)——后者是各家「对话补全」的强信号，
              // 能捕获 URL 不含关键词的私有端点（豆包/元宝/千问/Gemini 等）。
              const isStream = /event-stream/i.test(ct);
              const pq = pathAndQuery(fetchUrl);
              const qualifies = urlIsChatCandidate(fetchUrl) || (isStream && !CHAT_CONTROL_PATH_RE.test(pq));
              if (!qualifies) {
                if (endInFlight) endInFlight();
                return;
              }
              if (!endInFlight && isStream) endInFlight = beginChatInFlight(fetchUrl);
              Promise.all([reqBodyPromise, readAll(resp.clone())]).then(([reqBody, text]) => {
                ipcRenderer.send('capture:page', { url: fetchUrl, method: 'POST', requestBody: reqBody || '', responseText: text, contentType: ct });
              }).catch(() => { }).finally(() => {
                if (endInFlight) endInFlight();
              });
            } catch (e) {
              if (endInFlight) endInFlight();
            }
          }).catch(() => {
            if (endInFlight) endInFlight();
          });
        } else if (endInFlight) {
          endInFlight();
        }
      } catch (e) {
        if (endInFlight) endInFlight();
      }
      return p;
    };
    // 让 fetch.toString() 仍像原生，降低被检测概率
    try { window.fetch.toString = () => origFetch.toString(); } catch (e) { }

    // ---- 同时 hook XMLHttpRequest ----
    // 很多站点（尤其 gRPC-web / 国产站：元宝/千问/豆包/Kimi）用 XHR 而非 fetch 发对话请求，只 hook fetch 会全漏。
    try {
      const XHR = window.XMLHttpRequest;
      if (XHR && !XHR.__ahubHooked) {
        const _open = XHR.prototype.open;
        const _send = XHR.prototype.send;
        XHR.prototype.open = function (method, url) {
          try {
            this.__ahub = { method: String(method || 'GET').toUpperCase(), url: '' };
            try { this.__ahub.url = new URL(url, location.href).href; } catch (e) { this.__ahub.url = String(url || ''); }
          } catch (e) { }
          return _open.apply(this, arguments);
        };
        XHR.prototype.send = function (body) {
          try {
            const meta = this.__ahub;
            if (meta && window.__ahubCaptureOn && meta.method === 'POST') {
              const reqBody = extractSyncBody(body);
              const endInFlight = urlIsChatCandidate(meta.url) ? beginChatInFlight(meta.url) : null;
              this.addEventListener('loadend', function () {
                try {
                  const ct = (this.getResponseHeader && this.getResponseHeader('content-type')) || '';
                  const pq = pathAndQuery(meta.url);
                  if (urlIsChatCandidate(meta.url) || (/event-stream/i.test(ct) && !CHAT_CONTROL_PATH_RE.test(pq))) {
                    let text = '';
                    try { text = this.responseText || ''; } catch (e) { text = ''; } // 二进制 responseType 会抛，忽略
                    if (text) {
                      ipcRenderer.send('capture:page', { url: meta.url, method: meta.method, requestBody: reqBody, responseText: text, contentType: ct });
                    }
                  }
                } catch (e) { } finally {
                  if (endInFlight) endInFlight();
                }
              });
            }
          } catch (e) { }
          return _send.apply(this, arguments);
        };
        XHR.__ahubHooked = true;
      }
    } catch (e) { }

    // ---- DOM 抓取采集循环（主路线，跨传输通吃）----
    // 每 2s 用站点 adapter 读渲染出的完整对话；内容或生成态有变化才发。数据仅在 __ahubCaptureOn 时上报。
    try {
      const domc = require('./dom_collect');
      let lastSig = '';
      let learnRequested = false;
      setInterval(function () {
        try {
          if (!window.__ahubCaptureOn) return;
          // 陌生站点（无内置适配器）：后台问一次 LLM 学出选择器规则，按域名缓存，只请求一次。
          // 不等它回来——这一轮先用零知识通用启发式兜底，学到的规则会在之后的轮询里生效。
          if (!learnRequested && !domc.pickAdapter()) {
            learnRequested = true;
            try {
              const skeleton = domc.buildSkeleton();
              ipcRenderer.invoke('webagent:learn-adapter', { host: location.hostname, skeleton: skeleton })
                .then(function (res) {
                  if (res && res.ok && res.selectors && res.selectors.length) {
                    domc.setLearnedAdapter(res);
                  }
                  try { ipcRenderer.send('capture:debug', { event: 'webagent-adapter-learn-result', host: location.hostname, ok: !!(res && res.ok), cached: !!(res && res.cached) }); } catch (_) { }
                }).catch(function () { });
            } catch (_) { }
          }
          const conv = domc.collect();
          if (!conv || !conv.messages || conv.messages.length === 0) return;
          const sig = JSON.stringify({ m: conv.messages, g: !!conv.generating });
          if (sig === lastSig) return;
          lastSig = sig;
          ipcRenderer.send('capture:dom', conv);
        } catch (e) { }
      }, 2000);
      try { ipcRenderer.send('capture:debug', { event: 'dom-collector-armed', adapter: (domc.pickAdapter() || {}).name || null }); } catch (e) { }
    } catch (e) {
      try { ipcRenderer.send('capture:debug', { event: 'dom-collector-error', msg: '' + (e && e.message) }); } catch (_) { }
    }

    try { ipcRenderer.send('capture:debug', { event: 'installed', fetchType: typeof window.fetch, xhr: true }); } catch (e) { }
  } catch (e) {
    try { require('electron').ipcRenderer.send('capture:debug', { event: 'install-error', msg: '' + (e && e.message) }); } catch (_) { }
  }
})();
