'use strict';
/**
 * 网页 AI 对话采集 —— 解析适配层（健壮性核心）。
 *
 * 设计原则：generic-first + 按站点覆盖。
 *  - 通用解析器足够强：自动识别 SSE / 整体 JSON；自动区分「增量流」与「累积流」；
 *    多种常见响应形状 + 深度兜底提取。=> 未适配的新站点也能抓到内容，不至于空。
 *  - 各站点只在通用解析器不够时，用 ADAPTERS 覆盖 isChat/convId/parsePrompt/parseAnswer 中的某几项。
 *
 * 对外：parseCapture({url, method, requestBody, responseText}) -> { ok, host, adapter, conversationId, prompt, answer }
 */

// ---------------- 基础工具 ----------------
function safeJson(s) { try { return JSON.parse(s); } catch (_) { return null; } }
function hostOf(url) { try { return new URL(url, 'https://_local_').hostname; } catch (_) { return ''; } }

function scanJsonValues(raw, starters) {
  raw = String(raw || '');
  const allowed = new Set(starters || ['{', '[']);
  const values = [];
  let i = 0;
  while (i < raw.length) {
    const start = raw[i];
    if (!allowed.has(start)) { i++; continue; }
    const close = start === '{' ? '}' : ']';
    let depth = 0, inStr = false, esc = false;
    for (let j = i; j < raw.length; j++) {
      const ch = raw[j];
      if (inStr) {
        if (esc) esc = false;
        else if (ch === '\\') esc = true;
        else if (ch === '"') inStr = false;
      } else {
        if (ch === '"') inStr = true;
        else if (ch === start) depth++;
        else if (ch === close) {
          depth--;
          if (depth === 0) {
            const parsed = safeJson(raw.slice(i, j + 1));
            if (parsed !== null) values.push(parsed);
            i = j + 1;
            break;
          }
        }
      }
    }
    i++;
  }
  return values;
}

function collapseText(parts) {
  return parts.filter((x) => typeof x === 'string' && x).join('');
}

function contentToText(c, depth = 0, seen = new Set()) {
  if (c == null || depth > 8) return '';
  if (typeof c === 'string') return c;
  if (typeof c === 'number' || typeof c === 'boolean') return String(c);
  if (Array.isArray(c)) {
    return collapseText(c.map((x) => contentToText(x, depth + 1, seen)));
  }
  if (typeof c !== 'object') return '';
  if (seen.has(c)) return '';
  seen.add(c);

  const preferredKeys = [
    'text',
    'value',
    'content',
    'message',
    'prompt',
    'answer',
    'output',
    'response',
    'parts',
    'contents',
    'messages',
    'items',
  ];
  for (const key of preferredKeys) {
    if (c[key] !== undefined) {
      const t = contentToText(c[key], depth + 1, seen);
      if (t) return t;
    }
  }
  if (typeof c.type === 'string' && typeof c.text === 'string') return c.text;
  return '';
}

const CONTROL_PIECE_RE = /^(?:enable|disable)_(?:web_)?search$|^(?:web_search|search_start|search_end|tool_call|function_call|call_tool|thought_start|thought_end|heartbeat|ping|pong|\[plugin:.*?\])$/i;

function isControlPiece(s) {
  if (typeof s !== 'string') return false;
  const t = s.trim();
  if (!t) return false;
  return CONTROL_PIECE_RE.test(t);
}

// 从「一个流事件 / 一个 JSON 块」里抽出它承载的文本（增量或累积皆返回其文本）
function extractPiece(j) {
  if (j == null) return '';
  if (typeof j === 'string') return isControlPiece(j) ? '' : j;
  if (typeof j !== 'object') return '';
  if (typeof j.action === 'string' && isControlPiece(j.action)) return '';
  if (typeof j.status === 'string' && isControlPiece(j.status)) return '';
  let res = '';
  // Claude 旧式 completion 流
  if (typeof j.completion === 'string') res = j.completion;
  // Claude messages：content_block_delta
  else if (j.delta && typeof j.delta.text === 'string') res = j.delta.text;
  else if (j.delta && typeof j.delta.content === 'string') res = j.delta.content;
  // OpenAI chat.completions
  else if (Array.isArray(j.choices)) {
    let s = '';
    for (const c of j.choices) {
      if (c && c.delta && typeof c.delta.content === 'string') s += c.delta.content;
      else if (c && c.message && typeof c.message.content !== 'undefined') s += contentToText(c.message.content);
      else if (c && typeof c.text === 'string') s += c.text;
    }
    if (s) res = s;
  }
  // ChatGPT web：message.content.parts
  else if (j.message && typeof j.message.content !== 'undefined') {
    const t = contentToText(j.message.content);
    if (t) res = t;
  }
  else if (Array.isArray(j.parts)) {
    const t = contentToText(j.parts);
    if (t) res = t;
  }
  else if (Array.isArray(j.contents)) {
    const t = contentToText(j.contents);
    if (t) res = t;
  }
  else if (Array.isArray(j.messages)) {
    const t = contentToText(j.messages);
    if (t) res = t;
  }
  else if (Array.isArray(j.items)) {
    const t = contentToText(j.items);
    if (t) res = t;
  }
  else if (Array.isArray(j.candidates)) {
    for (const cand of j.candidates) {
      const t = extractPiece(cand);
      if (t) { res = t; break; }
    }
  }
  // 常见直白字段
  else if (typeof j.text === 'string') res = j.text;
  else if (typeof j.content !== 'undefined') { const t = contentToText(j.content); if (t) res = t; }
  else if (typeof j.answer === 'string') res = j.answer;
  else if (typeof j.response === 'string') res = j.response;
  else if (typeof j.output === 'string') res = j.output;
  else if (typeof j.v === 'string') res = j.v; // 某些站点的增量字段
  // 嵌套 data
  else if (j.data && typeof j.data === 'object') { const t = extractPiece(j.data); if (t) res = t; }
  else if (typeof j.data === 'string') res = j.data;

  return isControlPiece(res) ? '' : res;
}

