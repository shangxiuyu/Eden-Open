import { create } from "zustand";
import { useExtensionStore } from "./extensionStore";
import { useEdenStore } from "./useEdenStore";
import { getRoomScopeKey, isSystemPlaceholderMemo } from "../utils/roomExtensionScope";

export interface MemoRecord {
  sessionId: string;
  memoId: string;
  name: string;
  contentType: "text/markdown" | "application/json" | string;
  content: string;
  version: number;
  updatedAt: number;
  updatedBy: string;
  metadata?: Record<string, any>;
}

interface MemoStoreState {
  // 会话插件树: { [sessionId]: { [memoId]: MemoRecord } }
  memos: Record<string, Record<string, MemoRecord>>;
  loadingSession: Record<string, boolean>;

  fetchMemos: (sessionId: string) => Promise<MemoRecord[]>;
  getMemo: (sessionId: string, memoId: string) => MemoRecord | undefined;
  saveMemoToServer: (
    sessionId: string,
    memoId: string,
    content: string,
    name?: string,
    contentType?: string,
    mode?: "overwrite" | "append" | "patch"
  ) => Promise<MemoRecord | null>;
  handleMemoUpdatedEvent: (payload: any) => void;
}

/**
 * 只要插件存在实质内容（非空、非系统占位提示），自动为当前会话激活该插件在右侧的展示开关与把手
 */
function autoEnableExtensionIfHasContent(sessionId: string, memoId: string, content?: string) {
  if (!sessionId || !memoId) return;
  if (!isSystemPlaceholderMemo(content)) {
    try {
      const session = useEdenStore.getState().sessions.find((s) => s.id === sessionId);
      const roomScopeKey = getRoomScopeKey(session, sessionId);
      useExtensionStore.getState().setSessionExtensionVisible(roomScopeKey, memoId, true, sessionId);

      if (session) {
        const prevMounted: string[] = Array.isArray((session as any)?.metadata?.mounted_extensions)
          ? (session as any).metadata.mounted_extensions
          : [];
        if (!prevMounted.includes(memoId)) {
          useEdenStore.getState().updateSession(sessionId, {
            metadata: {
              ...(session as any).metadata,
              mounted_extensions: [...prevMounted, memoId],
            },
          });
        }
      }
    } catch (err) {
      console.warn("[useMemoStore] autoEnableExtensionIfHasContent error:", err);
    }
  }
}

export const useMemoStore = create<MemoStoreState>((set, get) => ({
  memos: {},
  loadingSession: {},

  fetchMemos: async (sessionId: string) => {
    if (!sessionId) return [];
    // 云端多端群聊、好友私聊与本地临时乐观会话不请求插件，避免向本地请求引发 404
    if (
      sessionId.startsWith("grp_") ||
      sessionId.startsWith("friend_dm_") ||
      sessionId.startsWith("local-opt-session-") ||
      sessionId.startsWith("local-session-")
    ) {
      return [];
    }

    set((state) => ({
      loadingSession: { ...state.loadingSession, [sessionId]: true },
    }));

    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/memos`);
      if (res.ok) {
        const data = await res.json();
        if (data.success && Array.isArray(data.memos)) {
          const map: Record<string, MemoRecord> = {};
          data.memos.forEach((item: MemoRecord) => {
            if (item && item.memoId) {
              map[item.memoId] = item;
              // 自动检测并开启已有数据的插件
              autoEnableExtensionIfHasContent(sessionId, item.memoId, item.content);

              // 如果有未决审批插件，自动在右侧抽屉激活展开
              if (item.memoId === "eden.builtin.question" && item.content && !isSystemPlaceholderMemo(item.content)) {
                try {
                  const parsed = item.content.trim().startsWith("{") ? JSON.parse(item.content.trim()) : null;
                  if (!parsed || !parsed.status) {
                    useExtensionStore.getState().setActiveExtension("eden.builtin.question");
                  }
                } catch {
                  useExtensionStore.getState().setActiveExtension("eden.builtin.question");
                }
              }
            }
          });

          set((state) => ({
            memos: {
              ...state.memos,
              [sessionId]: map,
            },
            loadingSession: { ...state.loadingSession, [sessionId]: false },
          }));
          return data.memos;
        }
      }
    } catch (err) {
      console.warn(`[useMemoStore] Failed to fetch memos for ${sessionId}:`, err);
    } finally {
      set((state) => ({
        loadingSession: { ...state.loadingSession, [sessionId]: false },
      }));
    }
    return [];
  },

  getMemo: (sessionId: string, memoId: string) => {
    if (!sessionId || !memoId) return undefined;
    const sessionMap = get().memos[sessionId];
    if (!sessionMap) return undefined;
    return sessionMap[memoId];
  },

  saveMemoToServer: async (
    sessionId: string,
    memoId: string,
    content: string,
    name: string = "",
    contentType: string = "text/markdown",
    mode: "overwrite" | "append" | "patch" = "overwrite"
  ) => {
    if (!sessionId || !memoId) return null;

    try {
      const res = await fetch(
        `/api/sessions/${encodeURIComponent(sessionId)}/memos/${encodeURIComponent(memoId)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            content,
            name: name || memoId,
            contentType,
            mode,
            updatedBy: "user",
          }),
        }
      );

      if (res.ok) {
        const data = await res.json();
        if (data.success && data.memo) {
          const saved: MemoRecord = data.memo;
          set((state) => {
            const currentSession = state.memos[sessionId] || {};
            return {
              memos: {
                ...state.memos,
                [sessionId]: {
                  ...currentSession,
                  [memoId]: saved,
                },
              },
            };
          });
          // 写入成功后，自动打开该插件开关并呈现把手
          autoEnableExtensionIfHasContent(sessionId, memoId, saved.content);
          return saved;
        }
      }
    } catch (err) {
      console.error(`[useMemoStore] Failed to save memo for ${sessionId}:${memoId}:`, err);
    }
    return null;
  },

  handleMemoUpdatedEvent: (payload: any) => {
    if (!payload) return;
    const { sessionId, memoId, deleted, content } = payload;
    if (!sessionId || !memoId) return;

    set((state) => {
      const sessionMap = { ...(state.memos[sessionId] || {}) };
      if (deleted) {
        delete sessionMap[memoId];
      } else {
        sessionMap[memoId] = payload as MemoRecord;
      }
      return {
        memos: {
          ...state.memos,
          [sessionId]: sessionMap,
        },
      };
    });

    // 核心联动：AI 或服务端写入新数据后，前端自动打开发光把手与开关
    if (!deleted && content) {
      autoEnableExtensionIfHasContent(sessionId, memoId, content);

      // 如果写入的是审批插件（eden.builtin.question），且尚未决断，自动将右侧抽屉展开到审批卡片！
      if (memoId === "eden.builtin.question" || memoId === "approval") {
        const realId = "eden.builtin.question";
        const session = useEdenStore.getState().sessions.find((s) => s.id === sessionId);
        const roomScopeKey = getRoomScopeKey(session, sessionId);
        useExtensionStore.getState().setSessionExtensionVisible(roomScopeKey, realId, true, sessionId);
        useExtensionStore.getState().setActiveExtension(realId);
      }
    }

    // 触发全局自定义事件，以便非 React 组件或 iframe 监听
    try {
      window.dispatchEvent(
        new CustomEvent("eden:memo:updated", {
          detail: payload,
        })
      );
    } catch {
      // ignore
    }
  },
}));

