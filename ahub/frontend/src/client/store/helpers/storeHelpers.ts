/**
 * Helper utilities for Eden Zustand store:
 * - Bootstrap localStorage caching with debounce
 * - Agent address normalization & model-update protection window
 * - Message history deduplication & tool-call merging
 * - Session unread count pruning & cloud group reconciliation
 */

import type { Session, Message, AgentDefinition } from "@shared/types";
import { getDefaultUserAvatar, resolveUserAvatarUrl } from "~/constants/userAvatar";

export const DEBUG_AHUB_FRONTEND =
  import.meta.env.DEV && typeof localStorage !== "undefined" && localStorage.getItem("ahub_debug_frontend") === "1";

export const debugLog = (...args: any[]) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

export const BOOTSTRAP_CACHE_KEY = "eden_bootstrap_cache_v1";
const BOOTSTRAP_CACHE_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

export type BootstrapCache = {
  savedAt: number;
  sessions: Session[];
  agents: AgentDefinition[];
};

const BUILTIN_AGENT_ID_ADDRESSES: Record<string, string> = {
  "claude-code-id": "claude-code@eden.ai",
  "her-id": "her@eden.ai",
  "opencode-id": "opencode@eden.ai",
  "hermes-id": "hermes@eden.ai",
  "workbuddy-id": "workbuddy@eden.ai",
  "codex-id": "codex@eden.ai",
  "alice-id": "alice@eden.ai",
  "antigravity-id": "antigravity@eden.ai",
  "kratos-id": "kratos@eden.ai",
  "gemini-cli-id": "gemini@eden.ai",
  "web-claude-id": "claude@eden.ai",
  "web-qwen-id": "qwen@eden.ai",
  "gpt-researcher-agent-id": "gpt-researcher@eden.ai",
};

export function normalizeAgentAddress(agent: AgentDefinition): AgentDefinition {
  const metadata = ((agent as any).metadata || {}) as Record<string, any>;
  const address = metadata.address || BUILTIN_AGENT_ID_ADDRESSES[agent.id] || agent.id;
  return {
    ...agent,
    displayId: address,
    metadata: {
      ...metadata,
      address,
    },
  } as AgentDefinition;
}

export function readBootstrapCache(): BootstrapCache {
  if (typeof localStorage === "undefined") {
    return { savedAt: 0, sessions: [], agents: [] };
  }
  try {
    const parsed = JSON.parse(localStorage.getItem(BOOTSTRAP_CACHE_KEY) || "null");
    if (!parsed || typeof parsed !== "object") {
      return { savedAt: 0, sessions: [], agents: [] };
    }
    const savedAt = Number(parsed.savedAt) || 0;
    if (!savedAt || Date.now() - savedAt > BOOTSTRAP_CACHE_MAX_AGE_MS) {
      localStorage.removeItem(BOOTSTRAP_CACHE_KEY);
      return { savedAt: 0, sessions: [], agents: [] };
    }
    return {
      savedAt,
      sessions: Array.isArray(parsed.sessions) ? parsed.sessions : [],
      agents: Array.isArray(parsed.agents) ? parsed.agents : [],
    };
  } catch {
    localStorage.removeItem(BOOTSTRAP_CACHE_KEY);
    return { savedAt: 0, sessions: [], agents: [] };
  }
}

const initialBootstrapCache = readBootstrapCache();
let cachedSessions: Session[] = initialBootstrapCache.sessions;
let cachedAgents: AgentDefinition[] = initialBootstrapCache.agents.map(normalizeAgentAddress);
let bootstrapCacheDebounceTimer: any = null;

export function getInitialCachedSessions(): Session[] {
  return cachedSessions;
}

export function getInitialCachedAgents(): AgentDefinition[] {
  return cachedAgents;
}

export function resetBootstrapCache(): void {
  if (bootstrapCacheDebounceTimer) {
    clearTimeout(bootstrapCacheDebounceTimer);
    bootstrapCacheDebounceTimer = null;
  }
  if (typeof localStorage !== "undefined") {
    localStorage.removeItem(BOOTSTRAP_CACHE_KEY);
  }
  cachedSessions = [];
  cachedAgents = [];
}

