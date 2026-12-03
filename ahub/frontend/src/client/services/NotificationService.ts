import { useEdenStore } from "@/store/useEdenStore";
import { useUiSettingsStore } from "@/store/uiSettingsStore";

export interface NotifyMessageOptions {
  sessionId: string;
  senderName?: string;
  content: string;
}

/**
 * Clean and truncate message text for notification preview.
 */
export function formatNotificationBody(content: string, maxLength = 80): string {
  if (!content) return "";
  // 1. Replace images and links without matching nested brackets
  const stripped = content
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "[图片]")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/```[\s\S]*?```/g, "[代码块]")
    .replace(/#+\s+/g, "")
    .replace(/[*_~`>]/g, "")
    .replace(/\s+/g, " ")
    .trim();

  if (stripped.length <= maxLength) {
    return stripped;
  }
  return stripped.slice(0, maxLength) + "…";
}

export class NotificationService {
  private static initialized = false;
  private static cleanupDesktopListener: (() => void) | null = null;

  /**
   * Initialize desktop notification click listener if in Electron runtime.
   */
  static init(): void {
    if (this.initialized) return;
    this.initialized = true;

    const desktop = typeof window !== "undefined" ? (window as any).ahubDesktop : null;
    if (desktop?.onNotificationClick) {
      this.cleanupDesktopListener = desktop.onNotificationClick((payload: { sessionId?: string }) => {
        if (payload?.sessionId) {
          useEdenStore.getState().setActiveSessionId(payload.sessionId);
          if (typeof window !== "undefined" && window.location.pathname !== "/chatroom") {
            window.dispatchEvent(
              new CustomEvent("eden:navigate", { detail: { path: "/chatroom" } })
            );
          }
        }
      });
    }
  }

  static shutdown(): void {
    if (this.cleanupDesktopListener) {
      this.cleanupDesktopListener();
      this.cleanupDesktopListener = null;
    }
    this.initialized = false;
  }

  /**
   * Request browser notification permission if available.
   */
  static async requestPermission(): Promise<NotificationPermission | "unsupported"> {
    if (typeof window === "undefined" || !("Notification" in window)) {
      return "unsupported";
    }
    try {
      return await window.Notification.requestPermission();
    } catch {
      return "denied";
    }
  }

  /**
   * Whether incoming message qualifies for a system notification.
   */
  static shouldNotify(sessionId: string): boolean {
    const enabled = useUiSettingsStore.getState().messageNotifications;
    if (!enabled) return false;

    // If app is currently visible and active session is the same, no need to interrupt
    const isAppFocused =
      typeof document !== "undefined" && !document.hidden && document.hasFocus();
    const activeSessionId = useEdenStore.getState().activeSessionId;

    if (isAppFocused && activeSessionId === sessionId) {
      return false;
    }

    return true;
  }

  /**
   * Dispatch a system notification (macOS Electron native banner or Web Notification).
   */
  static notifyNewMessage(options: NotifyMessageOptions): boolean {
    const { sessionId, senderName, content } = options;
    if (!this.shouldNotify(sessionId)) {
      return false;
    }

    const title = senderName ? `${senderName}` : "Eden AI";
    const body = formatNotificationBody(content);

    // 1. Electron Desktop Runtime
    const desktop = typeof window !== "undefined" ? (window as any).ahubDesktop : null;
    if (desktop?.notifyMessage) {
      desktop.notifyMessage({
        title,
        body,
        sessionId,
      });
      return true;
    }

    // 2. Web Browser Fallback
    if (
      typeof window !== "undefined" &&
      "Notification" in window &&
      window.Notification.permission === "granted"
    ) {
      try {
        const notif = new window.Notification(title, {
          body,
          icon: "/favicon.ico",
        });
        notif.onclick = () => {
          window.focus();
          if (sessionId) {
            useEdenStore.getState().setActiveSessionId(sessionId);
            if (window.location.pathname !== "/chatroom") {
              window.dispatchEvent(
                new CustomEvent("eden:navigate", { detail: { path: "/chatroom" } })
              );
            }
          }
        };
        return true;
      } catch {
        return false;
      }
    }

    return false;
  }
}
