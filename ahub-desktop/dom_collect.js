'use strict';
/**
 * 网页 AI 对话「DOM 抓取」采集核心（借鉴 ContextHub 的 adapter 模式：每站一组消息选择器 + 角色推断）。
 * 相比网络拦截：读的是最终渲染出来的对话，与传输方式(fetch/XHR/gRPC/batchexecute/二进制)无关 → 跨站更稳。
 *
 * 运行在 BrowserView 页面上下文（chatbot_view_preload 里 require）。依赖全局 document/window/location。
 * 对外：collect() -> { id, title, url, messages:[{role, content}] } | null
 */

// ---------------- __tbox_utils（自实现，对齐 ContextHub collect.js 用到的 API） ----------------
function isVisible(el) {
  if (!el || !el.getBoundingClientRect) return false;
  try {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity || '1') === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  } catch (e) { return false; }
}
function normalizeWhitespace(str) {
  return String(str == null ? '' : str)
    .replace(/ /g, ' ')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .replace(/[ \t]{2,}/g, ' ')
    .trim();
}
function extractText(el) {
  if (!el) return '';
  return normalizeWhitespace(el.innerText || el.textContent || '');
}
function normalizeRole(r) {
  r = String(r || '').toLowerCase();
  if (/user|human|你|question|prompt/.test(r)) return 'user';
  if (/assistant|bot|\bai\b|answer|response|reply|model|gpt/.test(r)) return 'assistant';
  return '';
}
function classSig(el) {
  let s = '';
  try {
    s += (el.className && el.className.toString ? el.className.toString() : '') + ' ';
    if (el.getAttribute) {
      s += (el.getAttribute('data-role') || '') + ' ' + (el.getAttribute('data-testid') || '') + ' ' +
        (el.getAttribute('data-message-author-role') || '') + ' ' + (el.getAttribute('role') || '');
    }
  } catch (e) { }
  return s.toLowerCase();
}
// 向上找几层，从 class/属性里推断角色
function inferRoleFromClasses(node) {
  let el = node, depth = 0;
  while (el && depth < 5) {
    const c = classSig(el);
    if (/(^|[^a-z])(user|human)([^a-z]|$)|自己|我方|question|user-message|human-message/.test(c)) return 'user';
    if (/(assistant|robot|\bbot\b|\bai\b|answer|response|reply|model|markdown|md-content)/.test(c)) return 'assistant';
    el = el.parentElement; depth++;
  }
  return '';
}
// 多选择器查询 → 去重 + DOM 顺序 + 去掉被其它选中节点包含的（避免嵌套重复）
function queryUniqueNodes(selectors) {
  const arr = [];
  const seen = new Set();
  for (const sel of selectors) {
    let nodes;
    try { nodes = document.querySelectorAll(sel); } catch (e) { continue; }
    for (const n of nodes) { if (!seen.has(n)) { seen.add(n); arr.push(n); } }
  }
  arr.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1);
  return arr.filter((n) => !arr.some((m) => m !== n && m.contains(n)));
}
function htmlToMarkdown(root) {
  if (!root || !root.childNodes) return '';

  function walk(node) {
    if (!node) return '';
    if (node.nodeType === 3) {
      return node.nodeValue || '';
    }
    if (node.nodeType === 1) {
      if (!isVisible(node)) return '';
      const tag = (node.tagName || '').toLowerCase();
      if (['script', 'style', 'noscript', 'svg'].includes(tag)) return '';
      if (tag === 'br') return '\n';

      const children = Array.from(node.childNodes).map(walk).join('');

      if (/^h[1-6]$/.test(tag)) {
        const hashes = '#'.repeat(parseInt(tag[1], 10));
        return `\n\n${hashes} ${children.trim()}\n\n`;
      }
      if (tag === 'strong' || tag === 'b') {
        const t = children.trim();
        return t ? `**${t}**` : '';
      }
      if (tag === 'em' || tag === 'i') {
        const t = children.trim();
        return t ? `*${t}*` : '';
      }
      if (tag === 'pre') {
        return `\n\n\`\`\`\n${children.trim()}\n\`\`\`\n\n`;
      }
      if (tag === 'code') {
        if (node.parentElement && (node.parentElement.tagName || '').toLowerCase() === 'pre') {
          return children;
        }
        const t = children.trim();
        return t ? `\`${t}\`` : '';
      }
      if (tag === 'li') {
        let text = children.trim();
        text = text.replace(/^[ \t\u00a0\u200b\u3000]*[·•●・‧∙⋅⸱\u00b7\u2022\u2027\u2219\u22c5\u2e31\u30fb\u25cf\u25cb][ \t\u00a0\u200b\u3000]*/, '');
        return `\n- ${text}\n`;
      }
      if (tag === 'ul' || tag === 'ol') {
        return `\n${children}\n`;
      }
      if (tag === 'a') {
        const href = node.getAttribute('href') || '';
        const t = children.trim();
        if (href && !href.startsWith('javascript:') && t) {
          return `[${t}](${href})`;
        }
        return t;
      }
      if (['p', 'div', 'section', 'article', 'blockquote'].includes(tag)) {
        const t = children.trim();
        return t ? `\n\n${t}\n\n` : '';
      }
      return children;
    }
    return '';
  }

  const result = walk(root);
  return normalizeWhitespace(result);
}
function extractRichContent(node) {
  const assets = [];
  try {
    node.querySelectorAll('img').forEach((img) => {
      const s = img.currentSrc || img.src || '';
      if (s && !s.startsWith('data:')) assets.push({ type: 'image', src: s });
    });
  } catch (e) { }
  return { html: '', assets };
}
function collectNodeImages(node) {
  try {
    return Array.from(node.querySelectorAll('img'))
      .map((img) => img.currentSrc || img.src || '')
      .filter(Boolean);
  } catch (_) {
    return [];
  }
}
function isDeepSeekThoughtNode(el) {
  let cur = el, depth = 0;
  while (cur && depth < 5) {
    const c = classSig(cur);
    if (/thinking|thought|reasoning|chain-of|ds-think/.test(c)) return true;
    cur = cur.parentElement; depth++;
  }
  return false;
}

