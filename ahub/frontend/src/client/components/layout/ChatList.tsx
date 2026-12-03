import React, { useEffect, useState } from "react";
import { useEdenStore } from "~/store/useEdenStore";
import type { Session } from "@shared/types";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { CHAT_DRAFT_CHANGED_EVENT, getChatDraft } from "~/utils/chatDrafts";
import { isLifestyleSession, LIFESTYLE_CLUSTER_GROUP_KEY } from "~/utils/lifestyleHub";
import {
  ChatListContextMenu,
  ChatListDeleteDialog,
  ChatListProfileModal,
  ChatListRenameDialog,
  type LongPressMenuState,
} from "./chat-list/ChatListDialogs";
import { ChatListItem } from "./chat-list/ChatListItem";
import {
  displayableHeartbeatMessage,
  formatSessionListTime,
  getSessionTimestamp,
} from "./chat-list/ChatListTimeUtils";

// Re-export time formatting utilities for backwards compatibility and tests
export { formatSessionListTime, getSessionTimestamp, getSessionScopeKey };

interface ChatListProps {
  activeSessionId: string | null;
  onSessionSelect: (sessionId: string) => void;
  searchQuery?: string;
  avatarOnly?: boolean;
}

export function getOfficialWebBotScopeKey(name?: string | null): string | null {
  if (!name) return null;
  const low = name.trim().toLowerCase();
  if (low === "deepseek") return "official_web_deepseek";
  if (low === "chatgpt") return "official_web_chatgpt";
  if (low === "claude") return "official_web_claude";
  if (low === "kimi") return "official_web_kimi";
  if (low === "gemini") return "official_web_gemini";
  if (low === "通义千问" || low === "qwen") return "official_web_qwen";
  if (low === "元宝" || low.includes("yuanbao")) return "official_web_yuanbao";
  if (low === "豆包" || low.includes("doubao")) return "official_web_doubao";
  if (low === "notebooklm" || low.includes("notebook")) return "official_web_notebooklm";
  if (low === "openmaic" || low.includes("openmaic")) return "official_web_openmaic";
  if (low.includes("小红书") || low.includes("点点")) return "official_web_xiaohongshu";
  return null;
}

function getSessionScopeKey(session: Session): string {
  if (
    session.id.startsWith("friend_dm_") ||
    session.id.startsWith("grp_") ||
    (session as any).metadata?.is_friend_chat ||
    (session as any).metadata?.channel === "friend_dm" ||
    (session as any).metadata?.channel === "group"
  ) {
    return session.id;
  }
  const officialKey = getOfficialWebBotScopeKey(session.name);
  if (officialKey) {
    return officialKey;
  }
  if (isLifestyleSession(session)) {
    return LIFESTYLE_CLUSTER_GROUP_KEY;
  }
  if (session.type === "group") {
    const memberKey = [...((session as any).memberIds || [])]
      .filter((id: string) => id && id !== "ws-bridge" && id !== "user_bridge")
      .sort()
      .join(",");
    return memberKey || session.id;
  }
  return (session as any).agentId || (session as any).metadata?.agent_ids?.[0] || session.id;
}

