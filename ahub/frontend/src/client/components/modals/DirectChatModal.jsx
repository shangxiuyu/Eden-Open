/**
 * [INPUT]: 依赖 react, react-router-dom, lucide-react, @/store/useEdenStore, @/utils/WebSocketClient, @/components/common/AgentAvatar
 * [OUTPUT]: 对外提供 DirectChatModal 组件，用于快速发起单聊会话（与群聊弹窗UI风格统一）
 * [POS]: components/modals/DirectChatModal.jsx
 */

import React, { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { Search, X, MessageSquare, Bot, Users, Check, UserCheck } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { UserAvatar } from "@/components/common/UserAvatar";
import { getFriendUserId, normalizeFriendItem } from "@/utils/friendUtils";
import { useEdenStore } from "@/store/useEdenStore";
import { wsClient } from "@/utils/WebSocketClient";
import { fuzzyMatchFields } from "@/utils/fuzzySearch";
import { visibleAgentRoster } from "@/utils/agentRoster";
import { cn } from "@/lib/utils";

export function DirectChatModal({ open, onOpenChange }) {
  const navigate = useNavigate();
  const rawAgents = useEdenStore((state) => state.agents) || [];
  const sessions = useEdenStore((state) => state.sessions) || [];
  const friends = useEdenStore((state) => state.friends) || [];
  const fetchFriends = useEdenStore((state) => state.fetchFriends);
  const startFriendChat = useEdenStore((state) => state.startFriendChat);

  const [activeTab, setActiveTab] = useState("agents"); // 'agents' | 'friends'
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedTarget, setSelectedTarget] = useState(null); // { type: 'agent' | 'friend', data: any }
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (open) {
      if (fetchFriends) {
        fetchFriends();
      }
      setSelectedTarget(null);
      setSearchQuery("");
      setActiveTab("agents");
    }
  }, [open, fetchFriends]);

  const availableAgents = visibleAgentRoster(rawAgents);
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

  // 发起 Agent 单聊
  const handleStartAgentChat = (agent) => {
    if (!agent || !agent.id) return;
    const agentId = agent.id;
    const agentName = agent.name || "";
    const agentAvatar = agent.avatar || "🤖";
    const normalizedAgentId = agentId.toLowerCase();
    const prefixId = normalizedAgentId.split("@")[0];

    const matchesTargetAgent = (id) => {
      if (!id) return false;
      const low = String(id).trim().toLowerCase();
      if (low === normalizedAgentId) return true;
      if (prefixId && low.split("@")[0] === prefixId) return true;
      return false;
    };

    // 检查是否已有单聊（支持精确 ID、无域名别名、metadata 以及名称兜底匹配）
    const existingSession = sessions.find((s) => {
      const memberIds = (s.memberIds || []).filter(
        (id) => id && id !== "ws-bridge" && id !== "user_bridge"
      );
      if (memberIds.length > 1) return false;

      if (s.agentId && matchesTargetAgent(s.agentId)) return true;
      if (memberIds.length === 1 && matchesTargetAgent(memberIds[0])) return true;
      if (s.metadata?.agentId && matchesTargetAgent(s.metadata.agentId)) return true;
      if (Array.isArray(s.metadata?.agent_ids)) {
        const metaList = s.metadata.agent_ids.filter(
          (id) => id && id !== "ws-bridge" && id !== "user_bridge"
        );
        if (metaList.length === 1 && matchesTargetAgent(metaList[0])) return true;
      }

      if (
        agentName &&
        s.name &&
        s.name.trim().toLowerCase() === agentName.trim().toLowerCase() &&
        (s.type === "direct" || memberIds.length <= 1)
      ) {
        return true;
      }

      return false;
    });

    if (existingSession) {
      useEdenStore.getState().setActiveSessionId(existingSession.id);
      onOpenChange(false);
      navigate(`/chatroom`);
      return;
    }

    const clientRequestId = `local-opt-session-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const optimisticSession = {
      id: clientRequestId,
      type: "direct",
      name: agentName || "AI 智能体",
      avatar: agentAvatar,
      agentId: agentId,
      agentName: agentName,
      memberIds: [agentId],
      memberCount: 1,
      createdAt: Date.now(),
      updatedAt: Date.now(),
      metadata: {
        agent_ids: [agentId],
        localPendingSession: true,
      },
    };

    useEdenStore.getState().addSession(optimisticSession);
    useEdenStore.getState().setActiveSessionId(clientRequestId);

    window.setTimeout(() => {
      const state = useEdenStore.getState();
      const stillPending = state.sessions.some(
        (candidate) =>
          candidate.id === clientRequestId &&
          candidate.metadata?.localPendingSession === true
      );
      if (stillPending) {
        state.removeSession(clientRequestId);
        if (state.activeSessionId === clientRequestId) {
          const fallback = state.sessions.find((s) => s.id !== clientRequestId);
          state.setActiveSessionId(fallback ? fallback.id : null);
        }
      }
    }, 15000);

    wsClient.send({
      type: "create_session",
      data: {
        type: "direct",
        agentIds: [agentId],
        clientRequestId,
      },
    });

    onOpenChange(false);
    navigate(`/chatroom`);
  };

  // 发起好友单聊
  const handleStartFriendChat = async (friend) => {
    if (!friend) return;
    const friendId = getFriendUserId(friend);
    if (!friendId) return;
    setIsSubmitting(true);
    try {
      if (startFriendChat) {
        const sessionId = await startFriendChat(friendId);
        if (sessionId) {
          useEdenStore.getState().setActiveSessionId(sessionId);
          onOpenChange(false);
          navigate("/chatroom");
        }
      }
    } catch (err) {
      console.error("[DirectChatModal] Start friend chat error:", err);
    } finally {
      setIsSubmitting(false);
    }
  };

  // 统一发起对话
  const handleStartChat = () => {
    if (!selectedTarget) return;
    if (selectedTarget.type === "agent") {
      handleStartAgentChat(selectedTarget.data);
    } else if (selectedTarget.type === "friend") {
      handleStartFriendChat(selectedTarget.data);
    }
  };

  const handleCardClick = (target) => {
    // 如果已经选中同一个，再次点击直接发起进入
    if (
      selectedTarget &&
      selectedTarget.type === target.type &&
      selectedTarget.data?.id === target.data?.id
    ) {
      if (target.type === "agent") {
        handleStartAgentChat(target.data);
      } else {
        handleStartFriendChat(target.data);
      }
      return;
    }
    setSelectedTarget(target);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[450px] border-border/40 bg-card/95 backdrop-blur-2xl">
        <DialogHeader>
          <DialogTitle className="text-xl font-bold flex items-center gap-2">
            <MessageSquare className="w-5 h-5 text-primary" />
            发起单聊
          </DialogTitle>
          <DialogDescription className="text-muted-foreground/70">
            选择一个智能体开启专属一对一对话
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 space-y-4 flex-1 flex flex-col justify-between">
          {/* Tab 导航切换与搜索框 */}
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
                  {selectedTarget?.type === "agent" && (
                    <span className="size-4 rounded-full bg-primary text-primary-foreground text-[10px] flex items-center justify-center font-bold">
                      1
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
                  {selectedTarget?.type === "friend" && (
                    <span className="size-4 rounded-full bg-primary text-primary-foreground text-[10px] flex items-center justify-center font-bold">
                      1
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
                      const isSelected =
                        selectedTarget?.type === "agent" && selectedTarget?.data?.id === agent.id;
                      return (
                        <button
                          key={agent.id}
                          type="button"
                          onClick={() => handleCardClick({ type: "agent", data: agent })}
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
                            <p className="text-[10px] opacity-65 truncate mt-0.5">
                              {agent.description || agent.systemPrompt || "专属智能体"}
                            </p>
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
                      const isSelected =
                        selectedTarget?.type === "friend" && getFriendUserId(selectedTarget?.data) === friendUid;

                      return (
                        <button
                          key={friendUid}
                          type="button"
                          onClick={() => handleCardClick({ type: "friend", data: f })}
                          className={cn(
                            "flex items-center gap-2.5 p-2 rounded-xl transition-all border text-left cursor-pointer",
                            isSelected
                              ? "bg-primary/10 border-primary/40 text-primary shadow-xs"
                              : "bg-muted/30 hover:bg-muted/50 text-foreground border-border/40"
                          )}
                        >
                          <UserAvatar
                            avatar={u.avatar || f.avatar}
                            name={name}
                            userId={friendUid}
                            size={32}
                            className="rounded-xl"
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

          {/* 发起对话按钮 */}
          <Button
            size="lg"
            onClick={handleStartChat}
            disabled={isSubmitting || !selectedTarget}
            className="w-full h-11 rounded-xl shadow-lg shadow-primary/20 group font-semibold text-xs cursor-pointer"
            style={{ background: "var(--color-primary)", color: "var(--color-primary-foreground)" }}
          >
            <MessageSquare className="w-3.5 h-3.5 mr-1.5 group-hover:scale-110 transition-transform" />
            进入单聊
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}



