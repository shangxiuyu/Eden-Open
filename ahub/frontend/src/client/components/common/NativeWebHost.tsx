import { useEffect, useRef, useState } from "react";
import { Globe2, X } from "lucide-react";

// 是否用原生 BrowserView 渲染 web agent（默认开）。回退到旧的 <webview>：
// 控制台执行 localStorage.setItem('ahub_native_webview','0') 后刷新即可。
export const USE_NATIVE_VIEW = (() => {
  try { return localStorage.getItem("ahub_native_webview") !== "0"; } catch { return true; }
})();

// 主进程是否暴露了原生视图能力（即跑的是带 main_preload 的本地源码/新版桌面端）
export function hasNativeViewApi() {
  return typeof window !== "undefined" && !!window.ahubNativeView;
}

export function webAgentPartitionForUrl(rawUrl?: string, fallback = "webagent") {
  const clean = (value: string) =>
    value
      .toLowerCase()
      .replace(/@.*$/, "")
      .replace(/[^a-z0-9_.-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 48);
  let key = "";
  try {
    const host = new URL(rawUrl || "").hostname.toLowerCase().replace(/^www\./, "");
    if (host.includes("qianwen.com") || host.includes("tongyi.aliyun.com")) key = "qwen";
    else if (host.includes("doubao.com")) key = "doubao";
    else if (host.includes("claude.ai")) key = "claude";
    else if (host.includes("deepseek.com")) key = "deepseek";
    else if (host.includes("chatgpt.com") || host.includes("openai.com")) key = "chatgpt";
    else if (host.includes("gemini.google.com") || host === "google.com" || host.endsWith(".google.com")) key = "gemini";
    else if (host.includes("kimi.moonshot.cn") || host.includes("kimi.com")) key = "kimi";
    else if (host.includes("yuanbao.tencent.com")) key = "yuanbao";
    else if (host.includes("xiaohongshu.com")) key = "xiaohongshu";
    else if (host.includes("maic.chat") || host.includes("openmaic")) key = "openmaic";
    else if (host.includes("zhidemai.com")) key = "zhidemai";
    else if (host.includes("feishu.cn") || host.includes("larksuite.com")) key = "feishu";
    else key = clean(host);
  } catch {}
  return `persist:webagent-${key || clean(fallback) || "default"}`;
}

/**
 * 原生内嵌网页宿主：本身只是一个占位 div，负责把自己的屏幕矩形持续同步给主进程，
 * 由主进程在该矩形上贴一个 BrowserView 渲染真实官网。组件卸载即通知主进程移除视图。
 * 仅在 Electron 且主窗口 preload 暴露了 window.ahubNativeView 时生效（否则上层应回退 <webview>）。
 */
export interface NativeWebMeta {
  agentId?: string;
  agentName?: string;
  avatar?: string;
  isMiniProgram?: boolean;
  appId?: string;
  reloadOnAttach?: boolean;
}

export function NativeWebHost({ url, meta }: { url: string; meta?: NativeWebMeta }) {
  const ref = useRef<HTMLDivElement>(null);
  const [tabsState, setTabsState] = useState<NativeWebTabsState>({
    tabs: [],
    activeTabId: "main",
  });

  useEffect(() => {
    const api = window.ahubNativeView;
    const el = ref.current;
    if (!api || !el) return;
    const measure = () => {
      const r = el.getBoundingClientRect();
      return { x: r.left, y: r.top, width: r.width, height: r.height };
    };
    const unsubscribe = api.onTabsChanged?.((state) => setTabsState(state));
    let isMounted = true;
    let rafId = 0;
    let last = "";

    const doAttach = () => {
      if (!isMounted) return;
      const b = measure();
      api.attach?.(url, b, meta)?.then((state: any) => {
        if (state && isMounted) setTabsState(state);
        last = "";
      }).catch((error: unknown) => {
        console.warn("[NativeWebHost] Failed to attach native web view", error);
      });
    };

    doAttach();
    // 自愈重试：应对页面加载、生命周期竞态或未就绪导致的短暂脱落（同 url 在主进程中不会触发页面重新加载，仅确保 addBrowserView 处于挂载可见状态）
    const t1 = setTimeout(doAttach, 180);
    const t2 = setTimeout(doAttach, 450);
    const t3 = setTimeout(doAttach, 1100);

    // BrowserView 是原生层，永远盖在 React DOM 之上——任何弹窗/下拉/遮罩都会被它挡住。
    // 解法：每帧在占位区域内采样若干点，若某点最上层的 DOM 元素不属于本占位 div，
    // 说明有浮层压上来了 → 把 BrowserView 挪到屏幕外（保留 webContents，不销毁不闪），
    // 浮层关闭后采样恢复正常，下一帧自动把它移回原位。零侵入，覆盖所有现有/未来弹窗。
    const SAMPLES: [number, number][] = [
      [0.5, 0.5], [0.12, 0.12], [0.88, 0.12], [0.12, 0.88], [0.88, 0.88],
      [0.5, 0.12], [0.5, 0.88], [0.12, 0.5], [0.88, 0.5],
    ];
    const isCovered = (b: { x: number; y: number; width: number; height: number }) => {
      if (b.width < 2 || b.height < 2) return false;
      for (const [fx, fy] of SAMPLES) {
        const x = b.x + b.width * fx, y = b.y + b.height * fy;
        let top: Element | null = null;
        try { top = document.elementFromPoint(x, y); } catch { continue; }
        if (!top) continue; // 点在视口外
        if (top === el || el.contains(top) || top.contains(el)) continue; // 自己/祖先，未被盖
        return true; // 命中一个外来浮层
      }
      return false;
    };

    // 用 rAF 轮询矩形，仅在变化时下发 setBounds —— 覆盖窗口缩放/侧栏收起/动画/滚动等一切布局位移
    const loop = () => {
      if (!isMounted) return;
      const b = measure();
      const covered = isCovered(b);
      // 被盖时移到屏幕外（保持宽高，避免 0 尺寸在部分平台异常）
      const eff = covered ? { x: -100000, y: -100000, width: b.width, height: b.height } : b;
      const key = `${covered ? "H" : "S"}|${Math.round(eff.x)}|${Math.round(eff.y)}|${Math.round(eff.width)}|${Math.round(eff.height)}`;
      if (key !== last) { last = key; api.setBounds?.(eff); }
      rafId = requestAnimationFrame(loop);
    };
    rafId = requestAnimationFrame(loop);

    const handleWindowActive = () => {
      last = "";
      doAttach();
    };
    window.addEventListener("resize", handleWindowActive);
    window.addEventListener("focus", handleWindowActive);
    window.addEventListener("eden:session-selected", handleWindowActive);

    return () => {
      isMounted = false;
      clearTimeout(t1);
      clearTimeout(t2);
      clearTimeout(t3);
      cancelAnimationFrame(rafId);
      unsubscribe?.();
      window.removeEventListener("resize", handleWindowActive);
      window.removeEventListener("focus", handleWindowActive);
      window.removeEventListener("eden:session-selected", handleWindowActive);
      try { api.detach?.(); } catch {}
    };
  }, [meta?.agentId, meta?.agentName, meta?.avatar, meta?.appId, meta?.isMiniProgram, url]);

  const showTabs = tabsState.tabs.length > 1;

  return (
    <div
      onClick={() => {
        const el = ref.current;
        if (el && window.ahubNativeView?.attach) {
          const r = el.getBoundingClientRect();
          window.ahubNativeView.attach(url, { x: r.left, y: r.top, width: r.width, height: r.height }, meta);
        }
      }}
      className="flex h-full w-full min-h-0 flex-col bg-premium-bg-main"
    >
      {showTabs && (
        <div
          className="flex h-10 shrink-0 items-end gap-0.5 overflow-x-auto border-b border-premium-border/60 bg-premium-bg-secondary px-2 pt-1"
          role="tablist"
          aria-label="网页标签页"
        >
          {tabsState.tabs.map((tab) => {
            const active = tab.id === tabsState.activeTabId;
            return (
              <div
                key={tab.id}
                className={`group flex h-9 min-w-[112px] max-w-[220px] items-center border-b-2 px-2 transition-colors ${
                  active
                    ? "border-primary bg-premium-bg-main text-premium-text-primary"
                    : "border-transparent text-premium-text-secondary hover:bg-premium-bg-hover hover:text-premium-text-primary"
                }`}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={active}
                  title={tab.title || tab.url}
                  onClick={() => window.ahubNativeView?.activateTab?.(tab.id)}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left"
                >
                  <Globe2 size={14} className="shrink-0" />
                  <span className="truncate text-xs font-medium">{tab.title || "新标签页"}</span>
                </button>
                {tab.closable && (
                  <button
                    type="button"
                    title="关闭标签页"
                    aria-label={`关闭 ${tab.title || "新标签页"}`}
                    onClick={() => window.ahubNativeView?.closeTab?.(tab.id)}
                    className="ml-1 flex size-6 shrink-0 items-center justify-center text-premium-text-tertiary hover:bg-premium-bg-hover hover:text-premium-text-primary"
                  >
                    <X size={13} />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
      <div ref={ref} className="min-h-0 w-full flex-1" />
    </div>
  );
}