const U = { isVisible, normalizeWhitespace, extractText, normalizeRole, inferRoleFromClasses, queryUniqueNodes, htmlToMarkdown, extractRichContent, isDeepSeekThoughtNode };

// ---------------- 通用采集（adapter 只给 selectors + role 时用） ----------------
function genericCollect(ad) {
  const nodes = queryUniqueNodes([
    ...(ad.selectors || []),
    'main article',
    'main [role="article"]',
    '[data-testid*="message"]',
    '[data-testid*="turn"]',
    '[data-message-author-role]',
    '[class*="message"]',
    '[class*="chat-item"]',
  ]);
  const messages = [];
  const seen = new Set();
  for (const node of nodes) {
    if (!isVisible(node)) continue;
    if (node.closest && node.closest('aside, nav, header, [class*="sidebar" i], [data-testid*="sidebar" i]')) continue;
    let role = '';
    try { role = ad.role ? ad.role(node) : normalizeRole(inferRoleFromClasses(node)); } catch (e) { }
    if (!role) continue;
    const text = role === 'assistant' ? (htmlToMarkdown(node) || extractText(node)) : extractText(node);
    const images = role === 'assistant' ? collectNodeImages(node) : [];
    if ((!text || text.length < 2) && images.length === 0) continue;
    const k = role + ':' + text + ':' + images.join('|');
    if (seen.has(k)) continue;
    seen.add(k);
    messages.push({ role, content: text || '', images });
  }
  return { id: location.href, title: document.title, url: location.href, messages: messages.slice(-200) };
}

