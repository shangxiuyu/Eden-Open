/**
 * Eden Store - 全局状态管理
 *
 * 使用 Zustand 管理应用状态
 */

import { create } from "zustand";
import type {
  Session,
  Message,
  AgentDefinition,
  Skill,
  SkillRepository,
  UserInterest,
  Moment,
  LlmConfig,
  A2UIMessage,
} from "@shared/types";
// @ts-ignore - sessionHistory.js is a JavaScript file
import { sessionHistoryDB } from "~/services/storage/sessionHistory";
import { wsClient } from "~/utils/WebSocketClient";
import { groupsAPI } from "~/services/api";
import {
  debugLog,
  getInitialCachedSessions,
  getInitialCachedAgents,
  writeBootstrapCache,
  resetBootstrapCache,
  mergeById,
  mergeHistoryWithLocalMessages,
  pruneUnreadCounts,
  mergeAgentRoster,
} from "./helpers/storeHelpers";
import {
  createFriendsAndCloudGroupSlice,
  createSkillsAndLlmSlice,
  createDiscoveryAndMiniProgramsSlice,
} from "./slices/domainSlices";

const unreadCompletionMessageKeys = new Set<string>();

export interface SessionRunningState {
  status: "waiting" | "thinking" | "using_tool" | "generating";
  toolName?: string;
  senderName?: string;
  previewText?: string;
  timestamp?: number;
}

interface EdenStore {
  // WebSocket 连接状态
  connected: boolean;
  setConnected: (connected: boolean) => void;

  // 会话列表
  sessions: Session[];
  setSessions: (sessions: Session[]) => void;
  syncCloudGroups: () => Promise<"ok_push" | "ok_poll" | "unauthenticated" | "token_expired" | "error">;
  addSession: (session: Session) => void;
  updateSession: (sessionId: string, updates: Partial<Session>) => void;
  replaceSession: (temporarySessionId: string, session: Session) => boolean;
  removeSession: (sessionId: string) => void;
  deleteSession: (sessionId: string) => Promise<void>;

  // 当前活动会话
  activeSessionId: string | null;
  setActiveSessionId: (sessionId: string | null) => void;

  // 会话运行状态 (正在输入、思考中、调用工具等)
  sessionRunningStates: Map<string, SessionRunningState>;
  setSessionRunningState: (sessionId: string, state: SessionRunningState | null) => void;
  clearSessionRunningState: (sessionId: string) => void;

  // 消息
  messages: Map<string, Message[]>;
  setMessages: (sessionId: string, messages: Message[]) => void;
  addMessage: (message: Message) => void;
  messageHistoryLoading: Record<string, boolean>;
  setMessageHistoryLoading: (sessionId: string, loading: boolean) => void;
  upsertMessage: (
    sessionId: string,
    messageId: string,
    updates: Partial<Message>,
    options?: { persist?: boolean; updateUnread?: boolean }
  ) => void;
  deleteMessage: (sessionId: string, messageId: string) => void;

  // Agent 状态 (正在输入、思考中、调用工具等)
  agentStatuses: Map<string, { status: string; toolName?: string; reasoning?: string }>;
  setAgentStatus: (agentId: string, status: { status: string; toolName?: string; reasoning?: string } | null) => void;

  // 所有可用 Agents
  agents: AgentDefinition[];
  setAgents: (agents: AgentDefinition[]) => void;
  updateAgentModel: (agentIdOrName: string, updates: { llm_config?: string; model?: string }) => void;
  removeAgent: (agentId: string) => void;

  // 好友系统 (WeChat-style friends)
  friends: Array<{
    id: string;
    email: string;
    displayName: string;
    rawDisplayName: string;
    alias: string;
    avatar?: string | null;
    createdAt?: string;
  }>;
  setFriends: (friends: any[]) => void;
  friendRequests: any[];
  setFriendRequests: (requests: any[]) => void;
  pendingFriendRequestsCount: number;
  setPendingFriendRequestsCount: (count: number) => void;
  fetchFriends: () => Promise<void>;
  fetchFriendRequests: () => Promise<void>;
  fetchPendingFriendRequestsCount: () => Promise<void>;
  startFriendChat: (friendId: string) => Promise<string | null>;
  // Skills
  skills: Skill[];
  setSkills: (skills: Skill[]) => void;
  // Repos
  repos: SkillRepository[];
  setRepos: (repos: SkillRepository[]) => void;
  skillPath: string | null;
  setSkillPath: (path: string | null) => void;

