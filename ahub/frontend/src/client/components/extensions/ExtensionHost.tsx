import React, { useEffect, useRef, useState } from "react";
import type { EdenExtensionManifest, SidecarExtensionProps } from "../../types/extension";
import { extensionBridge } from "../../services/extensionBridge";
import { useMemoStore } from "../../store/memoStore";
import { TreeSidecar } from "./builtin/TreeSidecar";
import { LiveBlackboard } from "./builtin/LiveBlackboard";
import { TaskSidecar } from "./builtin/TaskSidecar";
import { QuestionStickyCard } from "./builtin/QuestionStickyCard";
import { AlertCircle, Loader2 } from "lucide-react";

interface ExtensionHostProps extends SidecarExtensionProps {
  manifest: EdenExtensionManifest;
}

export const ExtensionHost: React.FC<ExtensionHostProps> = (props) => {
  const { manifest } = props;
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const [iframeLoaded, setIframeLoaded] = useState(false);

  // 1. 原生内置插件渲染映射
  if (manifest.entry.type === "builtin") {
    switch (manifest.entry.componentKey) {
      case "tree":
        return <TreeSidecar {...props} />;
      case "blackboard":
        return <LiveBlackboard {...props} />;
      case "task":
        return <TaskSidecar {...props} />;
      case "question":
        return <QuestionStickyCard {...props} />;
      default:
        return (
          <div className="flex flex-col items-center justify-center h-full p-6 text-center text-premium-text-secondary">
            <AlertCircle className="size-8 text-amber-400 mb-2" />
            <p className="text-xs">未找到指定的内置组件: {manifest.entry.componentKey}</p>
          </div>
        );
    }
  }

  // 2. 本地微应用类型渲染 (Mini-Program)
  if (manifest.entry.type === "mini-program") {
    const miniAppUrl = `/mini_programs/${manifest.entry.appId}/index.html`;
    return (
      <div className="relative w-full h-full bg-background overflow-hidden">
        <iframe
          ref={iframeRef}
          src={miniAppUrl}
          className="w-full h-full border-none"
          sandbox="allow-scripts allow-forms allow-same-origin allow-popups"
          title={manifest.name}
        />
      </div>
    );
  }

  // 3. 用户/线上第三方自定义插件渲染 (Iframe 沙箱 + Bridge 接入)
  if (manifest.entry.type === "iframe") {
    const targetUrl = manifest.entry.url;

    useEffect(() => {
      // 监听来自该自定义插件的跨域安全通信
      const unsubscribe = extensionBridge.on(manifest.id, async (message) => {
        // 权限校验拦截：发消息
        if (message.type === "EDEN_EXT_SEND_MESSAGE") {
          if (!extensionBridge.verifyPermission(manifest, "chat:send")) {
            console.warn(`[ExtensionHost] 插件 ${manifest.name} 尝试发消息，但未获得 chat:send 权限！`);
            return;
          }
          if (message.payload?.content) {
            props.onSendMessage(message.payload.content, message.payload.mentions);
          }
        }
        // 跨域便签双向保存
        if (message.type === "EDEN_MEMO_SAVE") {
          try {
            await useMemoStore.getState().saveMemoToServer(
              props.sessionId,
              manifest.id,
              typeof message.payload?.content === "string"
                ? message.payload.content
                : JSON.stringify(message.payload?.content || {}),
              manifest.name,
              message.payload?.contentType || "text/markdown"
            );
          } catch (err) {
            console.warn(`[ExtensionHost] Failed to handle EDEN_MEMO_SAVE:`, err);
          }
        }
      });

      // 监听全局便签更新事件，向 Iframe 派发
      const handleMemoUpdate = (evt: Event) => {
        const customEvt = evt as CustomEvent;
        if (customEvt.detail?.sessionId === props.sessionId && customEvt.detail?.memoId === manifest.id) {
          extensionBridge.postToIframe(iframeRef.current, manifest.id, "EDEN_MEMO_UPDATED", customEvt.detail);
        }
      };
      window.addEventListener("eden:memo:updated", handleMemoUpdate);

      return () => {
        unsubscribe();
        window.removeEventListener("eden:memo:updated", handleMemoUpdate);
      };
    }, [manifest.id, manifest.name, props.sessionId, props.onSendMessage]);

    const handleIframeLoad = () => {
      setIframeLoaded(true);
      // 宿主向 Iframe 发送握手初始化数据，包含当前最新聊天消息与当前插件便签数据
      const memo = useMemoStore.getState().getMemo(props.sessionId, manifest.id);
      extensionBridge.postToIframe(iframeRef.current, manifest.id, "EDEN_EXT_INIT", {
        sessionId: props.sessionId,
        sessionName: props.sessionName,
        isGroupChat: props.isGroupChat,
        activeAgents: props.activeAgents,
        memo: memo || null,
        messages: (props.messages || []).slice(-15).map((m: any) => ({
          sender: m.sender || (m.isUser ? "user" : "assistant"),
          content: m.content || "",
        })),
      });
    };

    // 监听群聊消息更新，通知自定义插件
    useEffect(() => {
      if (iframeLoaded && iframeRef.current) {
        extensionBridge.postToIframe(iframeRef.current, manifest.id, "EDEN_EXT_CONTEXT_UPDATE", {
          messages: (props.messages || []).slice(-15).map((m: any) => ({
            sender: m.sender || (m.isUser ? "user" : "assistant"),
            content: m.content || "",
          })),
        });
      }
    }, [props.messages, iframeLoaded, manifest.id]);

    return (
      <div className="relative w-full h-full bg-background overflow-hidden">
        {!iframeLoaded && (
          <div className="absolute inset-0 flex items-center justify-center bg-background/80 backdrop-blur-sm z-10">
            <Loader2 className="size-6 text-primary animate-spin" />
          </div>
        )}
        <iframe
          ref={iframeRef}
          src={targetUrl}
          onLoad={handleIframeLoad}
          className="w-full h-full border-none"
          sandbox="allow-scripts allow-forms allow-same-origin allow-popups"
          title={manifest.name}
        />
      </div>
    );
  }

  return null;
};
