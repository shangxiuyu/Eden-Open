import type {
  Skill,
  Moment,
} from "@shared/types";
import { wsClient } from "~/utils/WebSocketClient";
import { friendsAPI, groupsAPI } from "~/services/api";
import { useAuthStore } from "../authStore";
import { resolveUserAvatarUrl } from "~/constants/userAvatar";
import { checkAndDispatchBackgroundGroupAgents } from "~/utils/groupAgentDispatcher";
import {
  normalizeFriendItem,
  normalizeFriendRequestItem,
} from "~/utils/friendUtils";
import {
  debugLog,
  buildCloudGroupSession,
} from "../helpers/storeHelpers";

export function createFriendsAndCloudGroupSlice(set: any, get: any) {
  return {
    friends: [],
    setFriends: (friends: any[]) => set({ friends }),
    friendRequests: [],
    setFriendRequests: (friendRequests: any[]) => set({ friendRequests }),
    pendingFriendRequestsCount: 0,
    setPendingFriendRequestsCount: (pendingFriendRequestsCount: number) => set({ pendingFriendRequestsCount }),
    fetchFriends: async () => {
      try {
        const friends = await friendsAPI.fetchFriends();
        const normalizedFriends = (friends || []).map(normalizeFriendItem);
        set({ friends: normalizedFriends });
      } catch (err) {
        debugLog("[fetchFriends] error:", err);
      }
    },
    fetchFriendRequests: async () => {
      try {
        const res = await friendsAPI.fetchRequests();
        const normalizedRequests = (res.requests || []).map(normalizeFriendRequestItem);
        set({ friendRequests: normalizedRequests, pendingFriendRequestsCount: res.pendingCount });
      } catch (err) {
        debugLog("[fetchFriendRequests] error:", err);
      }
    },
    fetchPendingFriendRequestsCount: async () => {
      try {
        const count = await friendsAPI.fetchPendingCount();
        set({ pendingFriendRequestsCount: count });
      } catch (err) {
        debugLog("[fetchPendingFriendRequestsCount] error:", err);
      }
    },
    startFriendChat: async (friendId: string) => {
      try {
        const res = await friendsAPI.startChat(friendId);
        if (res?.sessionId) {
          const sessionId = res.sessionId;
          const state = get();
          const authUser = (useAuthStore as any)?.getState?.()?.user;
          const currentUserId = authUser?.id || "";
          const targetFriendUserId = res.friendUserId || friendId;
          const sessionName = res.name || "好友";
          const resolvedAvatar = resolveUserAvatarUrl(res.avatar) || res.avatar || null;
          const existing = state.sessions.find((s: any) => s.id === sessionId);
          if (!existing) {
            const friendSession = {
              id: sessionId,
              name: sessionName,
              topic: sessionName,
              type: "direct_friend",
              tenant_id: targetFriendUserId,
              avatar: resolvedAvatar,
              metadata: {
                type: "direct_friend",
                kind: "friend_chat",
                is_friend_chat: true,
                channel: "friend_dm",
                friendUserId: targetFriendUserId,
                friend_user_id: targetFriendUserId,
                participants: [currentUserId, targetFriendUserId].filter(Boolean),
                participantNames: {
                  [currentUserId]: authUser?.displayName || "我",
                  [targetFriendUserId]: sessionName,
                },
                participantAvatars: {
                  [currentUserId]: authUser?.avatar || null,
                  [targetFriendUserId]: resolvedAvatar,
                },
              },
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            };
            state.addSession(friendSession as any);
          } else {
            state.setSessions(
              state.sessions.map((s: any) =>
                s.id === sessionId
                  ? {
                    ...s,
                    name: sessionName || s.name,
                    type: "direct_friend",
                    tenant_id: targetFriendUserId || s.tenant_id,
                    avatar: resolvedAvatar || s.avatar,
                    metadata: {
                      ...(s.metadata || {}),
                      type: "direct_friend",
                      kind: "friend_chat",
                      is_friend_chat: true,
                      channel: "friend_dm",
                      friendUserId: targetFriendUserId,
                      friend_user_id: targetFriendUserId,
                    },
                  }
                  : s
              )
            );
          }
          wsClient.getSessionList();
          get().setActiveSessionId(sessionId);
          return sessionId;
        }
        return null;
      } catch (err) {
        console.error("[startFriendChat] error:", err);
        return null;
      }
    },

    syncCloudGroups: async (): Promise<"ok_push" | "ok_poll" | "unauthenticated" | "token_expired" | "error"> => {
      try {
        const result = await (groupsAPI as any).fetchGroupsWithStatus();
        if (result.status !== "ok" || !Array.isArray(result.groups)) {
          if (result.status === "auth_required") {
            return result.reason === "token_expired" || result.reason === "http_401"
              ? "token_expired"
              : "unauthenticated";
          }
          return "error";
        }
        const groups = result.groups;
        const pushActive = Boolean(result.pushActive);

        const currentSessions = get().sessions || [];
        const sessionMap = new Map(currentSessions.map((s: any) => [s.id, s]));
        const cloudGroupIdSet = new Set(groups.map((g: any) => g.id));
        const activeId = get().activeSessionId;
        const activeSession = activeId ? (sessionMap.get(activeId) as any) : null;
        const friendsList = get().friends || [];
        const activeFriendId =
          activeSession?.metadata?.friendUserId ||
          activeSession?.metadata?.friend_user_id ||
          activeSession?.tenant_id;
        const isActiveFriendStillInList = Boolean(
          activeId?.startsWith("friend_dm_") &&
          activeFriendId &&
          friendsList.some(
            (f: any) =>
              f.id === activeFriendId ||
              f.friend_id === activeFriendId ||
              f.friendUserId === activeFriendId
          )
        );
        const isActiveJustUpdated = Boolean(
          activeId?.startsWith("friend_dm_") &&
          activeSession?.updated_at &&
          Date.now() - Date.parse(activeSession.updated_at) < 15000
        );
        const skipPruneEmptyCloud =
          groups.length === 0 &&
          Boolean(activeId?.startsWith("friend_dm_")) &&
          (isActiveFriendStillInList || (friendsList.length === 0 && isActiveJustUpdated));

        let hasChanges = false;
        const updatedSessions = skipPruneEmptyCloud
          ? [...currentSessions]
          : currentSessions.filter((s: any) => {
            const isManagedCloudDm = s.id?.startsWith("friend_dm_");
            if (isManagedCloudDm && !cloudGroupIdSet.has(s.id)) {
              hasChanges = true;
              return false;
            }
            return true;
          });

        const currentUserId = (useAuthStore as any)?.getState()?.user?.id;

        for (const g of groups) {
          const existing = sessionMap.get(g.id) as any;
          const { sessionObj, shouldUpdate } = buildCloudGroupSession(g, existing, currentUserId);

          if (!existing) {
            updatedSessions.unshift(sessionObj);
            hasChanges = true;
          } else if (shouldUpdate) {
            const idx = updatedSessions.findIndex((s: any) => s.id === g.id);
            if (idx !== -1) {
              updatedSessions[idx] = {
                ...existing,
                ...sessionObj,
                metadata: { ...existing.metadata, ...sessionObj.metadata },
              };
              hasChanges = true;
            }
          }

          // 同步未读消息计数
          const activeId = get().activeSessionId;
          if (activeId === g.id) {
            if (typeof g.unreadCount === "number" && g.unreadCount > 0) {
              (groupsAPI as any).markAsRead(g.id).catch(() => { });
            }
            if ((get().unreadCounts[g.id] || 0) > 0) {
              get().clearUnreadCount(g.id);
            }
          } else if (typeof g.unreadCount === "number") {
            const currentCount = get().unreadCounts[g.id] || 0;
            if (currentCount !== g.unreadCount) {
              get().setUnreadCount(g.id, g.unreadCount);
            }
          }
        }

        if (hasChanges) {
          set({ sessions: updatedSessions });
          const currentActiveId = get().activeSessionId;
          if (
            !skipPruneEmptyCloud &&
            currentActiveId?.startsWith("friend_dm_") &&
            !cloudGroupIdSet.has(currentActiveId)
          ) {
            get().setActiveSessionId(updatedSessions[0]?.id || null);
          }
        }

        // 后台检查群聊是否有提及当前用户本地 AI 的新消息，若有则自动触发回复（好友不点开页面也能回复）
        checkAndDispatchBackgroundGroupAgents(groups).catch((err) => {
          console.debug("[useEdenStore] checkAndDispatchBackgroundGroupAgents error:", err);
        });
        if (typeof window !== "undefined") {
          window.dispatchEvent(
            new CustomEvent("eden:cloud-groups-synced", { detail: { pushActive } })
          );
        }
        return pushActive ? "ok_push" : "ok_poll";
      } catch (err) {
        console.debug("[useEdenStore] syncCloudGroups error:", err);
        return "error";
      }
    },
  };
}