// 深度兜底：在 texty 键下找最长字符串（最后手段，避免抓到 id 等噪声）
function deepText(o, depth) {
  depth = depth || 0;
  if (depth > 7 || o == null || typeof o !== 'object') return '';
  const KEYS = new Set(['content', 'text', 'message', 'answer', 'completion', 'parts', 'delta', 'data', 'choices', 'response', 'output']);
  let best = '';
  const keys = Array.isArray(o) ? o.map((_, i) => i) : Object.keys(o);
  for (const k of keys) {
    const v = o[k];
    if (typeof v === 'string') {
      if ((KEYS.has(k) || Array.isArray(o)) && !isControlPiece(v) && v.length > best.length) best = v;
    } else if (v && typeof v === 'object') {
      const r = deepText(v, depth + 1);
      if (r.length > best.length && !isControlPiece(r)) best = r;
    }
  }
  return best;
}

// 增量流直拼：仅滤掉明确控制词，严格保留纯空白/换行增量分片（"\n", "\n\n", " "）
function joinDeltaPieces(pieces) {
  if (!Array.isArray(pieces)) return '';
  const out = pieces
    .filter((p) => typeof p === 'string' && p.length > 0 && !isControlPiece(p))
    .join('');
  return out.trim().length > 0 ? out : '';
}

// 一组文本片段 -> 最终答案：自动区分「累积流」（每帧是目前全文）与「增量流」（每帧是新增）
function reducePieces(pieces) {
  if (!Array.isArray(pieces)) return '';
  const ps = pieces
    .filter((p) => typeof p === 'string' && p.length > 0)
    .filter((p) => !isControlPiece(p));
  if (ps.length === 0) return '';
  if (ps.length === 1) return ps[0].trim().length > 0 ? ps[0] : '';

  // 只用有非空内容的实质帧判断累积流，避免纯换行/空格分片拉低匹配率
  const substantive = ps.filter((p) => p.trim().length > 0);
  if (substantive.length >= 2) {
    let cumulativeMatches = 0;
    const totalTransitions = substantive.length - 1;
    for (let i = 1; i < substantive.length; i++) {
      const prev = substantive[i - 1];
      const cur = substantive[i];
      if (
        cur === prev ||
        (cur.length > prev.length && cur.startsWith(prev)) ||
        (prev.length >= 15 && cur.length >= prev.length && cur.includes(prev.slice(0, 15)))
      ) {
        cumulativeMatches++;
      }
    }
    if (totalTransitions > 0 && (cumulativeMatches / totalTransitions) >= 0.5) {
      let best = substantive[substantive.length - 1];
      for (let i = substantive.length - 1; i >= 0; i--) {
        if (substantive[i].length > best.length) best = substantive[i];
      }
      return best;
    }
  }

  // 非累积流走纯增量拼接（保留所有换行与空白分片，不再对短增量做 startsWith 覆盖）
  return joinDeltaPieces(ps);
}

// ---------------- 通用解析：答案 ----------------
// DeepSeek 网页版专用：兼容 fragments 初始快照、APPEND 增量、SEARCH/THINK 过滤与纯字符串续帧
function parseDeepseekAnswer(raw) {
  if (!raw) return '';
  const pieces = [];
  let curEvent = '';
  let activeFragType = 'RESPONSE';

  const handleFragments = (frags) => {
    if (!Array.isArray(frags)) return;
    for (const frag of frags) {
      if (!frag || typeof frag !== 'object') continue;
      if (typeof frag.type === 'string') activeFragType = frag.type.toUpperCase();
      if (activeFragType === 'RESPONSE' && typeof frag.content === 'string' && frag.content) {
        pieces.push(frag.content);
      }
    }
  };

  for (const line of String(raw).split(/\r?\n/)) {
    const ev = line.match(/^event:\s*(.*)$/);
    if (ev) { curEvent = ev[1].trim(); continue; }
    const m = line.match(/^data:\s?(.*)$/);
    if (!m) continue;
    const payload = m[1].trim();
    if (!payload || payload === '[DONE]') continue;
    if (curEvent === 'title' || curEvent === 'update_session' || curEvent === 'close' || curEvent === 'ready') continue;
    const j = safeJson(payload);
    if (!j || typeof j !== 'object') continue;

    if (j.v && typeof j.v === 'object' && !Array.isArray(j.v) && j.v.response && Array.isArray(j.v.response.fragments)) {
      handleFragments(j.v.response.fragments);
      continue;
    }
    if (j.p === 'response/fragments' && Array.isArray(j.v)) {
      handleFragments(j.v);
      continue;
    }
    if (typeof j.v === 'string') {
      const isFragContentPath = typeof j.p === 'string' && /^response\/fragments\/-?\d+\/content$/.test(j.p);
      const isPlainDelta = j.p === undefined && j.o === undefined;
      if ((isPlainDelta || isFragContentPath) && activeFragType === 'RESPONSE') {
        pieces.push(j.v);
      }
    }
  }
  return joinDeltaPieces(pieces);
}

