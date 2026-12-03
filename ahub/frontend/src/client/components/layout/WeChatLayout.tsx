import React, { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { useSearchParams } from "react-router-dom";
import { useEdenStore } from "~/store/useEdenStore";
import { useUiSettingsStore } from "@/store/uiSettingsStore";
import { motion, AnimatePresence } from "framer-motion";

import { ChatList } from "./ChatList";
import { ChatWindow } from "./ChatWindow";
import { OfficialChatWindow } from "./OfficialChatWindow";
import { ContactsPage } from "./ContactsPage";
import { cn } from "@/lib/utils";
import { useThemeStore } from "@/store/themeStore";
import { Search, X } from "lucide-react";

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const electronDragRegionStyle = { WebkitAppRegion: "drag" } as CSSProperties;

function useMediaQuery(query: string) {
  const [matches, setMatches] = useState(() => {
    if (typeof window === "undefined") return false;
    return window.matchMedia(query).matches;
  });

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);

  return matches;
}

export function WeChatLayout() {
  const [activeTab] = useState<"chat" | "contacts">("chat");
  const activeSessionId = useEdenStore((state) => state.activeSessionId);
  const [isChatDetailsSplitOpen, setIsChatDetailsSplitOpen] = useState(() => {
    const currentSessionId = useEdenStore.getState().activeSessionId;
    if (!currentSessionId) return false;
    const saved = useUiSettingsStore.getState().sessionFileSplit[currentSessionId];
    return Boolean(saved?.isOpen);
  });
  const isDesktop = useMediaQuery("(min-width: 768px)");
  const containerRef = useRef<HTMLDivElement>(null);
  const [searchParams, setSearchParams] = useSearchParams();

  // Tree 里每条沉淀都写着 `> 📌 来源会话：[…](/chatroom?room=<id>)`。这个参数以前
  // 没人读，链接点进来只会落在上次那个房间 —— 溯源是断的。这里把它接上。
  const roomParam = searchParams.get("room");
  useEffect(() => {
    if (!roomParam) return;
    // 1. 如果是临时乐观 ID，绝不覆盖已有活动会话，并直接清理 URL 参数
    if (roomParam.startsWith("local-opt-session-") || roomParam.startsWith("local-session-")) {
      const next = new URLSearchParams(searchParams);
      next.delete("room");
      setSearchParams(next, { replace: true });
      return;
    }
    // 2. 检查 store 中是否存在这个合法 session，若不存在绝不覆盖已有的有效会话
    const targetSession = useEdenStore.getState().sessions.find((s) => s.id === roomParam);
    if (!targetSession) {
      const next = new URLSearchParams(searchParams);
      next.delete("room");
      setSearchParams(next, { replace: true });
      return;
    }
    // 3. 只有在确实存在对应有效会话时，才同步切换
    if (useEdenStore.getState().activeSessionId !== roomParam) {
      useEdenStore.getState().setActiveSessionId(roomParam);
    }
    // 用完就摘掉，免得后续在这个页面里切换会话时参数还拽着不放
    const next = new URLSearchParams(searchParams);
    next.delete("room");
    setSearchParams(next, { replace: true });
  }, [roomParam, searchParams, setSearchParams]);

  // 挂载时立即执行一次群聊与单聊房间同步（全局高频同步已由 App 级 workerTimer 统一接管）
  useEffect(() => {
    useEdenStore.getState().syncCloudGroups();
  }, []);

  // Chat list width / collapse state persisted in UI settings.
  const storedChatListWidth = useUiSettingsStore((state) => state.chatListWidth);
  const setStoredChatListWidth = useUiSettingsStore((state) => state.setChatListWidth);
  const isChatListCollapsed = useUiSettingsStore((state) => state.isChatListCollapsed);
  const setIsChatListCollapsed = useUiSettingsStore((state) => state.setChatListCollapsed);
  const [resizingWidth, setResizingWidth] = useState<number | null>(null);
  const effectiveChatListWidth = resizingWidth ?? storedChatListWidth;
  const handleResizeStart = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.detail > 1) return;
    e.preventDefault();
    const container = containerRef.current;
    if (!container) return;
    const startX = e.clientX;
    const startWidth = effectiveChatListWidth;
    const containerWidth = container.getBoundingClientRect().width;
    const minWidth = 160;
    const maxWidth = Math.min(560, containerWidth * 0.55);
    setResizingWidth(startWidth);
    const onMouseMove = (ev: MouseEvent) => {
      const delta = ev.clientX - startX;
      let next = startWidth + delta;
      if (next < minWidth) next = minWidth;
      if (next > maxWidth) next = maxWidth;
      setResizingWidth(next);
    };
    const onMouseUp = (ev: MouseEvent) => {
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      const delta = ev.clientX - startX;
      const finalWidth = startWidth + delta;
      if (finalWidth < 160) {
        setIsChatListCollapsed(true);
      } else {
        setStoredChatListWidth(Math.max(minWidth, Math.min(maxWidth, finalWidth)));
      }
      setResizingWidth(null);
    };
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
  };
  const theme = useThemeStore((state) => state.theme);
  const frameGutterClass = "bg-[var(--color-sidebar-background)]";
  const searchQuery = useEdenStore((state) => state.searchQuery);
  const setSearchQuery = useEdenStore((state) => state.setSearchQuery);
  const setActiveSessionId = useEdenStore((state) => state.setActiveSessionId);
  const sessions = useEdenStore((state) => state.sessions);

  // 找到当前会话并判断是否为官方 AI 会话
  const currentSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId),
    [sessions, activeSessionId]
  );
  const agents = useEdenStore((state) => state.agents);
  const agentsById = useMemo(() => new Map(agents.map((agent) => [agent.id, agent])), [agents]);

  // 兼容 direct 会话与单智能体群组（Single-Member Group）会话的 Agent ID 获取
  const sessionAgentId = currentSession
    ? (currentSession.type === "group"
      ? (((currentSession as any).memberIds || []).find((id: string) => id && id !== "ws-bridge" && id !== "user_bridge" && !id.startsWith("u_")) || (currentSession as any).memberIds?.[0])
      : ((currentSession as any).agentId || (currentSession as any).metadata?.agent_ids?.[0] || (currentSession as any).metadata?.agentId))
    : null;

  const currentAgent = sessionAgentId ? agentsById.get(sessionAgentId) : null;
  const isWebAgent = currentAgent?.type === "web" || Boolean((currentAgent as any)?.metadata?.url) || Boolean((currentSession as any)?.metadata?.url);
  const isLocalAgent = currentAgent?.category === "local" || sessionAgentId?.toLowerCase().includes("harness");

  const isFriendSession = Boolean(
    currentSession?.metadata?.is_friend_chat ||
    currentSession?.metadata?.channel === "friend_dm" ||
    currentSession?.id?.startsWith("friend_dm_")
  );

  // 过滤掉 bridge 智能体与真人用户，提取实际参与的智能体成员
  const rawMembers = (currentSession as any)?.memberIds || [];
  const realAgentMembers = rawMembers.filter(
    (id: any) =>
      typeof id === "string" &&
      id &&
      id !== "ws-bridge" &&
      id !== "user_bridge" &&
      id !== "WebUser" &&
      !id.startsWith("u_")
  );

  // 使用极其健壮的多维度安全模糊判定（涵盖大写、小写、无后缀、有后缀、名字匹配、ID匹配）
  const isOfficialAgent = !isFriendSession && currentSession && !isLocalAgent && (
    // A. 显式标记为 Web 类型或带有访问 URL 的智能体
    isWebAgent ||
    // B. 会话名称包含各主流官方 Web AI 品牌
    /^(DeepSeek|ChatGPT|Claude|Kimi|Gemini|通义千问|小红书|豆包|元宝|海纳|什么值得买|NotebookLM|LongCat|OpenMAIC)/i.test(currentSession.name || "") ||
    (currentSession.name && (
      currentSession.name.includes("小红书") ||
      currentSession.name.includes("点点") ||
      currentSession.name.includes("豆包") ||
      currentSession.name.includes("元宝") ||
      currentSession.name.includes("海纳") ||
      currentSession.name.includes("值得买")
    )) ||
    // C. 或者 Agent ID 中包含了相关的核心词
    Boolean(sessionAgentId && (
      (sessionAgentId.toLowerCase().includes("deepseek") && !sessionAgentId.toLowerCase().includes("harness")) ||
      sessionAgentId.toLowerCase().includes("chatgpt") ||
      sessionAgentId.toLowerCase().includes("openai") ||
      (sessionAgentId.toLowerCase().includes("claude") && !sessionAgentId.toLowerCase().includes("code")) ||
      sessionAgentId.toLowerCase().includes("kimi") ||
      sessionAgentId.toLowerCase().includes("gemini") ||
      sessionAgentId.toLowerCase().includes("qwen") ||
      sessionAgentId.toLowerCase().includes("xiaohongshu") ||
      sessionAgentId.toLowerCase().includes("doubao") ||
      sessionAgentId.toLowerCase().includes("yuanbao") ||
      sessionAgentId.toLowerCase().includes("haina") ||
      sessionAgentId.toLowerCase().includes("zhidemai") ||
      sessionAgentId.toLowerCase().includes("openmaic") ||
      sessionAgentId.toLowerCase().includes("longcat") ||
      sessionAgentId.toLowerCase().includes("notebook")
    ))
  ) && (
      // D. 确保这不是多智能体协同的多人协同群聊（剔除 bridge 之后成员数不超过 1）
      realAgentMembers.length <= 1
    );

  useEffect(() => {
    if (!activeSessionId) {
      setIsChatDetailsSplitOpen((prev) => (prev ? false : prev));
      return;
    }
    const saved = useUiSettingsStore.getState().sessionFileSplit[activeSessionId];
    const shouldOpen = Boolean(saved?.isOpen);
    setIsChatDetailsSplitOpen((prev) => (prev === shouldOpen ? prev : shouldOpen));
  }, [activeSessionId]);

  const storedDetailsPanelWidth = useUiSettingsStore((state) => state.detailsPanelWidth);
  const [containerWidth, setContainerWidth] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth - 64 : 1200
  );

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          setContainerWidth(entry.contentRect.width);
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const MIN_CHAT_WIDTH = 420;
  const MIN_FULL_LIST_WIDTH = 220;
  const AVATAR_ONLY_WIDTH = 68;

  const { calculatedChatListWidth, isAvatarOnly } = React.useMemo(() => {
    if (!isDesktop || isChatListCollapsed) {
      return { calculatedChatListWidth: 0, isAvatarOnly: false };
    }
    if (!isChatDetailsSplitOpen) {
      return { calculatedChatListWidth: effectiveChatListWidth, isAvatarOnly: false };
    }
    // 右侧工作区分栏开启时，计算剩余给会话列表和聊天的可用宽度
    const remainWidth = containerWidth - storedDetailsPanelWidth;
    const availableForList = remainWidth - MIN_CHAT_WIDTH;

    if (availableForList < MIN_FULL_LIST_WIDTH) {
      // 空间不足以完整展示会话列表，被挤压为仅展示头像模式
      return { calculatedChatListWidth: AVATAR_ONLY_WIDTH, isAvatarOnly: true };
    }
    // 优先满足聊天区 MIN_CHAT_WIDTH，挤压会话列表宽度
    const squeezed = Math.min(effectiveChatListWidth, availableForList);
    return { calculatedChatListWidth: Math.max(MIN_FULL_LIST_WIDTH, squeezed), isAvatarOnly: false };
  }, [
    isDesktop,
    isChatListCollapsed,
    isChatDetailsSplitOpen,
    effectiveChatListWidth,
    containerWidth,
    storedDetailsPanelWidth,
  ]);

  const showChatListPane = !activeSessionId || isDesktop;

  // 规范化传给 webview 的目标 agentId（保持强稳定，避免因 agents 异步加载前后 ID 格式不一致导致反复重新挂载）
  let normalizedAgentId = "";

  // 1. 👑 【稳定第一优先级】直接看会话显示的名称进行强行分流，绝对稳定、不受异步加载抖动影响
  if (currentSession && currentSession.name) {
    const lowerName = currentSession.name.toLowerCase();
    if (lowerName.includes("deepseek") && !lowerName.includes("harness")) {
      normalizedAgentId = "deepseek";
    } else if (lowerName.includes("chatgpt") || lowerName.includes("openai")) {
      normalizedAgentId = "chatgpt";
    } else if (lowerName.includes("claude") && !lowerName.includes("code")) {
      normalizedAgentId = "claude";
    } else if (lowerName.includes("kimi")) {
      normalizedAgentId = "web-kimi";
    } else if (lowerName.includes("小红书") || lowerName.includes("点点")) {
      normalizedAgentId = "xiaohongshu";
    } else if (lowerName.includes("豆包")) {
      normalizedAgentId = "doubao";
    } else if (lowerName.includes("元宝")) {
      normalizedAgentId = "yuanbao";
    } else if (lowerName.includes("海纳") || lowerName.includes("值得买")) {
      normalizedAgentId = "haina";
    } else if (lowerName.includes("gemini")) {
      normalizedAgentId = "gemini";
    } else if (lowerName.includes("千问") || lowerName.includes("qwen")) {
      normalizedAgentId = "qwen";
    }
  }

  // 2. 🛡️ 【后备优先级】依据绑定的 Agent ID 进行识别并剥离域名后缀
  if (!normalizedAgentId && sessionAgentId) {
    const rawKey = sessionAgentId.split("@")[0].toLowerCase();
    if (rawKey.includes("deepseek") && !rawKey.includes("harness")) {
      normalizedAgentId = "deepseek";
    } else if (rawKey.includes("chatgpt") || rawKey.includes("openai")) {
      normalizedAgentId = "chatgpt";
    } else if (rawKey.includes("claude") && !rawKey.includes("code")) {
      normalizedAgentId = "claude";
    } else if (rawKey.includes("kimi")) {
      normalizedAgentId = "web-kimi";
    } else if (rawKey.includes("xiaohongshu")) {
      normalizedAgentId = "xiaohongshu";
    } else if (rawKey.includes("doubao")) {
      normalizedAgentId = "doubao";
    } else if (rawKey.includes("yuanbao")) {
      normalizedAgentId = "yuanbao";
    } else {
      normalizedAgentId = rawKey;
    }
  }

  // 调试日志输出，帮助在开发者控制台中一击即中地查阅状态
  if (DEBUG_AHUB_FRONTEND) {
    console.log("[WeChatLayout] Session Matching Details:", {
      activeSessionId,
      type: currentSession?.type,
      name: currentSession?.name,
      sessionAgentId,
      isOfficialAgent,
      normalizedAgentId
    });
  }

  return (
    <div ref={containerRef} className="flex h-screen bg-[var(--color-sidebar-background)] font-sans text-premium-text-primary overflow-hidden relative">
      <AnimatePresence mode="popLayout" initial={false}>
        {/* 中间栏 - List (Mobile: hide when activeSessionId; Desktop: always show) */}
        {showChatListPane && (
          <motion.div
            key="chat-list"
            className={cn(
              "flex flex-col md:pt-2 md:pb-2 pl-0 relative transition-[width] duration-150 ease-out",
              activeSessionId ? "hidden md:flex md:flex-none md:shrink-0" : "flex flex-1 md:flex-none md:shrink-0",
              isChatListCollapsed && "md:w-0 md:overflow-hidden"
            )}
            style={{ width: isDesktop && !isChatListCollapsed ? calculatedChatListWidth : undefined }}
            initial={!isDesktop ? { x: "-20%", opacity: 0 } : false}
            animate={{ x: 0, opacity: 1 }}
            exit={!isDesktop ? { x: "-20%", opacity: 0 } : undefined}
            transition={{ type: "spring", damping: 25, stiffness: 200 }}
          >
            <div
              aria-hidden="true"
              className={cn("hidden md:block absolute inset-x-0 top-0 h-2", frameGutterClass)}
              style={electronDragRegionStyle}
            />
            <div className={cn("hidden md:block absolute inset-x-0 bottom-0 h-2", frameGutterClass)} />
            <div className={cn("hidden md:block absolute right-0 top-2 bottom-2 w-[6px]", frameGutterClass)} />
            {!isChatListCollapsed && !isAvatarOnly && (
              <div
                className="hidden md:block absolute right-0 top-2 bottom-2 w-1 cursor-col-resize z-30 hover:bg-primary/20 active:bg-primary/30 transition-colors"
                onMouseDown={handleResizeStart}
                onDoubleClick={() => setIsChatListCollapsed(true)}
                title="拖拽调整宽度，双击隐藏"
              />
            )}
            <div className="relative z-10 flex-1 bg-premium-bg-main mr-0 md:mr-[6px] overflow-hidden flex flex-col md:rounded-[10px] md:shadow-sm">
              {/* Desktop Search Area */}
              {!isAvatarOnly && (
                <div className="hidden md:block px-4 pb-2 pt-4">
                  <div className="h-9 bg-premium-bg-secondary/55 rounded-md px-3 text-sm text-premium-text-tertiary flex items-center gap-2 border border-premium-border/60 focus-within:border-primary/30 focus-within:ring-2 focus-within:ring-primary/10 transition-[border-color,box-shadow]">
                    <Search className="size-3.5 shrink-0" aria-hidden="true" />
                    <input
                      type="text"
                      placeholder="搜索会话"
                      className="bg-transparent border-none outline-none w-full text-premium-text-primary placeholder:text-premium-text-tertiary"
                      style={{ WebkitAppRegion: "no-drag" }}
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      onMouseDown={(e) => e.stopPropagation()}
                      onClick={(e) => {
                        e.stopPropagation();
                        e.currentTarget.focus();
                      }}
                    />
                    {searchQuery && (
                      <button
                        type="button"
                        onClick={() => setSearchQuery("")}
                        className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-premium-text-tertiary hover:bg-premium-bg-hover hover:text-premium-text-primary transition-colors"
                        aria-label="清空搜索"
                        title="清空搜索"
                      >
                        <X size={15} />
                      </button>
                    )}
                  </div>
                </div>
              )}

              {isAvatarOnly && (
                <div className="hidden md:flex justify-center pt-3 pb-1">
                  <button
                    type="button"
                    onClick={() => {
                      // 点击搜索图标恢复完整会话列表宽度
                      setStoredChatListWidth(300);
                    }}
                    title="搜索与展开完整会话列表"
                    className="w-8 h-8 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Search className="size-4" />
                  </button>
                </div>
              )}

              {activeTab === "chat" ? (
                <ChatList
                  activeSessionId={activeSessionId}
                  onSessionSelect={setActiveSessionId}
                  searchQuery={isAvatarOnly ? "" : searchQuery}
                  avatarOnly={isAvatarOnly}
                />
              ) : (
                <ContactsPage />
              )}
            </div>
          </motion.div>
        )}

        {/* 右侧栏 - Content (Mobile: slide in when activeSessionId; Desktop: always show) */}
        {(activeSessionId || isDesktop) && (
          <motion.div
            key="chat-content"
            className={cn(
              "flex-1 min-w-0 md:pt-2 md:pb-2 pr-0 md:pr-2 z-10 relative",
              activeSessionId ? "flex h-full" : "hidden md:flex"
            )}
            initial={!isDesktop ? { x: "100%" } : false}
            animate={{ x: 0 }}
            exit={!isDesktop ? { x: "100%" } : undefined}
            transition={{ type: "spring", damping: 30, stiffness: 300 }}
          >
            <div
              aria-hidden="true"
              className={cn("hidden md:block absolute inset-x-0 top-0 h-2", frameGutterClass)}
              style={electronDragRegionStyle}
            />
            <div className={cn("hidden md:block absolute inset-x-0 bottom-0 h-2", frameGutterClass)} />
            <div className={cn("hidden md:block absolute right-0 top-2 bottom-2 w-2", frameGutterClass)} />
            <div className={cn(
              "relative z-10 h-full w-full bg-premium-bg-main shadow-sm overflow-hidden",
              activeSessionId ? "rounded-none md:rounded-[10px]" : "rounded-[10px]"
            )}>
              {activeSessionId ? (
                isOfficialAgent ? (
                  <OfficialChatWindow
                    key={activeSessionId}
                    sessionId={activeSessionId}
                    agentId={sessionAgentId || normalizedAgentId || ""}
                  />
                ) : (
                  <ChatWindow
                    sessionId={activeSessionId}
                    detailsSplitOpen={isChatDetailsSplitOpen}
                    onDetailsSplitOpenChange={setIsChatDetailsSplitOpen}
                  />
                )
              ) : (
                <div className="flex h-full items-center justify-center bg-background px-6 text-center relative">
                  <div
                    aria-hidden="true"
                    className="hidden md:block absolute inset-x-0 top-0 h-14 select-none [-webkit-app-region:drag]"
                    style={electronDragRegionStyle}
                  />
                  <p className="text-[17px] font-medium text-muted-foreground select-none">
                    Eden，赋予思想以生命
                  </p>
                </div>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