export function createSkillsAndLlmSlice(set: any) {
  return {
    // Skills
    skills: [] as Skill[],
    setSkills: (skills: Skill[]) => set({ skills }),

    // Repos
    repos: [],
    setRepos: (repos: any[]) => set({ repos }),
    skillPath: null as string | null,
    setSkillPath: (skillPath: string | null) => set({ skillPath }),

    // Actions
    createGroupChat: (agentIds: string[], name: string) => {
      wsClient.send({
        type: "create_session",
        data: {
          type: "group",
          agentIds,
          name,
        },
      });
    },

    discoverSkills: () => {
      wsClient.discoverSkills();
    },

    initSkills: () => {
      wsClient.initSkills();
    },

    discoverRepos: () => {
      wsClient.discoverRepos();
    },

    selectRepo: (repoPath: string) => {
      wsClient.selectRepo(repoPath);
    },
    toggleSkill: (skillPath: string) => {
      set((state: any) => ({
        skills: state.skills.map((skill: Skill) =>
          skill.path === skillPath ? { ...skill, enabled: !skill.enabled } : skill
        ),
      }));
      wsClient.toggleSkill(skillPath);
    },
    updateSkillParams: (skillPath: string, params: any) => {
      wsClient.updateSkillParams(skillPath, params);
    },
    updateAgentSkills: (agentId: string, skills: string[]) => {
      wsClient.updateAgentSkills(agentId, skills);
    },

    // LLM Configs
    llmConfigs: [],
    setLlmConfigs: (llmConfigs: any[]) => set({ llmConfigs }),
    getLlmConfigs: () => {
      wsClient.getLlmConfigs();
    },
    updateLlmConfig: (id: string, updates: any) => {
      wsClient.updateLlmConfig(id, updates);
    },
    addLlmConfig: (config: any) => {
      wsClient.addLlmConfig(config);
    },
    deleteLlmConfig: (id: string) => {
      wsClient.deleteLlmConfig(id);
    },
    llmHealth: {},
    setLlmHealth: (health: any) =>
      set((state: any) => ({ llmHealth: { ...state.llmHealth, ...health } })),
    lastScanResult: null,
    setLastScanResult: (r: any) => set({ lastScanResult: r }),
    scanLocalModels: (sources?: string[]) => {
      wsClient.scanLocalModels(sources);
    },
    probeLlmConfigs: (ids?: string[]) => {
      wsClient.probeLlmConfigs(ids);
    },
  };
}

