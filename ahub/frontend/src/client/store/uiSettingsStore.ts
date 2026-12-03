import { create } from "zustand";
import { persist } from "zustand/middleware";

export interface OpenFileTab {
  type?: "file" | "miniProgram";
  path: string;
  root?: string;
  title?: string;
  appId?: string;
}

export interface FileSplitState {
  path: string;
  root?: string;
  isOpen: boolean;
  type?: "file" | "miniProgram";
  appId?: string;
  title?: string;
  tabs?: OpenFileTab[];
}

export const isSameWorkspaceTab = (
  t1?: { type?: string; path?: string; appId?: string } | null,
  t2?: { type?: string; path?: string; appId?: string } | null
): boolean => {
  if (!t1 || !t2) return false;
  const type1 = t1.type || (t1.path?.startsWith("mp:") || t1.appId ? "miniProgram" : "file");
  const type2 = t2.type || (t2.path?.startsWith("mp:") || t2.appId ? "miniProgram" : "file");
  if (type1 !== type2) return false;
  if (type1 === "miniProgram") {
    const id1 = (t1.appId || t1.path?.replace(/^mp:/, "") || "").trim().toLowerCase();
    const id2 = (t2.appId || t2.path?.replace(/^mp:/, "") || "").trim().toLowerCase();
    return Boolean(id1 && id2 && id1 === id2);
  }
  const p1 = (t1.path || "").replace(/\\/g, "/").replace(/\/+$/, "").trim();
  const p2 = (t2.path || "").replace(/\\/g, "/").replace(/\/+$/, "").trim();
  if (!p1 || !p2) return false;
  if (p1 === p2) return true;
  if (p1.endsWith("/" + p2) || p2.endsWith("/" + p1)) return true;
  const b1 = p1.split("/").pop();
  const b2 = p2.split("/").pop();
  if (b1 && b2 && b1 === b2 && (!p1.startsWith("/") || !p2.startsWith("/"))) {
    return true;
  }
  return false;
};

export type FontSize = "small" | "compact" | "standard" | "expanded" | "large";

interface UiSettingsState {
  /** Global product font size level. */
  fontSize: FontSize;
  setFontSize: (size: FontSize) => void;
  /** Whether to render the "已思考" (reasoning) module in agent messages. */
  showThinking: boolean;
  setShowThinking: (show: boolean) => void;
  /** Whether to render tool calls module in agent messages. Default: false. */
  showToolCalls: boolean;
  setShowToolCalls: (show: boolean) => void;
  /** Open web links inside the right sidebar instead of the system browser. */
  openLinksInSidebar: boolean;
  setOpenLinksInSidebar: (open: boolean) => void;
  /** Preferred side for the in-app web link preview panel. */
  linkPreviewDockSide: "left" | "right";
  setLinkPreviewDockSide: (side: "left" | "right") => void;
  /** How each direct-chat AI exposes independent conversation branches. */
  directChatSessionDisplayByAgent: Record<string, "quick" | "tabs">;
  setDirectChatSessionDisplayForAgent: (agentId: string, display: "quick" | "tabs") => void;
  /** System message notifications for AI replies / proactive messages. */
  messageNotifications: boolean;
  setMessageNotifications: (enabled: boolean) => void;
  /** Width of the chat list pane in the chatroom layout (desktop only). */
  chatListWidth: number;
  setChatListWidth: (width: number) => void;
  /** Width of the right details/workspace split panel. */
  detailsPanelWidth: number;
  setDetailsPanelWidth: (width: number) => void;
  /** Whether the chat list pane is collapsed on desktop. */
  isChatListCollapsed: boolean;
  setChatListCollapsed: (collapsed: boolean) => void;
  toggleChatListCollapsed: () => void;
  /** Per-session active left file split state so it persists across page navigations */
  sessionFileSplit: Record<string, FileSplitState>;
  setSessionFileSplit: (sessionId: string, state: FileSplitState | null) => void;
}

