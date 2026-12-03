/**
 * [INPUT]: 依赖 react-router-dom, lucide-react, @/store/authStore, @/components/ui/button, @/lib/utils
 * [OUTPUT]: 对外提供 Sidebar 组件
 * [POS]: components/layout 的左侧导航栏，用于登录后的业务导航
 */

import React, { useState, useEffect } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  MessageSquare,
  Users,
  Compass,
  Plus,
  X,
  PanelLeftOpen,
  Bot,
  Sparkles,
  MessageCircle,
  UserPlus,
  ArrowDownToLine,
} from "lucide-react";
import { useAuthStore } from "@/store/authStore";
import { UserAvatar } from "@/components/common/UserAvatar";
import { useUiSettingsStore } from "@/store/uiSettingsStore";
import { Button } from "@/components/ui/button";
import { UnreadCountBadge } from "@/components/ui/UnreadCountBadge";
import { cn } from "@/lib/utils";
import { motion, AnimatePresence } from "framer-motion";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { CreateTopicForm } from "@/components/forms/CreateTopicForm";
import { CreateAgentModal } from "@/components/modals/CreateAgentModal";
import { DirectChatModal } from "@/components/modals/DirectChatModal";
import { AddFriendModal } from "@/components/modals/AddFriendModal";
import { useEdenStore } from "@/store/useEdenStore";
import { DEFAULT_USER_AVATAR, getDefaultUserAvatar } from "@/constants/userAvatar";
import {
  getPinnedMiniPrograms,
  PINNED_MINI_PROGRAMS_EVENT,
  unpinMiniProgram
} from "@/utils/pinnedMiniPrograms";
import { miniProgramIconSrc } from "@/utils/miniProgramIcons";

// 小橙序 icon：橙子切片。未选中=灰色线描（随 currentColor，与其它导航 icon 一致）；
// 选中=彩色切片（橙色果肉 + 米白果皮，呼应「橙」字）。
function OrangeIcon({ className, active = false }) {
  if (active) {
    return (
      <svg viewBox="0 0 24 24" className={className} xmlns="http://www.w3.org/2000/svg">
        <circle cx="12" cy="12" r="11" fill="#F6E7CE" />
        <circle cx="12" cy="12" r="11" fill="none" stroke="#E89A48" strokeWidth="0.9" />
        <circle cx="12" cy="12" r="8.6" fill="#F2A14A" />
        <g stroke="#F6E7CE" strokeWidth="1.3" strokeLinecap="round">
          <line x1="3.4" y1="12" x2="20.6" y2="12" />
          <line x1="12" y1="3.4" x2="12" y2="20.6" />
          <line x1="5.92" y1="5.92" x2="18.08" y2="18.08" />
          <line x1="5.92" y1="18.08" x2="18.08" y2="5.92" />
        </g>
        <circle cx="12" cy="12" r="0.9" fill="#F6E7CE" />
      </svg>
    );
  }
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      xmlns="http://www.w3.org/2000/svg"
    >
      <circle cx="12" cy="12" r="9" />
      <circle cx="12" cy="12" r="6.8" />
      <line x1="12" y1="12" x2="18.8" y2="12" />
      <line x1="12" y1="12" x2="16.81" y2="16.81" />
      <line x1="12" y1="12" x2="12" y2="18.8" />
      <line x1="12" y1="12" x2="7.19" y2="16.81" />
      <line x1="12" y1="12" x2="5.2" y2="12" />
      <line x1="12" y1="12" x2="7.19" y2="7.19" />
      <line x1="12" y1="12" x2="12" y2="5.2" />
      <line x1="12" y1="12" x2="16.81" y2="7.19" />
    </svg>
  );
}

const MENU_ITEMS = [
  { icon: MessageSquare, label: "聊天室", path: "/chatroom" },
  { icon: Users, label: "AI", path: "/agents" },
  { icon: Compass, label: "发现", path: "/timeline" },
  { icon: OrangeIcon, label: "小橙序", path: "/miniprograms" },
];

