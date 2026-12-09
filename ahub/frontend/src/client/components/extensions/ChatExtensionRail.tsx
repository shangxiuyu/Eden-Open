import React, { useState, useRef, useEffect } from "react";
import { useExtensionStore } from "../../store/extensionStore";
import { useEdenStore } from "../../store/useEdenStore";
import { useMemoStore } from "../../store/memoStore";
import { resolveRoomExtensionMap, isSystemPlaceholderMemo, getRoomScopeKey } from "../../utils/roomExtensionScope";
import { wsClient } from "../../utils/WebSocketClient";
import { Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { QuestionStickyCard } from "./builtin/QuestionStickyCard";

interface ChatExtensionRailProps {
  sessionId?: string;
  className?: string;
}

const STORAGE_KEY_SINGLE_TABS = "eden_chat_extension_single_tab_positions_v1";

const DEFAULT_TOP_POSITIONS: Record<string, number> = {
  "eden.builtin.task": 60,
  "eden.builtin.question": 104,
  "eden.builtin.tree": 148,
  "eden.builtin.blackboard": 192,
};

export const ChatExtensionRail: React.FC<ChatExtensionRailProps> = ({ sessionId, className }) => {
  const extensions = useExtensionStore((state) => state.extensions);
  const sessionExtensionVisibility = useExtensionStore((state) => state.sessionExtensionVisibility);
  const activeExtensionId = useExtensionStore((state) => state.activeExtensionId);
  const isSidecarOpen = useExtensionStore((state) => state.isSidecarOpen);
  const toggleExtension = useExtensionStore((state) => state.toggleExtension);
  const setActiveExtension = useExtensionStore((state) => state.setActiveExtension);
  const unregisterExtension = useExtensionStore((state) => state.unregisterExtension);
  const sessions = useEdenStore((state) => state.sessions);
  const messages = useEdenStore((state) => (sessionId ? state.messages.get(sessionId) : undefined));

  const currentSession = sessions.find((s) => s.id === sessionId);
  const currentSessionId = sessionId || currentSession?.id;

  const hasChildTasks = React.useMemo(() => {
    if (!currentSessionId) return false;
    return sessions.some((s) => (s as any)?.metadata?.parent_session_id === currentSessionId);
  }, [sessions, currentSessionId]);

  const taskMemo = useMemoStore((state) =>
    currentSessionId ? state.getMemo(currentSessionId, "eden.builtin.task") : undefined
  );
  const hasSubstantiveTaskMemo = React.useMemo(() => {
    return Boolean(taskMemo?.content && !isSystemPlaceholderMemo(taskMemo.content));
  }, [taskMemo?.content]);

  const blackboardMemo = useMemoStore((state) =>
    currentSessionId ? state.getMemo(currentSessionId, "eden.builtin.blackboard") : undefined
  );
  const hasSubstantiveBlackboardMemo = React.useMemo(() => {
    return Boolean(blackboardMemo?.content && !isSystemPlaceholderMemo(blackboardMemo.content));
  }, [blackboardMemo?.content]);

  const sessionMap = resolveRoomExtensionMap(
    sessionExtensionVisibility,
    currentSession,
    sessionId,
    {
      hasChildTasks,
      hasSubstantiveTaskMemo,
      hasSubstantiveBlackboardMemo,
    }
  );

  // 1. 感知当前会话是否存在 AI 等待回答的提问
  const awaitingUserQuestion = React.useMemo(() => {
    if (!messages || messages.length === 0) return null;
    for (let i = messages.length - 1; i >= 0; i--) {
      const m: any = messages[i];
      if (m?.isUser || m?.sender === "user") return null;
      if (m?.awaitingUserQuestion?.question) return m.awaitingUserQuestion;
    }
    return null;
  }, [messages]);

  // 订阅持久化审批插件
  const persistedQuestionMemo = useMemoStore((state) =>
    sessionId ? state.getMemo(sessionId, "eden.builtin.question") : undefined
  );

  const hasPendingApproval = React.useMemo(() => {
    if (awaitingUserQuestion) return true;
    if (persistedQuestionMemo?.content) {
      const raw = persistedQuestionMemo.content.trim();
      if (!isSystemPlaceholderMemo(raw)) {
        try {
          const parsed = JSON.parse(raw);
          if (parsed && !parsed.status) return true;
        } catch {
          // 非 JSON 格式的自定义内容（如文本/Markdown 审批插件），只要未决断就视为 pending approval
          return true;
        }
      }
    }
    return false;
  }, [awaitingUserQuestion, persistedQuestionMemo]);

  // 记录已经自动展开过的审批事项唯一标识，避免用户手动关闭后死循环重新弹开
  const lastAutoOpenedKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (!hasPendingApproval || !sessionId) return;
    const approvalKey = `${sessionId}:${persistedQuestionMemo?.updatedAt || awaitingUserQuestion?.toolCallId || "pending"}`;
    if (lastAutoOpenedKeyRef.current !== approvalKey) {
      lastAutoOpenedKeyRef.current = approvalKey;
      setActiveExtension("eden.builtin.question");
      if (currentSession) {
        const roomScopeKey = getRoomScopeKey(currentSession, sessionId);
        useExtensionStore.getState().setSessionExtensionVisible(roomScopeKey, "eden.builtin.question", true, sessionId);
      }
    }
  }, [hasPendingApproval, sessionId, persistedQuestionMemo?.updatedAt, awaitingUserQuestion?.toolCallId, currentSession, setActiveExtension]);


  const visibleExtensions = extensions.filter((ext) => {
    if (!ext.enabled) return false;
    if (ext.id === "eden.builtin.question" && hasPendingApproval) return true;
    return !!sessionMap[ext.id];
  });


  // 会话切换时自动预拉取插件数据；若该会话插件内已有数据，自动激活展示对应侧边把手
  useEffect(() => {
    if (sessionId) {
      useMemoStore.getState().fetchMemos(sessionId);
    }
  }, [sessionId]);

  // 自动将当前房间挂载的插件列表双向对齐并同步给服务端
  useEffect(() => {
    if (!sessionId || !currentSession) return;
    const currentMounted = visibleExtensions.map((e) => e.id);
    const serverMounted = Array.isArray((currentSession as any)?.metadata?.mounted_extensions)
      ? (currentSession as any).metadata.mounted_extensions
      : null;

    const isDifferent =
      !serverMounted ||
      serverMounted.length !== currentMounted.length ||
      currentMounted.some((id) => !serverMounted.includes(id));

    if (isDifferent && currentMounted.length > 0) {
      wsClient.send({
        type: "update_session",
        data: {
          sessionId,
          updates: {
            mountedExtensions: currentMounted,
          },
        },
      });
    }
  }, [sessionId, visibleExtensions.length, currentSession]);

  // 每个标签各自独立的 Top 位置映射 { [extId]: topPixels }
  const [positions, setPositions] = useState<Record<string, number>>(() => {
    if (typeof window === "undefined") return DEFAULT_TOP_POSITIONS;
    try {
      const saved = localStorage.getItem(STORAGE_KEY_SINGLE_TABS);
      if (saved) {
        return { ...DEFAULT_TOP_POSITIONS, ...JSON.parse(saved) };
      }
    } catch (_) {}
    return DEFAULT_TOP_POSITIONS;
  });

  // 记录正在拖拽的标签 ID
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const dragStartYRef = useRef(0);
  const dragStartTopRef = useRef(0);
  const hasMovedRef = useRef(false);

  const handleMouseDown = (e: React.MouseEvent, id: string) => {
    if (e.button !== 0) return;
    e.preventDefault();
    setDraggingId(id);
    hasMovedRef.current = false;
    dragStartYRef.current = e.clientY;
    dragStartTopRef.current = positions[id] ?? (DEFAULT_TOP_POSITIONS[id] || 120);

    const handleMouseMove = (moveEvent: MouseEvent) => {
      const deltaY = moveEvent.clientY - dragStartYRef.current;
      if (Math.abs(deltaY) > 3) {
        hasMovedRef.current = true;
      }
      const maxTop = Math.max(100, (window?.innerHeight || 800) - 80);
      const nextTop = Math.min(Math.max(dragStartTopRef.current + deltaY, 40), maxTop);

      setPositions((prev) => ({
        ...prev,
        [id]: nextTop,
      }));
    };

    const handleMouseUp = () => {
      setDraggingId(null);
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";

      setPositions((latestPositions) => {
        try {
          localStorage.setItem(STORAGE_KEY_SINGLE_TABS, JSON.stringify(latestPositions));
        } catch (_) {}
        return latestPositions;
      });
    };

    document.body.style.userSelect = "none";
    document.body.style.cursor = "ns-resize";
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
  };

  const getShortLabel = (ext: { id: string; name: string }) => {
    switch (ext.id) {
      case "eden.builtin.task":
        return "支线";
      case "eden.builtin.question":
        return "审批";
      case "eden.builtin.tree":
        return "Tree";
      case "eden.builtin.blackboard":
        return "黑板";
      default:
        return ext.name.slice(0, 4);
    }
  };

  const getSolidTabStyle = (id: string, isActive: boolean) => {
    if (isActive) {
      return "bg-[#0ea5e9] text-white shadow-md";
    }

    switch (id) {
      case "eden.builtin.task":
        return "bg-[#6366f1] text-white hover:bg-[#4f46e5] active:bg-[#4338ca] shadow-xs";
      case "eden.builtin.question":
        // 温暖灵动的琥珀金/落日橙，代表审批与授权决断
        return "bg-[#f59e0b] text-white hover:bg-[#d97706] active:bg-[#b45309] shadow-xs";
      case "eden.builtin.tree":
        return "bg-[#10b981] text-white hover:bg-[#059669] active:bg-[#047857]";
      case "eden.builtin.blackboard":
        return "bg-[#18181c] text-white hover:bg-[#27272a] active:bg-[#09090b] shadow-xs border border-white/[0.08]";
      default:
        return "bg-[#64748b] text-white hover:bg-[#475569] active:bg-[#334155]";
    }
  };

  // 如果当前聊天室没有任何开启的插件，完全不渲染
  if (visibleExtensions.length === 0) {
    return null;
  }

  return (
    <>
      {!isSidecarOpen && (
        <div className={cn("absolute inset-y-0 right-0 w-0 pointer-events-none z-40 select-none", className)}>
          {visibleExtensions.map((ext, idx) => {
            const isQuestionExt = ext.id === "eden.builtin.question";
            const hasAwaitingQuestion = isQuestionExt && hasPendingApproval;
            const isActive = activeExtensionId === ext.id;
            const solidClass = getSolidTabStyle(ext.id, isActive);
            const label = getShortLabel(ext);
            const top = positions[ext.id] ?? (DEFAULT_TOP_POSITIONS[ext.id] || 90 + idx * 46);
            const isThisDragging = draggingId === ext.id;

            return (
              <div
                key={ext.id}
                style={{ top: `${top}px` }}
                className={cn(
                  "absolute right-0 pointer-events-auto flex items-center group",
                  isThisDragging ? "cursor-ns-resize z-50 transition-none" : "z-40 transition-[top] duration-75 ease-out"
                )}
              >
                {/* 悬停 Tooltip */}
                <div className="absolute right-[100%] mr-2 px-2.5 py-1 rounded-md bg-popover/95 border border-border/80 text-foreground text-xs shadow-xl opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity duration-150 whitespace-nowrap z-50 flex items-center gap-2 backdrop-blur-md">
                  <span>
                    {ext.name}
                    {hasAwaitingQuestion ? " (AI 正在等待审批决策)" : " (可按住拖拽)"}
                  </span>
                  {!ext.isBuiltin && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        unregisterExtension(ext.id);
                      }}
                      className="text-muted-foreground hover:text-destructive p-0.5 transition-colors"
                      title="移除此插件"
                    >
                      <Trash2 size={11} />
                    </button>
                  )}
                </div>

                {/* 横向纯文字把手 */}
                <div
                  onMouseDown={(e) => handleMouseDown(e, ext.id)}
                  onClick={() => {
                    if (!hasMovedRef.current) {
                      toggleExtension(ext.id);
                    }
                  }}
                  title={
                    hasAwaitingQuestion
                      ? "AI 发起提问/审批，点击在右侧抽屉打开"
                      : `${ext.name} 插件 (按住上下拖动)`
                  }
                  className={cn(
                    "h-7 px-2.5 rounded-l-md rounded-r-none border-0 shadow-sm transition-all duration-150 cursor-grab active:cursor-grabbing",
                    "flex items-center justify-center font-medium text-[11.5px] whitespace-nowrap tracking-wide",
                    "hover:translate-x-[-3px] active:translate-x-0",
                    isThisDragging && "shadow-lg scale-105 opacity-90",
                    solidClass,
                    // 呼吸微光动效：当有待决提问时把手呼吸闪烁
                    hasAwaitingQuestion &&
                      "shadow-[0_0_12px_rgba(245,158,11,0.7)] ring-1 ring-amber-300 animate-pulse font-semibold"
                  )}
                >
                  <span>{label}</span>

                  {/* 待决问题徽标 */}
                  {hasAwaitingQuestion ? (
                    <span className="ml-1.5 size-2 rounded-full bg-white animate-ping" />
                  ) : ext.badge ? (
                    <span className="ml-1.5 size-1.5 rounded-full bg-white/90" />
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
};
