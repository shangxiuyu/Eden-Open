import { useEffect } from "react";
import { NativeWebHost } from "./NativeWebHost";
import { useSeedStore, captureKeyForAgent } from "~/store/useSeedStore";

function capApi(): any {
  return typeof window !== "undefined" ? (window as any).ahubCapture : undefined;
}

function webAiApi(): any {
  return typeof window !== "undefined" ? (window as any).ahubWebAI : undefined;
}

/**
 * 原生 web agent 视图（BrowserView 渲染官网）。
 * 采集不再有页面内工具栏——是否采集完全由「我的 → Seed」里对该 agent 的授权决定：
 *   总开关开 且 该 agent 被授权 → 打开此页面时自动开始采集，离开时停止。
 * 采集数据仅存本机，在 Seed 页查看。
 *
 * 另外：官网页面里选中文字后右键「收藏到 Eden」，主进程会把选区推到这里，
 * 由本组件带 JWT 调 /api/favorites 落库（与群聊收藏同一张表、同一个发现页入口）。
 * 结果反馈走主进程系统通知——因 BrowserView 盖在 DOM 之上，DOM 浮层会被网页挡住。
 */
export function NativeWebAgentView({
  agentId,
  url,
  title,
  avatar,
}: {
  agentId: string;
  url: string;
  title?: string;
  avatar?: string;
}) {
  const enabled = useSeedStore((s) => s.enabled);
  const authorized = useSeedStore((s) => !s.disabledIds.includes(agentId));

  useEffect(() => {
    const api = capApi();
    if (!api) return;
    const key = captureKeyForAgent(agentId);
    if (enabled && authorized) {
      api.start(key);
      return () => { try { api.stop(); } catch { } };
    }
    return;
  }, [agentId, enabled, authorized]);

  // 订阅主进程转发的「右键收藏」事件，落到收藏库
  useEffect(() => {
    const api = webAiApi();
    if (!api || !api.onSaveFavorite) return;
    const off = api.onSaveFavorite(async (payload: any) => {
      const content = (payload?.content || "").trim();
      const images = Array.isArray(payload?.images) ? payload.images : [];
      // 只有图片没文字也可收藏（收藏整段图文时文字可能为空）
      if (!content && images.length === 0) return;
      const sender = payload?.agentName || title || "网页 AI";
      try {
        const res = await fetch("/api/favorites", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: `来自 ${sender} 的收藏`,
            items: [
              {
                senderName: sender,
                avatar: payload?.avatar || avatar || "",
                content,
                images,
                timestamp: Date.now(),
                isUser: false,
              },
            ],
          }),
        });
        const data = await res.json();
        try { api.notify?.(!!data?.success, data?.success ? "" : (data?.error || "")); } catch { }
      } catch {
        try { api.notify?.(false, "网络错误，请稍后重试"); } catch { }
      }
    });
    return () => { try { off && off(); } catch { } };
  }, [title, avatar]);

  return <NativeWebHost key={`${agentId}-${url}`} url={url} meta={{ agentId, agentName: title, avatar }} />;
}