// ChatGPT's sidebar and composer contain many nodes whose class/test id includes
// "message" or "gpt". They are not conversation turns, but genericCollect can
// mistake them for one while a new response is still being generated. The author
// role attribute is the stable boundary for actual ChatGPT transcript messages.
function stripChatGPTSrLabel(text, node) {
  let out = String(text || '').trim();
  if (!out) return '';
  const srNodes = node.querySelectorAll('.sr-only, [data-conversation-role]');
  for (const sr of srNodes) {
    const label = normalizeWhitespace(sr.textContent || '');
    if (label && out.startsWith(label)) {
      out = out.slice(label.length).trim();
    }
  }
  return out.replace(/^(?:ChatGPT\s*说|你说|ChatGPT\s*said|You\s*said)\s*[:：]\s*/i, '').trim();
}

function chatGPTCollect() {
  const messages = [];
  const seen = new Set();
  const pushNode = (node, role) => {
    if (!node || !role || !isVisible(node)) return;
    const raw = role === 'assistant'
      ? (htmlToMarkdown(node) || extractText(node))
      : extractText(node);
    const content = stripChatGPTSrLabel(raw, node);
    const images = role === 'assistant' ? collectNodeImages(node) : [];
    if (!content && images.length === 0) return;
    const key = role + ':' + content + ':' + images.join('|');
    if (seen.has(key)) return;
    seen.add(key);
    messages.push({ role, content, images });
  };

  for (const node of Array.from(document.querySelectorAll('[data-message-author-role]'))) {
    pushNode(node, normalizeRole(node.getAttribute('data-message-author-role')));
  }

  if (messages.length === 0) {
    const unitNodes = Array.from(document.querySelectorAll(
      '[data-content-search-unit-key$=":user"],[data-content-search-unit-key$=":assistant"],' +
      '[data-chatgpt-search-unit-key$=":user"],[data-chatgpt-search-unit-key$=":assistant"]'
    ));
    for (const node of unitNodes) {
      if (unitNodes.some((other) => other !== node && node.contains(other))) continue;
      const unitKey = node.getAttribute('data-content-search-unit-key')
        || node.getAttribute('data-chatgpt-search-unit-key')
        || '';
      const role = normalizeRole(unitKey.split(':').pop());
      pushNode(node, role);
    }
  }

  return messages.length
    ? { id: location.href, title: document.title, url: location.href, messages: messages.slice(-200) }
    : null;
}

// ---------------- DeepSeek 专用采集（助手 .ds-markdown，用户取前面的兄弟节点；移植自 ContextHub） ----------------
function deepseekCollect() {
  const mdElements = Array.from(document.querySelectorAll('.ds-markdown')).filter(isVisible);
  const messages = [];
  const seen = new Set();
  for (const mdEl of mdElements) {
    if (isDeepSeekThoughtNode(mdEl)) continue; // 跳过"思考"节点
    // 往上找用户气泡（助手 markdown 的前一个可见兄弟且不含 .ds-markdown）
    let cursor = mdEl.parentElement, userEl = null;
    for (let depth = 0; depth < 8 && cursor && cursor !== document.body; depth++) {
      const prev = cursor.previousElementSibling;
      if (prev && isVisible(prev) && !prev.querySelector('.ds-markdown')) {
        const t = extractText(prev);
        if (t && t.length >= 1) { userEl = prev; break; }
      }
      cursor = cursor.parentElement;
    }
    if (userEl) {
      const ut = extractText(userEl);
      if (ut && !seen.has('u:' + ut)) { seen.add('u:' + ut); messages.push({ role: 'user', content: ut }); }
    }
    const at = htmlToMarkdown(mdEl) || extractText(mdEl);
    const imgs = collectNodeImages(mdEl);
    if ((at && at.length >= 2) || imgs.length > 0) {
      const key = 'a:' + at + ':' + imgs.join('|');
      if (!seen.has(key)) {
        seen.add(key);
        if (!userEl && messages.length > 0 && messages[messages.length - 1].role === 'assistant') {
          const prevMsg = messages[messages.length - 1];
          if (at) prevMsg.content = prevMsg.content ? (prevMsg.content + '\n\n' + at) : at;
          if (imgs.length) prevMsg.images = Array.from(new Set([...(prevMsg.images || []), ...imgs]));
        } else {
          messages.push({ role: 'assistant', content: at || '', images: imgs });
        }
      }
    }
  }
  return { id: location.href, title: document.title, url: location.href, messages: messages.slice(-200) };
}