export function flushBootstrapCache(): void {
  if (typeof localStorage === "undefined") return;
  try {
    localStorage.setItem(
      BOOTSTRAP_CACHE_KEY,
      JSON.stringify({
        savedAt: Date.now(),
        sessions: cachedSessions,
        agents: cachedAgents,
      })
    );
  } catch (error) {
    console.warn("[Store] Failed to persist bootstrap cache:", error);
  }
}

export function writeBootstrapCache(
  updates: Partial<Pick<BootstrapCache, "sessions" | "agents">>,
  immediate = false
): void {
  if (typeof localStorage === "undefined") return;
  cachedSessions = (updates.sessions ?? cachedSessions).filter(
    (session) => session.metadata?.localPendingSession !== true
  );
  cachedAgents = updates.agents ? updates.agents.map(normalizeAgentAddress) : cachedAgents;

  if (immediate) {
    if (bootstrapCacheDebounceTimer) {
      clearTimeout(bootstrapCacheDebounceTimer);
      bootstrapCacheDebounceTimer = null;
    }
    flushBootstrapCache();
    return;
  }

  if (bootstrapCacheDebounceTimer) {
    clearTimeout(bootstrapCacheDebounceTimer);
  }
  bootstrapCacheDebounceTimer = setTimeout(() => {
    bootstrapCacheDebounceTimer = null;
    flushBootstrapCache();
  }, 600);
}

if (typeof window !== "undefined") {
  window.addEventListener("beforeunload", () => {
    if (bootstrapCacheDebounceTimer) {
      clearTimeout(bootstrapCacheDebounceTimer);
      flushBootstrapCache();
    }
  });
}

/**
 * Merge two arrays of items keyed by `key`, deduplicating by that key.
 * Existing entries are updated in place (later wins); new ones are appended.
 */
export function mergeById<T extends Record<string, any>>(
  existing: T[] | undefined,
  incoming: T[],
  key: string
): T[] {
  const merged = [...(existing || [])];
  for (const item of incoming) {
    const id = item?.[key];
    const idx = id != null ? merged.findIndex((m) => m?.[key] === id) : -1;
    if (idx > -1) {
      merged[idx] = { ...merged[idx], ...item };
    } else {
      merged.push(item);
    }
  }
  return merged;
}

export function mergeHistoryWithLocalMessages(
  historyMessages: Message[],
  localMessages: Message[]
): Message[] {
  const localById = new Map(localMessages.map((message) => [message.id, message]));
  const mergedById = new Map<string, Message>();
  let latestHistoryTimestamp = 0;

  for (const historyMessage of historyMessages) {
    latestHistoryTimestamp = Math.max(latestHistoryTimestamp, historyMessage.timestamp || 0);
    const localMessage = localById.get(historyMessage.id);
    if (!localMessage) {
      mergedById.set(historyMessage.id, historyMessage);
      continue;
    }

    mergedById.set(historyMessage.id, {
      ...localMessage,
      ...historyMessage,
      toolCalls: historyMessage.toolCalls
        ? mergeById(localMessage.toolCalls, historyMessage.toolCalls, "id")
        : localMessage.toolCalls,
      toolResults: historyMessage.toolResults
        ? mergeById(localMessage.toolResults, historyMessage.toolResults, "toolCallId")
        : localMessage.toolResults,
      content: historyMessage.content?.trim() ? historyMessage.content : localMessage.content,
      reasoning: historyMessage.reasoning?.trim() ? historyMessage.reasoning : localMessage.reasoning,
    });
  }

  for (const localMessage of localMessages) {
    if (mergedById.has(localMessage.id)) continue;

    // 关键去重：如果本地临时乐观消息与云端已落库历史消息的内容相同且时间在15秒内，直接视为已同步，丢弃临时副本
    const alreadyExistsInHistory = historyMessages.some(
      (hm) =>
        hm.content === localMessage.content &&
        Math.abs((hm.timestamp || 0) - (localMessage.timestamp || 0)) < 15000
    );
    if (alreadyExistsInHistory) continue;

    const isLocalOnlyStreaming = localMessage.isStreaming === true;
    const isNewerThanHistory =
      historyMessages.length > 0 && (localMessage.timestamp || 0) > latestHistoryTimestamp;

    if (isLocalOnlyStreaming || isNewerThanHistory) {
      mergedById.set(localMessage.id, localMessage);
    }
  }

  return Array.from(mergedById.values()).sort(
    (a, b) => (a.timestamp || 0) - (b.timestamp || 0)
  );
}