export function Sidebar({ className }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { logout, user } = useAuthStore();

  const unreadCounts = useEdenStore((state) => state.unreadCounts);
  const chatDetailsOverlayOpen = useEdenStore((state) => state.chatDetailsOverlayOpen);
  const isChatListCollapsed = useUiSettingsStore((state) => state.isChatListCollapsed);
  const setIsChatListCollapsed = useUiSettingsStore((state) => state.setChatListCollapsed);
  const setChatListWidth = useUiSettingsStore((state) => state.setChatListWidth);
  const sessions = useEdenStore((state) => state.sessions);
  const activeSessionId = useEdenStore((state) => state.activeSessionId);
  const totalUnreadCount = React.useMemo(() => {
    let sum = 0;
    const taskIds = new Set(
      (sessions || [])
        .filter((s) => s.metadata?.is_task_session || s.metadata?.parent_session_id)
        .map((s) => s.id)
    );
    for (const [id, count] of Object.entries(unreadCounts)) {
      if (!taskIds.has(id)) sum += count;
    }
    return sum;
  }, [unreadCounts, sessions]);
  const miniPrograms = useEdenStore((state) => state.miniPrograms);
  const miniProgramsById = React.useMemo(
    () => new Map((miniPrograms || []).map((app) => [app.id, app])),
    [miniPrograms]
  );
  const fallbackSessionId = sessions && sessions.length > 0 ? sessions[0].id : "default-session";
  const [pinnedMiniPrograms, setPinnedMiniPrograms] = React.useState(() => getPinnedMiniPrograms());

  // 发现（朋友圈/公众号）聚合未读 → 主导航红点
  const moments = useEdenStore((state) => state.moments);
  const articles = useEdenStore((state) => state.articles);
  const momentsSeenTs = useEdenStore((state) => state.momentsSeenTs);
  const articlesSeenTs = useEdenStore((state) => state.articlesSeenTs);
  const discoverUnread = React.useMemo(
    () =>
      (moments || []).some((m) => (m.timestamp || 0) > momentsSeenTs) ||
      (articles || []).some((a) => (a.publishedAt || a.timestamp || 0) > articlesSeenTs),
    [moments, articles, momentsSeenTs, articlesSeenTs]
  );

  const [isCreateChatroomOpen, setIsCreateChatroomOpen] = React.useState(false);
  const [isCreateAgentOpen, setIsCreateAgentOpen] = React.useState(false);
  const [isDirectChatOpen, setIsDirectChatOpen] = React.useState(false);
  const [isAddFriendOpen, setIsAddFriendOpen] = React.useState(false);
  const fetchFriends = useEdenStore((state) => state.fetchFriends);
  const [desktopUpdate, setDesktopUpdate] = React.useState(null);
  const [isUpdateDismissed, setIsUpdateDismissed] = React.useState(false);

  React.useEffect(() => {
    const bridge = window.ahubDesktop;
    if (!bridge) return undefined;
    let active = true;
    if (typeof bridge.getUpdateInfo === "function") {
      bridge.getUpdateInfo()
        .then((info) => {
          if (active && info?.hasUpdate) setDesktopUpdate(info);
        })
        .catch(() => {});
    }
    const unsubscribe = typeof bridge.onUpdateAvailable === "function"
      ? bridge.onUpdateAvailable((info) => {
          if (active && info?.hasUpdate) setDesktopUpdate(info);
        })
      : undefined;
    return () => {
      active = false;
      if (typeof unsubscribe === "function") unsubscribe();
    };
  }, []);

  React.useEffect(() => {
    const syncPinnedMiniPrograms = () => {
      setPinnedMiniPrograms(getPinnedMiniPrograms());
    };
    window.addEventListener(PINNED_MINI_PROGRAMS_EVENT, syncPinnedMiniPrograms);
    window.addEventListener("storage", syncPinnedMiniPrograms);
    return () => {
      window.removeEventListener(PINNED_MINI_PROGRAMS_EVENT, syncPinnedMiniPrograms);
      window.removeEventListener("storage", syncPinnedMiniPrograms);
    };
  }, []);

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  const handleTopicCreated = (topic) => {
    setIsCreateChatroomOpen(false);
    navigate("/chatroom");
  };

  const handleChatroomClick = (e) => {
    if (location.pathname === "/chatroom" && isChatListCollapsed) {
      e.preventDefault();
      setChatListWidth(300);
      setIsChatListCollapsed(false);
    }
  };

  const openPinnedMiniProgram = (appId) => {
    const sessionId = activeSessionId || fallbackSessionId;
    const isCurrent = location.pathname.startsWith("/mp-runner/") && location.pathname.includes(`/${encodeURIComponent(appId)}`);
    if (isCurrent) {
      window.dispatchEvent(new CustomEvent("ahub:reload-mini-program", { detail: { appId } }));
    } else {
      navigate(`/mp-runner/${encodeURIComponent(sessionId)}/${encodeURIComponent(appId)}`);
    }
  };

  const removePinnedMiniProgram = (event, appId) => {
    event.stopPropagation();
    unpinMiniProgram(appId);
    setPinnedMiniPrograms(getPinnedMiniPrograms());
  };

  // 检测是否处于 Electron 桌面客户端环境中
  const isElectron = typeof window !== 'undefined' && window.navigator && window.navigator.userAgent.toLowerCase().includes('electron');

  const displayName = user?.displayName || user?.nickname || user?.username || user?.email || "Guest";
  const userAvatar = user?.avatar || getDefaultUserAvatar(user?.id || user?.email);
  const isImageAvatar = userAvatar && (userAvatar.startsWith("http") || userAvatar.startsWith("/") || userAvatar.startsWith("data:image"));
  const [avatarError, setAvatarError] = useState(false);

  useEffect(() => {
    setAvatarError(false);
  }, [userAvatar]);

  return (
    <aside
      className={cn(
        "sticky top-0 w-[70px] flex-shrink-0 flex flex-col border-r border-border/40 bg-[var(--color-sidebar-background)] h-screen transition-all duration-300",
        chatDetailsOverlayOpen ? "z-0 pointer-events-none" : "z-40",
        className
      )}
    >
      {isElectron && (
        <div
          aria-hidden="true"
          className="absolute inset-x-0 top-0 h-8"
          style={{ WebkitAppRegion: "drag" }}
        />
      )}

      {/* Window control spacer & Drag region (macOS 红绿灯安全区域) */}
      <div
        className="h-11 flex-shrink-0"
        style={{ WebkitAppRegion: "drag", cursor: "default" }}
      />

      {/* Action: Quick Create Menu */}
      <div className="px-2.5 pb-3 border-b border-border/40 flex justify-center">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="primary"
              size="icon"
              className="w-10 h-10 rounded-xl shadow-md shadow-primary/20 hover:scale-105 transition-all group data-[state=open]:scale-105"
              title="快捷发起 / 创建"
            >
              <Plus className="h-5 w-5 group-hover:rotate-90 group-data-[state=open]:rotate-45 transition-transform duration-300" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            side="right"
            align="start"
            sideOffset={14}
            className="w-56 p-1.5 rounded-2xl bg-card/95 backdrop-blur-2xl border-border/50 shadow-2xl z-50 animate-in fade-in-0 zoom-in-95 data-[side=right]:slide-in-from-left-2 duration-150"
          >
            {/* 1. 发起单聊 */}
            <DropdownMenuItem
              onClick={() => setIsDirectChatOpen(true)}
              className="flex items-center gap-3 px-3 py-2.5 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
            >
              <div className="w-8 h-8 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                <MessageSquare className="w-4 h-4" />
              </div>
              <div className="flex flex-col min-w-0">
                <span className="text-xs font-medium text-foreground">
                  发起单聊
                </span>
                <span className="text-[11px] text-muted-foreground/75 truncate">
                  与单个 Agent 快速对话
                </span>
              </div>
            </DropdownMenuItem>

            {/* 2. 发起群聊 */}
            <DropdownMenuItem
              onClick={() => setIsCreateChatroomOpen(true)}
              className="flex items-center gap-3 px-3 py-2.5 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
            >
              <div className="w-8 h-8 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                <Users className="w-4 h-4" />
              </div>
              <div className="flex flex-col min-w-0">
                <span className="text-xs font-medium text-foreground">
                  发起群聊
                </span>
                <span className="text-[11px] text-muted-foreground/75 truncate">
                  集结多 Agent 团队讨论
                </span>
              </div>
            </DropdownMenuItem>

            {/* 3. 创建智能体 */}
            <DropdownMenuItem
              onClick={() => setIsCreateAgentOpen(true)}
              className="flex items-center gap-3 px-3 py-2.5 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
            >
              <div className="w-8 h-8 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                <Bot className="w-4 h-4" />
              </div>
              <div className="flex flex-col min-w-0">
                <span className="text-xs font-medium text-foreground">
                  创建智能体
                </span>
                <span className="text-[11px] text-muted-foreground/75 truncate">
                  接入或定制专属 AI
                </span>
              </div>
            </DropdownMenuItem>

            {/* 4. 添加好友 */}
            <DropdownMenuItem
              onClick={() => {
                fetchFriends();
                setIsAddFriendOpen(true);
              }}
              className="flex items-center gap-3 px-3 py-2.5 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
            >
              <div className="w-8 h-8 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                <UserPlus className="w-4 h-4" />
              </div>
              <div className="flex flex-col min-w-0">
                <span className="text-xs font-medium text-foreground">
                  添加好友
                </span>
                <span className="text-[11px] text-muted-foreground/75 truncate">
                  搜索并添加好友（上限10人）
                </span>
              </div>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {/* 弹窗 1：发起群聊 / 聊天室 */}
      <Dialog open={isCreateChatroomOpen} onOpenChange={setIsCreateChatroomOpen}>
        <DialogContent className="sm:max-w-[450px] border-border/40 bg-card/95 backdrop-blur-2xl">
          <DialogHeader>
            <DialogTitle className="text-xl font-bold flex items-center gap-2">
              <Users className="w-5 h-5 text-primary" />
              聊天室
            </DialogTitle>
            <DialogDescription className="text-muted-foreground/70">
              设置讨论主题并集结您的 Agent 专家团队
            </DialogDescription>
          </DialogHeader>
          <div className="mt-4">
            <CreateTopicForm onSuccess={handleTopicCreated} />
          </div>
        </DialogContent>
      </Dialog>

      {/* 弹窗 2：创建智能体 */}
      <CreateAgentModal
        open={isCreateAgentOpen}
        onOpenChange={setIsCreateAgentOpen}
        onSuccess={() => {}}
      />

      {/* 弹窗 3：发起单聊 */}
      <DirectChatModal
        open={isDirectChatOpen}
        onOpenChange={setIsDirectChatOpen}
      />

      {/* 弹窗 4：添加好友 */}
      <AddFriendModal
        open={isAddFriendOpen}
        onOpenChange={setIsAddFriendOpen}
        onSuccess={() => {
          fetchFriends();
          useEdenStore.getState().fetchFriendRequests?.();
          useEdenStore.getState().fetchPendingFriendRequestsCount?.();
        }}
      />

      {/* Navigation Links */}
      <nav className="flex-1 min-h-0 flex flex-col py-3 px-1.5 overflow-hidden">
        {/* Main Nav Items (Fixed) */}
        <div className="flex-shrink-0 space-y-1.5">
          {MENU_ITEMS.map((item) => {
            const isActive = location.pathname === item.path;
            const isCollapsedChatroom = item.path === "/chatroom" && isChatListCollapsed;
            const IconComponent = isCollapsedChatroom ? PanelLeftOpen : item.icon;
            return (
              <Link key={item.path} to={item.path} onClick={item.path === "/chatroom" ? handleChatroomClick : undefined}>
                <motion.div
                  whileHover={{ y: -2 }}
                  whileTap={{ scale: 0.95 }}
                  className={cn(
                    "flex flex-col items-center justify-center py-2.5 rounded-xl transition-all duration-300 group relative",
                    isActive
                      ? "text-primary bg-primary/5"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/30"
                  )}
                >
                  {/* Active Indicator (Vertical line on the left) */}
                  {isActive && (
                    <motion.div
                      layoutId="sidebarActiveInd"
                      className="absolute left-0 w-1 h-6 bg-primary rounded-r-full"
                      transition={{ type: "spring", stiffness: 300, damping: 30 }}
                    />
                  )}

                  <div
                    className={cn(
                      "w-9 h-9 flex items-center justify-center rounded-xl transition-all duration-300 mb-1 relative",
                      isActive
                        ? "bg-primary/10 shadow-sm"
                        : isCollapsedChatroom
                          ? "bg-primary/10"
                          : "group-hover:bg-primary/5"
                    )}
                  >
                    <IconComponent
                      className={cn(
                        "h-5 w-5 shrink-0",
                        isActive
                          ? "text-primary"
                          : isCollapsedChatroom
                            ? "text-primary"
                            : "text-muted-foreground group-hover:text-primary/70"
                      )}
                      {...(!isCollapsedChatroom && item.path === "/miniprograms" ? { active: isActive } : {})}
                    />
                    {item.path === "/chatroom" && totalUnreadCount > 0 && (
                      <UnreadCountBadge
                        count={totalUnreadCount}
                        className="absolute -top-1.5 -right-1.5 z-10"
                      />
                    )}
                    {item.path === "/timeline" && discoverUnread && (
                      <span
                        className="absolute -top-1 -right-1 w-2.5 h-2.5 rounded-full z-10 border-0 ring-0 shadow-none outline-none"
                        style={{ backgroundColor: '#FF3B30', border: 0, boxShadow: 'none' }}
                      />
                    )}
                  </div>
                  <span
                    className={cn(
                      "text-[10px] font-medium tracking-tight transition-colors whitespace-nowrap",
                      isActive
                        ? "text-primary"
                        : "text-muted-foreground/60 group-hover:text-primary/70"
                    )}
                  >
                    {item.label}
                  </span>
                </motion.div>
              </Link>
            );
          })}
        </div>

        {/* Pinned Mini-Programs (Dedicated scrollable module with ultra-thin scrollbar) */}
        {pinnedMiniPrograms.length > 0 && (
          <div className="flex-1 min-h-0 pt-2 mt-2 border-t border-border/30 overflow-y-auto sidebar-pinned-scrollbar space-y-1.5">
            {pinnedMiniPrograms.map((pinnedApp) => {
              const liveApp = miniProgramsById.get(pinnedApp.id);
              const displayApp = liveApp || pinnedApp;
              const appIcon = miniProgramIconSrc(displayApp);
              const isCurrent =
                location.pathname.startsWith("/mp-runner/") &&
                location.pathname.includes(`/${encodeURIComponent(pinnedApp.id)}`);

              return (
                <div
                  key={pinnedApp.id}
                  className="relative group/pinned"
                >
                  <button
                    type="button"
                    onClick={() => openPinnedMiniProgram(pinnedApp.id)}
                    className={cn(
                      "w-full flex flex-col items-center justify-center py-2.5 rounded-xl transition-all duration-300 text-muted-foreground hover:text-foreground hover:bg-muted/30",
                      isCurrent && "text-foreground bg-muted/40 font-semibold"
                    )}
                    title={`${displayApp.name || pinnedApp.id}（点击打开，当前页再次点击可刷新）`}
                  >
                    <div className="w-9 h-9 flex items-center justify-center rounded-xl transition-all duration-300 mb-1 relative">
                      <img src={appIcon} alt="" className="w-6 h-6 rounded-md object-contain block" />
                    </div>
                    <span className="text-[10px] font-medium tracking-tight transition-colors whitespace-nowrap text-muted-foreground/60 group-hover/pinned:text-primary/70 max-w-[60px] truncate">
                      {displayApp.name || pinnedApp.id}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={(event) => removePinnedMiniProgram(event, pinnedApp.id)}
                    className="absolute right-1 top-1.5 w-4 h-4 rounded-full bg-background border border-border/60 text-muted-foreground hover:text-foreground hover:border-primary/50 flex items-center justify-center shadow-sm opacity-0 pointer-events-none group-hover/pinned:opacity-100 group-hover/pinned:pointer-events-auto transition-all"
                    title="取消固定"
                    aria-label={`取消固定 ${displayApp.name || pinnedApp.id}`}
                  >
                    <X className="w-2.5 h-2.5" />
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </nav>

      {/* User Info */}
      <div className="p-2 pb-5 w-full flex flex-col items-center">
        {desktopUpdate?.hasUpdate && !isUpdateDismissed && (
          <div className="relative group/update mb-3 w-full flex justify-center">
            <button
              type="button"
              onClick={() => window.ahubDesktop?.openUpdateDownload?.()}
              className="flex items-center gap-1 px-2 py-1 rounded-full bg-primary/10 hover:bg-primary/15 border border-primary/25 text-primary text-[10px] font-semibold transition-all shadow-sm max-w-[68px]"
              title={
                desktopUpdate.notes
                  ? `发现新版本 v${desktopUpdate.version}：${desktopUpdate.notes}（点击下载）`
                  : `发现新版本 v${desktopUpdate.version}，点击前往下载`
              }
              aria-label={`下载新版本 v${desktopUpdate.version}`}
            >
              <span className="relative flex h-1.5 w-1.5 shrink-0">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-primary opacity-75" />
                <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-primary" />
              </span>
              <ArrowDownToLine className="w-2.5 h-2.5 shrink-0" />
              <span className="truncate">v{desktopUpdate.version}</span>
            </button>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setIsUpdateDismissed(true);
              }}
              className="absolute -right-0.5 -top-1 w-3.5 h-3.5 rounded-full bg-background border border-border/70 text-muted-foreground hover:text-foreground flex items-center justify-center shadow-sm opacity-0 group-hover/update:opacity-100 transition-opacity"
              title="暂不提醒"
              aria-label="关闭更新提示"
            >
              <X className="w-2 h-2" />
            </button>
          </div>
        )}
        <Link
          to="/mine"
          className="w-full flex flex-col items-center gap-1 group hover:opacity-85 transition-all duration-300"
          title="个人中心"
        >
          {/* User Profile Avatar */}
          <UserAvatar
            avatar={user?.avatar}
            name={displayName}
            userId={user?.id || user?.email}
            size={36}
            shape="circle"
            className="group-hover:scale-105 group-hover:border-primary/50 transition-all duration-300 shadow-sm"
          />

          {/* User Nickname */}
          <span className="text-[10px] font-semibold text-muted-foreground group-hover:text-primary transition-colors max-w-[60px] truncate text-center leading-tight mt-1 px-1">
            {displayName}
          </span>
        </Link>
      </div>
    </aside>
  );
}