function stripXhsChromeLines(lines) {
  const chrome = new Set(['首页', '点点', '直播', '发布', '通知', '我']);
  return lines.filter((line) => line && !chrome.has(line));
}

// 兜底路：仅在 .round-item 结构选择器一个都不命中时才会被调用（例如点点改版）。
// 把整页文字拍平成"第一行当 prompt、剩下全部当 answer"，只对纯单轮对话准——多轮场景下
// 会把后续轮次的文字全部糊进第一轮的 answer 里。已知有这个局限，仅作最坏情况的降级。
function xiaohongshuCollectLegacy() {
  const candidates = queryUniqueNodes([
    'main',
    "[class*='chat']",
    "[class*='conversation']",
    "[class*='message']",
    "[class*='answer']",
    "[class*='markdown']",
  ]).filter(isVisible);
  let best = '';
  for (const node of candidates) {
    const text = extractText(node);
    if (text.length > best.length) best = text;
  }
  if (!best) best = extractText(document.body);

  let lines = stripXhsChromeLines(best.split(/\n+/).map((line) => normalizeWhitespace(line)).filter(Boolean));
  if (lines.length < 3) return null;

  let prompt = lines[0] || '';
  const titlePrompt = normalizeWhitespace(String(document.title || '').replace(/\s*-?\s*点点$/, ''));
  if (titlePrompt && titlePrompt !== '小红书') prompt = titlePrompt;

  while (lines.length && lines[0] === prompt) lines.shift();
  if (lines.length && lines[0] === prompt) lines.shift();
  if (lines.length && /^ai总结\d+篇笔记生成$/.test(lines[0])) lines.shift();

  const answer = normalizeWhitespace(lines.join('\n\n'));
  if (!prompt || !answer || answer.length < 20) return null;
  return {
    id: location.href,
    title: document.title,
    url: location.href,
    messages: [
      { role: 'user', content: prompt },
      { role: 'assistant', content: answer },
    ],
  };
}

// 点点每轮问答落在独立的 .round-item[data-round-id] 容器里（Vue scoped 组件的语义化 class
// 名，不是哈希原子类，比"抓全页最长文本块再按行切"稳定得多）——按轮次结构逐个提取，
// 而不是把整页文字拍平成一问一答，从根上支持多轮对话。
// .round-item 内部结构（实机验证过）：
//   .user-message__text                        用户这一轮的提问
//   .ai-message[.ai-message-finished]           助手这一轮的回答容器，finished 后缀=生成完毕
//     .progress-wrapper > .progress-text        "ai总结N篇笔记生成" 噪音行，独立兄弟节点，
//                                                只要不碰它就不会混进答案，不需要正则剥离
//     .markdown-block[data-original-text]       正文，同一轮可能有多个（穿插图片块），
//                                                data-original-text 是未渲染的原始 markdown
function xiaohongshuCollect() {
  let conversationId = '';
  try { conversationId = new URL(location.href).searchParams.get('conversationId') || ''; } catch (e) { }
  if (!conversationId) return null;

  const rounds = document.querySelectorAll('.round-item');
  if (!rounds.length) return xiaohongshuCollectLegacy();

  const messages = [];
  for (const round of rounds) {
    const userEl = round.querySelector('.user-message__text');
    const userText = userEl ? extractText(userEl) : '';
    if (userText) messages.push({ role: 'user', content: userText });

    const parts = [];
    round.querySelectorAll('.markdown-block').forEach((md) => {
      const raw = md.getAttribute('data-original-text') || md.innerText || '';
      const text = normalizeWhitespace(raw.replace(/​/g, ''));
      if (text) parts.push(text);
    });
    const answer = normalizeWhitespace(parts.join('\n\n'));
    if (answer) messages.push({ role: 'assistant', content: answer });
  }
  if (!messages.length) return xiaohongshuCollectLegacy();

  return { id: location.href, title: document.title, url: location.href, messages: messages.slice(-200) };
}

