import React, { useMemo, useState, useEffect, useRef } from "react";
import type { SidecarExtensionProps } from "../../../types/extension";
import { useEdenStore } from "../../../store/useEdenStore";
import { useMemoStore } from "../../../store/memoStore";
import { isSystemPlaceholderMemo } from "../../../utils/roomExtensionScope";
import { aggregateTaskCards } from "./taskSidecarHelpers";
import { TaskDetailedCard } from "./TaskDetailedCard";
import { wsClient } from "~/utils/WebSocketClient";
import {
  Layers,
  Sparkles,
  RotateCw,
  ChevronsUpDown,
  ChevronsDownUp,
  CheckCircle2,
} from "lucide-react";
import { cn } from "@/lib/utils";

export const TaskSidecar: React.FC<SidecarExtensionProps> = ({ sessionId }) => {
  const sessions = useEdenStore((state) => state.sessions);
  const setActiveSessionId = useEdenStore((state) => state.setActiveSessionId);
  const sessionRunningStates = useEdenStore((state) => state.sessionRunningStates);
  const agents = useEdenStore((state) => state.agents);

  // 1. 获取插件 Store
  const fetchMemos = useMemoStore((state) => state.fetchMemos);
  const saveMemoToServer = useMemoStore((state) => state.saveMemoToServer);

  const agentsById = useMemo(() => {
    const map = new Map<string, any>();
    agents.forEach((ag) => map.set(ag.id, ag));
    return map;
  }, [agents]);

  // 2. 当前所在聊天室对应的会话
  const currentSession = useMemo(
    () => sessions.find((s) => s.id === sessionId),
    [sessions, sessionId]
  );

  // 3. 解析该任务族群的“主线母会话”ID
  const rootSessionId =
    (currentSession as any)?.metadata?.parent_session_id || currentSession?.id || sessionId;

  // 4. 解析从该主线母会话派生出的所有子任务会话 (Child Task Sessions)
  const childTaskSessions = useMemo(() => {
    if (!rootSessionId) return [];
    const list = sessions
      .filter((s) => {
        if (s.id === rootSessionId) return false;
        const meta = (s as any)?.metadata;
        if (!meta) return false;
        return meta.is_task_session === true && meta.parent_session_id === rootSessionId;
      })
      .sort((a, b) => (a.createdAt || 0) - (b.createdAt || 0));

    // 如果当前会话本身就是一个子任务会话，且不在列表中，则补入
    if (
      currentSession &&
      (currentSession as any)?.metadata?.is_task_session &&
      (currentSession as any)?.metadata?.parent_session_id === rootSessionId &&
      !list.some((s) => s.id === currentSession.id)
    ) {
      list.push(currentSession);
    }
    return list;
  }, [sessions, rootSessionId, currentSession]);

  // 5. 插件内容读取（优先读当前会话的 task memo，若无则回退母会话）
  const taskMemo = useMemoStore((state) => {
    if (!sessionId) return undefined;
    const current = state.getMemo(sessionId, "eden.builtin.task");
    if (current && current.content) return current;
    if (rootSessionId && rootSessionId !== sessionId) {
      return state.getMemo(rootSessionId, "eden.builtin.task");
    }
    return current;
  });

  useEffect(() => {
    if (sessionId) fetchMemos(sessionId);
    if (rootSessionId && rootSessionId !== sessionId) fetchMemos(rootSessionId);
  }, [sessionId, rootSessionId, fetchMemos]);

  const memoMarkdown = useMemo(() => {
    if (typeof taskMemo?.content === "string") {
      const raw = taskMemo.content.trim();
      return isSystemPlaceholderMemo(raw) ? "" : raw;
    }
    return "";
  }, [taskMemo]);

  const rootMessages = useEdenStore((state) =>
    rootSessionId && rootSessionId !== sessionId ? state.messages.get(rootSessionId) : undefined
  );
  const currentMessages = useEdenStore((state) => (sessionId ? state.messages.get(sessionId) : undefined));

  const combinedMessages = useMemo(() => {
    const list = [...(currentMessages || [])];
    if (rootMessages) {
      rootMessages.forEach((rm) => {
        if (!list.some((m) => m.id === rm.id)) list.push(rm);
      });
    }
    return list;
  }, [currentMessages, rootMessages]);

  // 6. 聚合任务卡片列表 (1 个卡片 = 1 个详细具体的任务，内含待办清单 + 对话协作)
  const taskCards = useMemo(() => {
    return aggregateTaskCards({
      messages: combinedMessages,
      childTaskSessions,
      memoMarkdown,
      agentsById,
      sessionRunningStates,
    });
  }, [combinedMessages, childTaskSessions, memoMarkdown, agentsById, sessionRunningStates]);

  // 7. 卡片折叠/展开状态管理
  const [expandedCardIds, setExpandedCardIds] = useState<Set<string>>(() => {
    const set = new Set<string>();
    // 默认：最新的卡片或正在运行的卡片展开
    taskCards.forEach((card, index) => {
      if (card.status === "running" || index === taskCards.length - 1) {
        set.add(card.id);
      }
    });
    return set;
  });

  // 当前展开的卡片数量
  const expandedCardsCount = useMemo(() => {
    return taskCards.filter((c) => expandedCardIds.has(c.id)).length;
  }, [taskCards, expandedCardIds]);

  // 当任务列表更新时，确保最新或正在执行的卡片处于展开状态
  useEffect(() => {
    if (taskCards.length > 0) {
      setExpandedCardIds((prev) => {
        const next = new Set(prev);
        taskCards.forEach((card, idx) => {
          if (card.status === "running" || (idx === taskCards.length - 1 && next.size === 0)) {
            next.add(card.id);
          }
        });
        return next;
      });
    }
  }, [taskCards]);

  // 监听外部聚焦事件（如用户点击了 session:// 链接）
  useEffect(() => {
    const handleFocusTaskSession = (e: any) => {
      const targetId = e?.detail?.sessionId;
      if (targetId) {
        setExpandedCardIds((prev) => {
          const next = new Set(prev);
          next.add(targetId);
          return next;
        });
      }
    };
    window.addEventListener("eden:focus-task-session", handleFocusTaskSession);
    return () => window.removeEventListener("eden:focus-task-session", handleFocusTaskSession);
  }, []);

  const toggleCardExpand = (cardId: string) => {
    setExpandedCardIds((prev) => {
      const next = new Set(prev);
      if (next.has(cardId)) {
        next.delete(cardId);
      } else {
        next.add(cardId);
      }
      return next;
    });
  };

  const isAllExpanded = useMemo(() => {
    if (taskCards.length === 0) return false;
    return taskCards.every((c) => expandedCardIds.has(c.id));
  }, [taskCards, expandedCardIds]);

  const handleToggleAllExpand = () => {
    if (isAllExpanded) {
      setExpandedCardIds(new Set());
    } else {
      setExpandedCardIds(new Set(taskCards.map((c) => c.id)));
    }
  };

  // 全局刷新所有子任务房间消息与会话列表
  const [isRefreshing, setIsRefreshing] = useState(false);
  const handleRefresh = () => {
    setIsRefreshing(true);
    wsClient.getSessionList();
    taskCards.forEach((c) => {
      if (c.sessionId) {
        wsClient.getMessageHistory(c.sessionId);
      }
    });
    if (sessionId) fetchMemos(sessionId);
    setTimeout(() => setIsRefreshing(false), 600);
  };

  // 交互式待办勾选保存
  const handleToggleStepCheckbox = async (matchIndex?: number) => {
    if (matchIndex === undefined || !memoMarkdown || !sessionId) return;
    let currentIndex = 0;
    const nextMarkdown = memoMarkdown.replace(
      /^([\s]*[-*+]\s+\[)([ xX])(\])/gm,
      (match, prefix, checkState, suffix) => {
        if (currentIndex === matchIndex) {
          const nextState = checkState.trim() ? " " : "x";
          currentIndex++;
          return `${prefix}${nextState}${suffix}`;
        }
        currentIndex++;
        return match;
      }
    );
    await saveMemoToServer(sessionId, "eden.builtin.task", nextMarkdown, "支线");
  };

  return (
    <div className="flex flex-col h-full bg-background text-foreground select-none font-sans overflow-hidden">
      {/* 
        1. 极简顶栏：标题、任务计数、全部展开/折叠与刷新
      */}
      <div className="shrink-0 px-3.5 py-2.5 border-b border-border/40 bg-muted/15 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <div className="size-6 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0">
            <Layers size={13} />
          </div>
          <span className="text-xs font-semibold text-foreground truncate">支线任务</span>
          {taskCards.length > 0 && (
            <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-primary/10 text-primary font-mono shrink-0">
              {taskCards.length} 个任务
            </span>
          )}
        </div>

        {/* 右侧极简控制按钮 */}
        <div className="flex items-center gap-1 shrink-0">
          {taskCards.length > 0 && (
            <button
              type="button"
              onClick={handleToggleAllExpand}
              className="flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
              title={isAllExpanded ? "全部收起" : "全部展开"}
            >
              {isAllExpanded ? <ChevronsDownUp size={12} /> : <ChevronsUpDown size={12} />}
              <span>{isAllExpanded ? "收起全部" : "展开全部"}</span>
            </button>
          )}

          <button
            type="button"
            onClick={handleRefresh}
            className="p-1 rounded-md text-muted-foreground hover:text-primary hover:bg-muted transition-colors"
            title="刷新任务列表与对话"
          >
            <RotateCw size={12} className={isRefreshing ? "animate-spin text-primary" : ""} />
          </button>
        </div>
      </div>

      {/* 
        2. 任务卡片列表流 (1 个卡片 = 1 个详细具体的任务，内含待办清单 + 对话协作)
      */}
      <div
        className={cn(
          "flex-1 min-h-0 bg-background flex flex-col p-2.5",
          taskCards.length > 1
            ? "overflow-y-auto nice-scrollbar gap-2.5"
            : "overflow-hidden"
        )}
      >
        {taskCards.length > 0 ? (
          taskCards.map((task) => (
            <TaskDetailedCard
              key={task.id}
              task={task}
              isSingleCard={taskCards.length === 1}
              isSoleExpanded={expandedCardsCount === 1 && expandedCardIds.has(task.id)}
              isExpanded={expandedCardIds.has(task.id)}
              onToggleExpand={() => toggleCardExpand(task.id)}
              onToggleStepCheckbox={handleToggleStepCheckbox}
              onOpenInMainWindow={setActiveSessionId}
            />
          ))
        ) : (
          /* 空状态 */
          <div className="flex flex-col items-center justify-center h-full p-6 text-center space-y-3">
            <div className="size-12 rounded-2xl bg-muted/60 flex items-center justify-center text-muted-foreground">
              <Sparkles size={20} className="text-primary/70" />
            </div>
            <div className="space-y-1">
              <p className="text-xs font-semibold text-foreground">当前会话暂无派工任务</p>
              <p className="text-[11.5px] text-muted-foreground leading-relaxed max-w-[260px]">
                向秘书 AI 提出需求时，秘书将精准调度专家 AI，并在此处生成独立的任务卡片，展示任务清单待办与详细对话协作。
              </p>
            </div>
          </div>
        )}
      </div>

      {/* 
        3. 底部极简状态条
      */}
      <div className="h-7 px-3 border-t border-border/30 bg-muted/10 text-[10px] text-muted-foreground/70 flex items-center justify-between shrink-0 select-none">
        <span className="flex items-center gap-1">
          <CheckCircle2 size={11} className="text-emerald-500/80" />
          <span>双轨独立会话，主支线无缝协同</span>
        </span>
        <span className="font-mono">
          {taskCards.length > 0 ? `${taskCards.length} 项协作进行中` : "实时同步"}
        </span>
      </div>
    </div>
  );
};