/**
 * Keep unread state per real conversation branch.
 */
export function pruneUnreadCounts(
  sessions: Session[],
  activeSessionId: string | null,
  unreadCounts: Record<string, number>
): Record<string, number> {
  const visibleSessionIds = new Set(
    sessions
      .filter((session) => !session.id.startsWith("sess_ml") && (session as any).metadata?.kind !== "search")
      .map((session) => session.id)
  );

  let changed = false;
  for (const key of Object.keys(unreadCounts)) {
    if (!visibleSessionIds.has(key)) {
      changed = true;
      break;
    }
  }

  if (!changed) {
    return unreadCounts;
  }

  const prunedCounts = { ...unreadCounts };
  for (const key of Object.keys(prunedCounts)) {
    if (!visibleSessionIds.has(key)) {
      delete prunedCounts[key];
    }
  }

  debugLog("[pruneUnreadCounts] Diagnostic:", {
    sessions: sessions.map((s) => ({ id: s.id, name: s.name, updatedAt: s.updatedAt })),
    activeSessionId,
    originalUnreadCounts: unreadCounts,
    visibleSessionIds: Array.from(visibleSessionIds),
    prunedCounts,
    changed,
  });

  if (typeof localStorage !== "undefined") {
    localStorage.setItem("eden_unread_counts", JSON.stringify(prunedCounts));
  }
  return prunedCounts;
}

/**
 * Merge incoming agent list with existing store agents while protecting
 * recent manual model switches (15s protection window).
 */
export function mergeAgentRoster(
  existingAgents: AgentDefinition[],
  incomingAgents: AgentDefinition[]
): { merged: AgentDefinition[]; changed: boolean } {
  const normalized = incomingAgents.map(normalizeAgentAddress);
  const existingMap = new Map(existingAgents.map((a) => [a.id, a]));
  existingAgents.forEach((a) => {
    if (a.name) existingMap.set(a.name, a);
  });

  const merged = normalized.map((incoming) => {
    const existing = existingMap.get(incoming.id) || existingMap.get(incoming.name);
    if (!existing) return incoming;

    const isRecentlyModelUpdated =
      existing.metadata?._modelUpdatedAt &&
      Date.now() - Number(existing.metadata._modelUpdatedAt) < 15000;

    const effectiveModel = isRecentlyModelUpdated
      ? existing.model || existing.metadata?.model || incoming.model
      : incoming.model ?? undefined;

    const effectiveLlmConfig = isRecentlyModelUpdated
      ? existing.metadata?.llm_config || incoming.metadata?.llm_config
      : incoming.metadata?.llm_config;

    const effectiveModelInMeta = isRecentlyModelUpdated
      ? existing.metadata?.model || incoming.metadata?.model || effectiveModel
      : incoming.metadata?.model;

    const baseExistingMeta: Record<string, any> = { ...(existing.metadata || {}) };
    if (!isRecentlyModelUpdated) {
      delete baseExistingMeta.model;
      delete baseExistingMeta.llm_config;
    }

    return {
      ...existing,
      ...incoming,
      model: effectiveModel,
      avatar: incoming.avatar || existing.avatar,
      description: incoming.description || existing.description,
      capabilities: incoming.capabilities?.length ? incoming.capabilities : existing.capabilities,
      category: incoming.category || existing.category,
      metadata: {
        ...baseExistingMeta,
        ...(incoming.metadata || {}),
        ...(isRecentlyModelUpdated
          ? {
              llm_config: effectiveLlmConfig,
              model: effectiveModelInMeta,
              _modelUpdatedAt: existing.metadata._modelUpdatedAt,
            }
          : {}),
      },
    };
  });

  const unchanged =
    existingAgents.length === merged.length &&
    existingAgents.every((a, i) => {
      const b = merged[i];
      return (
        a.id === b.id &&
        (a as any).status === (b as any).status &&
        a.name === b.name &&
        a.description === b.description &&
        a.category === b.category &&
        a.avatar === b.avatar &&
        a.model === b.model &&
        JSON.stringify(a.metadata) === JSON.stringify(b.metadata)
      );
    });

  return { merged, changed: !unchanged };
}