function claudeCollect() {
  const messages = [];
  const seen = new Set();
  const add = (role, node) => {
    if (!node || !isVisible(node)) return;
    const text = extractText(node);
    const images = collectNodeImages(node);
    if ((!text || text.length < 2) && images.length === 0) return;
    const key = role + ':' + text;
    if (seen.has(key)) return;
    seen.add(key);
    messages.push({ role, content: text, images });
  };

  const directNodes = queryUniqueNodes([
    "[data-testid='user-message']",
    "[data-testid='assistant-message']",
    "[data-testid='conversation-turn']",
    "[data-testid*='message']",
    "[data-testid*='turn']",
    "[class*='font-user-message']",
    "[class*='font-claude-message']",
    "[class*='user-message']",
    "[class*='assistant-message']",
    "[class*='message-row']",
  ]);
  for (const node of directNodes) {
    const sig = classSig(node);
    const tid = (node.getAttribute && (node.getAttribute('data-testid') || '')).toLowerCase();
    let role = '';
    if (/user|human/.test(tid) || /font-user-message|user-message/.test(sig)) role = 'user';
    if (/assistant|claude/.test(tid) || /font-claude-message|assistant-message|claude-message/.test(sig)) role = 'assistant';
    if (!role) role = normalizeRole(inferRoleFromClasses(node));
    if (role) add(role, node);
  }

  // Current Claude layouts often put the actual markdown in font-* nodes
  // without a useful data-testid on the outer turn. Keep DOM order intact
  // because shadowOnDomData settles from the last collected message.
  for (const node of queryUniqueNodes([
    '.font-user-message',
    '[class*="font-user-message"]',
    '.font-claude-message',
    '[class*="font-claude-message"]',
  ])) {
    const sig = classSig(node);
    if (/font-user-message/.test(sig)) add('user', node);
    if (/font-claude-message/.test(sig)) add('assistant', node);
  }

  if (messages.length) {
    return { id: location.href, title: document.title, url: location.href, messages: messages.slice(-200) };
  }
  return null;
}

const YUANBAO_BULLET_CHARS = '[·•●・‧∙⋅⸱\\u00b7\\u2022\\u2027\\u2219\\u22c5\\u2e31\\u30fb\\u25cf\\u25cb]';
const YUANBAO_WS = '[ \\t\\u00a0\\u200b\\u3000]';

function cleanYuanbaoAssistantText(raw) {
  let text = String(raw || '').trim();
  // 1. 去除元宝顶部的状态标识（如 "已处理", "已完成", "深度思考 已完成"）
  text = text.replace(/^(?:(?:深度思考\s*)?(?:已处理|已完成|处理完成|正在思考))\s*\n*/gi, '');
  // 2. 去除元宝底部的 App 推广导流横幅及工具栏残留
  text = text.replace(/\n*\s*随时随地[，,\s]*想问就问[\s\S]*立即下载.*$/gi, '');
  text = text.replace(/\n*\s*(?:立即下载|下载)\s*App.*$/gi, '');
  text = text.replace(/\n*\s*下载元宝电脑版.*$/gi, '');
  // 3. 修复富文本列表项渲染时的折行问题：当 bullet 点（·、•、●、∙ 等）独立成行时，合并为标准 Markdown 列表项 "- "
  const bulletLineRegex = new RegExp(`^${YUANBAO_WS}*${YUANBAO_BULLET_CHARS}${YUANBAO_WS}*\\n+${YUANBAO_WS}*`, 'gm');
  text = text.replace(bulletLineRegex, '- ');
  // 3.1 修复同一行开头的 bullet 点
  const bulletInlineRegex = new RegExp(`^${YUANBAO_WS}*${YUANBAO_BULLET_CHARS}${YUANBAO_WS}*`, 'gm');
  text = text.replace(bulletInlineRegex, '- ');
  // 4. 优化列表前的小标题：若列表项上一行为简短标题，转换为 Markdown 加粗 "**小标题**"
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
  // 5. 清理连续超过2个的换行符
  text = text.replace(/\n{3,}/g, '\n\n');
  return text.trim();
}

