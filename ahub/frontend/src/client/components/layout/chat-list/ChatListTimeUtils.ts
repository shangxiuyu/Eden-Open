import type { Session } from "@shared/types";

export function getSessionTimestamp(session?: Session | null): number {
  if (!session) return 0;
  const ts =
    session.lastMessage?.timestamp ||
    session.updatedAt ||
    session.createdAt ||
    (session as any).updated_at ||
    (session as any).created_at ||
    (session as any).metadata?.updatedAt ||
    (session as any).metadata?.createdAt ||
    0;

  if (typeof ts === "number") {
    return ts < 100000000000 ? ts * 1000 : ts;
  }
  if (typeof ts === "string") {
    const parsed = new Date(ts).getTime();
    if (!Number.isNaN(parsed) && parsed > 0) return parsed;
    const num = Number(ts);
    if (!Number.isNaN(num) && num > 0) {
      return num < 100000000000 ? num * 1000 : num;
    }
  }
  return 0;
}

export function formatSessionListTime(rawTimestamp?: number | string | Date | null): string {
  if (!rawTimestamp) return "";

  let timeMs = 0;
  if (typeof rawTimestamp === "number") {
    timeMs = rawTimestamp < 100000000000 ? rawTimestamp * 1000 : rawTimestamp;
  } else if (typeof rawTimestamp === "string") {
    const parsed = new Date(rawTimestamp).getTime();
    if (!Number.isNaN(parsed) && parsed > 0) {
      timeMs = parsed;
    } else {
      const num = Number(rawTimestamp);
      if (!Number.isNaN(num) && num > 0) {
        timeMs = num < 100000000000 ? num * 1000 : num;
      }
    }
  } else if (rawTimestamp instanceof Date) {
    timeMs = rawTimestamp.getTime();
  }

  if (!timeMs || Number.isNaN(timeMs) || timeMs <= 0) return "";

  const target = new Date(timeMs);
  const now = new Date();

  const targetYear = target.getFullYear();
  const currentYear = now.getFullYear();

  const targetDayStart = new Date(targetYear, target.getMonth(), target.getDate()).getTime();
  const todayStart = new Date(currentYear, now.getMonth(), now.getDate()).getTime();
  const dayDiff = Math.round((todayStart - targetDayStart) / (24 * 60 * 60 * 1000));

  // 今天：显示具体时间（如 14:30）
  if (dayDiff === 0) {
    const hours = String(target.getHours()).padStart(2, "0");
    const minutes = String(target.getMinutes()).padStart(2, "0");
    return `${hours}:${minutes}`;
  }

  // 昨天：显示 "昨天"
  if (dayDiff === 1) {
    return "昨天";
  }

  // 同一周内（2-6天前且在同一自然周）：显示星期几
  const currentDayOfWeek = now.getDay() === 0 ? 7 : now.getDay();
  if (dayDiff > 1 && dayDiff < currentDayOfWeek) {
    const weekDays = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
    return weekDays[target.getDay()];
  }

  // 同一年内更早时间：显示 M月d日（如 9月11日）
  if (targetYear === currentYear) {
    return `${target.getMonth() + 1}月${target.getDate()}日`;
  }

  // 跨年：显示 yyyy/M/d
  return `${targetYear}/${target.getMonth() + 1}/${target.getDate()}`;
}

export function displayableHeartbeatMessage(content: unknown): string | null {
  if (typeof content !== "string") return null;
  const raw = content.trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/i, "");
  if (!/["']?should[_-]?send["']?\s*:/i.test(raw)) return null;
  try {
    const decision = JSON.parse(raw);
    if (!decision || typeof decision !== "object" || !("should_send" in decision)) return null;
    return decision.should_send && typeof decision.message === "string"
      ? decision.message.trim()
      : "";
  } catch {
    return null;
  }
}

export function getLatestPreviewLine(text?: string): string {
  if (!text) return "";
  const lines = text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length === 0) return "";
  return lines[lines.length - 1];
}