  // Actions
  discoverSkills: () => void;
  initSkills: () => void;
  discoverRepos: () => void;
  selectRepo: (repoPath: string) => void;
  toggleSkill: (skillPath: string) => void;
  updateSkillParams: (skillPath: string, params: any) => void;
  updateAgentSkills: (agentId: string, skills: string[]) => void;
  createGroupChat: (agentIds: string[], name: string) => void;

  // Discovery
  interests: UserInterest[];
  setInterests: (interests: UserInterest[]) => void;
  moments: Moment[];
  setMoments: (moments: Moment[]) => void;
  addMoment: (moment: Moment) => void;
  reconcileMoment: (moment: Moment) => void;
  updateMoment: (moment: Moment) => void;
  // LLM Configs
  llmConfigs: LlmConfig[];
  setLlmConfigs: (configs: LlmConfig[]) => void;
  getLlmConfigs: () => void;
  updateLlmConfig: (id: string, updates: Partial<LlmConfig>) => void;
  addLlmConfig: (config: Omit<LlmConfig, "id">) => void;
  deleteLlmConfig: (id: string) => void;
  // Connectivity health per config id: { status, detail }
  llmHealth: Record<string, { status: string; detail: string }>;
  setLlmHealth: (health: Record<string, { status: string; detail: string }>) => void;
  scanLocalModels: (sources?: string[]) => void;
  probeLlmConfigs: (ids?: string[]) => void;
  lastScanResult: {
    discovered: number;
    imported: any[];
    skipped: number;
    status?: "scanning" | "done" | "error";
    error?: string;
    code?: string;
  } | null;
  setLastScanResult: (r: {
    discovered: number;
    imported: any[];
    skipped: number;
    status?: "scanning" | "done" | "error";
    error?: string;
    code?: string;
  } | null) => void;

  // Persistence
  loadMessagesFromDB: (sessionId: string) => Promise<void>;
  clearSessionHistory: (sessionId: string) => Promise<void>;
  clearTenantState: () => Promise<void>;

  // A2UI Configs
  agentA2UIConfigs: Map<string, A2UIMessage>;
  setAgentA2UIConfig: (agentId: string, message: A2UIMessage) => void;

  // Mini Programs
  miniPrograms: any[];
  setMiniPrograms: (apps: any[]) => void;
  activeMiniProgramId: string | null;
  setActiveMiniProgramId: (appId: string | null) => void;
  miniProgramStates: Record<string, any>;
  setMiniProgramState: (appId: string, state: any) => void;
  mpRuntimeStatus: Record<string, any>;
  setMpRuntimeStatus: (appId: string, status: any) => void;
  mpLogs: Record<string, string[]>;
  setMpLogs: (appId: string, logs: string[]) => void;

  // Official Accounts (Articles)
  articles: any[];
  setArticles: (articles: any[]) => void;
  // 公众号主题（一个 agent 可有多个）。由 articles_list / accounts_list 推送。
  accounts: any[];
  setAccounts: (accounts: any[]) => void;
  // Discover unread watermarks (朋友圈 / 公众号 红点): last-seen timestamp per feed.
  momentsSeenTs: number;
  articlesSeenTs: number;
  markMomentsSeen: () => void;
  markArticlesSeen: () => void;
  // 搜一搜完成红点：搜索是后端会话驱动的，切走页面也会在后台跑完；
  // 用"最近一次结果完成时间" vs "用户最后看过的时间"这对水位判断是否有未看的结果。
  searchSeenTs: number;
  searchLastCompletedTs: number;
  markSearchSeen: () => void;
  subscriptions: string[];
  setSubscriptions: (subscriptions: string[]) => void;

  // 搜索
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  // 移动端：发现页进入二级子页面时为 true，App 据此隐藏底部导航
  discoverSubpageOpen: boolean;
  setDiscoverSubpageOpen: (open: boolean) => void;
  // 桌面端：聊天详情右侧抽屉打开时，外层导航应退到遮罩下方
  chatDetailsOverlayOpen: boolean;
  setChatDetailsOverlayOpen: (open: boolean) => void;
  // 更新 Session 的最后一条消息 (用于侧边栏实时更新)
  updateSessionLastMessage: (sessionId: string, message: Message) => void;
  // 置顶会话
  pinnedSessionIds: string[];
  togglePinSession: (sessionId: string, extraScopeKey?: string) => void;
  // 未读消息数量
  unreadCounts: Record<string, number>;
  setUnreadCount: (sessionId: string, count: number) => void;
  incrementUnreadCount: (sessionId: string) => void;
  clearUnreadCount: (sessionId: string) => void;
  markAssistantCompletionUnread: (
    sessionId: string,
    messageId: string,
    message: Pick<Message, "sender" | "senderId" | "isUser">
  ) => void;
}