// ChatGPT web「delta_encoding v1」协议专用（真实样本在 capture_adapters.test.js）。帧形态：
// ① event:delta_encoding 的 data:"v1"（协议握手，纯 JSON 字符串）——通用解析会把 "v1" 当回答开头
// ② {p:"/message/content/parts/0",o:"append",v:"文本"} 正文增量
// ③ {v:"文本"}（续帧省略 p/o）
// ④ {o:"patch",v:[{p,o,v}...]} 批量补丁，结尾正文常藏在子操作里（漏了会截断）
// ⑤ {v:{message:{author:{role:"user"}...}}} 整条消息回显（含用户输入！deepText 抠 parts 会把
//    用户消息拼进回答造成重复）、{type:"input_message"/"title_generation"/...} 控制帧
// 规则：只收「v 是字符串且 o 缺省或为 append、p 缺省或指向 message/content/parts」的增量，
// patch 数组递归按同规则收；对象 v / 带 type 的帧一律不收。
function extractChatGPTMessageText(msg) {
  if (!msg || typeof msg !== 'object') return '';
  if (msg.author?.role && msg.author.role !== 'assistant') return '';
  if (msg.recipient && msg.recipient !== 'all') return '';
  const c = msg.content;
  if (!c || typeof c !== 'object') return '';
  if (c.content_type && c.content_type !== 'text' && c.content_type !== 'multimodal_text') return '';
  if (Array.isArray(c.parts)) {
    return c.parts
      .map((p) => (typeof p === 'string' ? p : (p && typeof p === 'object' && typeof p.text === 'string' ? p.text : '')))
      .join('');
  }
  return typeof c.text === 'string' ? c.text : '';
}

function isChatGPTVisibleAssistantMsg(msg) {
  if (!msg || typeof msg !== 'object') return null;
  if (msg.author?.role && msg.author.role !== 'assistant') return false;
  if (msg.recipient && msg.recipient !== 'all') return false;
  const ct = msg.content?.content_type;
  if (ct && ct !== 'text' && ct !== 'multimodal_text') return false;
  return true;
}

function parseChatGPTAnswer(raw) {
  if (!raw) return '';
  const pieces = [];
  let latestSnapshot = '';
  let activeAssistant = true;
  const isPartsPath = (p) => p === undefined || p === '' || /\/message\/content\/parts(?:\/\d+)?$/.test(String(p));
  const collectOp = (op) => {
    if (!op || typeof op !== 'object') return;
    if (op.o === 'patch' && Array.isArray(op.v)) {
      for (const sub of op.v) collectOp(sub);
      return;
    }
    if (op.v && typeof op.v === 'object' && !Array.isArray(op.v) && op.v.message) {
      const visible = isChatGPTVisibleAssistantMsg(op.v.message);
      if (visible !== null) activeAssistant = visible;
      const snap = extractChatGPTMessageText(op.v.message);
      if (snap) latestSnapshot = snap;
      return;
    }
    if (!activeAssistant || !isPartsPath(op.p)) return;
    if (typeof op.v === 'string') {
      if (op.o === 'replace') {
        pieces.length = 0;
        pieces.push(op.v);
      } else if (op.o === undefined || op.o === 'append' || op.o === 'add') {
        pieces.push(op.v);
      }
    } else if (Array.isArray(op.v) && (op.o === 'add' || op.o === 'replace') && /\/message\/content\/parts$/.test(String(op.p || ''))) {
      const joined = op.v.filter((x) => typeof x === 'string').join('');
      if (joined) {
        if (op.o === 'replace') pieces.length = 0;
        pieces.push(joined);
      }
    }
  };
  for (const line of String(raw).split(/\r?\n/)) {
    const m = line.match(/^data:\s?(.*)$/);
    if (!m) continue;
    const payload = m[1].trim();
    if (!payload || payload === '[DONE]') continue;
    const j = safeJson(payload);
    if (j === null || typeof j !== 'object' || j.type) continue;
    if (j.message && typeof j.message === 'object') {
      const visible = isChatGPTVisibleAssistantMsg(j.message);
      if (visible !== null) activeAssistant = visible;
      const snap = extractChatGPTMessageText(j.message);
      if (snap) latestSnapshot = snap;
      continue;
    }
    collectOp(j);
  }
  const streamed = pieces.join('');
  return streamed || latestSnapshot;
}

/**
 * 从 ChatGPT `/backend-api/conversation/<id>` 响应体 mapping 树中提取最新一轮已生成/完成的主体 assistant 回复。
 */
