'use strict';
/**
 * 采集数据合并逻辑（纯函数，可单测）。混合策略：网络采集更干净 → 优先；DOM 兜底可补全不完整 network 会话。
 * 存储格式：data = { <convId>: { url, title, updatedAt, source:'network'|'dom'|'mixed', messages:[{role,content}] } }
 */

// 网络拦截：把一次对话(prompt/answer)追加进会话，标记 network。若该会话原是 dom，网络覆盖之。
function mergeNetworkTurn(data, { cid, url, prompt, answer, ts }) {
  data = data || {};
  const prev = data[cid] && (data[cid].source === 'network' || data[cid].source === 'mixed')
    ? data[cid]
    : { url: url || '', title: (data[cid] && data[cid].title) || '', messages: [], source: 'network' };
  prev.source = 'network';
  if (url) prev.url = url;
  const have = new Set((prev.messages || []).map((m) => m.role + ':' + m.content));
  if (prompt && !have.has('user:' + prompt)) prev.messages.push({ role: 'user', content: prompt });
  if (answer && !have.has('assistant:' + answer)) prev.messages.push({ role: 'assistant', content: answer });
  prev.updatedAt = ts || Date.now();
  data[cid] = prev;
  return { data, changed: true };
}

function hasAssistant(messages) {
  return Array.isArray(messages) && messages.some((m) => m && m.role === 'assistant' && m.content);
}

function mergeMessagesByContent(a, b) {
  const out = [];
  const seen = new Set();
  for (const m of [...(a || []), ...(b || [])]) {
    if (!m || !m.role || !m.content) continue;
    const key = m.role + ':' + m.content;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ role: m.role, content: m.content });
  }
  return out;
}

function messageKey(m) {
  return (m && m.role ? m.role : '') + ':' + (m && m.content ? m.content : '');
}

function mergeSlidingDomSnapshot(prevMessages, nextMessages) {
  const prev = Array.isArray(prevMessages) ? prevMessages : [];
  const next = Array.isArray(nextMessages) ? nextMessages : [];
  let overlap = 0;
  const max = Math.min(prev.length, next.length);
  for (let size = max; size > 0; size--) {
    let ok = true;
    for (let i = 0; i < size; i++) {
      if (messageKey(prev[prev.length - size + i]) !== messageKey(next[i])) {
        ok = false;
        break;
      }
    }
    if (ok) {
      overlap = size;
      break;
    }
  }
  if (overlap > 0) return prev.concat(next.slice(overlap));
  return mergeMessagesByContent(prev, next);
}

// 关于这场对话的元信息，重建对象时要一起带上。aliases 记的是「同一场对话
// 曾经用过的其他 id」——合并会把落败的 cid 从存储里删掉，不留下来就等于把
// 一条身份线索丢了，后端也就无从知道两个 id 是一回事。
function carriedMeta(prev) {
  const out = {};
  if (prev && Array.isArray(prev.aliases) && prev.aliases.length) out.aliases = prev.aliases;
  return out;
}

function aliasList(winnerCid, winner, loserCid, loser) {
  const out = new Set(Array.isArray(winner.aliases) ? winner.aliases : []);
  for (const a of Array.isArray(loser && loser.aliases) ? loser.aliases : []) out.add(a);
  if (loserCid) out.add(loserCid);
  if (loser && loser.url) out.add(loser.url);
  out.delete(winnerCid);
  if (winner && winner.url) out.delete(winner.url);
  return Array.from(out).filter(Boolean);
}

