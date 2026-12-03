
import { MOMENTS_BACKGROUNDS } from "./momentsBackgrounds";

export const CHAT_BACKGROUND_PRESETS = MOMENTS_BACKGROUNDS;

const CHAT_BG_STORAGE_PREFIX = "ahub_chat_bg_";

export function getChatBackgroundUrl(
  sessionId: string | undefined,
  metadata?: Record<string, any> | null
): string | undefined {
  if (!sessionId || typeof window === "undefined") return undefined;

  const custom = window.localStorage.getItem(CHAT_BG_STORAGE_PREFIX + sessionId);
  if (custom) return custom;

  const metaUrl = metadata?.chatBackground;
  if (typeof metaUrl === "string" && metaUrl) return metaUrl;

  return undefined;
}

export function isPresetBackground(url: string | undefined): boolean {
  return !!url && CHAT_BACKGROUND_PRESETS.includes(url);
}

export function isCustomBackground(url: string | undefined): boolean {
  return !!url && url.startsWith("data:");
}

export function storeChatBackgroundUrl(
  sessionId: string | undefined,
  url: string,
  isCustom = false
) {
  if (!sessionId || typeof window === "undefined") return;

  if (isCustom) {
    window.localStorage.setItem(CHAT_BG_STORAGE_PREFIX + sessionId, url);
  } else {
    window.localStorage.removeItem(CHAT_BG_STORAGE_PREFIX + sessionId);
  }
}

export function clearChatBackground(sessionId: string | undefined) {
  if (!sessionId || typeof window === "undefined") return;
  window.localStorage.removeItem(CHAT_BG_STORAGE_PREFIX + sessionId);
}

export function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(new Error("读取图片失败"));
    reader.readAsDataURL(file);
  });
}
