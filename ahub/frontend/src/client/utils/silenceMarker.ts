// 识别形如 [SILENCE] 的静默占位标记。要求方括号内的字母依次、连续出现
// （允许在被截断的流式片段中提前结束），但不会被单独的 "[" 或任意单字母误判。
const SILENCE_PREFIX = "SILENCE";

export function isSilenceMarker(text: string, { partial = false }: { partial?: boolean } = {}): boolean {
  const trimmed = (text || "").trim().toUpperCase();
  if (!trimmed.startsWith("[")) return false;
  let inner = trimmed.slice(1);
  if (inner.endsWith("]")) inner = inner.slice(0, -1);
  if (!inner) return false; // 单独的 "[" 不算
  if (!SILENCE_PREFIX.startsWith(inner)) return false; // 必须是 SILENCE 的真前缀
  if (partial) return true; // 流式中间态：允许标记还没打完
  return inner === SILENCE_PREFIX; // 终态要求完整的 SILENCE 单词
}

const SILENCE_TOKEN_RE = /^\[SILENCE\]\s*/i;

export function stripSilencePrefix(text: string): string {
  return text.replace(SILENCE_TOKEN_RE, "");
}

