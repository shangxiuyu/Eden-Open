'use strict';

/**
 * Shadow Web Agent runtime helpers for Eden Desktop.
 *
 * Keeps pure readiness probing, gate/captcha detection, human handoff flow,
 * streaming-aware DOM settlement, LRU session eviction, and CDP precision
 * input helpers cleanly separated from Electron window wiring in main.js so
 * they can be unit-tested independently.
 */

const SHADOW_DOM_SETTLE_IDLE_MS = 2600;
const SHADOW_DOM_SETTLE_GENERATING_MS = 6500;
const SHADOW_DOM_SETTLE_INFLIGHT_MS = 10000;
const DEFAULT_MAX_SHADOW_SESSIONS = 8;
const DEFAULT_IDLE_TTL_MS = 30 * 60 * 1000;

const AUTH_URL_RE = /(?:^|\/)(?:login|signin|sign-in|auth|oauth|sso|passport|accounts\.google\.com)(?:[/?#]|$)/i;
const CHALLENGE_TEXT_RE = /(verify you are human|just a moment\.\.\.|checking your browser|cf-challenge|turnstile|请完成(?:安全)?验证|滑块验证|点击验证|安全验证|人机验证)/i;
const LOGIN_PROMPT_RE = /(?:请先?登录|扫码登录|手机号登录|密码登录|sign\s*in\s*to\s*continue|log\s*in\s*to\s*continue|continue\s*with\s*google)/i;
const ORG_DISABLED_RE = /this organization has been disabled/i;

/**
 * Build an in-page probe script that inspects composer availability,
 * login/captcha gates, generation state, and last assistant text.
 */
function buildShadowPageProbeJs(site) {
  return `(function(siteName){
    try{
      function visible(el){
        if(!el || !el.getBoundingClientRect) return false;
        var s=getComputedStyle(el);
        if(s.display==='none'||s.visibility==='hidden'||parseFloat(s.opacity||'1')===0) return false;
        var r=el.getBoundingClientRect();
        return r.width>1 && r.height>1;
      }
      var url=String(location.href||'');
      var bodyText=((document.body && document.body.innerText)||'').slice(0, 4000);
      var composerSelectors=[
        '#prompt-textarea',
        'textarea',
        'div[contenteditable="true"]',
        '[role="textbox"][contenteditable="true"]',
        '[contenteditable="plaintext-only"]'
      ];
      if(siteName==='xiaohongshu'){
        composerSelectors=['textarea','div[contenteditable="true"]'];
      }
      var composers=[];
      for(var i=0;i<composerSelectors.length;i++){
        try{
          var found=document.querySelectorAll(composerSelectors[i]);
          for(var j=0;j<found.length;j++){
            if(visible(found[j])) composers.push(found[j]);
          }
        }catch(_){}
      }
      var hasComposer=composers.length>0;
      var hasChallenge=!!document.querySelector('iframe[src*="turnstile"],iframe[src*="challenges.cloudflare.com"],#challenge-form,.cf-turnstile')
        || ${CHALLENGE_TEXT_RE.toString()}.test(bodyText);
      var stopBtn=document.querySelector('button[aria-label*="Stop" i],button[data-testid*="stop" i],[aria-label*="停止生成"],[aria-label*="停止回答"]');
      var isGenerating=!!(stopBtn && visible(stopBtn));
      var lastAssistant='';
      var assistantNodes=document.querySelectorAll('[data-message-author-role="assistant"],[data-content-search-unit-key$=":assistant"],[data-chatgpt-search-unit-key$=":assistant"],[data-testid*="assistant"],.model-response-text,.ds-markdown');
      if(assistantNodes && assistantNodes.length){
        lastAssistant=(assistantNodes[assistantNodes.length-1].innerText||'').replace(/^(?:ChatGPT\s*说|ChatGPT\s*said)\s*[:：]\s*/i,'').trim().slice(0,240);
      }
      return {
        url:url,
        title:String(document.title||''),
        hasComposer:hasComposer,
        hasChallenge:hasChallenge,
        orgDisabled:${ORG_DISABLED_RE.toString()}.test(bodyText),
        hasLoginPrompt:${LOGIN_PROMPT_RE.toString()}.test(bodyText),
        isGenerating:isGenerating,
        lastAssistant:lastAssistant
      };
    }catch(e){
      return {url:'',title:'',hasComposer:false,hasChallenge:false,orgDisabled:false,hasLoginPrompt:false,isGenerating:false,lastAssistant:'',err:''+e.message};
    }
  })(${JSON.stringify(String(site || 'claude'))})`;
}

/**
 * Pure classifier converting a page probe result into a structured state.
 */
function classifyShadowPageState(probe) {
  if (!probe || typeof probe !== 'object') {
    return { status: 'loading', reason: 'no-probe' };
  }
  if (probe.orgDisabled) {
    return { status: 'gate', reason: 'org-disabled', recoverable: false };
  }
  if (probe.hasChallenge) {
    return { status: 'gate', reason: 'challenge', recoverable: true };
  }
  if (probe.hasComposer) {
    return { status: 'ready', reason: 'composer-visible' };
  }
  const url = String(probe.url || '');
  if (AUTH_URL_RE.test(url) || probe.hasLoginPrompt) {
    return { status: 'gate', reason: 'login', recoverable: true };
  }
  return { status: 'loading', reason: 'waiting-composer' };
}

/**
 * Probe a WebContents page state safely.
 */
async function probeShadowPageState(wc, site) {
  if (!wc || (typeof wc.isDestroyed === 'function' && wc.isDestroyed())) {
    return { probe: null, classified: { status: 'dead', reason: 'destroyed' } };
  }
  try {
    const probe = await wc.executeJavaScript(buildShadowPageProbeJs(site));
    return { probe, classified: classifyShadowPageState(probe) };
  } catch (err) {
    return {
      probe: null,
      classified: { status: 'loading', reason: 'eval-error', detail: String(err && err.message ? err.message : err) },
    };
  }
}

/**
 * Condition-based readiness waiter replacing fixed setTimeout(3000) / setTimeout(400).
 * Confirms transient gate states across two consecutive polls so brief redirects do not misfire.
 */
async function waitForShadowReady(wc, site, options = {}) {
  const timeoutMs = Math.max(200, Number(options.timeoutMs) || 10000);
  const intervalMs = Math.max(50, Number(options.intervalMs) || 150);
  const probeFn = options.probeFn || probeShadowPageState;
  const sleepFn = options.sleepFn || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const nowFn = options.nowFn || Date.now;

  const deadline = nowFn() + timeoutMs;
  let lastGateReason = null;
  let gateStreak = 0;
  let lastSnapshot = null;

  while (true) {
    const res = await probeFn(wc, site);
    lastSnapshot = res;
    const c = res && res.classified ? res.classified : { status: 'loading' };

    if (c.status === 'dead') return { status: 'dead', ...res };
    if (c.status === 'ready') return { status: 'ready', ...res };

    if (c.status === 'gate') {
      if (c.recoverable === false) {
        return { status: 'gate', reason: c.reason, recoverable: false, ...res };
      }
      if (lastGateReason === c.reason) {
        gateStreak += 1;
      } else {
        lastGateReason = c.reason;
        gateStreak = 1;
      }
      if (gateStreak >= 2) {
        return { status: 'gate', reason: c.reason, recoverable: true, ...res };
      }
    } else {
      lastGateReason = null;
      gateStreak = 0;
    }

    if (nowFn() >= deadline) {
      return { status: 'timeout', ...(lastSnapshot || {}) };
    }
    await sleepFn(intervalMs);
  }
}

/**
 * Interactive human handoff when a shadow page hits a login or captcha gate.
 * Brings the shadow window forward, waits for the user to restore composer readiness,
 * and hides the window again so the same session resumes seamlessly.
 */
async function handoffShadowForHuman(session, gateReason, hooks = {}) {
  const timeoutMs = Math.max(500, Number(hooks.timeoutMs) || 90000);
  const intervalMs = Math.max(50, Number(hooks.intervalMs) || 400);
  const probeFn = hooks.probeFn || probeShadowPageState;
  const sleepFn = hooks.sleepFn || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const nowFn = hooks.nowFn || Date.now;
  const showWindow = hooks.showWindow;
  const hideWindow = hooks.hideWindow;
  const onStatus = hooks.onStatus;

  if (!session || !session.win || (typeof session.win.isDestroyed === 'function' && session.win.isDestroyed())) {
    return { ok: false, error: '影子窗口已关闭，无法接管验证' };
  }

  const url = session.wc && typeof session.wc.getURL === 'function' ? session.wc.getURL() : '';
  session.handoffActive = true;
  if (typeof showWindow === 'function') showWindow(session, gateReason, url);
  if (typeof onStatus === 'function') {
    onStatus({
      roomId: session.roomId,
      site: session.site,
      status: 'needs_human',
      reason: gateReason || 'login',
      url,
    });
  }

  const deadline = nowFn() + timeoutMs;
  try {
    while (nowFn() < deadline) {
      if (!session.win || (typeof session.win.isDestroyed === 'function' && session.win.isDestroyed())) {
        if (typeof onStatus === 'function') {
          onStatus({ roomId: session.roomId, site: session.site, status: 'handoff_aborted', reason: gateReason });
        }
        return { ok: false, error: '用户关闭了接管验证窗口' };
      }
      const res = await probeFn(session.wc, session.site);
      const c = res && res.classified;
      if (c && c.status === 'ready') {
        if (typeof hideWindow === 'function') hideWindow(session);
        if (typeof onStatus === 'function') {
          onStatus({ roomId: session.roomId, site: session.site, status: 'resumed', reason: gateReason });
        }
        return { ok: true, resolved: true, probe: res.probe };
      }
      if (c && c.status === 'gate' && c.recoverable === false) {
        return { ok: false, error: `账号或组织状态不可用 (${c.reason})` };
      }
      await sleepFn(intervalMs);
    }
    if (typeof onStatus === 'function') {
      onStatus({ roomId: session.roomId, site: session.site, status: 'handoff_timeout', reason: gateReason });
    }
    return { ok: false, error: `等待人工完成${gateReason === 'challenge' ? '安全验证' : '登录'}超时` };
  } finally {
    session.handoffActive = false;
  }
}

/**
 * Decide how shadowOnDomData should handle an incoming DOM snapshot.
 * Uses shorter settle time when generation finished, longer guard while still generating.
 */
function evaluateDomSettleDecision(input) {
  const {
    rawContent,
    hasImages,
    injectedText,
    baselineAssistant,
    isGenerating,
    inFlightNet,
    isLoadingPlaceholderFn,
    isDomNoiseFn,
    fatalAnswerFn,
    stripInjectedPrefixFn,
    site,
  } = input || {};

  const baseText = rawContent || (hasImages ? '已生成图片' : '');
  const answer = typeof stripInjectedPrefixFn === 'function'
    ? stripInjectedPrefixFn(baseText, injectedText)
    : baseText;

  if (!answer) return { action: 'ignore', reason: 'empty' };
  if (!hasImages && !answer.replace(/[:：\-\*\s#•.。…]+/g, '')) {
    return { action: 'ignore', reason: 'punctuation-only' };
  }
  if (baselineAssistant && answer === baselineAssistant) {
    return { action: 'ignore', reason: 'baseline-unchanged' };
  }
  if (typeof isLoadingPlaceholderFn === 'function' && isLoadingPlaceholderFn(answer)) {
    return { action: 'ignore', reason: 'loading-placeholder' };
  }
  if (typeof isDomNoiseFn === 'function' && isDomNoiseFn(site, answer)) {
    return { action: 'ignore', reason: 'dom-noise' };
  }
  if (typeof fatalAnswerFn === 'function') {
    const fatal = fatalAnswerFn(site, answer, 'dom');
    if (fatal) return { action: 'fatal', error: fatal };
  }

  let settleMs = SHADOW_DOM_SETTLE_IDLE_MS;
  if (inFlightNet) settleMs = SHADOW_DOM_SETTLE_INFLIGHT_MS;
  else if (isGenerating) settleMs = SHADOW_DOM_SETTLE_GENERATING_MS;

  return {
    action: 'schedule',
    answer,
    settleMs,
  };
}

/**
 * Identify idle shadow sessions to evict based on TTL and max-session cap.
 * Never evicts busy, pending, or currently visible/handoff sessions.
 */
function collectIdleShadowSessions(sessionsIterable, options = {}) {
  const now = Number(options.now || Date.now());
  const maxSessions = Math.max(1, Number(options.maxSessions || DEFAULT_MAX_SHADOW_SESSIONS));
  const idleTtlMs = Math.max(1000, Number(options.idleTtlMs || DEFAULT_IDLE_TTL_MS));

  const entries = [];
  for (const [key, s] of sessionsIterable) {
    if (!s) continue;
    const isVisible = !!(s.win && typeof s.win.isDestroyed === 'function' && !s.win.isDestroyed() && typeof s.win.isVisible === 'function' && s.win.isVisible());
    const protectedSession = !!(s.busy || s.pending || s.handoffActive || isVisible);
    entries.push({
      key,
      session: s,
      lastUsedAt: Number(s.lastUsedAt || 0),
      protectedSession,
    });
  }

  const evictKeys = [];
  const remaining = [];
  for (const item of entries) {
    if (!item.protectedSession && item.lastUsedAt > 0 && (now - item.lastUsedAt) > idleTtlMs) {
      evictKeys.push(item.key);
    } else {
      remaining.push(item);
    }
  }

  if (remaining.length > maxSessions) {
    const candidates = remaining
      .filter((x) => !x.protectedSession)
      .sort((a, b) => a.lastUsedAt - b.lastUsedAt);
    let excess = remaining.length - maxSessions;
    for (const c of candidates) {
      if (excess <= 0) break;
      evictKeys.push(c.key);
      excess -= 1;
    }
  }

  return evictKeys;
}

/**
 * Safely run a CDP command sequence on a shadow WebContents without leaving a
 * persistent debugger attached on CDP-sensitive sites unless already attached.
 */
async function withShadowDebugger(wc, fn, options = {}) {
  if (!wc || !wc.debugger || (typeof wc.isDestroyed === 'function' && wc.isDestroyed())) {
    return { ok: false, err: 'debugger-unavailable' };
  }
  const keepAttached = !!options.keepAttached;
  const wasAttached = typeof wc.debugger.isAttached === 'function' && wc.debugger.isAttached();
  let attachedHere = false;
  try {
    if (!wasAttached) {
      wc.debugger.attach('1.3');
      attachedHere = true;
    }
    const result = await fn((method, params) => wc.debugger.sendCommand(method, params || {}));
    return { ok: true, result };
  } catch (err) {
    return { ok: false, err: String(err && err.message ? err.message : err) };
  } finally {
    if (attachedHere && !keepAttached) {
      try {
        if (typeof wc.debugger.isAttached !== 'function' || wc.debugger.isAttached()) {
          wc.debugger.detach();
        }
      } catch (_) {}
    }
  }
}

/**
 * Find the best send button or composer box via CDP Accessibility tree when DOM
 * heuristics fail, then click/insertText/press Enter using trusted CDP Input events.
 */
async function cdpFallbackSubmit(wc, text, coords, options = {}) {
  return withShadowDebugger(wc, async (send) => {
    await send('DOM.enable');
    await send('Accessibility.enable');

    let targetX = coords && Number.isFinite(coords.x) ? coords.x : null;
    let targetY = coords && Number.isFinite(coords.y) ? coords.y : null;

    if (targetX == null || targetY == null) {
      const tree = await send('Accessibility.getFullAXTree', { depth: 12 });
      const nodes = (tree && tree.nodes) || [];
      const textbox = nodes.find((n) => {
        const role = n && n.role && n.role.value;
        const ignored = !!(n && n.ignored);
        return !ignored && (role === 'textbox' || role === 'searchbox') && n.backendDOMNodeId;
      });
      if (textbox && textbox.backendDOMNodeId) {
        try { await send('DOM.focus', { backendNodeId: textbox.backendDOMNodeId }); } catch (_) {}
        const box = await send('DOM.getBoxModel', { backendNodeId: textbox.backendDOMNodeId }).catch(() => null);
        const content = box && box.model && box.model.content;
        if (Array.isArray(content) && content.length >= 6) {
          targetX = Math.round((content[0] + content[4]) / 2);
          targetY = Math.round((content[1] + content[5]) / 2);
        }
      }
    }

    if (targetX != null && targetY != null) {
      await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: targetX, y: targetY });
      await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: targetX, y: targetY, button: 'left', clickCount: 1 });
      await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: targetX, y: targetY, button: 'left', clickCount: 1 });
    }

    if (options.insertText && typeof text === 'string' && text.length > 0) {
      await send('Input.insertText', { text });
    }

    await send('Input.dispatchKeyEvent', {
      type: 'rawKeyDown',
      key: 'Enter',
      code: 'Enter',
      windowsVirtualKeyCode: 13,
      nativeVirtualKeyCode: 13,
    });
    await send('Input.dispatchKeyEvent', {
      type: 'char',
      text: '\r',
      unmodifiedText: '\r',
      key: 'Enter',
      code: 'Enter',
      windowsVirtualKeyCode: 13,
      nativeVirtualKeyCode: 13,
    });
    await send('Input.dispatchKeyEvent', {
      type: 'keyUp',
      key: 'Enter',
      code: 'Enter',
      windowsVirtualKeyCode: 13,
      nativeVirtualKeyCode: 13,
    });

    return { submittedVia: 'cdp-enter', x: targetX, y: targetY };
  }, options);
}

module.exports = {
  SHADOW_DOM_SETTLE_IDLE_MS,
  SHADOW_DOM_SETTLE_GENERATING_MS,
  SHADOW_DOM_SETTLE_INFLIGHT_MS,
  DEFAULT_MAX_SHADOW_SESSIONS,
  DEFAULT_IDLE_TTL_MS,
  buildShadowPageProbeJs,
  classifyShadowPageState,
  probeShadowPageState,
  waitForShadowReady,
  handoffShadowForHuman,
  evaluateDomSettleDecision,
  collectIdleShadowSessions,
  withShadowDebugger,
  cdpFallbackSubmit,
};