// DOM 抓取：整段会话快照 upsert。完整 network 不覆盖；半截 network（常见：只有 user）允许 DOM 补全 AI 回复。
function mergeDomConv(data, { cid, url, title, messages, ts }) {
  data = data || {};
  if (!Array.isArray(messages) || messages.length === 0) return { data, changed: false };
  if (data[cid] && data[cid].source === 'network') {
    const prev = data[cid];
    if (!hasAssistant(messages) || (hasAssistant(prev.messages) && (prev.messages || []).length >= messages.length)) {
      return { data, changed: false };
    }
    const merged = mergeMessagesByContent(prev.messages, messages);
    const prevSig = JSON.stringify(prev.messages || []);
    const nextSig = JSON.stringify(merged);
    if (prevSig === nextSig) return { data, changed: false };
    data[cid] = {
      ...carriedMeta(prev),
      url: prev.url || url || '',
      title: prev.title || title || '',
      updatedAt: ts || Date.now(),
      messages: merged,
      source: 'mixed',
    };
    return { data, changed: true };
  }
  if (data[cid] && data[cid].source === 'dom') {
    const prev = data[cid];
    const prevMessages = Array.isArray(prev.messages) ? prev.messages : [];
    if (messages.length < prevMessages.length) {
      const merged = mergeSlidingDomSnapshot(prevMessages, messages);
      const prevSig = JSON.stringify(prevMessages);
      const nextSig = JSON.stringify(merged);
      if (prevSig === nextSig) return { data, changed: false };
      data[cid] = {
        ...carriedMeta(prev),
        url: prev.url || url || '',
        title: prev.title || title || '',
        updatedAt: ts || Date.now(),
        messages: merged,
        source: 'dom',
      };
      return { data, changed: true };
    }
  }
  const prevSig = data[cid] ? JSON.stringify(data[cid].messages) : '';
  const nextSig = JSON.stringify(messages);
  if (prevSig === nextSig) return { data, changed: false };
  data[cid] = { ...carriedMeta(data[cid]), url: url || '', title: title || '', updatedAt: ts || Date.now(), messages, source: 'dom' };
  return { data, changed: true };
}

function normalizeForMatch(s) {
  return String(s == null ? '' : s).replace(/\s+/g, ' ').trim().toLowerCase();
}
function lastUserMessage(messages) {
  const arr = Array.isArray(messages) ? messages : [];
  for (let i = arr.length - 1; i >= 0; i--) {
    if (arr[i] && arr[i].role === 'user' && arr[i].content) return normalizeForMatch(arr[i].content);
  }
  return '';
}
const SOURCE_RANK = { network: 2, mixed: 1, dom: 0 };

// 同一场对话可能被 network(会话id来自请求体，如 DeepSeek 的 chat_session_id) 和
// DOM(会话id只能从页面 url 兜底算) 分别存进两个不同的 cid —— 二者拿不到共同的会话 id
// 时无法在 mergeNetworkTurn/mergeDomConv 里天然合并，导致列表出现内容相同的重复卡片。
// 这里在每次写入后，按「最后一条用户消息内容相同 + 更新时间相近」把落在别的 cid 下的
// 同一场对话收编进来：保留信息更全的一份（network > mixed > dom；标题取非空的一个）。
function dedupeByContent(data, justCid, windowMs) {
  windowMs = windowMs == null ? 5 * 60 * 1000 : windowMs;
  data = data || {};
  let currentCid = justCid;
  const initialTarget = data[currentCid];
  if (!initialTarget) return { data, mergedInto: currentCid };
  const targetUser = lastUserMessage(initialTarget.messages);
  if (!targetUser) return { data, mergedInto: currentCid };
  for (const otherCid of Object.keys(data)) {
    if (otherCid === currentCid || !data[otherCid]) continue;
    const target = data[currentCid];
    if (!target) break;
    const other = data[otherCid];
    if (Math.abs((other.updatedAt || 0) - (target.updatedAt || 0)) > windowMs) continue;
    if (lastUserMessage(other.messages) !== targetUser) continue;
    const keepCurrent = (SOURCE_RANK[target.source] || 0) >= (SOURCE_RANK[other.source] || 0);
    const winnerCid = keepCurrent ? currentCid : otherCid;
    const loserCid = keepCurrent ? otherCid : currentCid;
    const winner = data[winnerCid];
    const loser = data[loserCid];
    data[winnerCid] = {
      url: winner.url || loser.url || '',
      title: winner.title || loser.title || '',
      updatedAt: Math.max(winner.updatedAt || 0, loser.updatedAt || 0),
      messages: winner.messages,
      source: winner.source === 'network' && loser.source !== 'network' ? 'mixed' : winner.source,
      // loserCid 马上就要从存储里消失，但它是同一场对话的另一个 id。
      // 记在赢家身上，后端才能把两个 id 归到同一场对话，而不是各自建一条。
      aliases: aliasList(winnerCid, winner, loserCid, loser),
    };
    delete data[loserCid];
    currentCid = winnerCid;
  }
  return { data, mergedInto: currentCid };
}

function toSortedConversations(data) {
  return Object.entries(data || {})
    .map(([convId, v]) => ({ convId, ...v }))
    .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
}

module.exports = { mergeNetworkTurn, mergeDomConv, dedupeByContent, toSortedConversations };
