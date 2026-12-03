import React, { useState, useEffect, useCallback, useRef, useMemo } from "react";
import type { SidecarExtensionProps } from "../../../types/extension";
import { useEdenStore } from "../../../store/useEdenStore";
import { useMemoStore } from "../../../store/memoStore";
import { getRoomScopeKey } from "../../../utils/roomExtensionScope";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkBreaks from "remark-breaks";
import {
  Sparkles,
  Loader2,
  AlertCircle,
  RotateCw,
  ClipboardList,
  Bot,
  History,
  ChevronDown,
  ArrowLeft,
  Check,
  Calendar,
  Layers,
  Edit3,
  Save,
  X,
  Plus,
  ListTodo,
  FileText,
  Send,
  CheckCircle2,
} from "lucide-react";
import { cn } from "@/lib/utils";

interface LLMBlackboardCache {
  markdown: string;
  timestamp: number;
  messageCount: number;
  sessionName?: string;
}

// 从黑板 Markdown 中提取最具辨识度的核心会议议题
function extractBlackboardTopic(markdown?: string | null): string | null {
  if (!markdown) return null;

  const topicMatch = markdown.match(/###\s*[📌一\d\s]*[、.]?\s*会议议题[^\n]*\n+([^\n#]+)/i);
  if (topicMatch && topicMatch[1]) {
    let clean = topicMatch[1]
      .replace(/^[-*•·]\s*/, "")
      .replace(/[`*#]/g, "")
      .trim();
    if (
      clean.length >= 2 &&
      !clean.includes("尚未开启实质性讨论") &&
      !clean.includes("随着双方交流展开")
    ) {
      clean = clean.replace(/[。；;:]$/, "");
      return clean;
    }
  }

  const boldMatch = markdown.match(/\*\*([^*]{3,25})\*\*/);
  if (boldMatch && boldMatch[1]) {
    const clean = boldMatch[1].trim().replace(/[:：]$/, "");
    if (clean.length >= 3 && !clean.includes("核心标签") && !clean.includes("议题")) {
      return clean;
    }
  }

  return null;
}

// 格式化时间为友好区分的人性化表达
function formatSessionDisplayTime(timestamp?: number): string {
  if (!timestamp) return "";
  const date = new Date(timestamp);
  const now = new Date();
  const isToday = date.toDateString() === now.toDateString();

  const yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  const isYesterday = date.toDateString() === yesterday.toDateString();

  const timeStr = date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });

  if (isToday) return `今天 ${timeStr}`;
  if (isYesterday) return `昨天 ${timeStr}`;
  return `${date.getMonth() + 1}月${date.getDate()}日 ${timeStr}`;
}

export const LiveBlackboard: React.FC<SidecarExtensionProps> = ({
  sessionId,
  sessionName,
  messages = [],
}) => {
  const allSessions = useEdenStore((state) => state.sessions);

  // 1. 聊天室维度感知：获取当前会话及当前聊天室唯一的 roomScopeKey
  const currentSession = useMemo(() => {
    return allSessions.find((s) => s.id === sessionId);
  }, [allSessions, sessionId]);

  const currentRoomKey = useMemo(() => {
    return getRoomScopeKey(currentSession, sessionId);
  }, [currentSession, sessionId]);

  // 过滤出归属本聊天室的所有会话列表（按时间倒序）
  const roomSessions = useMemo(() => {
    return allSessions
      .filter((s) => getRoomScopeKey(s, s.id) === currentRoomKey)
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
  }, [allSessions, currentRoomKey]);

  // 2. 当前黑板视窗正在查看的会话 ID
  const [viewingSessionId, setViewingSessionId] = useState<string>(sessionId);
  const [isSessionDropdownOpen, setIsSessionDropdownOpen] = useState<boolean>(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  // 当外部主会话切换时，自动同步查看当前新主会话
  useEffect(() => {
    setViewingSessionId(sessionId);
    setIsSessionDropdownOpen(false);
  }, [sessionId]);

  // 点击外部关闭会话选择下拉菜单
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setIsSessionDropdownOpen(false);
      }
    };
    if (isSessionDropdownOpen) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [isSessionDropdownOpen]);

  const isViewingHistory = viewingSessionId !== sessionId;
  const viewingSession = useMemo(() => {
    return roomSessions.find((s) => s.id === viewingSessionId) || currentSession;
  }, [roomSessions, viewingSessionId, currentSession]);

  // 安全读取指定 key 的缓存
  const readCache = useCallback((key: string): LLMBlackboardCache | null => {
    try {
      const raw = localStorage.getItem(key);
      if (raw) {
        const parsed: LLMBlackboardCache = JSON.parse(raw);
        if (parsed && typeof parsed.markdown === "string" && parsed.markdown.trim().length > 0) {
          return parsed;
        }
      }
    } catch {
      // 容错处理
    }
    return null;
  }, []);

  // 获取会话的高区分度语义标题
  const getSessionMeaningfulTitle = useCallback(
    (s?: any): string => {
      if (!s) return "未命名会话";

      const cache = readCache(`eden_blackboard_llm_cache_v12_${s.id}`);
      if (cache?.markdown) {
        const topic = extractBlackboardTopic(cache.markdown);
        if (topic) return topic;
      }

      if (s.summary && typeof s.summary === "string" && s.summary.trim().length > 0) {
        return s.summary.trim();
      }

      const lastContent = s.lastMessage?.content;
      if (lastContent && typeof lastContent === "string" && lastContent.trim().length > 0) {
        const clean = lastContent
          .replace(/<think>[\s\S]*?<\/think>/gi, "")
          .replace(/\[.*?\]/g, "")
          .trim();
        if (clean) {
          return clean.length > 20 ? clean.slice(0, 20) + "..." : clean;
        }
      }

      const baseName = s.title || s.name;
      const agentName = s.agentName || (currentSession as any)?.agentName;
      if (baseName && baseName !== agentName && baseName !== "未命名会话") {
        return baseName;
      }

      const timeStr = formatSessionDisplayTime(s.updatedAt || s.createdAt);
      return timeStr ? `研讨记录 (${timeStr})` : (agentName || "会话记录");
    },
    [readCache, currentSession]
  );

  const activeStorageKey = `eden_blackboard_llm_cache_v12_${viewingSessionId || "default"}`;

  const validMessages = useMemo(() => {
    return (messages || []).filter((m: any) => {
      const text = typeof m.content === "string" ? m.content.trim() : "";
      return text.length > 0;
    });
  }, [messages]);

  const hasSessionCache = useCallback(
    (targetSessionId: string) => {
      const cache = readCache(`eden_blackboard_llm_cache_v12_${targetSessionId}`);
      return !!(cache && cache.markdown);
    },
    [readCache]
  );

  // 当前看板展示的 Markdown 正文
  const [markdownContent, setMarkdownContent] = useState<string | null>(() => {
    const cached = readCache(activeStorageKey);
    return cached?.markdown || null;
  });

  const fetchMemos = useMemoStore((state) => state.fetchMemos);
  const saveMemoToServer = useMemoStore((state) => state.saveMemoToServer);
  const serverMemo = useMemoStore((state) =>
    state.getMemo(viewingSessionId, "eden.builtin.blackboard")
  );

  const meaningfulTopic = useMemo(
    () => getSessionMeaningfulTitle(viewingSession),
    [getSessionMeaningfulTitle, viewingSession]
  );

  // 1. 初始化或切换查看会话时，拉取服务端便签状态
  useEffect(() => {
    if (viewingSessionId) {
      fetchMemos(viewingSessionId);
    }
  }, [viewingSessionId, fetchMemos]);

  // 2. 当服务端便签更新时实时响应
  useEffect(() => {
    if (serverMemo && typeof serverMemo.content === "string") {
      const serverText = serverMemo.content.trim();
      if (serverText) {
        setMarkdownContent(serverText);
        const cacheData: LLMBlackboardCache = {
          markdown: serverText,
          timestamp: serverMemo.updatedAt ? Math.floor(serverMemo.updatedAt * 1000) : Date.now(),
          messageCount: validMessages.length,
          sessionName: sessionName || meaningfulTopic,
        };
        localStorage.setItem(activeStorageKey, JSON.stringify(cacheData));
      }
    }
  }, [serverMemo, activeStorageKey, validMessages.length, sessionName, meaningfulTopic]);

  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [isSynthesizing, setIsSynthesizing] = useState<boolean>(false);
  const [fetchError, setFetchError] = useState<string | null>(null);

  // 3. 人机共创：自由编辑模式状态
  const [isEditing, setIsEditing] = useState<boolean>(false);
  const [editText, setEditText] = useState<string>("");
  const editTextareaRef = useRef<HTMLTextAreaElement>(null);

  // 4. 底部即时追加输入栏状态
  const [quickInput, setQuickInput] = useState<string>("");
  const [quickType, setQuickType] = useState<"todo" | "note">("todo");
  const [isSaving, setIsSaving] = useState<boolean>(false);

  // 切换查看的会话时，瞬时更新展示该会话的缓存，退出编辑态
  useEffect(() => {
    const cached = readCache(activeStorageKey);
    setMarkdownContent(cached?.markdown || null);
    setFetchError(null);
    setIsEditing(false);
  }, [activeStorageKey, readCache]);

  // 核心保存函数（统一写入服务端与本地）
  const persistMarkdown = useCallback(
    async (newMarkdown: string, toastTip?: string) => {
      const clean = newMarkdown.trim();
      setMarkdownContent(clean);
      setIsSaving(true);

      const cacheData: LLMBlackboardCache = {
        markdown: clean,
        timestamp: Date.now(),
        messageCount: validMessages.length,
        sessionName: sessionName || meaningfulTopic,
      };
      try {
        localStorage.setItem(activeStorageKey, JSON.stringify(cacheData));
      } catch {}

      try {
        await saveMemoToServer(
          viewingSessionId,
          "eden.builtin.blackboard",
          clean,
          "黑板",
          "text/markdown",
          "overwrite"
        );
        useMemoStore.getState().handleMemoUpdatedEvent({
          sessionId: viewingSessionId,
          memoId: "eden.builtin.blackboard",
          name: "黑板",
          contentType: "text/markdown",
          content: clean,
          updatedAt: Date.now() / 1000,
          updatedBy: "user",
        });
        if (toastTip) {
          setToastMessage(toastTip);
          setTimeout(() => setToastMessage(null), 2000);
        }
      } catch (err) {
        console.error("[LiveBlackboard] Failed to persist markdown:", err);
      } finally {
        setIsSaving(false);
      }
    },
    [activeStorageKey, validMessages.length, sessionName, meaningfulTopic, saveMemoToServer, viewingSessionId]
  );

  // 交互式打勾 Checklist 项
  const handleToggleChecklist = useCallback(
    (targetTaskIndex: number) => {
      if (isViewingHistory || !markdownContent) return;

      let currentIndex = 0;
      const updated = markdownContent.replace(
        /^([ \t]*[-*+]|\d+\.)[ \t]+\[([ xX])\]/gm,
        (match, prefix, check) => {
          if (currentIndex === targetTaskIndex) {
            currentIndex++;
            const isCurrentlyChecked = check.trim().length > 0;
            const nextChar = isCurrentlyChecked ? " " : "x";
            return `${prefix} [${nextChar}]`;
          }
          currentIndex++;
          return match;
        }
      );

      persistMarkdown(updated);
    },
    [isViewingHistory, markdownContent, persistMarkdown]
  );

  // 快捷追加待办或要点
  const handleQuickAppendSubmit = useCallback(
    (e?: React.FormEvent) => {
      if (e) e.preventDefault();
      const text = quickInput.trim();
      if (!text || isViewingHistory) return;

      const newLine = quickType === "todo" ? `- [ ] ${text}` : `- ${text}`;
      let base = (markdownContent || "").trim();

      let nextMarkdown = "";
      if (!base) {
        nextMarkdown = `### 📋 讨论看板与待办\n\n${newLine}\n`;
      } else {
        nextMarkdown = `${base}\n${newLine}\n`;
      }

      setQuickInput("");
      persistMarkdown(nextMarkdown, quickType === "todo" ? "已追加待办项" : "已记录要点");
    },
    [quickInput, isViewingHistory, quickType, markdownContent, persistMarkdown]
  );

  // 进入编辑模式
  const handleStartEdit = () => {
    if (isViewingHistory) return;
    setEditText(markdownContent || "");
    setIsEditing(true);
    setTimeout(() => {
      if (editTextareaRef.current) {
        editTextareaRef.current.focus();
      }
    }, 50);
  };

  // 保存编辑模式内容
  const handleSaveEdit = () => {
    persistMarkdown(editText, "已保存黑板修改");
    setIsEditing(false);
  };

  // 取消编辑模式
  const handleCancelEdit = () => {
    setIsEditing(false);
  };

  // 待办事项数量与完成度统计
  const taskStats = useMemo(() => {
    if (!markdownContent) return { total: 0, completed: 0, percent: 0 };
    const matches = markdownContent.match(/^[ \t]*[-*+]\s+\[([ xX])\]/gm) || [];
    const total = matches.length;
    const completed = matches.filter((m) => /\[[xX]\]/.test(m)).length;
    const percent = total > 0 ? Math.round((completed / total) * 100) : 0;
    return { total, completed, percent };
  }, [markdownContent]);

  // 核心提炼逻辑：智能增量更新与全量提炼
  const runSynthesize = useCallback(
    async (isManualTrigger = false) => {
      if (isViewingHistory) return;

      if (validMessages.length === 0) {
        setMarkdownContent(null);
        return;
      }

      const cached = readCache(activeStorageKey);
      const hasCachedContent = !!(cached && cached.markdown && cached.markdown.trim().length > 0);
      const cachedCount = cached?.messageCount || 0;

      if (!isManualTrigger && hasCachedContent && validMessages.length <= cachedCount) {
        return;
      }

      const isIncremental = !isManualTrigger && hasCachedContent && validMessages.length > cachedCount;
      const newMessagesDelta = validMessages.length - cachedCount;

      setIsSynthesizing(true);
      setFetchError(null);

      if (isManualTrigger) {
        setToastMessage("AI 正在重新生成全量看板...");
      } else if (isIncremental) {
        setToastMessage(`发现 ${newMessagesDelta} 条新增讨论，AI 正在增量更新看板...`);
      }

      const meaningfulTopic = getSessionMeaningfulTitle(viewingSession);

      try {
        const response = await fetch("/api/blackboard/synthesize", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            sessionId,
            sessionName: sessionName || meaningfulTopic,
            messages: validMessages,
            previousMarkdown: isIncremental ? cached.markdown : null,
            incrementalMode: isIncremental,
          }),
        });

        if (response.ok) {
          const result = await response.json();
          if (result.success && result.markdown) {
            const cleanMarkdown = result.markdown.trim();
            setMarkdownContent(cleanMarkdown);
            const cacheData: LLMBlackboardCache = {
              markdown: cleanMarkdown,
              timestamp: Date.now(),
              messageCount: validMessages.length,
              sessionName: sessionName || meaningfulTopic,
            };
            localStorage.setItem(activeStorageKey, JSON.stringify(cacheData));
            useMemoStore.getState().handleMemoUpdatedEvent({
              sessionId,
              memoId: "eden.builtin.blackboard",
              name: "黑板",
              contentType: "text/markdown",
              content: cleanMarkdown,
              updatedAt: Date.now() / 1000,
              updatedBy: "model:llm",
            });
            setToastMessage(isIncremental ? "已增量更新看板" : "已更新黑板纪要");
            setTimeout(() => setToastMessage(null), 2500);
            return;
          } else if (result.error) {
            throw new Error(result.error);
          }
        } else {
          throw new Error(`HTTP ${response.status}`);
        }
      } catch (error: any) {
        console.warn("[LiveBlackboard] LLM synthesize request failed:", error);
        setFetchError(error?.message || "大模型提炼接口异常");
        setToastMessage("提炼未完成，可重试");
        setTimeout(() => setToastMessage(null), 2000);
      } finally {
        setIsSynthesizing(false);
      }
    },
    [isViewingHistory, validMessages, readCache, activeStorageKey, sessionId, sessionName, viewingSession, getSessionMeaningfulTitle]
  );

  // 监听 Sidecar 顶栏统一触发的 🔄 刷新事件
  useEffect(() => {
    const onSidecarRefresh = (e: Event) => {
      const customEvt = e as CustomEvent;
      if (!customEvt.detail?.extensionId || customEvt.detail.extensionId === "eden.builtin.blackboard") {
        runSynthesize(true);
      }
    };

    window.addEventListener("eden:extension:refresh", onSidecarRefresh);
    return () => window.removeEventListener("eden:extension:refresh", onSidecarRefresh);
  }, [runSynthesize]);

  // 规范化 Markdown 列表符号
  const formattedMarkdown = useMemo(() => {
    if (!markdownContent) return "";
    return markdownContent
      .replace(/^[•·]\s*/gm, "- ")
      .replace(/([^\n])\s+[•·]\s+/g, "$1\n- ");
  }, [markdownContent]);

  // 闭包内计数器，给每个 checkbox 对应其在 Markdown 中的准确下标
  let renderCheckboxCounter = 0;

  return (
    <div className="relative flex flex-col h-full bg-background text-foreground select-none font-sans overflow-hidden transition-colors duration-200">
      {/* 顶栏控制条 */}
      <div className="relative z-30 shrink-0 border-b border-border/50 bg-muted/20 px-3 py-2">
        <div className="flex items-center justify-between gap-2">
          {/* 会话选择器触发按钮 */}
          <div className="relative flex-1 min-w-0" ref={dropdownRef}>
            <button
              type="button"
              onClick={() => setIsSessionDropdownOpen((prev) => !prev)}
              className={cn(
                "flex items-center gap-1.5 w-full text-left px-2 py-1 rounded-md text-xs font-medium transition-colors border",
                isViewingHistory
                  ? "bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/30 hover:bg-amber-500/15"
                  : "bg-background/80 text-foreground/90 border-border/60 hover:bg-muted hover:border-border"
              )}
            >
              <History size={13} className={isViewingHistory ? "text-amber-500 shrink-0" : "text-primary/80 shrink-0"} />
              <span className="truncate flex-1">
                {isViewingHistory ? (
                  <>
                    <span className="opacity-75 text-[11px] font-normal">[历史] </span>
                    <span className="font-medium">{getSessionMeaningfulTitle(viewingSession)}</span>
                  </>
                ) : (
                  <>
                    <span className="text-primary font-semibold text-[11px]">[当前] </span>
                    <span className="font-medium">{getSessionMeaningfulTitle(viewingSession)}</span>
                  </>
                )}
              </span>
              {roomSessions.length > 1 && (
                <span className="text-[10px] px-1 py-0.2 rounded bg-muted/80 text-muted-foreground font-mono shrink-0">
                  {roomSessions.length}
                </span>
              )}
              <ChevronDown size={12} className={cn("text-muted-foreground shrink-0 transition-transform duration-200", isSessionDropdownOpen && "rotate-180")} />
            </button>

            {/* 下拉浮层 */}
            {isSessionDropdownOpen && (
              <div className="absolute top-full left-0 mt-1 w-full max-w-[320px] bg-popover text-popover-foreground rounded-xl border border-border shadow-xl py-1 z-50 animate-in fade-in zoom-in-95 duration-150">
                <div className="px-3 py-1.5 text-[11px] font-medium text-muted-foreground flex items-center justify-between border-b border-border/40">
                  <span className="flex items-center gap-1">
                    <Layers size={11} />
                    <span>本聊天室会话看板 ({roomSessions.length})</span>
                  </span>
                  <span className="text-[10px] text-muted-foreground/70">点击切换查看</span>
                </div>
                <div className="max-h-[240px] overflow-y-auto py-1 nice-scrollbar divide-y divide-border/20">
                  {roomSessions.map((s) => {
                    const isCurrent = s.id === sessionId;
                    const isSelected = s.id === viewingSessionId;
                    const hasCache = hasSessionCache(s.id);
                    const title = getSessionMeaningfulTitle(s);
                    const displayTime = formatSessionDisplayTime(s.updatedAt || s.createdAt);
                    return (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => {
                          setViewingSessionId(s.id);
                          setIsSessionDropdownOpen(false);
                        }}
                        className={cn(
                          "w-full text-left px-3 py-2 flex items-start gap-2 hover:bg-muted/60 transition-colors text-xs",
                          isSelected && "bg-primary/10 text-primary font-medium"
                        )}
                      >
                        <div className="mt-0.5 shrink-0">
                          {isSelected ? (
                            <Check size={13} className="text-primary" />
                          ) : (
                            <div className={cn("size-2 rounded-full mt-1", hasCache ? "bg-emerald-500/80" : "bg-muted-foreground/30")} />
                          )}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate font-medium text-foreground/90">{title}</span>
                            {isCurrent && (
                              <span className="text-[10px] px-1 rounded bg-primary/20 text-primary font-mono shrink-0">
                                当前
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-2 mt-0.5 text-[10px] text-muted-foreground">
                            {displayTime && (
                              <span className="flex items-center gap-0.5">
                                <Calendar size={10} />
                                {displayTime}
                              </span>
                            )}
                            <span>{hasCache ? "• 已沉淀看板" : "• 暂无看板"}</span>
                          </div>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* 顶栏操作按钮组 */}
          {!isViewingHistory && (
            <div className="flex items-center gap-1 shrink-0">
              {isEditing ? (
                <>
                  <button
                    type="button"
                    onClick={handleCancelEdit}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium bg-muted hover:bg-muted/80 text-muted-foreground transition-colors"
                  >
                    <X size={11} />
                    <span>取消</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleSaveEdit}
                    disabled={isSaving}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-medium bg-primary text-primary-foreground hover:opacity-90 active:scale-95 transition-all shadow-xs"
                  >
                    <Save size={11} />
                    <span>保存</span>
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={handleStartEdit}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium border border-border/70 hover:bg-muted/70 text-foreground/80 transition-colors"
                    title="自由编辑黑板 Markdown"
                  >
                    <Edit3 size={11.5} className="text-muted-foreground" />
                    <span>编辑</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => runSynthesize(true)}
                    disabled={isSynthesizing}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium bg-primary/10 hover:bg-primary/20 text-primary transition-colors"
                    title="让 AI 重新全量提炼会议纪要与待办"
                  >
                    <Sparkles size={11.5} className={cn(isSynthesizing && "animate-spin")} />
                    <span>AI 提炼</span>
                  </button>
                </>
              )}
            </div>
          )}

          {isViewingHistory && (
            <button
              type="button"
              onClick={() => setViewingSessionId(sessionId)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium bg-primary text-primary-foreground hover:opacity-90 active:scale-95 transition-all shrink-0 shadow-sm"
              title="返回当前正在聊天的会话看板"
            >
              <ArrowLeft size={11} />
              <span>回当前</span>
            </button>
          )}
        </div>
      </div>

      {/* 提示微卡片 */}
      {(toastMessage || (isSynthesizing && markdownContent)) && (
        <div className="absolute top-12 left-1/2 -translate-x-1/2 z-20 flex items-center gap-1.5 px-3 py-1 rounded-full bg-primary text-primary-foreground text-[11.5px] font-medium shadow-md animate-in fade-in slide-in-from-top-2 duration-200 pointer-events-none max-w-[90%] truncate">
          {isSynthesizing ? (
            <Loader2 size={12} className="shrink-0 animate-spin" />
          ) : (
            <Sparkles size={12} className="shrink-0" />
          )}
          <span className="truncate">{toastMessage || "AI 正在修润黑板..."}</span>
        </div>
      )}

      {/* 自由编辑模式全屏工作区 */}
      {isEditing ? (
        <div className="flex-1 flex flex-col min-h-0 bg-background p-3">
          <div className="flex items-center justify-between pb-2 text-[11px] text-muted-foreground">
            <span>支持 Markdown 与待办语法：输入 <code className="bg-muted px-1 rounded">- [ ] 待办内容</code></span>
            <span>按 Cmd+Enter / Ctrl+Enter 保存</span>
          </div>
          <textarea
            ref={editTextareaRef}
            value={editText}
            onChange={(e) => setEditText(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                e.preventDefault();
                handleSaveEdit();
              } else if (e.key === "Escape") {
                e.preventDefault();
                handleCancelEdit();
              }
            }}
            placeholder="在黑板上随意记录讨论要点、架构想法或任务清单..."
            className="flex-1 w-full resize-none rounded-xl border border-border/70 bg-muted/20 p-3.5 font-mono text-[12.5px] leading-relaxed text-foreground placeholder:text-muted-foreground/60 outline-none focus:border-primary/50 focus:ring-1 focus:ring-primary/20 nice-scrollbar select-text"
          />
        </div>
      ) : (
        /* 正常浏览与交互渲染区 */
        <div className="flex-1 overflow-y-auto px-4 py-3 nice-scrollbar bg-background transition-colors">
          {/* 空状态 */}
          {!isViewingHistory && validMessages.length === 0 && !markdownContent && (
            <div className="flex flex-col items-center justify-center h-full min-h-[260px] text-center px-4">
              <div className="w-10 h-10 rounded-2xl bg-muted/70 flex items-center justify-center text-muted-foreground mb-3">
                <ClipboardList size={20} />
              </div>
              <div className="text-sm font-medium text-foreground mb-1">黑板随时待命</div>
              <div className="text-xs text-muted-foreground leading-relaxed max-w-[240px]">
                在下方快捷输入待办或笔记，也可让对话中的 AI 随时把要点记录到黑板。
              </div>
            </div>
          )}

          {/* 有对话但尚未提炼，且暂无黑板内容 */}
          {!isViewingHistory && validMessages.length > 0 && !isSynthesizing && !markdownContent && !fetchError && (
            <div className="flex flex-col items-center justify-center h-full min-h-[260px] text-center px-4">
              <div className="w-10 h-10 rounded-2xl bg-primary/10 flex items-center justify-center text-primary mb-3">
                <ClipboardList size={20} />
              </div>
              <div className="text-sm font-medium text-foreground mb-1">黑板准备就绪</div>
              <div className="text-xs text-muted-foreground leading-relaxed max-w-[250px] mb-4">
                你可以随时让 AI 写入待办与结论，或点击下方按钮手动一键生成全量纪要。
              </div>
              <button
                type="button"
                onClick={() => runSynthesize(true)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-medium hover:opacity-90 active:scale-95 transition-all shadow-sm"
              >
                <Sparkles size={13} />
                <span>一键提炼黑板内容</span>
              </button>
            </div>
          )}

          {/* 正常展示黑板内容 */}
          {markdownContent && (
            <div className="pb-4">
              {/* 顶栏微型状态行：显示任务完成度与人机共创标记 */}
              <div className="flex items-center justify-between pb-2 mb-3 border-b border-border/40 text-[11px] text-muted-foreground/80">
                <span className="flex items-center gap-1.5">
                  <Bot size={12} className="text-primary/70" />
                  <span className="font-medium text-foreground/85">
                    {isViewingHistory ? "历史黑板快照" : "人机共享黑板"}
                  </span>
                </span>

                {taskStats.total > 0 && (
                  <div className="flex items-center gap-2">
                    <div className="flex items-center gap-1 text-[10.5px] font-mono font-medium text-primary">
                      <CheckCircle2 size={11} className="text-emerald-500" />
                      <span>{taskStats.completed}/{taskStats.total}</span>
                      <span className="text-muted-foreground">({taskStats.percent}%)</span>
                    </div>
                    {/* 微型进度条 */}
                    <div className="w-12 h-1.5 rounded-full bg-muted overflow-hidden">
                      <div
                        className="h-full bg-emerald-500 transition-all duration-300 rounded-full"
                        style={{ width: `${taskStats.percent}%` }}
                      />
                    </div>
                  </div>
                )}
              </div>

              {/* Markdown 正文区：支持点击 Checkbox 原生交互打勾 */}
              <div
                className="prose prose-sm max-w-none break-words select-text 
                prose-headings:font-semibold prose-headings:tracking-tight
                prose-h2:text-[13px] prose-h2:font-bold prose-h2:text-primary prose-h2:bg-primary/10 prose-h2:px-2 prose-h2:py-0.5 prose-h2:rounded prose-h2:w-fit prose-h2:mt-3.5 prose-h2:mb-1.5
                prose-h3:text-[12.5px] prose-h3:font-bold prose-h3:text-primary prose-h3:mt-3 prose-h3:mb-1.5
                prose-p:text-[12.5px] prose-p:leading-relaxed prose-p:my-1 prose-p:text-foreground/90
                prose-ul:my-1 prose-ul:ps-4 prose-li:my-1 prose-li:text-[12.5px] prose-li:leading-normal
                prose-strong:text-foreground prose-strong:font-semibold
                prose-hr:my-3 prose-hr:border-border/60
                prose-blockquote:not-italic prose-blockquote:quotes-none prose-blockquote:border-l-2 prose-blockquote:border-primary/60 prose-blockquote:bg-muted/30 prose-blockquote:px-3 prose-blockquote:py-2 prose-blockquote:rounded-r-xl prose-blockquote:my-2.5
                [--tw-prose-body:var(--color-foreground)] [--tw-prose-headings:var(--color-foreground)] [--tw-prose-bold:var(--color-foreground)] [--tw-prose-code:var(--color-foreground)] [--tw-prose-links:var(--color-primary)] [--tw-prose-quotes:var(--color-muted-foreground)] [--tw-prose-bullets:var(--color-muted-foreground)] [--tw-prose-counters:var(--color-muted-foreground)] [--tw-prose-hr:var(--color-border)] [--tw-prose-quote-borders:var(--color-border)] [--tw-prose-th-borders:var(--color-border)] [--tw-prose-td-borders:var(--color-border)] [--tw-prose-pre-bg:var(--color-muted)] [--tw-prose-pre-code:var(--color-foreground)]"
              >
                <ReactMarkdown
                  remarkPlugins={[remarkGfm, remarkBreaks]}
                  components={{
                    input: ({ node, ...props }) => {
                      if (props.type === "checkbox") {
                        const currentTaskIdx = renderCheckboxCounter++;
                        const isChecked = !!props.checked;
                        return (
                          <input
                            type="checkbox"
                            checked={isChecked}
                            onChange={() => handleToggleChecklist(currentTaskIdx)}
                            disabled={isViewingHistory}
                            className="size-3.5 mr-1.5 rounded text-primary focus:ring-primary/20 cursor-pointer accent-primary align-middle transition-transform active:scale-90"
                            title={isViewingHistory ? "历史记录不可修改" : "点击打勾/标记完成"}
                          />
                        );
                      }
                      return <input {...props} />;
                    },
                  }}
                >
                  {formattedMarkdown}
                </ReactMarkdown>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 底部快捷追加条：让用户直接在黑板上快捷记一笔 */}
      {!isViewingHistory && !isEditing && (
        <form
          onSubmit={handleQuickAppendSubmit}
          className="shrink-0 border-t border-border/50 bg-muted/20 p-2 flex items-center gap-1.5 z-20"
        >
          {/* 类型切换：待办 / 笔记要点 */}
          <button
            type="button"
            onClick={() => setQuickType((prev) => (prev === "todo" ? "note" : "todo"))}
            className={cn(
              "flex items-center gap-1 px-2 py-1.5 rounded-lg text-xs font-medium border transition-colors shrink-0",
              quickType === "todo"
                ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30"
                : "bg-primary/10 text-primary border-primary/30"
            )}
            title="点击切换：待办清单 / 笔记要点"
          >
            {quickType === "todo" ? (
              <>
                <ListTodo size={12} />
                <span>待办</span>
              </>
            ) : (
              <>
                <FileText size={12} />
                <span>要点</span>
              </>
            )}
          </button>

          <input
            type="text"
            value={quickInput}
            onChange={(e) => setQuickInput(e.target.value)}
            placeholder={quickType === "todo" ? "写条待办，按回车添加..." : "记个要点，按回车添加..."}
            className="flex-1 h-8 bg-background border border-border/70 rounded-lg px-2.5 text-xs text-foreground placeholder:text-muted-foreground/60 outline-none focus:border-primary/40 focus:ring-1 focus:ring-primary/20 transition-all select-text"
          />

          <button
            type="submit"
            disabled={!quickInput.trim()}
            className="size-8 rounded-lg bg-primary text-primary-foreground flex items-center justify-center hover:opacity-90 active:scale-95 disabled:opacity-40 disabled:pointer-events-none transition-all shrink-0"
            title="添加到黑板"
          >
            <Plus size={14} />
          </button>
        </form>
      )}
    </div>
  );
};
