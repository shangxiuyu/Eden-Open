import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { EdenExtensionManifest } from "../types/extension";

/**
 * 官方 4 大核心内置插件的默认 Manifest 定义
 */
export const DEFAULT_BUILTIN_EXTENSIONS: EdenExtensionManifest[] = [
  {
    id: "eden.builtin.tree",
    name: "Tree 维基",
    description: "本地 LLM Wiki 知识树，将聊天对话智能提炼并沉淀为可编辑、可溯源的个人维基页面",
    version: "1.0.0",
    icon: "GitBranch",
    author: "Eden Core Team",
    isBuiltin: true,
    enabled: true,
    order: 10,
    defaultWidth: 380,
    minWidth: 300,
    maxWidth: 680,
    permissions: ["chat:read", "context:sync"],
    entry: {
      type: "builtin",
      componentKey: "tree",
    },
  },
  {
    id: "eden.builtin.question",
    name: "审批",
    description: "AI 权限申请、敏感操作审批与 Ask User 决策插件",
    version: "1.0.0",
    icon: "ShieldCheck",
    author: "Eden Core Team",
    isBuiltin: true,
    enabled: true,
    order: 15,
    defaultWidth: 380,
    minWidth: 280,
    maxWidth: 640,
    permissions: ["chat:read", "chat:send"],
    entry: {
      type: "builtin",
      componentKey: "question",
    },
  },
  {
    id: "eden.builtin.task",
    name: "支线",
    description: "主线会话与支线任务会话列表及上下文追踪",
    version: "1.0.0",
    icon: "CheckSquare",
    author: "Eden Core Team",
    isBuiltin: true,
    enabled: true,
    order: 20,
    defaultWidth: 380,
    minWidth: 280,
    maxWidth: 640,
    permissions: ["chat:read", "context:sync"],
    entry: {
      type: "builtin",
      componentKey: "task",
    },
  },
  {
    id: "eden.builtin.blackboard",
    name: "黑板",
    description: "群聊核心大纲索引、结论要点与 Action Items 待办一览",
    version: "1.0.0",
    icon: "ClipboardList",
    author: "Eden Core Team",
    isBuiltin: true,
    enabled: true,
    order: 25,
    defaultWidth: 360,
    minWidth: 280,
    maxWidth: 600,
    permissions: ["chat:read", "context:sync"],
    entry: {
      type: "builtin",
      componentKey: "blackboard",
    },
  },
];

interface ExtensionStoreState {
  // 所有已注册的插件列表 (内置 + 用户自定义安装)
  extensions: EdenExtensionManifest[];

  // 当前激活/展开的插件 ID (null 表示折叠在 Rail 模式)
  activeExtensionId: string | null;

  // 记忆的侧边栏各插件宽度映射 { [pluginId]: width }
  panelWidths: Record<string, number>;

  // 全局侧边栏展开记忆 (默认展开与否)
  isSidecarOpen: boolean;

  // 是否处于沉浸式最大化状态
  isMaximized: boolean;

  // 跟着聊天室走的插件开启配置: { [sessionId]: { [extensionId]: boolean } }
  // 默认全部为 false（都不展示），用户需在聊天详情手动开启
  sessionExtensionVisibility: Record<string, Record<string, boolean>>;

  // 动作
  setActiveExtension: (id: string | null) => void;
  toggleExtension: (id: string) => void;
  closeSidecar: () => void;
  toggleMaximize: () => void;
  setPanelWidth: (id: string, width: number) => void;

  // 会话级/聊天室级插件显隐管理 (按聊天室隔离)
  toggleSessionExtension: (scopeKey: string, extensionId: string, mirrorKey?: string) => void;
  setSessionExtensionVisible: (scopeKey: string, extensionId: string, visible: boolean, mirrorKey?: string) => void;
  setSessionExtensionMap: (scopeKey: string, map: Record<string, boolean>) => void;
  copySessionExtensionMap: (sourceKey: string, targetKey: string) => void;

  // 插件管理动作 (支持用户自由扩展)
  registerExtension: (manifest: EdenExtensionManifest) => void;
  unregisterExtension: (id: string) => void;
  toggleExtensionEnabled: (id: string) => void;
  updateExtensionOrder: (reorderedIds: string[]) => void;
  updateExtensionBadge: (id: string, badge?: number | string | boolean) => void;
  resetToDefaults: () => void;
}