export const useUiSettingsStore = create<UiSettingsState>()(
  persist(
    (set) => ({
      fontSize: "small",
      setFontSize: (fontSize) => set({ fontSize }),
      showThinking: false, // Default: false (hide thinking module by default)
      setShowThinking: (showThinking) => set({ showThinking }),
      showToolCalls: false, // Default: false (hidden by default)
      setShowToolCalls: (showToolCalls) => set({ showToolCalls }),
      openLinksInSidebar: false,
      setOpenLinksInSidebar: (openLinksInSidebar) => set({ openLinksInSidebar }),
      messageNotifications: true, // Default: notify on AI replies
      setMessageNotifications: (messageNotifications) => set({ messageNotifications }),
      linkPreviewDockSide: "right",
      setLinkPreviewDockSide: (linkPreviewDockSide) => set({ linkPreviewDockSide }),
      directChatSessionDisplayByAgent: {},
      setDirectChatSessionDisplayForAgent: (agentId, display) =>
        set((state) => ({
          directChatSessionDisplayByAgent: {
            ...state.directChatSessionDisplayByAgent,
            [agentId]: display,
          },
        })),
      chatListWidth: 300,
      setChatListWidth: (chatListWidth) => set({ chatListWidth }),
      detailsPanelWidth: 460,
      setDetailsPanelWidth: (detailsPanelWidth) => set({ detailsPanelWidth }),
      isChatListCollapsed: false,
      setChatListCollapsed: (isChatListCollapsed) => set({ isChatListCollapsed }),
      toggleChatListCollapsed: () => set((state) => ({ isChatListCollapsed: !state.isChatListCollapsed })),
      sessionFileSplit: {},
      setSessionFileSplit: (sessionId, splitState) =>
        set((state) => {
          if (!sessionId) return state;
          const next = { ...state.sessionFileSplit };
          if (!splitState || !splitState.isOpen || (!splitState.path && !splitState.appId)) {
            delete next[sessionId];
          } else {
            const prev = next[sessionId];
            let rawTabs = splitState.tabs ? [...splitState.tabs] : (prev?.tabs ? [...prev.tabs] : []);
            const currentType = splitState.type || (splitState.path?.startsWith("mp:") || splitState.appId ? "miniProgram" : "file");
            const currentAppId = splitState.appId || (currentType === "miniProgram" ? splitState.path.replace(/^mp:/, "") : undefined);
            const currentPath = splitState.path || (currentAppId ? `mp:${currentAppId}` : "");

            // 1. Deduplicate incoming tabs
            const tabs: OpenFileTab[] = [];
            for (const t of rawTabs) {
              const idx = tabs.findIndex((u) => isSameWorkspaceTab(u, t));
              if (idx === -1) {
                tabs.push(t);
              } else if ((t.path || "").length > (tabs[idx].path || "").length) {
                tabs[idx] = t;
              }
            }

            const currentItem = {
              type: currentType,
              path: currentPath,
              appId: currentAppId,
            };

            const existingIdx = tabs.findIndex((t) => isSameWorkspaceTab(t, currentItem));
            if (existingIdx === -1) {
              tabs.push({
                type: currentType,
                path: currentPath,
                root: splitState.root,
                appId: currentAppId,
                title: splitState.title || (currentType === "miniProgram" ? (currentAppId || "小程序") : (currentPath.replace(/[/\\]+$/, "").split(/[/\\]/).pop() || currentPath)),
              });
            } else {
              // Update with more complete path/info if current has a longer/resolved path
              if (currentPath.length >= (tabs[existingIdx].path || "").length) {
                tabs[existingIdx] = {
                  ...tabs[existingIdx],
                  path: currentPath,
                  root: splitState.root || tabs[existingIdx].root,
                  title: splitState.title || tabs[existingIdx].title,
                };
              }
            }

            next[sessionId] = {
              ...splitState,
              type: currentType,
              path: currentPath,
              appId: currentAppId,
              tabs,
            };
          }
          return { sessionFileSplit: next };
        }),
    }),
    {
      name: "eden-ui-settings-storage",
      version: 5,
      migrate: (persistedState: any, version: number) => {
        if (version < 2) {
          if (!persistedState.fontSize || persistedState.fontSize === "standard") {
            persistedState.fontSize = "compact";
          }
        }
        if (version < 4) {
          if (persistedState.chatListWidth === 320 || persistedState.chatListWidth === 260) {
            persistedState.chatListWidth = 300;
          }
        }
        if (version < 5) {
          if (!persistedState.fontSize || persistedState.fontSize === "compact") {
            persistedState.fontSize = "small";
          }
        }
        return persistedState;
      },
    }
  )
);