function yuanbaoCollect() {
  try {
    const u = new URL(location.href);
    if (u.pathname.startsWith('/login') || u.pathname.startsWith('/about')) return null;
  } catch (e) { return null; }

  const messages = [];
  const seen = new Set();

  const turns = Array.from(document.querySelectorAll(
    "[class*='agent-chat'], [class*='user-chat'], [class*='chat-message'], [class*='chat_message']"
  )).filter(isVisible);

  for (const turn of turns) {
    const sig = classSig(turn);
    const isUser = /(^|[^a-z])(user|human)([^a-z]|$)|question|prompt|self/.test(sig);
    const isAssistant = /agent-chat|agent_chat|assistant|answer|response|reply/.test(sig);
    if (!isUser && !isAssistant) continue;

    const role = isUser ? 'user' : 'assistant';
    let contentNode = turn;
    if (role === 'assistant') {
      // 在 assistant 容器内，优先只提取正文 markdown 节点，避免混入顶部状态条或底部下载条
      const md = turn.querySelector("[class*='hyc-common-markdown'], [class*='markdown'], [class*='chat-content']");
      if (md && isVisible(md)) contentNode = md;
    }

    let text = role === 'assistant'
      ? (htmlToMarkdown(contentNode) || extractText(contentNode))
      : extractText(contentNode);
    if (role === 'assistant') {
      text = cleanYuanbaoAssistantText(text);
      if (/^(?:技能\s*)?专家模式/i.test(text) && /深度研究|PPT/i.test(text)) continue;
      if (/^处理中断$/i.test(text)) continue;
    }

    const images = role === 'assistant' ? collectNodeImages(turn) : [];
    if (!text && images.length === 0) continue;

    const key = role + ':' + text;
    if (seen.has(key)) continue;
    seen.add(key);
    messages.push({ role, content: text, images });
  }

  if (!messages.length) {
    const mds = Array.from(document.querySelectorAll("[class*='hyc-common-markdown']")).filter(isVisible);
    for (const md of mds) {
      let text = cleanYuanbaoAssistantText(htmlToMarkdown(md) || extractText(md));
      if (!text || (/(?:技能\s*)?专家模式/i.test(text) && /深度研究|PPT/i.test(text))) continue;
      const images = collectNodeImages(md);
      messages.push({ role: 'assistant', content: text, images });
    }
  }

  return messages.length
    ? { id: location.href, title: document.title, url: location.href, messages: messages.slice(-200) }
    : null;
}

