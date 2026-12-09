/**
 * [INPUT]: 依赖 @/components/ui (button), lucide-react
 * [OUTPUT]: 对外提供 CreateTopicForm 组件
 * [POS]: 用于 Sidebar 弹窗或 ModeratorPage 中创建聊天室（支持 AI + 好友混合群聊）
 */

import { useState, useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Play, Check, Search, X, Bot, Users, ShieldCheck, UserCheck, CornerDownLeft } from "lucide-react";
import { cn } from "@/lib/utils";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { visibleAgentRoster } from "~/utils/agentRoster";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { getDefaultUserAvatar, resolveUserAvatarUrl } from "@/constants/userAvatar";
import { getFriendUserId, normalizeFriendItem } from "@/utils/friendUtils";
import { groupsAPI } from "@/services/api";

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const debugLog = (...args) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

export function CreateTopicForm({ onSuccess }) {
  const [newTopicTitle, setNewTopicTitle] = useState("");
  const [titleError, setTitleError] = useState(false);
  const [activeTab, setActiveTab] = useState("agents"); // 'agents' | 'friends'
  const [selectedAgents, setSelectedAgents] = useState([]);
  const [selectedFriends, setSelectedFriends] = useState([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [createError, setCreateError] = useState("");
  const groupNameInputRef = useRef(null);

  // 从全局 Store 获取 Agents 与 好友列表
  const availableAgents = visibleAgentRoster(useEdenStore((state) => state.agents));
  const friends = useEdenStore((state) => state.friends) || [];
  const fetchFriends = useEdenStore((state) => state.fetchFriends);

  useEffect(() => {
    if (fetchFriends) {
      fetchFriends();
    }
  }, [fetchFriends]);

  const normalizedSearch = searchQuery.trim();

  // 过滤后的 Agents
  const filteredAgents = normalizedSearch
    ? availableAgents.filter((agent) =>
        fuzzyMatchFields([agent.name, agent.description, agent.id], normalizedSearch)
      )
    : availableAgents;

  // 过滤后的 好友
  const normalizedFriends = friends.map(normalizeFriendItem);
  const filteredFriends = normalizedSearch
    ? normalizedFriends.filter((f) => {
        const u = f.friend_user || {};
        return fuzzyMatchFields([f.alias, f.displayName, f.rawDisplayName, u.displayName, u.display_name, u.email, f.email, f.friend_id, u.id], normalizedSearch);
      })
    : normalizedFriends;

  const totalMembersCount = selectedAgents.length + selectedFriends.length;
  const isHybridGroup = selectedFriends.length > 0 && selectedAgents.length > 0;
  const isGroup = totalMembersCount > 1;

  const handleCreateTopic = async () => {
    if (totalMembersCount === 0) return;
    if ((isGroup || isHybridGroup) && !newTopicTitle.trim()) {
      setTitleError(true);
      groupNameInputRef.current?.focus();
      return;
    }

    setIsSubmitting(true);
    setCreateError("");
    try {
      // 1. 如果包含真实好友，必须在云端中枢创建混合群聊，失败时明确提示，绝不静默丢掉好友降级为纯本地群
      if (selectedFriends.length > 0) {
        const memberAgentsList = availableAgents
          .filter((a) => selectedAgents.includes(a.id))
          .map((a) => ({ id: a.id, name: a.name, avatar: a.avatar }));

        try {
          const res = await groupsAPI.createGroup({
            name: newTopicTitle.trim() || (isHybridGroup ? "好友与 AI 混合群" : "好友群聊"),
            memberUserIds: selectedFriends,
            memberAgents: memberAgentsList,
          });

          if (res?.groupId) {
            // 同步云端群列表并切换会话
            await useEdenStore.getState().syncCloudGroups();
            useEdenStore.getState().setActiveSessionId(res.groupId);

            debugLog("Hybrid group created and activated:", res.groupId);

            if (onSuccess) {
              onSuccess();
            }

            // 重置表单
            setNewTopicTitle("");
            setTitleError(false);
            setCreateError("");
            setSelectedAgents([]);
            setSelectedFriends([]);
            setSearchQuery("");
            return;
          }
          setCreateError("云端创建好友群聊失败，请稍后重试");
          return;
        } catch (cloudErr) {
          console.warn("[CreateTopicForm] Cloud group create failed:", cloudErr);
          setCreateError(cloudErr?.message || "云端创建好友群聊失败，请确认已登录云端账号后重试");
          return;
        }
      }

      // 2. 纯 AI 智能体群聊：通过本地 WebSocket 创建本地会话
      wsClient.createSession({
        type: isGroup ? "group" : "direct",
        agentIds: selectedAgents,
        name: isGroup ? newTopicTitle.trim() : undefined,
      });

      debugLog("Creating local agent session:", {
        title: newTopicTitle.trim(),
        agents: selectedAgents,
      });

      if (onSuccess) {
        onSuccess();
      }

      // 重置表单
      setNewTopicTitle("");
      setTitleError(false);
      setSelectedAgents([]);
      setSelectedFriends([]);
      setSearchQuery("");
    } finally {
      setIsSubmitting(false);
    }
  };

  const toggleAgentSelection = (agentId) => {
    setTitleError(false);
    setSelectedAgents((prev) =>
      prev.includes(agentId) ? prev.filter((id) => id !== agentId) : [...prev, agentId]
    );
  };

  const toggleFriendSelection = (friendUserId) => {
    setTitleError(false);
    setSelectedFriends((prev) =>
      prev.includes(friendUserId) ? prev.filter((id) => id !== friendUserId) : [...prev, friendUserId]
    );
  };

  return (
    <div className="space-y-4 flex-1 flex flex-col justify-between">
      {/* 混合群聊安全机制高亮提示条 */}
      {isHybridGroup && (
        <div className="px-3 py-2 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-600 dark:text-emerald-400 text-[11px] flex items-start gap-2 animate-in fade-in duration-200">
          <ShieldCheck className="size-4 shrink-0 mt-0.5" />
          <div className="leading-snug">
            <span className="font-semibold">已激活宿主安全防御策略：</span>
            好友在群内 @属于您的 AI 时，系统默认只允许文本问答；若触发修改文件或终端命令等危险操作，必须经您在群内确认后方可执行。
          </div>
        </div>
      )}

      {/* Tab 导航切换：AI 智能体 vs 我的好友 */}
      <div className="space-y-3">
        <div className="flex items-center justify-between gap-2 border-b border-border/40 pb-2">
          <div className="flex items-center gap-1.5 p-0.5 rounded-xl bg-muted/40 border border-border/30">
            <button
              type="button"
              onClick={() => setActiveTab("agents")}
              className={cn(
                "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer",
                activeTab === "agents"
                  ? "bg-card text-foreground shadow-xs font-semibold"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              <Bot className="size-3.5 text-primary" />
              <span>AI 智能体</span>
              {selectedAgents.length > 0 && (
                <span className="size-4 rounded-full bg-primary text-primary-foreground text-[10px] flex items-center justify-center font-bold">
                  {selectedAgents.length}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("friends")}
              className={cn(
                "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer",
                activeTab === "friends"
                  ? "bg-card text-foreground shadow-xs font-semibold"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              <Users className="size-3.5 text-primary" />
              <span>我的好友</span>
              {selectedFriends.length > 0 && (
                <span className="size-4 rounded-full bg-primary text-primary-foreground text-[10px] flex items-center justify-center font-bold">
                  {selectedFriends.length}
                </span>
              )}
            </button>
          </div>

          {/* 搜索框 */}
          <div className="relative w-[130px] sm:w-[160px]">
            <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground/55" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={activeTab === "agents" ? "搜索 Agent" : "搜索好友"}
              className="h-7.5 w-full rounded-lg border border-border/40 bg-muted/35 pl-7 pr-6 text-xs font-normal text-foreground placeholder:text-muted-foreground/60 outline-none transition-colors focus:border-primary/40 focus:bg-background/80"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery("")}
                className="absolute right-1.5 top-1/2 flex h-4 w-4 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground/70 transition-colors hover:text-foreground"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>
        </div>

        {/* 成员展示列表区域 */}
        <div className="max-h-[220px] sm:max-h-[320px] overflow-y-auto pr-1 scrollbar-thin scrollbar-thumb-muted-foreground/20 scrollbar-track-transparent">
          {activeTab === "agents" ? (
            /* Tab 1: Agent 列表 */
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {availableAgents.length === 0 ? (
                <div className="col-span-2 text-center py-6 text-xs text-muted-foreground">
                  正在加载 Agents...
                </div>
              ) : filteredAgents.length === 0 ? (
                <div className="col-span-2 text-center py-6 text-xs text-muted-foreground">
                  未找到匹配的 Agent
                </div>
              ) : (
                filteredAgents.map((agent) => {
                  const isSelected = selectedAgents.includes(agent.id);
                  return (
                    <button
                      key={agent.id}
                      type="button"
                      onClick={() => toggleAgentSelection(agent.id)}
                      className={cn(
                        "flex items-center gap-2.5 p-2 rounded-xl transition-all border text-left cursor-pointer",
                        isSelected
                          ? "bg-primary/10 border-primary/40 text-primary shadow-xs"
                          : "bg-muted/30 hover:bg-muted/50 text-foreground border-border/40"
                      )}
                    >
                      <div className="size-8 rounded-xl overflow-hidden flex items-center justify-center bg-muted/80 shrink-0 select-none">
                        <AgentAvatar
                          agentId={agent.id}
                          agentType={agent.type}
                          avatar={agent.avatar}
                          name={agent.name}
                          url={agent.metadata?.url}
                          size={32}
                          imageClassName="w-full h-full object-cover"
                          brandClassName="p-1"
                          textClassName="text-base drop-shadow-xs select-none"
                        />
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-semibold truncate leading-tight">{agent.name}</p>
                        <p className="text-[10px] opacity-65 truncate mt-0.5">{agent.description || "专属智能体"}</p>
                      </div>
                      {isSelected && (
                        <div className="size-4 rounded-full bg-primary flex items-center justify-center shrink-0">
                          <Check className="size-2.5 text-primary-foreground stroke-[3]" />
                        </div>
                      )}
                    </button>
                  );
                })
              )}
            </div>
          ) : (
            /* Tab 2: 好友列表 */
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {friends.length === 0 ? (
                <div className="col-span-2 flex flex-col items-center justify-center py-8 text-center text-muted-foreground/80">
                  <UserCheck className="size-8 opacity-30 mb-1.5" />
                  <p className="text-xs font-medium">暂无通讯录好友</p>
                  <p className="text-[10px] mt-0.5">可在左上角加号点击「添加好友」邀请朋友加入</p>
                </div>
              ) : filteredFriends.length === 0 ? (
                <div className="col-span-2 text-center py-6 text-xs text-muted-foreground">
                  未找到匹配的好友
                </div>
              ) : (
                filteredFriends.map((f) => {
                  const u = f.friend_user || {};
                  const friendUid = getFriendUserId(f);
                  const name = f.alias || f.displayName || u.displayName || u.display_name || u.email?.split("@")[0] || "好友";
                  const avatar = resolveUserAvatarUrl(u.avatar || f.avatar) || getDefaultUserAvatar(friendUid);
                  const isSelected = selectedFriends.includes(friendUid);

                  return (
                    <button
                      key={friendUid}
                      type="button"
                      onClick={() => toggleFriendSelection(friendUid)}
                      className={cn(
                        "flex items-center gap-2.5 p-2 rounded-xl transition-all border text-left cursor-pointer",
                        isSelected
                          ? "bg-primary/10 border-primary/40 text-primary shadow-xs"
                          : "bg-muted/30 hover:bg-muted/50 text-foreground border-border/40"
                      )}
                    >
                      <img
                        src={avatar}
                        alt={name}
                        className="size-8 rounded-xl object-cover shrink-0 bg-muted"
                        onError={(e) => {
                          e.currentTarget.src = getDefaultUserAvatar(friendUid);
                        }}
                      />
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-semibold truncate leading-tight">{name}</p>
                        <p className="text-[10px] opacity-65 truncate mt-0.5">{u.email || f.email || "Eden 用户"}</p>
                      </div>
                      {isSelected && (
                        <div className="size-4 rounded-full bg-primary flex items-center justify-center shrink-0">
                          <Check className="size-2.5 text-primary-foreground stroke-[3]" />
                        </div>
                      )}
                    </button>
                  );
                })
              )}
            </div>
          )}
        </div>
      </div>

      {/* 创建按钮（群聊模式下直接在底部操作栏内输入群聊名称并回车创建） */}
      {isGroup || isHybridGroup ? (
        <div
          className={cn(
            "relative flex items-center w-full h-11 rounded-xl border bg-background/95 pr-1.5 shadow-sm transition-all",
            titleError
              ? "border-destructive ring-2 ring-destructive/20"
              : "border-border/80 hover:border-border focus-within:border-primary/60 focus-within:ring-2 focus-within:ring-primary/15"
          )}
          style={{ WebkitAppRegion: "no-drag" }}
        >
          <Users className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground/70" />
          <input
            ref={groupNameInputRef}
            type="text"
            value={newTopicTitle}
            onChange={(e) => {
              setNewTopicTitle(e.target.value);
              if (titleError) setTitleError(false);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                handleCreateTopic();
              }
            }}
            disabled={isSubmitting}
            aria-label="群聊名称"
            placeholder={
              titleError
                ? "请先输入群聊名称，再按回车创建"
                : isHybridGroup
                  ? "输入混合群聊名称，按回车创建..."
                  : "输入群聊名称，按回车创建..."
            }
            className="h-full flex-1 min-w-0 bg-transparent pl-9 pr-2 text-xs font-medium text-foreground placeholder:text-muted-foreground/65 outline-none select-text"
            style={{ WebkitAppRegion: "no-drag" }}
          />
          <button
            type="button"
            disabled={isSubmitting}
            onClick={handleCreateTopic}
            className={cn(
              "shrink-0 inline-flex items-center gap-1 h-8 rounded-lg px-3 text-xs font-semibold transition-all cursor-pointer disabled:opacity-50",
              newTopicTitle.trim()
                ? "shadow-xs hover:brightness-110 active:scale-[0.98]"
                : "opacity-80 hover:opacity-100"
            )}
            style={{
              background: "var(--color-primary)",
              color: "var(--color-primary-foreground)",
              WebkitAppRegion: "no-drag",
            }}
            aria-label="创建群聊"
          >
            <CornerDownLeft className="w-3 h-3" />
            <span>{isSubmitting ? "创建中..." : "创建"}</span>
          </button>
        </div>
      ) : (
        <Button
          size="lg"
          onClick={handleCreateTopic}
          disabled={isSubmitting || totalMembersCount === 0}
          className="w-full h-11 rounded-xl shadow-lg shadow-primary/20 group font-semibold text-xs cursor-pointer"
          style={{ background: "var(--color-primary)", color: "var(--color-primary-foreground)" }}
        >
          <Play className="w-3.5 h-3.5 mr-1.5 group-hover:translate-x-0.5 transition-transform" />
          进入聊天室
        </Button>
      )}
      {createError && (
        <div className="px-3 py-2 rounded-xl text-xs bg-red-500/10 text-red-500 border border-red-500/20">
          {createError}
        </div>
      )}
    </div>
  );
}