export function ChatList({
  activeSessionId,
  onSessionSelect,
  searchQuery = "",
  avatarOnly = false,
}: ChatListProps) {
  const [, setDraftRevision] = useState(0);
  const sessions = useEdenStore((state) => state.sessions);
  const agents = useEdenStore((state) => state.agents);
  const agentsById = React.useMemo(
    () => new Map(agents.map((agent) => [agent.id, agent])),
    [agents]
  );
  const pinnedSessionIds = useEdenStore((state) => state.pinnedSessionIds);
  const pinnedSessionIdSet = React.useMemo(() => new Set(pinnedSessionIds), [pinnedSessionIds]);
  const isSessionPinned = React.useCallback(
    (s?: Session | null): boolean => {
      if (!s) return false;
      if (pinnedSessionIdSet.has(s.id)) return true;
      const scopeKey = getSessionScopeKey(s);
      return pinnedSessionIdSet.has(scopeKey);
    },
    [pinnedSessionIdSet]
  );
  const togglePinSession = useEdenStore((state) => state.togglePinSession);
  const unreadCounts = useEdenStore((state) => state.unreadCounts);
  const sessionRunningStates = useEdenStore((state) => state.sessionRunningStates);
  const messages = useEdenStore((state) => state.messages);
  const unreadCountsByScope = React.useMemo(() => {
    const totals = new Map<string, number>();
    sessions.forEach((session) => {
      if (session.id.startsWith("sess_ml") || (session as any).metadata?.kind === "search") return;
      // 支线子任务会话属于中枢秘书与专家的内部派单现场，不计入左侧主会话未读红点，杜绝打扰用户
      if ((session as any).metadata?.is_task_session || (session as any).metadata?.parent_session_id) return;
      const scopeKey = getSessionScopeKey(session);
      totals.set(scopeKey, (totals.get(scopeKey) || 0) + (unreadCounts[session.id] || 0));
    });
    return totals;
  }, [sessions, unreadCounts]);

  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [sessionToDelete, setSessionToDelete] = useState<string | null>(null);

  // 查看 AI 资料卡状态
  const [profileAgentId, setProfileAgentId] = useState<string | null>(null);
  const [profileSessionId, setProfileSessionId] = useState<string | undefined>(undefined);

  // 重命名会话状态
  const [renameDialogOpen, setRenameDialogOpen] = useState(false);
  const [sessionToRename, setSessionToRename] = useState<{ id: string; name: string } | null>(null);
  const [newSessionName, setNewSessionName] = useState("");

  // 右键/长按菜单绝对定位状态
  const [longPressMenu, setLongPressMenu] = useState<LongPressMenuState | null>(null);

  const handleOpenContextMenu = React.useCallback(
    (e: React.MouseEvent<HTMLDivElement>, sessionId: string) => {
      e.preventDefault();
      e.stopPropagation();

      if (navigator.vibrate) {
        navigator.vibrate(20);
      }

      const menuWidth = 156;
      const menuHeight = 175;

      let posX = 0;
      let posY = 0;

      // 优先使用鼠标光标的原生屏幕坐标 (clientX, clientY)
      if (typeof e.clientX === "number" && e.clientX > 0 && e.clientY > 0) {
        posX = e.clientX;
        posY = e.clientY;

        // 视口右边缘防溢出翻转
        if (posX + menuWidth > window.innerWidth - 12) {
          posX = Math.max(12, posX - menuWidth);
        }

        // 视口底边缘防溢出翻转（靠近底部时向上展开）
        if (posY + menuHeight > window.innerHeight - 12) {
          posY = Math.max(12, posY - menuHeight);
        }
      } else {
        // 回退方案：移动端无坐标长按或键盘触发时相对元素吸附
        const rect = e.currentTarget.getBoundingClientRect();
        posX = Math.max(
          12,
          Math.min(rect.left + rect.width / 2 - menuWidth / 2, window.innerWidth - menuWidth - 12)
        );
        posY = rect.bottom + 6;
        if (posY + menuHeight > window.innerHeight - 12) {
          posY = Math.max(12, rect.top - menuHeight - 6);
        }
      }

      setLongPressMenu({
        sessionId,
        x: posX,
        y: posY,
      });
    },
    []
  );

  // Close the long-press menu when clicking elsewhere
  useEffect(() => {
    const handleClickOutside = () => {
      setLongPressMenu(null);
    };
    window.addEventListener("click", handleClickOutside);
    return () => window.removeEventListener("click", handleClickOutside);
  }, []);

  useEffect(() => {
    const handleDraftChanged = () => {
      setDraftRevision((revision) => revision + 1);
    };
    window.addEventListener(CHAT_DRAFT_CHANGED_EVENT, handleDraftChanged);
    return () => window.removeEventListener(CHAT_DRAFT_CHANGED_EVENT, handleDraftChanged);
  }, []);

  function getLastMessage(session: Session): string {
    if (session.lastMessage) {
      const legacyHeartbeatMessage = displayableHeartbeatMessage(session.lastMessage.content);
      if (legacyHeartbeatMessage !== null) {
        return legacyHeartbeatMessage || (session.type === "group" ? "群聊已创建" : "开始对话");
      }
      const isGroup = session.type === "group" && (session as any).memberIds?.length > 1;
      const isRedundant = session.lastMessage.senderName === session.name;
      const prefix =
        isGroup && session.lastMessage.senderName && !isRedundant
          ? `${session.lastMessage.senderName}: `
          : "";
      const cleanContent = (session.lastMessage.content || "")
        .replace(/<think>[\s\S]*?(?:<\/think>|$)/gi, "")
        .replace(/<\/think>/gi, "")
        .trim();
      return prefix + (cleanContent || session.lastMessage.content);
    }
    return session.type === "group" ? "群聊已创建" : "开始对话";
  }

  // 获取并折叠会话：每个唯一参与者组合只显示一个会话（优先显示活动会话，否则显示最新会话）
  const displayedSessions = React.useMemo(() => {
    const groups = new Map<string, Session[]>();

    sessions.forEach((s) => {
      // 支线子任务会话是秘书在后台派发的专属执行房间，只在右侧栏【支线】便签中呈现，不出现在左侧主会话列表
      if ((s as any).metadata?.is_task_session || (s as any).metadata?.parent_session_id) {
        return;
      }
      const key = getSessionScopeKey(s);
      const existing = groups.get(key) || [];
      existing.push(s);
      groups.set(key, existing);
    });

    const pickBestSession = (candidates: Session[]): Session => {
      return [...candidates].sort((a, b) => {
        // 1. 有实际对话消息 (lastMessage) 的会话优先于空白无消息会话
        const aHasMsg = Boolean(a.lastMessage?.content);
        const bHasMsg = Boolean(b.lastMessage?.content);
        if (aHasMsg && !bHasMsg) return -1;
        if (!aHasMsg && bHasMsg) return 1;

        // 2. 按有效时间戳降序（最后消息时间优先，其次更新时间，其次创建时间）
        return getSessionTimestamp(b) - getSessionTimestamp(a);
      })[0];
    };

    let result = Array.from(groups.values())
      .map((group) => {
        // 如果当前正在查看的 activeSessionId 刚好在这一组内，优先显示当前活动会话，确保高亮不丢
        const activeItem = activeSessionId
          ? group.find((s) => s.id === activeSessionId)
          : null;
        if (activeItem) return activeItem;

        // 生活大管家集群优先挑选生活大管家智能体中有消息或最新的会话
        const stewardCandidates = group.filter(
          (s) => s.name === "生活大管家" || (s as any).agentId?.includes("life-steward")
        );
        if (stewardCandidates.length > 0) {
          return pickBestSession(stewardCandidates);
        }

        return pickBestSession(group);
      })
      .sort((a, b) => {
        const aPinned = isSessionPinned(a);
        const bPinned = isSessionPinned(b);
        if (aPinned && !bPinned) return -1;
        if (!aPinned && bPinned) return 1;

        // 秘书作为全局中枢助手，在未手动置顶的会话中优先置顶展示
        const aIsSecretary = a.name === "秘书" || (a as any).agentId?.includes("secretary");
        const bIsSecretary = b.name === "秘书" || (b as any).agentId?.includes("secretary");
        if (aIsSecretary && !bIsSecretary) return -1;
        if (!aIsSecretary && bIsSecretary) return 1;

        return getSessionTimestamp(b) - getSessionTimestamp(a);
      });

    let filtered = result;
    if (searchQuery.trim()) {
      const query = searchQuery.trim();
      filtered = filtered.filter((session) => {
        if (fuzzyMatchFields([session.name], query)) return true;
        if (isLifestyleSession(session, agentsById)) {
          if (
            fuzzyMatchFields(
              [
                session.name,
                "生活大管家",
                "淘宝AI",
                "叮咚AI",
                "叮咚买菜AI",
                "京东AI",
                "美团AI",
                "Keep AI",
                "微信AI",
                "飞猪AI",
                "淘宝",
                "叮咚",
                "京东",
                "美团",
                "Keep",
                "keep",
                "微信",
                "wechat",
                "飞猪",
                "flyai",
                "fliggy",
                "机票",
                "酒店",
                "公众号",
                "外卖",
                "生鲜",
                "运动",
                "健身",
                "体能",
              ],
              query
            )
          ) {
            return true;
          }
        }
        if (session.type === "group") {
          const memberIds = (session as any).memberIds || [];
          return memberIds.some((id: string) => {
            const agent = agentsById.get(id);
            return fuzzyMatchFields([agent?.name], query);
          });
        }
        if (session.type === "direct") {
          const agentId = (session as any).agentId;
          const agent = agentsById.get(agentId);
          return fuzzyMatchFields([agent?.name], query);
        }
        return false;
      });
    }

    return filtered.filter((s) => {
      if (s.id === activeSessionId) return true;
      if (s.id.startsWith("sess_ml")) return false;
      if ((s as any).metadata?.kind === "search") return false;
      return true;
    });
  }, [sessions, activeSessionId, searchQuery, agentsById, isSessionPinned]);

  const confirmDelete = async () => {
    if (sessionToDelete) {
      const allSessions = useEdenStore.getState().sessions;
      const targetSession = allSessions.find((s) => s.id === sessionToDelete);

      if (targetSession) {
        const key = getSessionScopeKey(targetSession);

        const roomSessions = allSessions.filter((s) => {
          const sKey = getSessionScopeKey(s);
          return sKey === key;
        });

        for (const s of roomSessions) {
          await useEdenStore.getState().deleteSession(s.id);
        }
      }
      setDeleteDialogOpen(false);
      setSessionToDelete(null);
    }
  };

  return (
    <div className="flex flex-col w-full bg-transparent h-full">
      {/* 会话列表 - WeChat Style */}
      <div className="chat-list-scrollbar flex-1 w-full overflow-y-auto">
        {displayedSessions.map((session, index) => {
          const isLast = index === displayedSessions.length - 1;
          const scopeKey = getSessionScopeKey(session);
          const unreadCount =
            unreadCounts[session.id] ?? unreadCountsByScope.get(scopeKey) ?? 0;
          const isActive = activeSessionId === session.id;
          const draft = isActive ? "" : getChatDraft(session.id);
          const lastMsg = getLastMessage(session);
          const isPinned = isSessionPinned(session);

          const runningState = (() => {
            const explicit = sessionRunningStates.get(session.id);
            const sessionMsgs = messages.get(session.id);
            const streamingMsg = sessionMsgs?.find((m) => m.isStreaming === true);
            if (streamingMsg) {
              const previewText =
                typeof streamingMsg.content === "string" && streamingMsg.content.trim()
                  ? streamingMsg.content
                  : typeof streamingMsg.reasoning === "string" &&
                    streamingMsg.reasoning.trim()
                    ? streamingMsg.reasoning
                    : (streamingMsg as any).currentToolName || explicit?.previewText || "";

              return {
                status: "generating" as const,
                toolName: (streamingMsg as any).currentToolName || explicit?.toolName,
                senderName: streamingMsg.senderName || explicit?.senderName,
                previewText,
                timestamp: streamingMsg.timestamp,
              };
            }
            if (explicit) {
              const lastM =
                sessionMsgs && sessionMsgs.length > 0
                  ? sessionMsgs[sessionMsgs.length - 1]
                  : null;
              const isAiComplete =
                lastM &&
                (lastM.isAi || lastM.sender === "agent" || !lastM.isUser) &&
                !lastM.isStreaming;
              const isExpired = Date.now() - (explicit.timestamp || 0) > 30000;
              if (isAiComplete || isExpired) {
                return null;
              }
              return explicit;
            }
            return null;
          })();

          return (
            <ChatListItem
              key={session.id}
              session={session}
              isActive={isActive}
              unreadCount={unreadCount}
              draft={draft}
              runningState={runningState}
              lastMsg={lastMsg}
              isPinned={isPinned}
              isLast={isLast}
              agentsById={agentsById}
              onSessionSelect={onSessionSelect}
              onOpenContextMenu={handleOpenContextMenu}
              avatarOnly={avatarOnly}
            />
          );
        })}

        {displayedSessions.length === 0 && (
          <div className="flex min-h-40 flex-col items-center justify-center px-6 py-12 text-center">
            <p className="text-sm text-premium-text-tertiary">
              {searchQuery.trim() ? "没有匹配的会话" : "暂无会话"}
            </p>
          </div>
        )}
      </div>

      {/* 右键/长按悬浮菜单 */}
      <ChatListContextMenu
        menu={longPressMenu}
        onClose={() => setLongPressMenu(null)}
        sessions={sessions}
        agents={agents}
        agentsById={agentsById}
        pinnedSessionIdSet={pinnedSessionIdSet}
        isSessionPinned={isSessionPinned}
        onTogglePin={(sid) => {
          const target = sessions.find((s) => s.id === sid);
          const scopeKey = target ? getSessionScopeKey(target) : undefined;
          togglePinSession(sid, scopeKey);
        }}
        onOpenRename={(sess) => {
          setSessionToRename(sess);
          setNewSessionName(sess.name);
          setRenameDialogOpen(true);
        }}
        onOpenDelete={(sid) => {
          setSessionToDelete(sid);
          setDeleteDialogOpen(true);
        }}
        onViewProfile={(aid, sid) => {
          setProfileAgentId(aid);
          setProfileSessionId(sid);
        }}
      />

      {/* 修改名称 Dialog */}
      <ChatListRenameDialog
        open={renameDialogOpen}
        onOpenChange={setRenameDialogOpen}
        sessionToRename={sessionToRename}
        newSessionName={newSessionName}
        onNewSessionNameChange={setNewSessionName}
        onSubmit={(e) => {
          e.preventDefault();
          if (sessionToRename && newSessionName.trim()) {
            useEdenStore.getState().updateSession(sessionToRename.id, {
              name: newSessionName.trim(),
            });
            setRenameDialogOpen(false);
          }
        }}
      />

      {/* AI 资料卡弹窗 */}
      <ChatListProfileModal
        agentId={profileAgentId}
        sessionId={profileSessionId}
        onClose={() => {
          setProfileAgentId(null);
          setProfileSessionId(undefined);
        }}
      />

      {/* 删除确认 Dialog */}
      <ChatListDeleteDialog
        open={deleteDialogOpen}
        onOpenChange={setDeleteDialogOpen}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