export function buildCloudGroupSession(
  g: any,
  existing: Session | undefined,
  currentUserId: string | undefined
): { sessionObj: Session; shouldUpdate: boolean } {
  const isFriendDm = g.id.startsWith("friend_dm_") || g.type === "friend_dm";
  const sessionAvatar =
    resolveUserAvatarUrl(g.avatar) || (isFriendDm ? getDefaultUserAvatar(g.friendUserId || g.id) : "");
  const rawAgentList = g.agents || [];
  const userList = g.users || [];
  const normalizedAgentList = rawAgentList.map((ag: any) => {
    const effectiveOwner = ag.ownerUserId || g.ownerUserId;
    return {
      ...ag,
      id: ag.agentId || ag.id,
      agentId: ag.agentId || ag.id,
      ownerUserId: effectiveOwner,
      isMine:
        ag.isMine !== undefined
          ? Boolean(ag.isMine)
          : effectiveOwner
          ? effectiveOwner === currentUserId
          : false,
    };
  });
  const agentIds = normalizedAgentList.map((a: any) => a.agentId || a.id).filter(Boolean);
  const userIds = userList.map((u: any) => u.userId || u.id).filter(Boolean);
  const allMemberIds = [...new Set([...userIds, ...agentIds])];
  const memberCount = userList.length + agentIds.length;

  const sessionObj: Session = {
    id: g.id,
    name: g.name || (isFriendDm ? "好友对话" : "群聊"),
    type: (isFriendDm ? "direct_friend" : "group") as any,
    ...(isFriendDm || (existing as any)?.tenant_id
      ? { tenant_id: isFriendDm ? (g.friendUserId || (existing as any)?.tenant_id) : (existing as any)?.tenant_id }
      : {}),
    avatar: sessionAvatar,
    memberIds: allMemberIds.length > 0 ? allMemberIds : (existing as any)?.memberIds || [],
    memberCount: memberCount > 0 ? memberCount : (existing as any)?.memberCount || allMemberIds.length,
    createdAt: g.createdAt ? g.createdAt * 1000 : Date.now(),
    updatedAt: g.updatedAt ? g.updatedAt * 1000 : Date.now(),
    lastMessage: g.lastMessage
      ? ({
          content: g.lastMessage.content,
          timestamp: g.lastMessage.timestamp,
          senderName: g.lastMessage.senderName,
        } as any)
      : existing?.lastMessage,
    metadata: {
      ...(existing?.metadata || {}),
      type: isFriendDm ? "direct_friend" : "group",
      kind: isFriendDm ? "friend_chat" : (existing?.metadata as any)?.kind,
      is_friend_chat: isFriendDm,
      channel: isFriendDm ? "friend_dm" : "group",
      group_id: g.id,
      friendUserId: g.friendUserId,
      friend_user_id: g.friendUserId,
      ownerUserId: g.ownerUserId || (existing?.metadata as any)?.ownerUserId,
      owner_user_id: g.ownerUserId || (existing?.metadata as any)?.owner_user_id,
      isOwner: g.isOwner,
      users: userList.length > 0 ? userList : (existing?.metadata as any)?.users || [],
      agents: normalizedAgentList.length > 0 ? normalizedAgentList : (existing?.metadata as any)?.agents || [],
      isHybrid: (userList.length > 0 && agentIds.length > 0) || (existing?.metadata as any)?.isHybrid,
    } as any,
  };

  if (!existing) {
    return { sessionObj, shouldUpdate: true };
  }

  const newMsg = g.lastMessage?.content;
  const oldMsg = existing.lastMessage?.content;
  const existingUsers: any[] = (existing?.metadata as any)?.users || [];
  const existingAgents: any[] = (existing?.metadata as any)?.agents || [];
  const userCountChanged = existingUsers.length !== userList.length;
  const agentSig = (list: any[]) =>
    list.map((a: any) => `${a.agentId || a.id}:${a.isMine ?? ""}:${a.ownerUserId ?? ""}`).join("|");
  const agentsChanged = agentSig(existingAgents) !== agentSig(normalizedAgentList);
  const shouldUpdate = Boolean(
    existing.name !== sessionObj.name || (newMsg && newMsg !== oldMsg) || userCountChanged || agentsChanged
  );
  return { sessionObj, shouldUpdate };
}