function extractChatGPTAssistantFromMapping(convJson, baselineMessageId = '') {
  if (!convJson || typeof convJson !== 'object' || !convJson.mapping || typeof convJson.mapping !== 'object') {
    return null;
  }
  const mapping = convJson.mapping;
  const chain = [];
  const visited = new Set();
  let curId = typeof convJson.current_node === 'string' ? convJson.current_node : '';
  while (curId && !visited.has(curId) && mapping[curId]) {
    visited.add(curId);
    chain.push(mapping[curId]);
    curId = mapping[curId].parent;
  }
  chain.reverse();

  let lastUserIdx = -1;
  for (let i = 0; i < chain.length; i += 1) {
    if (chain[i]?.message?.author?.role === 'user') lastUserIdx = i;
  }
  if (lastUserIdx < 0) return null;

  let lastAssistant = null;
  for (let i = lastUserIdx + 1; i < chain.length; i += 1) {
    const msg = chain[i]?.message;
    if (!msg || msg.author?.role !== 'assistant') continue;
    if (baselineMessageId && msg.id === baselineMessageId) continue;
    const text = extractChatGPTMessageText(msg).trim();
    if (!text) continue;
    const finished = msg.status === 'finished_successfully' || msg.end_turn === true;
    lastAssistant = {
      id: msg.id || '',
      text,
      finished,
      status: msg.status || '',
      endTurn: Boolean(msg.end_turn),
    };
  }
  return lastAssistant;
}