// ---------------- 站点 adapter 注册（选择器来自 ContextHub） ----------------
const ADAPTERS = [
  {
    host: /(^|\.)claude\.ai$/, name: 'Claude',
    collect: claudeCollect,
    selectors: [
      "[data-testid='user-message']",
      "[data-testid='assistant-message']",
      "[data-testid='conversation-turn']",
      "[data-testid*='message']",
      "[data-testid*='turn']",
    ],
    role: (n) => {
      const t = (n.getAttribute('data-testid') || '');
      if (t.includes('user')) return 'user';
      if (t.includes('assistant')) return 'assistant';
      return normalizeRole(inferRoleFromClasses(n));
    },
  },
  {
    host: /(^|\.)(chatgpt\.com|chat\.openai\.com)$/, name: 'ChatGPT',
    collect: chatGPTCollect,
  },
  { host: /(^|\.)deepseek\.com$/, name: 'DeepSeek', collect: deepseekCollect },
  {
    host: /(^|\.)(kimi\.moonshot\.cn|kimi\.com)$/, name: 'Kimi',
    selectors: ["[data-testid*='message']", "[class*='message']", "[class*='chat-item']", 'main article', 'main [role="article"]'],
    role: (n) => normalizeRole(inferRoleFromClasses(n)),
  },
  {
    host: /(^|\.)doubao\.com$/, name: 'Doubao',
    selectors: ["[data-testid*='message']", "[class*='message']", "[class*='chat-item']", 'main article', 'main [role="article"]'],
    role: (n) => normalizeRole(inferRoleFromClasses(n)),
  },
  {
    host: /(^|\.)yuanbao\.tencent\.com$/, name: 'Yuanbao',
    collect: yuanbaoCollect,
  },
  {
    host: /(^|\.)(tongyi\.aliyun\.com|qianwen\.com|tongyi\.com)$/, name: 'Qwen',
    selectors: [
      "[class*='questionItem']",
      "[class*='answerItem']",
      "[class*='chat-item']",
      "[class*='chat-message']",
      "[class*='messageItem']",
      "[class*='contentItem']",
      "[class*='bubble']",
      "[class*='dialogue']",
      "[class*='message']",
      'main article',
      'main [role="article"]'
    ],
    role: (n) => {
      const c = classSig(n);
      if (/question|user|human/.test(c)) return 'user';
      if (/answer|assistant|robot|bot|model/.test(c)) return 'assistant';
      return normalizeRole(inferRoleFromClasses(n));
    },
  },
  {
    host: /(^|\.)gemini\.google\.com$/, name: 'Gemini',
    selectors: ['user-query', 'model-response', "[class*='query-text']", "[class*='response-container']", 'main article', 'main [role="article"]'],
    role: (n) => {
      const tag = (n.tagName || '').toLowerCase();
      if (tag === 'user-query' || /query/.test(classSig(n))) return 'user';
      if (tag === 'model-response' || /response/.test(classSig(n))) return 'assistant';
      return normalizeRole(inferRoleFromClasses(n));
    },
  },
  {
    host: /(^|\.)xiaohongshu\.com$/, name: 'Xiaohongshu',
    collect: xiaohongshuCollect,
  },
];

function pickAdapter() {
  const host = (location && location.hostname) || '';
  return ADAPTERS.find((a) => { try { return a.host.test(host); } catch (e) { return false; } }) || null;
}

// ---------------- 学到的适配器（LLM 分析陌生站点结构后，按域名下发） ----------------
// 由 chatbot_view_preload.js 在没有内置/学到的适配器时，把 buildSkeleton() 的结果发给
// 主进程 → 后端 LLM 推断一次 → 通过 setLearnedAdapter() 回填。selectors/hints 都是声明式
// 数据（不是可执行代码），复用 genericCollect 的角色推断管线来实际采集。
let _learnedAdapter = null;
function setLearnedAdapter(cfg) {
  _learnedAdapter = (cfg && Array.isArray(cfg.selectors) && cfg.selectors.length) ? cfg : null;
}
function learnedAdCollect() {
  if (!_learnedAdapter) return null;
  const userHints = (_learnedAdapter.userHints || []).map((h) => String(h).toLowerCase()).filter(Boolean);
  const assistantHints = (_learnedAdapter.assistantHints || []).map((h) => String(h).toLowerCase()).filter(Boolean);
  const ad = {
    selectors: _learnedAdapter.selectors,
    role: (n) => {
      const c = classSig(n);
      if (userHints.some((h) => c.includes(h))) return 'user';
      if (assistantHints.some((h) => c.includes(h))) return 'assistant';
      return normalizeRole(inferRoleFromClasses(n));
    },
  };
  return genericCollect(ad);
}