export const useEdenStore = create<EdenStore>((set, get) => ({
  // WebSocket 连接状态
  connected: false,
  setConnected: (connected) => set({ connected }),

  // 会话列表
  sessions: getInitialCachedSessions(),
  setSessions: (sessions) => {
    const state = get();
    const pendingSessions = state.sessions.filter(
      (session) => session.metadata?.localPendingSession === true
    );
    const mergedSessions = [
      ...sessions,
      ...pendingSessions.filter(
        (pendingSession) => !sessions.some((session) => session.id === pendingSession.id)
      ),
    ];
    // 清理已经删除或不可见的会话，保留每个真实分支的未读数供标签页使用。
    const prunedCounts = pruneUnreadCounts(mergedSessions, state.activeSessionId, state.unreadCounts);

    set({
      sessions: mergedSessions,
      unreadCounts: prunedCounts
    });
    writeBootstrapCache({ sessions: mergedSessions });

    // Auto-selection logic: restore only real server sessions; stale localStorage
    // ids can otherwise strand the chat view on a non-existent room.
    const updatedState = get();
    const activeExists = updatedState.activeSessionId
      ? mergedSessions.some((s) => s.id === updatedState.activeSessionId)
      : false;
    if ((!updatedState.activeSessionId || !activeExists) && mergedSessions.length > 0) {
      const lastActiveId = localStorage.getItem("eden_last_active_session");
      const exists = mergedSessions.find(s => s.id === lastActiveId);

      if (exists && (!updatedState.activeSessionId || updatedState.activeSessionId !== lastActiveId)) {
        updatedState.setActiveSessionId(lastActiveId);
      } else {
        // Find the most recently active one (prefer lastMessage timestamp, then updatedAt)
        const getSessionActivityTs = (s: Session) =>
          Number(s.lastMessage?.timestamp) || Number(s.updatedAt) || Number(s.createdAt) || 0;
        const latest = [...mergedSessions].sort((a, b) => getSessionActivityTs(b) - getSessionActivityTs(a))[0];
        if (latest && latest.id !== updatedState.activeSessionId) {
          updatedState.setActiveSessionId(latest.id);
        }
      }
    } else if (updatedState.activeSessionId && !activeExists && mergedSessions.length === 0) {
      updatedState.setActiveSessionId(null);
    }
  },
  addSession: (session) =>
    set((state) => {
      const existingIndex = state.sessions.findIndex((s) => s.id === session.id);
      const nextSessions =
        existingIndex >= 0
          ? state.sessions.map((s) => (s.id === session.id ? { ...s, ...session } : s))
          : [session, ...state.sessions];
      writeBootstrapCache({ sessions: nextSessions });
      if (existingIndex >= 0) {
        return {
          sessions: nextSessions,
        };
      }
      return { sessions: nextSessions };
    }),
  updateSession: (sessionId, updates) => {
    try {
      wsClient.updateSession(sessionId, updates);
    } catch (_) { }
    set((state) => {
      const nextSessions = state.sessions.map((s) => (s.id === sessionId ? ({ ...s, ...updates } as Session) : s));
      writeBootstrapCache({ sessions: nextSessions });
      return { sessions: nextSessions };
    });
  },
  replaceSession: (temporarySessionId, session) => {
    const state = get();
    const temporaryIndex = state.sessions.findIndex((candidate) => candidate.id === temporarySessionId);
    if (temporaryIndex < 0) return false;

    const sessions = state.sessions.map((candidate) =>
      candidate.id === temporarySessionId ? session : candidate
    );
    writeBootstrapCache({ sessions });
    set({ sessions });
    return true;
  },
  removeSession: (sessionId) =>
    set((state) => {
      const sessions = state.sessions.filter((s) => s.id !== sessionId);
      writeBootstrapCache({ sessions });
      return { sessions };
    }),
  deleteSession: async (sessionId: string) => {
    const state = get();

    // 1. 清除 IndexedDB 中的历史记录
    await state.clearSessionHistory(sessionId);

    // 2. 从会话列表中移除
    state.removeSession(sessionId);
    state.clearSessionRunningState(sessionId);

    // 2.5 清除该会话的未读计数，防止卸载后变成孤儿未读数
    state.clearUnreadCount(sessionId);

    // 3. 如果是当前活动会话,清除活动状态
    if (state.activeSessionId === sessionId) {
      state.setActiveSessionId(null);
    }

    // 4. 通知服务器删除聊天
    wsClient.deleteSession(sessionId);

    // 5. 重新自动梳理未读计数
    const updatedState = get();
    const prunedCounts = pruneUnreadCounts(updatedState.sessions, updatedState.activeSessionId, updatedState.unreadCounts);
    if (prunedCounts !== updatedState.unreadCounts) {
      set({ unreadCounts: prunedCounts });
    }
  },

  // 当前活动会话
  activeSessionId: null,
  setActiveSessionId: (sessionId) => {
    set({ activeSessionId: sessionId, chatDetailsOverlayOpen: false });
    if (sessionId) {
      const isTemporarySession = get().sessions.some(
        (session) => session.id === sessionId && session.metadata?.localPendingSession === true
      );
      if (!isTemporarySession) {
        localStorage.setItem("eden_last_active_session", sessionId);
      }
      get().clearUnreadCount(sessionId);
      if (sessionId.startsWith("friend_dm_") || sessionId.startsWith("grp_")) {
        (groupsAPI as any).markAsRead(sessionId).catch(() => { });
      }
    } else {
      localStorage.removeItem("eden_last_active_session");
    }

    // 活动会话变化后，由于分组“代表”会发生变化，重新梳理未读计数
    const state = get();
    const prunedCounts = pruneUnreadCounts(state.sessions, state.activeSessionId, state.unreadCounts);
    if (prunedCounts !== state.unreadCounts) {
      set({ unreadCounts: prunedCounts });
    }
  },

  // 会话运行状态
  sessionRunningStates: new Map(),
  setSessionRunningState: (sessionId, runState) =>
    set((state) => {
      const next = new Map(state.sessionRunningStates);
      if (runState) {
        next.set(sessionId, runState);
      } else {
        next.delete(sessionId);
      }
      return { sessionRunningStates: next };
    }),
  clearSessionRunningState: (sessionId) =>
    set((state) => {
      if (!state.sessionRunningStates.has(sessionId)) return {};
      const next = new Map(state.sessionRunningStates);
      next.delete(sessionId);
      return { sessionRunningStates: next };
    }),

  // 消息
  messages: new Map(),
  messageHistoryLoading: {},
  setMessageHistoryLoading: (sessionId, loading) =>
    set((state) => ({
      messageHistoryLoading: {
        ...state.messageHistoryLoading,
        [sessionId]: loading,
      },
    })),
  setMessages: (sessionId, messages) =>
    set((state) => {
      const newMessages = new Map(state.messages);
      const localMessages = newMessages.get(sessionId) || [];
      const mergedMessages = mergeHistoryWithLocalMessages(messages || [], localMessages);
      newMessages.set(sessionId, mergedMessages);

      // 只持久化后端历史快照；本地 streaming 临时消息由最终消息落库，避免刷新后复活半截回复。
      if (messages && messages.length > 0) {
        sessionHistoryDB.saveMessages(messages, sessionId).catch((err: any) => {
          console.error("[Store] Failed to persist batch messages:", err);
        });
      }

      return { messages: newMessages };
    }),
  addMessage: (message) =>
    set((state) => {
      debugLog(`[Store] addMessage called for message ID: ${message.id}`);
      const newMessages = new Map(state.messages);
      const sessionMessages = [...(newMessages.get(message.sessionId) || [])];

      // 检查消息是否已存在
      const msgIndex = sessionMessages.findIndex((m) => m.id === message.id);
      if (msgIndex > -1) {
        const existingMessage = sessionMessages[msgIndex];
        sessionMessages[msgIndex] = {
          ...existingMessage,
          ...message,
          content: message.content?.trim() ? message.content : existingMessage.content,
          reasoning: message.reasoning?.trim() ? message.reasoning : existingMessage.reasoning,
          toolCalls: message.toolCalls
            ? mergeById(existingMessage.toolCalls, message.toolCalls, "id")
            : existingMessage.toolCalls,
          toolResults: message.toolResults
            ? mergeById(existingMessage.toolResults, message.toolResults, "toolCallId")
            : existingMessage.toolResults,
          isStreaming: false,
        };
      } else {
        const messageWithAttachments = message as Message & { attachments?: unknown[] };
        const hasMessagePayload =
          message.content.trim() ||
          message.reasoning?.trim() ||
          message.toolCalls ||
          message.toolResults ||
          message.files ||
          messageWithAttachments.attachments ||
          message.favorite ||
          message.share ||
          message.quote;
        // Skip pushing completely empty messages (no text, reasoning, tools, attachments, or cards)
        if (!hasMessagePayload) {
          debugLog("[Store] Ignored empty final message from agent.");

          // Clear Agent Status and save Map
          const newStatuses = new Map(state.agentStatuses);
          if (message.senderId) {
            newStatuses.delete(message.senderId);
          }
          return { messages: newMessages, agentStatuses: newStatuses };
        }
        sessionMessages.push(message);
      }

      const updatedMessage = msgIndex > -1 ? sessionMessages[msgIndex] : message;
      newMessages.set(message.sessionId, sessionMessages);

      // 异步保存到 IndexedDB (不阻塞 UI)
      sessionHistoryDB.saveMessage(updatedMessage, updatedMessage.sessionId).catch((err: any) => {
        console.error("[Store] Failed to persist message:", err);
      });

      // 清除 Agent 状态
      const newStatuses = new Map(state.agentStatuses);
      if (message.senderId) {
        newStatuses.delete(message.senderId);
      }

      return { messages: newMessages, agentStatuses: newStatuses };
    }),
  deleteMessage: (sessionId, messageId) =>
    set((state) => {
      const newMessages = new Map(state.messages);
      const sessionMessages = newMessages.get(sessionId);
      if (!sessionMessages) return {};
      const filteredMessages = sessionMessages.filter((m) => m.id !== messageId);
      newMessages.set(sessionId, filteredMessages);

      let runningUpdate = {};
      if (state.sessionRunningStates.has(sessionId)) {
        const hasStreaming = filteredMessages.some((m) => m.isStreaming === true);
        if (!hasStreaming) {
          const nextRunning = new Map(state.sessionRunningStates);
          nextRunning.delete(sessionId);
          runningUpdate = { sessionRunningStates: nextRunning };
        }
      }

      // 从 IndexedDB 移除该消息（keyPath 为 id），避免刷新后复活
      sessionHistoryDB.deleteMessage(messageId).catch((err: any) => {
        console.error("[Store] Failed to delete message from IndexedDB:", err);
      });
      return { messages: newMessages, ...runningUpdate };
    }),
  upsertMessage: (sessionId, messageId, updates, options = {}) =>
    set((state) => {
      const persist = options.persist ?? true;
      const updateUnread = options.updateUnread ?? true;
      const newMessages = new Map(state.messages);
      let sessionMessages = [...(newMessages.get(sessionId) || [])];
      const msgIndex = sessionMessages.findIndex((m) => m.id === messageId);
      const wasStreaming = msgIndex > -1 && sessionMessages[msgIndex].isStreaming === true;

      if (msgIndex > -1) {
        // 更新现有消息
        const existingMsg = sessionMessages[msgIndex];
        const content = typeof updates.content === "string" && updates.content.trim()
          ? updates.content
          : existingMsg.content;
        const reasoning = typeof updates.reasoning === "string" && updates.reasoning.trim()
          ? updates.reasoning
          : existingMsg.reasoning;
        sessionMessages[msgIndex] = {
          ...existingMsg,
          ...updates,
          isUsingTool: updates.isStreaming === false
            ? (updates.isUsingTool ?? false)
            : (updates.isUsingTool ?? existingMsg.isUsingTool),
          toolCalls: updates.toolCalls
            ? mergeById(existingMsg.toolCalls, updates.toolCalls, "id")
            : existingMsg.toolCalls,
          toolResults: updates.toolResults
            ? mergeById(existingMsg.toolResults, updates.toolResults, "toolCallId")
            : existingMsg.toolResults,
          content,
          reasoning,
        };
      } else {
        // 创建新消息
        // Clear any stale streaming / tool-using messages from the same sender
        // whenever a newer messageId arrives, so previous bubbles never stay stuck
        // spinning ("Working for Xs") or keep lingering cursors.
        if (updates.senderId) {
          for (let i = 0; i < sessionMessages.length; i++) {
            const m = sessionMessages[i];
            if ((m.isStreaming || m.isUsingTool) && m.senderId === updates.senderId) {
              sessionMessages[i] = {
                ...m,
                isStreaming: false,
                isUsingTool: false,
              };
            }
          }
        }
        const newMessage: Message = {
          id: messageId,
          sessionId,
          sender: "agent",
          content: updates.content || "",
          timestamp: Date.now(),
          ...updates,
        };
        sessionMessages.push(newMessage);
      }

      newMessages.set(sessionId, sessionMessages);

      // 持久化到 IndexedDB
      const updatedMsg = sessionMessages[msgIndex > -1 ? msgIndex : sessionMessages.length - 1];
      const shouldClearAgentStatus =
        updates.senderId &&
        updates.senderId !== "WebUser" &&
        updates.isStreaming === false;
      const newStatuses = shouldClearAgentStatus ? new Map(state.agentStatuses) : null;
      if (newStatuses) {
        newStatuses.delete(updates.senderId as string);
      }

      // 维护会话运行中状态
      let nextSessionRunningStates: Map<string, SessionRunningState> | null = null;
      if (updates.isStreaming) {
        let previewText = typeof updates.content === "string" ? updates.content : "";
        if (!previewText && typeof updates.reasoning === "string") {
          previewText = updates.reasoning;
        }
        if (!previewText && (updates as any).currentToolName) {
          previewText = (updates as any).currentToolName;
        }
        nextSessionRunningStates = new Map(state.sessionRunningStates);
        nextSessionRunningStates.set(sessionId, {
          status: "generating",
          toolName: (updates as any).currentToolName,
          senderName: updates.senderName,
          previewText,
          timestamp: Date.now(),
        });
      } else if (updates.isStreaming === false) {
        const hasOtherStreaming = sessionMessages.some((m) => m.id !== messageId && m.isStreaming === true);
        if (!hasOtherStreaming && state.sessionRunningStates.has(sessionId)) {
          nextSessionRunningStates = new Map(state.sessionRunningStates);
          nextSessionRunningStates.delete(sessionId);
        }
      }

      const runningUpdate = nextSessionRunningStates ? { sessionRunningStates: nextSessionRunningStates } : {};

      if (persist && updatedMsg) {
        sessionHistoryDB.saveMessage(updatedMsg, sessionId).catch((err: any) => {
          console.error("[Store] Failed to persist upserted message:", err);
        });
      }

      // 搜一搜完成红点：搜索是后端会话驱动的，切走页面也会在后台跑完，不依赖
      // TimelinePage/SearchView 是否还挂载。多 AI 搜索以"总结者的最终结果"为准
      // （否则某个参与 AI 先出结果就误报完成）；单 AI 搜索没有总结者，它自己的
      // 最终结果就是完成信号。不复用 unreadCounts——那套逻辑对 kind=search 会话
      // 是刻意排除的（见 pruneUnreadCounts），避免污染聊天列表的未读数。
      let searchCompletionUpdate: Partial<EdenStore> = {};
      if (
        updatedMsg &&
        updatedMsg.isStreaming !== true &&
        updatedMsg.content &&
        updatedMsg.sender !== "user" &&
        updatedMsg.isUser !== true &&
        updatedMsg.senderId !== "WebUser"
      ) {
        const session = state.sessions.find((s) => s.id === sessionId);
        const searchMeta = (session as any)?.metadata;
        if (searchMeta?.kind === "search") {
          const isCompletion = searchMeta.summarizer_id
            ? updatedMsg.senderId === searchMeta.summarizer_id
            : true;
          if (isCompletion) {
            const ts = Date.now();
            localStorage.setItem("eden_search_last_completed_ts", String(ts));
            searchCompletionUpdate = { searchLastCompletedTs: ts };
          }
        }
      }

      // AI 流式消息会先以 updateUnread: false 写入，再由同一 message id 的
      // 终态帧完成。离开该会话时，终态帧也需要算作一条未读，但只能记一次。
      const isNewFinalMessage = msgIndex === -1 && updates.isStreaming === false;
      const completedStreamingMessage = wasStreaming && updates.isStreaming === false;

      // 非活跃会话收到新的 AI 终态消息时增加未读计数（过滤系统/内部会话）。
      if (
        (isNewFinalMessage || completedStreamingMessage) &&
        updateUnread &&
        sessionId !== state.activeSessionId &&
        !sessionId.startsWith("sess_ml") &&
        updatedMsg &&
        updatedMsg.sender !== "user" &&
        updatedMsg.isUser !== true &&
        updatedMsg.senderId !== "WebUser"
      ) {
        const current = state.unreadCounts[sessionId] || 0;
        const newCounts = { ...state.unreadCounts, [sessionId]: current + 1 };
        localStorage.setItem("eden_unread_counts", JSON.stringify(newCounts));
        return {
          messages: newMessages,
          unreadCounts: newCounts,
          ...(newStatuses ? { agentStatuses: newStatuses } : {}),
          ...runningUpdate,
          ...searchCompletionUpdate,
        };
      }

      return {
        messages: newMessages,
        ...(newStatuses ? { agentStatuses: newStatuses } : {}),
        ...runningUpdate,
        ...searchCompletionUpdate,
      };
    }),

  // Agent 状态
  agentStatuses: new Map(),
  setAgentStatus: (agentId, status) =>
    set((state) => {
      const newStatuses = new Map(state.agentStatuses);
      if (status) {
        newStatuses.set(agentId, status);
      } else {
        newStatuses.delete(agentId);
      }
      return { agentStatuses: newStatuses };
    }),

  // 所有可用 Agents
  agents: getInitialCachedAgents(),
  setAgents: (agents) => {
    set((state) => {
      const { merged, changed } = mergeAgentRoster(state.agents, agents);
      writeBootstrapCache({ agents: merged });
      if (!changed) {
        return state;
      }
      return { agents: merged };
    });
  },
  updateAgentModel: (agentIdOrName, updates) =>
    set((state) => {
      const now = Date.now();
      const updatedAgents = state.agents.map((a) => {
        if (a.id === agentIdOrName || a.name === agentIdOrName) {
          const newModel = updates.model || a.model;
          const newLlmConfig = updates.llm_config !== undefined ? updates.llm_config : a.metadata?.llm_config;
          return {
            ...a,
            model: newModel,
            metadata: {
              ...(a.metadata || {}),
              llm_config: newLlmConfig,
              model: newModel,
              _modelUpdatedAt: now,
            },
          };
        }
        return a;
      });
      writeBootstrapCache({ agents: updatedAgents });
      return { agents: updatedAgents };
    }),
  removeAgent: (agentId) =>
    set((state) => ({
      agents: state.agents.filter((a) => a.id !== agentId),
    })),

  ...createFriendsAndCloudGroupSlice(set, get),
  ...createSkillsAndLlmSlice(set),
  ...createDiscoveryAndMiniProgramsSlice(set),

  // Persistence methods
  loadMessagesFromDB: async (sessionId: string) => {
    try {
      const messages = await sessionHistoryDB.getMessages(sessionId, { limit: 100 });
      if (messages && messages.length > 0) {
        debugLog(
          `[Store] Loaded ${messages.length} messages from IndexedDB for session ${sessionId}`
        );
        set((state) => {
          const newMessages = new Map(state.messages);
          const localMessages = newMessages.get(sessionId) || [];
          newMessages.set(sessionId, mergeHistoryWithLocalMessages(messages, localMessages));
          return { messages: newMessages };
        });
      }
    } catch (err) {
      console.error("[Store] Failed to load messages from IndexedDB:", err);
    }
  },

  clearSessionHistory: async (sessionId: string) => {
    try {
      await sessionHistoryDB.clearHistory(sessionId);
      debugLog(`[Store] Cleared history for session ${sessionId}`);
      set((state) => {
        const newMessages = new Map(state.messages);
        newMessages.set(sessionId, []);
        return { messages: newMessages };
      });
    } catch (err) {
      console.error("[Store] Failed to clear session history:", err);
    }
  },

  clearTenantState: async () => {
    await sessionHistoryDB.clearAll();
    localStorage.removeItem("eden_last_active_session");
    localStorage.removeItem("eden_moments_seen_ts");
    localStorage.removeItem("eden_articles_seen_ts");
    localStorage.removeItem("eden_search_seen_ts");
    localStorage.removeItem("eden_search_last_completed_ts");
    resetBootstrapCache();
    unreadCompletionMessageKeys.clear();
    set({
      connected: false,
      sessions: [],
      activeSessionId: null,
      messages: new Map(),
      messageHistoryLoading: {},
      agentStatuses: new Map(),
      agents: [],
      friends: [],
      friendRequests: [],
      pendingFriendRequestsCount: 0,
      skills: [],
      repos: [],
      interests: [],
      moments: [],
      llmConfigs: [],
      llmHealth: {},
      lastScanResult: null,
      agentA2UIConfigs: new Map(),
      miniPrograms: [],
      activeMiniProgramId: null,
      miniProgramStates: {},
      mpRuntimeStatus: {},
      mpLogs: {},
      articles: [],
      accounts: [],
      subscriptions: [],
      pinnedSessionIds: [],
      unreadCounts: {},
      searchQuery: "",
    });
  },
  updateSessionLastMessage: (sessionId, message) =>
    set((state) => {
      const newSessions = state.sessions.map((s) =>
        s.id === sessionId
          ? {
            ...s,
            lastMessage: {
              content: message.content,
              senderName: message.senderName,
              timestamp: message.timestamp,
            },
            updatedAt: message.timestamp,
          }
          : s
      );
      // 有新消息传入会更新会话的最后活跃时间，可能导致折叠分组的“最新代表”发生变更，重新梳理未读计数
      const prunedCounts = pruneUnreadCounts(newSessions, state.activeSessionId, state.unreadCounts);
      return { sessions: newSessions, unreadCounts: prunedCounts };
    }),
  pinnedSessionIds: (() => {
    try {
      return JSON.parse(localStorage.getItem("eden_pinned_sessions") || "[]");
    } catch {
      return [];
    }
  })(),
  togglePinSession: (sessionId, extraScopeKey) =>
    set((state) => {
      const isPinned =
        state.pinnedSessionIds.includes(sessionId) ||
        (extraScopeKey ? state.pinnedSessionIds.includes(extraScopeKey) : false);
      const toRemove = new Set([sessionId, extraScopeKey].filter(Boolean));
      const newPinned = isPinned
        ? state.pinnedSessionIds.filter((id) => !toRemove.has(id))
        : [
          ...state.pinnedSessionIds,
          sessionId,
          ...(extraScopeKey && extraScopeKey !== sessionId ? [extraScopeKey] : []),
        ];
      localStorage.setItem("eden_pinned_sessions", JSON.stringify(newPinned));
      return { pinnedSessionIds: newPinned };
    }),
  unreadCounts: (() => {
    try {
      return JSON.parse(localStorage.getItem("eden_unread_counts") || "{}");
    } catch {
      return {};
    }
  })(),
  markAssistantCompletionUnread: (sessionId, messageId, message) =>
    set((state) => {
      if (
        sessionId === state.activeSessionId ||
        sessionId.startsWith("sess_ml") ||
        message.sender === "user" ||
        message.isUser === true ||
        message.senderId === "WebUser"
      ) {
        return {};
      }

      const targetSession = state.sessions.find((s) => s.id === sessionId);
      if (
        (targetSession as any)?.metadata?.is_task_session ||
        (targetSession as any)?.metadata?.parent_session_id
      ) {
        return {};
      }

      const completionKey = `${sessionId}:${messageId}`;
      if (unreadCompletionMessageKeys.has(completionKey)) {
        return {};
      }
      unreadCompletionMessageKeys.add(completionKey);

      const current = state.unreadCounts[sessionId] || 0;
      const unreadCounts = { ...state.unreadCounts, [sessionId]: current + 1 };
      localStorage.setItem("eden_unread_counts", JSON.stringify(unreadCounts));
      return { unreadCounts };
    }),
  setUnreadCount: (sessionId, count) =>
    set((state) => {
      const targetSession = state.sessions.find((s) => s.id === sessionId);
      if (
        (targetSession as any)?.metadata?.is_task_session ||
        (targetSession as any)?.metadata?.parent_session_id
      ) {
        return {};
      }
      const newCounts = { ...state.unreadCounts, [sessionId]: count };
      localStorage.setItem("eden_unread_counts", JSON.stringify(newCounts));
      return { unreadCounts: newCounts };
    }),
  incrementUnreadCount: (sessionId) =>
    set((state) => {
      const targetSession = state.sessions.find((s) => s.id === sessionId);
      if (
        (targetSession as any)?.metadata?.is_task_session ||
        (targetSession as any)?.metadata?.parent_session_id
      ) {
        return {};
      }
      const current = state.unreadCounts[sessionId] || 0;
      const newCounts = { ...state.unreadCounts, [sessionId]: current + 1 };
      localStorage.setItem("eden_unread_counts", JSON.stringify(newCounts));
      return { unreadCounts: newCounts };
    }),
  clearUnreadCount: (sessionId) =>
    set((state) => {
      const newCounts = { ...state.unreadCounts, [sessionId]: 0 };
      localStorage.setItem("eden_unread_counts", JSON.stringify(newCounts));
      return { unreadCounts: newCounts };
    }),
}));
