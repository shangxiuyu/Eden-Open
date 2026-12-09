import React, { useRef, useState, useEffect } from "react";
import { useExtensionStore } from "../../store/extensionStore";
import { useEdenStore } from "../../store/useEdenStore";
import { useMemoStore } from "../../store/memoStore";
import {
  resolveRoomExtensionMap,
  isTaskRelatedSession,
  isSecretarySession,
  isSystemPlaceholderMemo,
} from "../../utils/roomExtensionScope";
import type { SidecarExtensionProps } from "../../types/extension";
import { ExtensionHost } from "./ExtensionHost";
import { X, Maximize2, Minimize2, RotateCw, Brain, GitBranch, Workflow, ClipboardList, ShieldCheck, Zap, Globe } from "lucide-react";
import { cn } from "@/lib/utils";

interface ChatExtensionSidecarProps extends Omit<SidecarExtensionProps, "onCloseSidecar" | "onMaximizeSidecar"> {
  className?: string;
  embedded?: boolean;
}

export const ChatExtensionSidecar: React.FC<ChatExtensionSidecarProps> = (props) => {
  const extensions = useExtensionStore((state) => state.extensions);
  const sessionExtensionVisibility = useExtensionStore((state) => state.sessionExtensionVisibility);
  const activeExtensionId = useExtensionStore((state) => state.activeExtensionId);
  const isSidecarOpen = useExtensionStore((state) => state.isSidecarOpen);
  const isMaximized = useExtensionStore((state) => state.isMaximized);
  const panelWidths = useExtensionStore((state) => state.panelWidths);
  const setPanelWidth = useExtensionStore((state) => state.setPanelWidth);
  const closeSidecar = useExtensionStore((state) => state.closeSidecar);
  const toggleMaximize = useExtensionStore((state) => state.toggleMaximize);
  const sessions = useEdenStore((state) => state.sessions);

  // 会话切换感知：按聊天室独立隔离插件。如果目标会话未启用当前展开的插件，自动收起侧边栏
  const prevSessionIdRef = useRef(props.sessionId);
  useEffect(() => {
    if (prevSessionIdRef.current !== props.sessionId) {
      prevSessionIdRef.current = props.sessionId;
      const targetSession = sessions.find((s) => s.id === props.sessionId);
      const targetHasChildTasks = Boolean(
        props.sessionId && sessions.some((s) => (s as any)?.metadata?.parent_session_id === props.sessionId)
      );
      const targetTaskMemo = props.sessionId
        ? useMemoStore.getState().getMemo(props.sessionId, "eden.builtin.task")
        : undefined;
      const targetHasTask = Boolean(targetTaskMemo?.content && !isSystemPlaceholderMemo(targetTaskMemo.content));

      const targetMap = resolveRoomExtensionMap(
        sessionExtensionVisibility,
        targetSession,
        props.sessionId,
        {
          hasChildTasks: targetHasChildTasks,
          hasSubstantiveTaskMemo: targetHasTask,
        }
      );
      
      // 特殊保护：若当前展开的是支线插件，且目标会话属于支线/任务会话族群或秘书统筹会话，绝对保持展开
      const isTaskRelated = isTaskRelatedSession(targetSession, {
        hasChildTasks: targetHasChildTasks,
        hasSubstantiveTaskMemo: targetHasTask,
      });
      if (activeExtensionId === "eden.builtin.task" && isTaskRelated) {
        return;
      }

      if (activeExtensionId && !targetMap[activeExtensionId]) {
        closeSidecar();
      }
    }
  }, [props.sessionId, activeExtensionId, sessionExtensionVisibility, sessions, closeSidecar]);

  const activeManifest = extensions.find((ext) => ext.id === activeExtensionId);

  // 严格检查当前展开的插件是否在当前聊天室/会话中被开启（按房间独立隔离）
  const currentSession = sessions.find((s) => s.id === props.sessionId);
  const currentSessionId = props.sessionId || currentSession?.id;
  const currentHasChildTasks = Boolean(
    currentSessionId && sessions.some((s) => (s as any)?.metadata?.parent_session_id === currentSessionId)
  );
  const currentTaskMemo = currentSessionId
    ? useMemoStore.getState().getMemo(currentSessionId, "eden.builtin.task")
    : undefined;
  const currentHasTask = Boolean(currentTaskMemo?.content && !isSystemPlaceholderMemo(currentTaskMemo.content));

  const sessionMap = resolveRoomExtensionMap(
    sessionExtensionVisibility,
    currentSession,
    props.sessionId,
    {
      hasChildTasks: currentHasChildTasks,
      hasSubstantiveTaskMemo: currentHasTask,
    }
  );
  const isAllowedInSession = Boolean(
    activeManifest &&
      (activeManifest.isBuiltin ||
        (activeExtensionId && !!sessionMap[activeExtensionId]) ||
        (activeExtensionId === "eden.builtin.task" &&
          isTaskRelatedSession(currentSession, {
            hasChildTasks: currentHasChildTasks,
            hasSubstantiveTaskMemo: currentHasTask,
          })))
  );


  // 默认宽度回退
  const defaultWidth = activeManifest?.defaultWidth || 380;
  const currentWidth = activeExtensionId ? (panelWidths[activeExtensionId] || defaultWidth) : defaultWidth;

  const [resizingWidth, setResizingWidth] = useState<number | null>(null);
  const [isResizing, setIsResizing] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const minWidth = activeManifest?.minWidth || 280;
  const maxWidth = activeManifest?.maxWidth || 760;

  // 鼠标拖拽左边缘调整宽度
  const handleMouseDown = (e: React.MouseEvent) => {
    e.preventDefault();
    setIsResizing(true);
    const startX = e.clientX;
    const startWidth = resizingWidth ?? currentWidth;

    const handleMouseMove = (moveEvent: MouseEvent) => {
      const deltaX = startX - moveEvent.clientX;
      const nextWidth = Math.min(Math.max(startWidth + deltaX, minWidth), maxWidth);
      setResizingWidth(nextWidth);
    };

    const handleMouseUp = (upEvent: MouseEvent) => {
      setIsResizing(false);
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";

      const deltaX = startX - upEvent.clientX;
      const finalWidth = Math.min(Math.max(startWidth + deltaX, minWidth), maxWidth);
      if (activeExtensionId) {
        setPanelWidth(activeExtensionId, finalWidth);
      }
      setResizingWidth(null);
    };

    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
  };

  const renderIcon = (iconName?: string) => {
    switch (iconName) {
      case "GitBranch":
      case "Brain":
        return <GitBranch size={15} className="text-emerald-400" />;
      case "Workflow":
        return <Workflow size={15} className="text-primary" />;
      case "ClipboardList":
        return <ClipboardList size={15} className="text-blue-400" />;
      case "ShieldCheck":
        return <ShieldCheck size={15} className="text-amber-400" />;
      case "Zap":
        return <Zap size={15} className="text-amber-400" />;
      default:
        return <Globe size={15} className="text-emerald-400" />;
    }
  };

  // 触发刷新/提炼动作
  const handleTriggerRefresh = () => {
    setIsRefreshing(true);
    // 派发全局刷新/提炼事件，内层组件可监听触发
    window.dispatchEvent(new CustomEvent("eden:extension:refresh", { detail: { extensionId: activeExtensionId } }));
    setTimeout(() => setIsRefreshing(false), 500);
  };

  if (!isSidecarOpen || !activeManifest || !isAllowedInSession) {
    return null;
  }

  if (props.embedded) {
    return (
      <div className={cn("h-full w-full min-h-0 overflow-hidden relative flex flex-col bg-background", props.className)}>
        <ExtensionHost
          {...props}
          manifest={activeManifest}
          onCloseSidecar={closeSidecar}
          onMaximizeSidecar={toggleMaximize}
        />
      </div>
    );
  }

  const effectiveWidth = isMaximized ? "100%" : `${resizingWidth ?? currentWidth}px`;
  const headerTitle = props.sessionName || activeManifest.name;

  return (
    <div
      ref={containerRef}
      style={{ width: effectiveWidth }}
      className={cn(
        "h-full flex flex-col bg-background border-l border-border relative z-30 shadow-2xl transition-[width] duration-150 ease-out",
        isResizing && "transition-none",
        props.className
      )}
    >
      {/* 拖拽把手 (仅在非最大化时有效) */}
      {!isMaximized && (
        <div
          onMouseDown={handleMouseDown}
          className="absolute -left-1.5 top-0 bottom-0 w-3 cursor-col-resize z-50 hover:bg-primary/20 active:bg-primary/40 transition-colors"
          title="拖拽调节侧栏宽度"
        />
      )}

      {/* 
        统一极简单层 Header 顶部栏：
        - 左侧：[图标] + 插件名称(如黑板) + [· 聊天室名称(如后援会，超长自动显示...)]
        - 中间：彻底移除版本号标签 (v1.0.0)
        - 右侧：同一行按序展示 [🔄 提炼/刷新] + [⛶ 最大化] + [✕ 关闭]
      */}
      <div className="h-11 px-3.5 border-b border-border bg-card/60 backdrop-blur-md flex items-center justify-between shrink-0 select-none transition-colors">
        {/* 左侧：图标 + 插件名称 + 关联聊天室名称 */}
        <div className="flex items-center gap-1.5 min-w-0 pr-2">
          <div className="p-1 rounded-md bg-muted text-foreground shrink-0">
            {renderIcon(activeManifest.icon)}
          </div>
          <span className="font-semibold text-xs tracking-tight text-foreground shrink-0">
            {activeManifest.name}
          </span>
          {props.sessionName && (
            <>
              <span className="text-muted-foreground/50 text-xs shrink-0">·</span>
              <span
                className="text-xs text-muted-foreground truncate max-w-[140px]"
                title={props.sessionName}
              >
                {props.sessionName}
              </span>
            </>
          )}
        </div>

        {/* 右侧控制按钮组 (同一行极简排布) */}
        <div className="flex items-center gap-1 shrink-0">
          {/* 提炼/刷新纯 Icon 按钮 */}
          <button
            onClick={handleTriggerRefresh}
            disabled={isRefreshing}
            className="p-1.5 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted active:scale-95 transition-all"
            title="提炼/刷新最新要点"
          >
            <RotateCw size={13.5} className={cn(isRefreshing && "animate-spin text-primary")} />
          </button>

          {/* 最大化/还原 */}
          <button
            onClick={toggleMaximize}
            className="p-1.5 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
            title={isMaximized ? "还原尺寸" : "最大化侧边栏"}
          >
            {isMaximized ? <Minimize2 size={13.5} /> : <Maximize2 size={13.5} />}
          </button>

          {/* 关闭/收起 */}
          <button
            onClick={closeSidecar}
            className="p-1.5 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
            title="收起插件"
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {/* 核心内容渲染视图 (通过 ExtensionHost 承载) */}
      <div className="flex-1 min-h-0 overflow-hidden relative">
        <ExtensionHost
          {...props}
          manifest={activeManifest}
          onCloseSidecar={closeSidecar}
          onMaximizeSidecar={toggleMaximize}
        />
      </div>
    </div>
  );
};