// 页面结构摘要（供 LLM 分析用）：data-testid 出现频次 + class 命中聊天类关键词的元素样本
// （标签/class/testid/role/文本长度 + ≤40 字文本片段，够辨认结构又不泄露完整对话）。
// 形状对齐 main.js 里 capture:probe-dom 的人工调试探针，是同一套思路的自动化版本。
function buildSkeleton() {
  try {
    const tidCounts = {};
    document.querySelectorAll('[data-testid]').forEach((el) => {
      const t = el.getAttribute('data-testid');
      tidCounts[t] = (tidCounts[t] || 0) + 1;
    });
    const testids = Object.keys(tidCounts).map((k) => [k, tidCounts[k]]).sort((a, b) => b[1] - a[1]).slice(0, 40);
    const pattern = /(message|chat|markdown|bubble|turn|answer|response|prose|query|reply|conversation|dialog)/i;
    const samples = [];
    const seen = new Set();
    const all = document.querySelectorAll('div,article,section,main *');
    for (let i = 0; i < all.length && samples.length < 30; i++) {
      const el = all[i];
      const cls = (el.className && el.className.toString) ? el.className.toString() : '';
      if (!pattern.test(cls)) continue;
      const key = cls.slice(0, 50);
      if (seen.has(key)) continue;
      seen.add(key);
      samples.push({
        tag: (el.tagName || '').toLowerCase(),
        cls: cls.slice(0, 100),
        testid: (el.getAttribute && el.getAttribute('data-testid')) || '',
        role: (el.getAttribute && (el.getAttribute('data-message-author-role') || el.getAttribute('role'))) || '',
        textLen: (el.innerText || '').trim().length,
        text: (el.innerText || '').trim().slice(0, 40),
      });
    }
    return { host: location.hostname, url: location.href, title: document.title, testids, samples };
  } catch (e) { return { host: (location && location.hostname) || '', testids: [], samples: [] }; }
}

function detectIsGenerating() {
  try {
    if (typeof window !== 'undefined' && Number(window.__ahubInFlightChatCount) > 0) return true;
    const selectors = [
      'button[aria-label*="Stop" i]',
      'button[data-testid*="stop" i]',
      '[role="button"][aria-label*="Stop" i]',
      '[aria-label*="停止生成"]',
      '[aria-label*="停止回答"]',
      '[aria-label*="停止输出"]',
      '[aria-label*="中断"]',
      '[aria-label*="暂停"]',
      '[title*="停止生成"]',
      '[class*="stop-generating" i]',
      '[class*="stopBtn" i]',
      '[class*="stop-btn" i]',
      '[class*="stop_btn" i]',
      '[aria-busy="true"]',
      '[data-is-streaming="true"]',
      '[data-talvt-turn-state="streaming"]',
      '[data-talvt-turn-state="in_progress"]',
    ];
    for (const sel of selectors) {
      let nodes;
      try { nodes = document.querySelectorAll(sel); } catch (_) { continue; }
      for (const n of nodes) {
        if (isVisible(n) && !n.disabled && n.getAttribute('aria-disabled') !== 'true') return true;
      }
    }
    const buttons = document.querySelectorAll('button, [role="button"]');
    for (const b of buttons) {
      if (!isVisible(b) || b.disabled) continue;
      const t = (b.textContent || '').trim();
      if (/^(?:停止生成|停止回答|停止输出|Stop generating|Stop)$/i.test(t)) return true;
    }
  } catch (_) {}
  return false;
}

function attachGeneratingFlag(conv) {
  if (!conv || !conv.messages || !conv.messages.length) return conv;
  conv.generating = detectIsGenerating();
  return conv;
}

function collect() {
  const ad = pickAdapter();
  if (ad) {
    try {
      const specific = ad.collect ? ad.collect() : genericCollect(ad);
      if (specific && specific.messages && specific.messages.length) return attachGeneratingFlag(specific);
    } catch (e) { }
    if (ad.strict) return null;
  }
  // 未内置专属适配器：优先用已学到的站点专属规则（更准），否则退化到零知识通用启发式（尽力采集而非直接放弃）。
  try {
    const learned = learnedAdCollect();
    if (learned && learned.messages && learned.messages.length) return attachGeneratingFlag(learned);
  } catch (e) { }
  try {
    const generic = genericCollect({});
    return (generic && generic.messages && generic.messages.length) ? attachGeneratingFlag(generic) : null;
  } catch (e) { return null; }
}

module.exports = { collect, pickAdapter, ADAPTERS, buildSkeleton, setLearnedAdapter, detectIsGenerating, utils: U };