function genericParseAnswer(raw) {
  if (!raw) return '';
  raw = String(raw);
  const isSSE = /^\s*(data:|event:)/m.test(raw);
  if (isSSE) {
    const pieces = [];
    for (const line of raw.split(/\r?\n/)) {
      const m = line.match(/^data:\s?(.*)$/);
      if (!m) continue;
      const payload = m[1].trim();
      if (!payload || payload === '[DONE]') continue;
      const j = safeJson(payload);
      // extractPiece 只认识几种见过的帧形状（choices/delta/message.content 等）；有些站点
      // （如 longcat.chat）把真正的文本包在一层不认识的自定义字段里（如 event.content），
      // 逐帧兜底用 deepText 在 content/text/message 等常见键名下深搜最长字符串再试一次。
      const piece = j === null ? '' : (extractPiece(j) || deepText(j));
      if (piece) pieces.push(piece);
    }
    const out = reducePieces(pieces);
    if (out) return out;
    return '';
  }
  // 非 SSE：整体 JSON（对象或数组）
  // 状态类接口（chat/list、task-check 等路径里恰好带对话关键词的）返回 {"code":0,"message":"success"}，
  // deepText 会把 "success" 这类状态词从 message 键下抠出来当"回答"。提取结果若只是个孤零零的
  // 状态词就丢弃——真实回答不可能全文只有 "success"/"ok" 这几个字。
  const isStatusWord = (s) => /^(success|ok|done|finished|complete[d]?|true|false|null|none|error|fail(ed|ure)?|pending|processing|voiceCall)$/i.test(String(s || '').trim());
  const j = safeJson(raw);
  if (Array.isArray(j)) {
    const out = reducePieces(j.map(extractPiece));
    if (out && !isStatusWord(out)) return out;
    const dt = deepText(j); if (dt && !isStatusWord(dt)) return dt;
  } else if (j && typeof j === 'object') {
    const p = extractPiece(j); if (p && !isStatusWord(p)) return p;
    const dt = deepText(j); if (dt && !isStatusWord(dt)) return dt;
  }
  const trimmed = raw.trim();
  if (trimmed && trimmed.length >= 2 && trimmed.length <= 200000) {
    if (!/^\s*[<{[]/.test(trimmed) && !/^\s*(ok|pong|true|false|null)\s*$/i.test(trimmed)) {
      return trimmed;
    }
  }
  return '';
}

// ---------------- 通用解析：prompt ----------------
function genericParsePrompt(raw) {
  if (!raw) return '';
  const rawStr = String(raw);
  const trimmed = rawStr.trim();
  if (!trimmed) return '';
  const j = safeJson(raw);
  if (!j || typeof j !== 'object') return '';
  // messages 数组：优先最后一条 user/human
  if (Array.isArray(j.messages) && j.messages.length) {
    for (let i = j.messages.length - 1; i >= 0; i--) {
      const msg = j.messages[i] || {};
      const role = String(msg.role || msg.author || '').toLowerCase();
      if (role === 'user' || role === 'human') {
        const t = contentToText(msg.content); if (t) return t;
      }
    }
    const last = j.messages[j.messages.length - 1] || {};
    const t = contentToText(last.content); if (t) return t;
  }
  // 直白字段
  for (const k of ['prompt', 'text', 'query', 'input', 'question', 'content', 'message']) {
    if (typeof j[k] === 'string' && j[k].trim()) return j[k];
    if (j[k] && typeof j[k] === 'object') { const t = contentToText(j[k]); if (t) return t; }
  }
  if (trimmed && !/^[\[{]/.test(trimmed)) {
    try {
      const params = new URLSearchParams(trimmed);
      for (const key of ['prompt', 'text', 'query', 'input', 'question', 'content', 'message']) {
        const v = params.get(key);
        if (v && v.trim()) return v;
      }
    } catch (_) { }
    return trimmed;
  }
  return '';
}

function parseFormValue(raw, key) {
  try {
    const params = new URLSearchParams(String(raw || ''));
    return params.get(key) || '';
  } catch (_) { return ''; }
}

function textFromKimiBlocks(blocks) {
  if (!Array.isArray(blocks)) return '';
  return collapseText(blocks.map((b) => contentToText(b && b.text && b.text.content)));
}

function kimiEvents(raw) {
  return scanJsonValues(raw, ['{']).filter((x) => x && typeof x === 'object');
}

function parseKimiPrompt(_body, responseText) {
  const events = kimiEvents(responseText);
  for (let i = events.length - 1; i >= 0; i--) {
    const m = events[i] && events[i].message;
    if (m && String(m.role || '').toLowerCase() === 'user') {
      const t = textFromKimiBlocks(m.blocks);
      if (t) return t;
    }
  }
  return genericParsePrompt(_body);
}

function parseKimiAnswer(raw) {
  const pieces = [];
  for (const e of kimiEvents(raw)) {
    const b = e && e.block;
    const text = b && b.text && typeof b.text.content === 'string' ? b.text.content : '';
    if (text && /block\.text/.test(String(e.mask || ''))) pieces.push(text);
  }
  return pieces.join('');
}

function kimiConvId(url, body, responseText) {
  for (const e of kimiEvents(responseText)) {
    if (e && e.chat && typeof e.chat.id === 'string' && e.chat.id) return e.chat.id;
  }
  return genericConvId(url, body);
}

function parseNestedJsonString(value) {
  if (typeof value !== 'string') return null;
  const s = value.trim();
  if (!s || !/^[\[{]/.test(s)) return null;
  return safeJson(s);
}

function googleRpcPayloads(raw) {
  const out = [];
  for (const value of scanJsonValues(raw, ['['])) {
    if (!Array.isArray(value)) continue;
    for (const row of value) {
      if (!Array.isArray(row)) continue;
      const payload = row.find((x) => typeof x === 'string' && /^[\[{]/.test(x.trim()));
      const parsed = parseNestedJsonString(payload);
      if (parsed) out.push(parsed);
    }
  }
  return out;
}

function parseGeminiPrompt(body) {
  const freq = parseFormValue(body, 'f.req');
  const outer = safeJson(freq);
  if (Array.isArray(outer) && typeof outer[1] === 'string') {
    const inner = safeJson(outer[1]);
    if (Array.isArray(inner) && Array.isArray(inner[0]) && typeof inner[0][0] === 'string') return inner[0][0];
  }
  return genericParsePrompt(body);
}

function parseGeminiAnswer(raw) {
  const pieces = [];
  for (const payload of googleRpcPayloads(raw)) {
    const candidates = payload && payload[4];
    if (!Array.isArray(candidates)) continue;
    for (const cand of candidates) {
      if (Array.isArray(cand) && Array.isArray(cand[1])) {
        const t = collapseText(cand[1].filter((x) => typeof x === 'string'));
        if (t) pieces.push(t);
      }
    }
  }
  return reducePieces(pieces);
}

function geminiConvId(url, body, responseText) {
  for (const payload of googleRpcPayloads(responseText)) {
    if (Array.isArray(payload && payload[1])) {
      const id = payload[1].find((x) => typeof x === 'string' && /^[cr]_/.test(x));
      if (id) return id;
    }
  }
  return genericConvId(url, body);
}

function parseYuanbaoAnswer(raw) {
  const pieces = [];
  const lines = String(raw || '').split(/\r?\n/);
  for (const line of lines) {
    const m = line.match(/^data:\s*(.*)$/);
    if (!m) continue;
    const payload = m[1].trim();
    if (!payload || payload === '[DONE]' || /^\[[A-Z_]+:/i.test(payload) || /^\[plugin:/i.test(payload)) continue;
    const j = safeJson(payload);
    if (!j || typeof j !== 'object') continue;
    if (j.type === 'text' && typeof j.msg === 'string') {
      pieces.push(j.msg);
    }
    if ((j.type === 'deepSearchAgent' || j.type === 'agent') && Array.isArray(j.contents)) {
      for (const item of j.contents) {
        if (item && item.type !== 'think') {
          if (typeof item.text === 'string') pieces.push(item.text);
          else if (typeof item.content === 'string') pieces.push(item.content);
          else if (typeof item.msg === 'string') pieces.push(item.msg);
        }
      }
    }
  }
  if (pieces.length) return pieces.join('');

  // 兜底：完整 JSON 响应（如 /v1/detail 或非流式响应）
  const j = safeJson(raw);
  if (j && Array.isArray(j.convs)) {
    for (let i = j.convs.length - 1; i >= 0; i--) {
      const conv = j.convs[i];
      if (conv && conv.speaker === 'ai' && Array.isArray(conv.speechesV2)) {
        for (const sp of conv.speechesV2) {
          for (const c of sp.content || []) {
            if (c && c.type === 'text' && typeof c.msg === 'string') return c.msg;
            if (c && Array.isArray(c.contents)) {
              const subPieces = [];
              for (const item of c.contents) {
                if (item && item.type !== 'think' && typeof item.text === 'string') {
                  subPieces.push(item.text);
                }
              }
              if (subPieces.length) return subPieces.join('');
            }
          }
        }
      }
    }
  }
  return '';
}

// ---------------- 豆包（字节跳动）专用解析 ----------------
// 豆包 /chat/completion SSE 流协议：
// ① FULL_MSG_NOTIFY 中 user_type:1 是用户回显（含 raw JSON），严禁当作正文；user_type:2 若出现则为机器人整条快照
// ② STREAM_MSG_NOTIFY 在 user_type:2 (bot) 时携带首个文本块
// ③ STREAM_CHUNK (patch_object:1 等含 content_block) 携带分块/空格/切换块的文本增量（需跳过 patch_object:111 的 tts_content 镜像）
// ④ CHUNK_DELTA 携带其余 {"text":"..."} 文本增量（含纯换行 "\n"、"\n\n"）
function extractDoubaoBlocksText(blocks) {
  if (!Array.isArray(blocks)) return '';
  let out = '';
  for (const cb of blocks) {
    const t = cb && cb.content && cb.content.text_block && cb.content.text_block.text;
    if (typeof t === 'string' && t.length > 0) out += t;
  }
  return out;
}

function parseDoubaoAnswer(raw) {
  if (!raw) return '';
  const pieces = [];
  const fullBotSnapshots = [];
  let curEvent = '';
  for (const line of String(raw).split(/\r?\n/)) {
    const ev = line.match(/^event:\s*(.*)$/);
    if (ev) { curEvent = ev[1].trim(); continue; }
    const m = line.match(/^data:\s?(.*)$/);
    if (!m) continue;
    const payload = m[1].trim();
    if (!payload || payload === '{}' || payload === '[DONE]') continue;
    const j = safeJson(payload);
    if (!j || typeof j !== 'object') continue;

    if (curEvent === 'STREAM_MSG_NOTIFY') {
      if (j.meta && j.meta.user_type === 2 && j.content && Array.isArray(j.content.content_block)) {
        const t = extractDoubaoBlocksText(j.content.content_block);
        if (t) pieces.push(t);
      }
    } else if (curEvent === 'STREAM_CHUNK') {
      if (Array.isArray(j.patch_op)) {
        for (const op of j.patch_op) {
          if (!op || typeof op !== 'object' || op.patch_object === 111 || op.patch_type === 3) continue;
          const pv = op.patch_value;
          if (pv && Array.isArray(pv.content_block)) {
            const t = extractDoubaoBlocksText(pv.content_block);
            if (t) pieces.push(t);
          }
        }
      }
    } else if (curEvent === 'CHUNK_DELTA') {
      if (typeof j.text === 'string' && j.text.length > 0) pieces.push(j.text);
    } else if (curEvent === 'FULL_MSG_NOTIFY') {
      if (j.message && j.message.user_type === 2 && Array.isArray(j.message.content_block)) {
        const t = extractDoubaoBlocksText(j.message.content_block);
        if (t) fullBotSnapshots.push(t);
      }
    }
  }
  const streamed = joinDeltaPieces(pieces);
  const snapshot = fullBotSnapshots.length ? fullBotSnapshots[fullBotSnapshots.length - 1] : '';
  let ans = (snapshot && snapshot.length > streamed.length) ? snapshot : (streamed || snapshot);
  if (ans.startsWith('#') && !ans.startsWith('# ') && !ans.startsWith('##')) {
    ans = '# ' + ans.slice(1);
  }
  return ans;
}

function parseDoubaoPrompt(body) {
  const j = safeJson(body);
  if (!j || !Array.isArray(j.messages)) return '';
  for (let i = j.messages.length - 1; i >= 0; i--) {
    const m = j.messages[i];
    if (Array.isArray(m.content_block)) {
      for (const cb of m.content_block) {
        const t = cb && cb.content && cb.content.text_block && cb.content.text_block.text;
        if (typeof t === 'string' && t.trim()) return t.trim();
      }
    }
  }
  return '';
}

function doubaoConvId(url, body, res) {
  const bj = safeJson(body);
  if (bj && bj.client_meta && bj.client_meta.conversation_id) return String(bj.client_meta.conversation_id);
  const mRes = String(res || '').match(/"conversation_id"\s*:\s*"(\d+)"/);
  if (mRes) return mRes[1];
  const mUrl = String(url || '').match(/\/chat\/(\d{10,})/);
  if (mUrl) return mUrl[1];
  return genericConvId(url, body);
}

// ---------------- 通用解析：会话 id ----------------
function genericConvId(url, requestBody) {
  const patterns = [
    /chat_conversations\/([\w-]{6,})/i,
    /conversations?\/([\w-]{6,})/i,
    /threads?\/([\w-]{6,})/i,
    /sessions?\/([\w-]{6,})/i,
    /\/chat\/([\w-]{6,})/i,
    /\/c\/([\w-]{6,})/i,
  ];
  for (const re of patterns) { const m = String(url || '').match(re); if (m) return m[1]; }
  try {
    const u = new URL(url, 'https://_local_');
    for (const key of ['conversation_id', 'conversationId', 'chatId', 'chat_id', 'session_id', 'sessionId', 'thread_id']) {
      const v = u.searchParams.get(key); if (v) return v;
    }
  } catch (_) { }
  const j = safeJson(requestBody);
  if (j && typeof j === 'object') {
    for (const key of ['conversation_id', 'conversationId', 'chatId', 'chat_id', 'session_id', 'sessionId', 'thread_id']) {
      if (typeof j[key] === 'string' && j[key]) return j[key];
    }
  }
  return '';
}

// 是否像「一次对话请求」（避免采到埋点/静态资源）。页面 fetch 常用相对路径，不能要求 http 开头。
// 只测路径+query，不测整个 URL——很多站点域名本身就带「chat」（longcat.chat、chat.deepseek.com 等），
// 测整串会把该域名下所有不相关接口（session-list/task-check 这类轮询/状态查询）都误判成"像对话"，
// 通用解析器再从它们的 {"code":0,"message":"success"} 之类响应里瞎抠一个字段当成"回答"，脏数据混进对话记录。
function looksLikeChat(url, method) {
  if (method && String(method).toUpperCase() !== 'POST') return false;
  let pathAndQuery = url || '';
  try {
    const u = new URL(url, 'https://_local_');
    pathAndQuery = u.pathname + u.search;
  } catch (_) { }
  // "ask" 单独加词边界：不然 task-check/mask/gasket 这类词里都含 "ask" 子串，会被误判。
  return /(chat|completion|conversation|messages|generate|stream|prompt|\bask\b|send|reply)/i.test(pathAndQuery);
}

// ---------------- 站点适配器（仅在通用不够时覆盖） ----------------
// 每个适配器可选实现：test(host) / isChat(url) / convId(url,body) / parsePrompt(body) / parseAnswer(text)
const ADAPTERS = [
  {
    id: 'claude',
    test: (h) => /(^|\.)claude\.ai$/.test(h),
    isChat: (u) => /\/completion\b/.test(u) || /\/retry_completion\b/.test(u),
    convId: (u, b) => {
      const m = String(u).match(/chat_conversations\/([\w-]{6,})/);
      return m ? m[1] : genericConvId(u, b);
    },
    // Claude 的 prompt/answer 用通用解析即可（completion / content_block_delta 已覆盖）
  },
  {
    // DeepSeek 网页版实测协议：纯文本片段是 {"v":"..."} 且只有这一个字段；
    // 其余同样含 "v" 的帧都带着 "p"/"o"（如 {"p":"response/status","o":"SET","v":"FINISHED"}
    // 或 event:title 的 {"content":"..."}）是流程控制/自动生成标题，混进通用解析会把
    // "FINISHED"+标题 拼进回答尾巴。这里窄化只认「只有 v 一个字段」的帧。
    id: 'deepseek',
    test: (h) => /(^|\.)deepseek\.com$/.test(h),
    isChat: (u) => /completion|chat/i.test(u),
    convId: (u, b) => {
      const j = safeJson(b);
      if (j && (j.chat_session_id || j.session_id)) return j.chat_session_id || j.session_id;
      return genericConvId(u, b);
    },
    parseAnswer: (raw) => parseDeepseekAnswer(raw) || genericParseAnswer(raw),
  },
  {
    // ChatGPT web：/backend-api/f/conversation，新版 delta_encoding v1 协议见 parseChatGPTAnswer。
    // 会话 id：请求体只有续聊才带 conversation_id，新会话首轮要从响应帧里捞
    // （resume_conversation_token / delta / title_generation 等帧都带 conversation_id）。
    id: 'chatgpt',
    test: (h) => /(^|\.)(chatgpt\.com|chat\.openai\.com)$/.test(h),
    isChat: (u) => {
      let path = String(u || '');
      try { path = new URL(u, 'https://_local_').pathname; } catch (_) { }
      return /\/backend-api\/(f\/)?conversation\/?$/i.test(path);
    },
    convId: (u, b, r) => {
      const j = safeJson(b);
      if (j && j.conversation_id) return j.conversation_id;
      const m = String(r || '').match(/"conversation_id"\s*:\s*"([\w-]{6,})"/);
      return m ? m[1] : genericConvId(u, b);
    },
    parseAnswer: (raw) => {
      const s = String(raw || '');
      // 新协议有明确指纹（delta_encoding 握手帧）：命中就完全信任专用解析，
      // 即使为空也不回落通用解析——回落会把 "v1"/用户回显再糊进来
      if (/^event:\s*delta_encoding/m.test(s)) return parseChatGPTAnswer(s);
      return parseChatGPTAnswer(s) || genericParseAnswer(s);
    },
  },
  {
    // Kimi：/api/chat/<id>/completion/stream，SSE 里多为 {event:'cmpl', text:'...'}，通用 j.text 覆盖
    id: 'kimi',
    test: (h) => /(^|\.)(kimi\.moonshot\.cn|kimi\.com)$/.test(h),
    isChat: (u) => /ChatService\/Chat\b|\/completion\/stream\b/i.test(u),
    parsePrompt: parseKimiPrompt,
    parseAnswer: (raw) => parseKimiAnswer(raw) || genericParseAnswer(raw),
    convId: (u, b, r) => {
      const m = String(u).match(/\/chat\/([\w-]{6,})/);
      return m ? m[1] : kimiConvId(u, b, r);
    },
  },
  {
    id: 'qwen',
    test: (h) => /(^|\.)(tongyi\.aliyun\.com|qianwen\.com)$/.test(h),
    isChat: (u) => {
      if (/\/config\b|\/list\b|\/report\b|\/benefit\b|\/member\b|\/info\b|\/sidebar\b|\/session\/change\b|\/query\b|\/token\b/i.test(u)) return false;
      return /\/chat\b|\/completion\b|\/dialog\b/i.test(u);
    },
    convId: (u, b, r) => {
      const fromUrlOrBody = genericConvId(u, b);
      if (fromUrlOrBody) return fromUrlOrBody;
      const m = String(r || '').match(/"(?:sessionId|conversationId|chatId)"\s*:\s*"([\w-]{6,})"/i);
      return m ? m[1] : '';
    },
  },
  {
    id: 'doubao',
    test: (h) => /(^|\.)doubao\.com$/.test(h),
    isChat: (u) => {
      if (/\/break_stream_msg\b|\/conversation\/modify\b|\/mark_conv_read\b|\/send_rate_limit\b|\/conversation_info\b/i.test(u)) return false;
      return /\/chat\/completion\b/i.test(u);
    },
    parsePrompt: parseDoubaoPrompt,
    parseAnswer: (raw) => parseDoubaoAnswer(raw) || (/FULL_MSG_NOTIFY|CHUNK_DELTA|STREAM_CHUNK/.test(String(raw || '')) ? '' : genericParseAnswer(raw)),
    convId: doubaoConvId,
  },
  {
    id: 'yuanbao',
    test: (h) => /(^|\.)yuanbao\.tencent\.com$/.test(h),
    isChat: (u) => /\/api\/chat\/[\w-]+/i.test(u),
    parseAnswer: parseYuanbaoAnswer,
    convId: (u, b) => {
      const j = safeJson(b);
      if (j && typeof j.conversationId === 'string' && j.conversationId) return j.conversationId;
      const m = String(u || '').match(/\/api\/chat\/([\w-]+)/i);
      return m ? m[1] : genericConvId(u, b);
    },
  },
  {
    id: 'gemini',
    test: (h) => /(^|\.)gemini\.google\.com$/.test(h),
    isChat: (u) => /\/StreamGenerate\b/i.test(u),
    parsePrompt: parseGeminiPrompt,
    parseAnswer: (raw) => parseGeminiAnswer(raw) || genericParseAnswer(raw),
    convId: geminiConvId,
  },
  {
    id: 'xiaohongshu',
    test: (h) => /(^|\.)xiaohongshu\.com$/.test(h),
    isChat: (u) => /(ai_chat|chat|conversation|message|generate|stream|prompt|dialog|talk|assistant|aigc)/i.test(u),
  },
  {
    // 龙猫AI（美团）：SSE 帧 data:{...,"event":{"type":"content","content":"<增量>"}}。
    // 帧类型有 search（联网搜索，content.resultList 是引文片段，不能当回答）/ content（正文增量）
    // / finish（结束）。通用 deepText 兜底会把 search 引文和正文糊在一起，故只收 content 帧。
    id: 'longcat',
    test: (h) => /(^|\.)longcat\.chat$/.test(h),
    isChat: (u) => /\/chat-completion/i.test(u),
    convId: (u, b, r) => {
      const m = String(r || '').match(/"conversationId"\s*:\s*"([\w-]{6,})"/);
      return m ? m[1] : genericConvId(u, b);
    },
    parsePrompt: (b) => {
      const j = safeJson(b);
      return (j && typeof j.content === 'string' && j.content) || genericParsePrompt(b);
    },
    parseAnswer: (raw) => {
      const pieces = [];
      for (const line of String(raw || '').split(/\r?\n/)) {
        const m = line.match(/^data:\s?(.*)$/);
        if (!m) continue;
        const j = safeJson(m[1].trim());
        const ev = j && j.event;
        if (ev && ev.type === 'content' && typeof ev.content === 'string') pieces.push(ev.content);
      }
      return reducePieces(pieces) || genericParseAnswer(raw);
    },
  },
  // 私有格式（Gemini / 豆包 / 元宝 / 通义千问）等拿到真实 _raw_<host>.json 后再精确补 parseAnswer/convId。
];

// ---------------- 对外主函数 ----------------
function parseCapture({ url, method, requestBody, responseText }) {
  const host = hostOf(url);
  const ad = ADAPTERS.find((a) => { try { return a.test(host); } catch (_) { return false; } });

  let isChat;
  try { isChat = ad && ad.isChat ? ad.isChat(url) : looksLikeChat(url, method); } catch (_) { isChat = looksLikeChat(url, method); }
  if (!isChat) return { ok: false, host, adapter: ad ? ad.id : 'generic' };

  let prompt = '', answer = '', conversationId = '';
  try { prompt = (ad && ad.parsePrompt ? ad.parsePrompt(requestBody, responseText) : genericParsePrompt(requestBody)) || ''; } catch (_) { }
  try { answer = (ad && ad.parseAnswer ? ad.parseAnswer(responseText) : genericParseAnswer(responseText)) || ''; } catch (_) { }
  try { conversationId = (ad && ad.convId ? ad.convId(url, requestBody, responseText) : genericConvId(url, requestBody)) || ''; } catch (_) { }

  return { ok: !!(prompt || answer), host, adapter: ad ? ad.id : 'generic', conversationId, prompt, answer };
}

module.exports = {
  parseCapture,
  looksLikeChat,
  extractChatGPTAssistantFromMapping,
  // 供 shadow 桥 / 单测复用
  parseAnswer: genericParseAnswer,
  parsePrompt: genericParsePrompt,
  _internals: { extractPiece, reducePieces, joinDeltaPieces, deepText, genericConvId, contentToText, safeJson, ADAPTERS, extractChatGPTAssistantFromMapping },
};
