import { create } from "zustand";
import { persist } from "zustand/middleware";

/**
 * Seed（种子：对话采集）设置：用户与 AI 的对话是重要资源，是 Tree 的种子——没有种子就没有 Tree。
 * 默认开启总开关并默认授权采集全部已入驻 AI（可通过开关按来源关闭）。采集数据仅存本机，
 * 但开启 Tree 沉淀后，被沉淀的内容会发送给用户配置的模型服务。
 */
interface SeedState {
  /** 总开关 */
  enabled: boolean;
  /** 被用户显式关闭采集的 agentId 列表（其余来源默认全部开启） */
  disabledIds: string[];
  setEnabled: (enabled: boolean) => void;
  isAuthorized: (agentId: string) => boolean;
  setAuthorized: (agentId: string, on: boolean) => void;
}

export const useSeedStore = create<SeedState>()(
  persist(
    (set, get) => ({
      enabled: true,
      disabledIds: [],
      setEnabled: (enabled) => set({ enabled }),
      isAuthorized: (agentId) => !get().disabledIds.includes(agentId),
      setAuthorized: (agentId, on) =>
        set((state) => ({
          disabledIds: on
            ? state.disabledIds.filter((id) => id !== agentId)
            : Array.from(new Set([...state.disabledIds, agentId])),
        })),
    }),
    {
      name: "ahub-context-settings",
      version: 2,
      migrate: (persistedState: any, version: number) => {
        if (version < 2) {
          // 从早期「默认关闭、逐个授权」升级为「默认全部打开收集」
          return {
            enabled: persistedState?.enabled ?? true,
            disabledIds: [],
          };
        }
        return {
          enabled: persistedState?.enabled ?? true,
          disabledIds: Array.isArray(persistedState?.disabledIds)
            ? persistedState.disabledIds
            : [],
        } as SeedState;
      },
    }
  )
);

/** 采集记录在本地/主进程的存储 key，前后端一致 */
export const captureKeyForAgent = (agentId: string) => `web-agent:${agentId}`;