export const useExtensionStore = create<ExtensionStoreState>()(
  persist(
    (set, get) => ({
      extensions: DEFAULT_BUILTIN_EXTENSIONS,
      activeExtensionId: null,
      sessionExtensionVisibility: {},
      panelWidths: {
        "eden.builtin.tree": 380,
        "eden.builtin.task": 380,
        "eden.builtin.blackboard": 360,
        "eden.builtin.question": 380,
      },
      isSidecarOpen: false,
      isMaximized: false,

      setActiveExtension: (id) => {
        if (!id) {
          set({ activeExtensionId: null, isSidecarOpen: false, isMaximized: false });
        } else {
          set({ activeExtensionId: id, isSidecarOpen: true });
        }
      },

      toggleExtension: (id) => {
        const { activeExtensionId, isSidecarOpen } = get();
        if (isSidecarOpen && activeExtensionId === id) {
          // 点击同一个则折叠收起为 Rail 模式
          set({ isSidecarOpen: false, activeExtensionId: null, isMaximized: false });
        } else {
          // 切换展开
          set({ isSidecarOpen: true, activeExtensionId: id });
        }
      },

      closeSidecar: () => {
        set({ isSidecarOpen: false, activeExtensionId: null, isMaximized: false });
      },

      toggleMaximize: () => {
        set((state) => ({ isMaximized: !state.isMaximized }));
      },

      setPanelWidth: (id, width) => {
        set((state) => ({
          panelWidths: {
            ...state.panelWidths,
            [id]: width,
          },
        }));
      },

      toggleSessionExtension: (scopeKey, extensionId, mirrorKey) => {
        if (!scopeKey || !extensionId) return;
        set((state) => {
          const currentMap =
            state.sessionExtensionVisibility[scopeKey] ||
            (mirrorKey ? state.sessionExtensionVisibility[mirrorKey] : {}) ||
            {};
          const nextVisible = !currentMap[extensionId];
          const updatedScope = { ...currentMap, [extensionId]: nextVisible };

          const nextVisibility: Record<string, Record<string, boolean>> = {
            ...state.sessionExtensionVisibility,
            [scopeKey]: updatedScope,
          };
          if (mirrorKey && mirrorKey !== scopeKey) {
            nextVisibility[mirrorKey] = updatedScope;
          }

          return { sessionExtensionVisibility: nextVisibility };
        });
      },

      setSessionExtensionVisible: (scopeKey, extensionId, visible, mirrorKey) => {
        if (!scopeKey || !extensionId) return;
        set((state) => {
          const currentMap =
            state.sessionExtensionVisibility[scopeKey] ||
            (mirrorKey ? state.sessionExtensionVisibility[mirrorKey] : {}) ||
            {};
          const updatedScope = { ...currentMap, [extensionId]: visible };

          const nextVisibility: Record<string, Record<string, boolean>> = {
            ...state.sessionExtensionVisibility,
            [scopeKey]: updatedScope,
          };
          if (mirrorKey && mirrorKey !== scopeKey) {
            nextVisibility[mirrorKey] = updatedScope;
          }

          return { sessionExtensionVisibility: nextVisibility };
        });
      },

      setSessionExtensionMap: (scopeKey, map) => {
        if (!scopeKey || !map) return;
        set((state) => ({
          sessionExtensionVisibility: {
            ...state.sessionExtensionVisibility,
            [scopeKey]: { ...map },
          },
        }));
      },

      copySessionExtensionMap: (sourceKey, targetKey) => {
        if (!sourceKey || !targetKey) return;
        set((state) => {
          const sourceMap = state.sessionExtensionVisibility[sourceKey];
          if (!sourceMap) return state;
          return {
            sessionExtensionVisibility: {
              ...state.sessionExtensionVisibility,
              [targetKey]: { ...sourceMap },
            },
          };
        });
      },

      registerExtension: (manifest) => {
        set((state) => {
          // 防止重复注册
          const existingIdx = state.extensions.findIndex((ext) => ext.id === manifest.id);
          if (existingIdx >= 0) {
            const updated = [...state.extensions];
            updated[existingIdx] = manifest;
            return { extensions: updated };
          }
          return {
            extensions: [...state.extensions, manifest],
          };
        });
      },

      unregisterExtension: (id) => {
        set((state) => {
          const target = state.extensions.find((ext) => ext.id === id);
          if (target?.isBuiltin) {
            console.warn(`[ExtensionStore] 内置核心插件不能删除: ${id}`);
            return state;
          }
          const filtered = state.extensions.filter((ext) => ext.id !== id);
          return {
            extensions: filtered,
            activeExtensionId: state.activeExtensionId === id ? null : state.activeExtensionId,
            isSidecarOpen: state.activeExtensionId === id ? false : state.isSidecarOpen,
          };
        });
      },

      toggleExtensionEnabled: (id) => {
        set((state) => ({
          extensions: state.extensions.map((ext) =>
            ext.id === id ? { ...ext, enabled: !ext.enabled } : ext
          ),
        }));
      },

      updateExtensionOrder: (reorderedIds) => {
        set((state) => {
          const idToOrder = new Map(reorderedIds.map((id, index) => [id, (index + 1) * 10]));
          const updated = state.extensions.map((ext) => {
            if (idToOrder.has(ext.id)) {
              return { ...ext, order: idToOrder.get(ext.id)! };
            }
            return ext;
          });
          return {
            extensions: updated.sort((a, b) => a.order - b.order),
          };
        });
      },

      updateExtensionBadge: (id, badge) => {
        set((state) => ({
          extensions: state.extensions.map((ext) =>
            ext.id === id ? { ...ext, badge } : ext
          ),
        }));
      },

      resetToDefaults: () => {
        set({
          extensions: DEFAULT_BUILTIN_EXTENSIONS,
          activeExtensionId: null,
          sessionExtensionVisibility: {},
          isSidecarOpen: false,
          isMaximized: false,
        });
      },
    }),
    {
      name: "eden_chat_extension_settings_v6",
      partialize: (state) => ({
        extensions: state.extensions,
        sessionExtensionVisibility: state.sessionExtensionVisibility,
        panelWidths: state.panelWidths,
        activeExtensionId: state.activeExtensionId,
        isSidecarOpen: state.isSidecarOpen,
      }),
      merge: (persistedState: any, currentState) => {
        if (!persistedState) return currentState;
        const DEPRECATED_IDS = new Set([
          "eden.builtin.tra",
          "eden.builtin.pipeline",
          "eden.builtin.dock",
          "custom.plugin.chaos-dice",
        ]);

        const savedExts: any[] = (persistedState.extensions || []).filter(
          (e: any) => !DEPRECATED_IDS.has(e?.id)
        );
        const savedMap = new Map(savedExts.map((e) => [e.id, e]));

        // 保证内置插件的名称（如“黑板”）、图标、描述与代码保持绝对一致，同时继承用户的 order / enabled 偏好
        const mergedExts: EdenExtensionManifest[] = currentState.extensions.map((defaultExt) => {
          const saved = savedMap.get(defaultExt.id);
          if (saved) {
            return {
              ...defaultExt,
              enabled: typeof saved.enabled === "boolean" ? saved.enabled : defaultExt.enabled,
              order: typeof saved.order === "number" ? saved.order : defaultExt.order,
              badge: saved.badge,
            };
          }
          return defaultExt;
        });

        // 追加用户额外注册的第三方非内置插件（严格排除已废弃插件，且要求非 isBuiltin）
        savedExts.forEach((saved) => {
          if (
            !DEPRECATED_IDS.has(saved.id) &&
            !saved.isBuiltin &&
            !currentState.extensions.some((e) => e.id === saved.id)
          ) {
            mergedExts.push(saved);
          }
        });

        // 清理会话插件可见性配置中废弃键
        const cleanSessionVisibility: Record<string, Record<string, boolean>> = {};
        if (persistedState.sessionExtensionVisibility) {
          for (const [scopeKey, map] of Object.entries(
            persistedState.sessionExtensionVisibility as Record<string, Record<string, boolean>>
          )) {
            if (map && typeof map === "object") {
              const cleaned: Record<string, boolean> = {};
              for (const [extKey, visible] of Object.entries(map)) {
                if (!DEPRECATED_IDS.has(extKey)) {
                  cleaned[extKey] = visible;
                }
              }
              cleanSessionVisibility[scopeKey] = cleaned;
            }
          }
        }

        const isObsoleteActive =
          !persistedState.activeExtensionId ||
          DEPRECATED_IDS.has(persistedState.activeExtensionId);

        return {
          ...currentState,
          ...persistedState,
          extensions: mergedExts.sort((a, b) => a.order - b.order),
          activeExtensionId: isObsoleteActive ? null : persistedState.activeExtensionId,
          isSidecarOpen: isObsoleteActive ? false : !!persistedState.isSidecarOpen,
          sessionExtensionVisibility: cleanSessionVisibility,
        };
      },
    }
  )
);
