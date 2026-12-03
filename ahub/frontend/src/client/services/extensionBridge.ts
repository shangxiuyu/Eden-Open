import type { BridgeMessage, EdenExtensionManifest } from "../types/extension";

export type BridgeEventHandler = (message: BridgeMessage) => void;

export class ExtensionBridge {
  private static instance: ExtensionBridge;
  private listeners: Map<string, Set<BridgeEventHandler>> = new Map();
  private originWhitelist: Set<string> = new Set(["*"]); // 可在生产环境中配置信任域名

  private constructor() {
    if (typeof window !== "undefined") {
      window.addEventListener("message", this.handleWindowMessage.bind(this));
    }
  }

  public static getInstance(): ExtensionBridge {
    if (!ExtensionBridge.instance) {
      ExtensionBridge.instance = new ExtensionBridge();
    }
    return ExtensionBridge.instance;
  }

  /**
   * 监听来自指定插件或所有插件的消息
   */
  public on(pluginId: string, handler: BridgeEventHandler): () => void {
    if (!this.listeners.has(pluginId)) {
      this.listeners.set(pluginId, new Set());
    }
    this.listeners.get(pluginId)!.add(handler);

    return () => {
      this.listeners.get(pluginId)?.delete(handler);
    };
  }

  /**
   * 宿主主动向特定沙箱 Iframe 派发事件
   */
  public postToIframe(
    iframeElement: HTMLIFrameElement | null,
    pluginId: string,
    type: BridgeMessage["type"],
    payload?: any
  ): void {
    if (!iframeElement || !iframeElement.contentWindow) return;

    const message: BridgeMessage = {
      source: "eden-host",
      pluginId,
      type,
      payload,
    };

    iframeElement.contentWindow.postMessage(message, "*");
  }

  /**
   * 校验插件调用权限
   */
  public verifyPermission(
    manifest: EdenExtensionManifest,
    requiredPermission: string
  ): boolean {
    if (manifest.isBuiltin) return true; // 内置插件默认信任
    if (!manifest.permissions) return false;
    return manifest.permissions.includes(requiredPermission as any);
  }

  /**
   * 处理 window 接收到的 postMessage
   */
  private handleWindowMessage(event: MessageEvent): void {
    const data = event.data;
    // 基础契约格式校验
    if (!data || data.source !== "eden-extension" || !data.pluginId || !data.type) {
      return;
    }

    const pluginId = data.pluginId;
    // 分发给插件专属监听器
    const handlers = this.listeners.get(pluginId);
    if (handlers && handlers.size > 0) {
      handlers.forEach((h) => {
        try {
          h(data);
        } catch (err) {
          console.error(`[ExtensionBridge] Error executing handler for ${pluginId}:`, err);
        }
      });
    }

    // 分发给全局监听器 ("*")
    const globalHandlers = this.listeners.get("*");
    if (globalHandlers && globalHandlers.size > 0) {
      globalHandlers.forEach((h) => {
        try {
          h(data);
        } catch (err) {
          console.error(`[ExtensionBridge] Error executing global handler:`, err);
        }
      });
    }
  }

  public destroy(): void {
    if (typeof window !== "undefined") {
      window.removeEventListener("message", this.handleWindowMessage.bind(this));
    }
    this.listeners.clear();
  }
}

export const extensionBridge = ExtensionBridge.getInstance();