export function createDiscoveryAndMiniProgramsSlice(set: any) {
  return {
    // Discovery
    interests: [],
    setInterests: (interests: any[]) => set({ interests }),
    moments: [] as Moment[],
    setMoments: (moments: Moment[]) => set({ moments }),
    addMoment: (moment: Moment) => set((state: any) => ({ moments: [moment, ...state.moments] })),
    deleteMoment: (momentId: string) =>
      set((state: any) => ({
        moments: state.moments.filter((m: Moment) => m.id !== momentId),
      })),
    reconcileMoment: (moment: Moment) =>
      set((state: any) => {
        const pendingIndex = moment.clientRequestId
          ? state.moments.findIndex((item: Moment) => item.clientRequestId === moment.clientRequestId)
          : -1;
        if (pendingIndex >= 0) {
          const moments = [...state.moments];
          moments[pendingIndex] = moment;
          return { moments };
        }
        if (state.moments.some((item: Moment) => item.id === moment.id)) {
          return {
            moments: state.moments.map((item: Moment) =>
              item.id === moment.id ? { ...item, ...moment } : item
            ),
          };
        }
        return { moments: [moment, ...state.moments] };
      }),
    updateMoment: (moment: Moment) =>
      set((state: any) => ({
        moments: state.moments.map((m: Moment) =>
          m.id === moment.id
            ? {
              ...m,
              ...moment,
              isLiked: moment.isLiked ?? m.isLiked,
              clientRequestId: moment.clientRequestId ?? m.clientRequestId,
            }
            : m
        ),
      })),

    // A2UI Configs
    agentA2UIConfigs: new Map(),
    setAgentA2UIConfig: (agentId: string, message: any) =>
      set((state: any) => {
        const newConfigs = new Map(state.agentA2UIConfigs);

        if (message.beginRendering) {
          newConfigs.set(agentId, message);
        } else if (message.surfaceUpdate) {
          const existing = newConfigs.get(agentId) || { surfaceUpdate: { components: [] } };
          newConfigs.set(agentId, {
            ...existing,
            surfaceUpdate: {
              components: message.surfaceUpdate.components,
            },
          });
        } else if (message.dataModelUpdate) {
          const existing = newConfigs.get(agentId);
          if (existing) {
            newConfigs.set(agentId, {
              ...existing,
              dataModelUpdate: message.dataModelUpdate,
            });
          }
        } else if (message.deleteSurface) {
          newConfigs.delete(agentId);
        }

        return { agentA2UIConfigs: newConfigs };
      }),

    // Mini Programs
    miniPrograms: [],
    setMiniPrograms: (miniPrograms: any[]) =>
      set((s: any) => {
        const nextRuntime = { ...(s.mpRuntimeStatus || {}) };
        for (const app of miniPrograms || []) {
          if (app?.id && app?.runtime) {
            nextRuntime[app.id] = app.runtime;
          }
        }
        return { miniPrograms, mpRuntimeStatus: nextRuntime };
      }),
    activeMiniProgramId: null as string | null,
    setActiveMiniProgramId: (activeMiniProgramId: string | null) => set({ activeMiniProgramId }),
    miniProgramStates: {},
    setMiniProgramState: (appId: string, state: any) =>
      set((s: any) => ({
        miniProgramStates: { ...s.miniProgramStates, [appId]: state },
      })),
    mpRuntimeStatus: {},
    setMpRuntimeStatus: (appId: string, status: any) =>
      set((s: any) => ({
        mpRuntimeStatus: { ...s.mpRuntimeStatus, [appId]: status },
      })),
    mpLogs: {},
    setMpLogs: (appId: string, logs: string[]) =>
      set((s: any) => ({ mpLogs: { ...s.mpLogs, [appId]: logs } })),

    // Official Accounts (Articles)
    articles: [],
    setArticles: (articles: any[]) => set({ articles }),
    accounts: [],
    setAccounts: (accounts: any[]) => set({ accounts }),
    momentsSeenTs: Number(localStorage.getItem("eden_moments_seen_ts")) || Date.now(),
    articlesSeenTs: Number(localStorage.getItem("eden_articles_seen_ts")) || Date.now(),
    markMomentsSeen: () => {
      const ts = Date.now();
      localStorage.setItem("eden_moments_seen_ts", String(ts));
      set({ momentsSeenTs: ts });
    },
    markArticlesSeen: () => {
      const ts = Date.now();
      localStorage.setItem("eden_articles_seen_ts", String(ts));
      set({ articlesSeenTs: ts });
    },
    searchSeenTs: Number(localStorage.getItem("eden_search_seen_ts")) || Date.now(),
    searchLastCompletedTs: Number(localStorage.getItem("eden_search_last_completed_ts")) || 0,
    markSearchSeen: () => {
      const ts = Date.now();
      localStorage.setItem("eden_search_seen_ts", String(ts));
      set({ searchSeenTs: ts });
    },
    subscriptions: [],
    setSubscriptions: (subscriptions: string[]) => set({ subscriptions }),

    // 搜索与覆盖面板
    searchQuery: "",
    setSearchQuery: (searchQuery: string) => set({ searchQuery }),
    discoverSubpageOpen: false,
    setDiscoverSubpageOpen: (discoverSubpageOpen: boolean) => set({ discoverSubpageOpen }),
    chatDetailsOverlayOpen: false,
    setChatDetailsOverlayOpen: (chatDetailsOverlayOpen: boolean) => set({ chatDetailsOverlayOpen }),
  };
}

