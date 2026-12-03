import { useState, useEffect, useRef, useCallback } from "react";
import {
  RotateCw,
  ShieldAlert,
  Zap,
  Cpu,
  Layout,
  ExternalLink
} from "lucide-react";
import { useEdenStore } from "~/store/useEdenStore";
import { motion } from "framer-motion";
import { USE_NATIVE_VIEW, hasNativeViewApi, webAgentPartitionForUrl } from "../common/NativeWebHost";
import { NativeWebAgentView } from "../common/NativeWebAgentView";
import { AgentAvatar } from "@/components/common/AgentAvatar";

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const debugLog = (...args: unknown[]) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

interface OfficialChatWindowProps {
  sessionId: string;
  agentId: string;
}

export function OfficialChatWindow({ sessionId, agentId }: OfficialChatWindowProps) {
  const sessions = useEdenStore((state) => state.sessions);
  const agents = useEdenStore((state) => state.agents);
  const webviewRef = useRef<any>(null);
  const [isLoading, setIsLoading] = useState(true);

  // 找到当前会话数据
  const currentSession = sessions.find((s) => s.id === sessionId);
  const sessionAgentId = currentSession
    ? (currentSession.type === "group"
      ? ((currentSession as any).memberIds || []).find((id: string) => id && id !== "ws-bridge" && id !== "user_bridge")
      : ((currentSession as any).agentId || (currentSession as any).metadata?.agent_ids?.[0] || (currentSession as any).metadata?.agentId))
    : null;

  // 强容错检索目标 Agent 实体（支持完整 ID、无域名别名、前缀及名称匹配）
  const currentAgent = agents.find((a) => {
    if (!a) return false;
    if (agentId && a.id === agentId) return true;
    if (sessionAgentId && a.id === sessionAgentId) return true;
    const aPrefix = (a.id || "").split("@")[0].toLowerCase();
    const targetPrefix = (agentId || "").split("@")[0].toLowerCase();
    if (targetPrefix && aPrefix === targetPrefix) return true;
    const sessionPrefix = (sessionAgentId || "").split("@")[0].toLowerCase();
    if (sessionPrefix && aPrefix === sessionPrefix) return true;
    if (currentSession?.name && a.name && a.name.trim().toLowerCase() === currentSession.name.trim().toLowerCase()) return true;
    return false;
  });

  // 检测当前是否处于 Electron 桌面客户端环境中
  const isElectron =
    typeof window !== "undefined" &&
    window.navigator &&
    (hasNativeViewApi() ||
      window.navigator.userAgent.toLowerCase().includes("electron") ||
      window.location.search.includes("preload="));

  // 提取 Electron 传参的本地 preload 绝对路径
  const urlParams = new URLSearchParams(window.location.search);
  const rawPreloadPath = urlParams.get("preload") || undefined;
  let preloadPath = undefined;
  if (rawPreloadPath) {
    if (rawPreloadPath.startsWith("file://") || rawPreloadPath.startsWith("asar://")) {
      preloadPath = rawPreloadPath;
    } else {
      // 智能判断打包后的 asar 路径，Electron 20+ 中 asar 内的 preload 必须使用 asar:// 协议
      preloadPath = rawPreloadPath.includes(".asar")
        ? `asar://${rawPreloadPath}`
        : `file://${rawPreloadPath}`;
    }
  }

  // 官方主流 Chatbot 静态品牌配置表
  const PRESET_CHATBOTS: Record<string, { name: string; url: string; badge?: string; color?: string; desc: string }> = {
    "deepseek": {
      name: "DeepSeek 官方版",
      url: "https://chat.deepseek.com",
      badge: "原厂直连 • 免 API 费",
      color: "text-blue-500 bg-blue-500/10 border-blue-500/20",
      desc: "直接访问 DeepSeek 官方网站，畅享最新 V3 及 R1 推理大模型，感受极致深度思考力。"
    },
    "chatgpt": {
      name: "ChatGPT 官方版",
      url: "https://chatgpt.com",
      badge: "原厂直连 • 免 API 费",
      color: "text-emerald-500 bg-emerald-500/10 border-emerald-500/20",
      desc: "无缝直连 OpenAI ChatGPT 官方网站，支持登录个人账号，免费享受 GPT-4o 和 o1 模型。"
    },
    "claude": {
      name: "Claude 官方版",
      url: "https://claude.ai/new",
      badge: "原厂直连 • 免 API 费",
      color: "text-orange-500 bg-orange-500/10 border-orange-500/20",
      desc: "直接访问 Anthropic Claude 官方网站，畅享最优质的 Sonnet 3.5 智能模型。"
    },
    "web-kimi": {
      name: "Kimi 官方版",
      url: "https://kimi.moonshot.cn/",
      badge: "原厂直连 • 免 API 费",
      color: "text-green-500 bg-green-500/10 border-green-500/20",
      desc: "直接访问 Moonshot Kimi 官方网站，体验强大的长上下文和智能搜索对话。"
    },
    "kimi": {
      name: "Kimi 官方版",
      url: "https://kimi.moonshot.cn/",
      badge: "原厂直连 • 免 API 费",
      color: "text-green-500 bg-green-500/10 border-green-500/20",
      desc: "直接访问 Moonshot Kimi 官方网站，体验强大的长上下文和智能搜索对话。"
    },
    "gemini": {
      name: "Gemini 官方版",
      url: "https://gemini.google.com/app",
      badge: "原厂直连 • 免 API 费",
      color: "text-indigo-500 bg-indigo-500/10 border-indigo-500/20",
      desc: "直接访问 Google Gemini 官方网站，畅享原生多模态 AI 服务。"
    },
    "qwen": {
      name: "通义千问 官方版",
      url: "https://tongyi.aliyun.com/qianwen/",
      badge: "原厂直连 • 免 API 费",
      color: "text-purple-500 bg-purple-500/10 border-purple-500/20",
      desc: "直接访问阿里云通义千问官方网站，体验先进的中文大语言模型服务。"
    },
    "doubao": {
      name: "豆包 官方版",
      url: "https://www.doubao.com/chat/",
      badge: "原厂直连 • 免 API 费",
      color: "text-blue-500 bg-blue-500/10 border-blue-500/20",
      desc: "直接访问字节跳动豆包官方网站，打通抖音内容生态，体验流畅的中文 AI 对话。"
    },
    "yuanbao": {
      name: "腾讯元宝 官方版",
      url: "https://yuanbao.tencent.com/",
      badge: "原厂直连 • 免 API 费",
      color: "text-emerald-500 bg-emerald-500/10 border-emerald-500/20",
      desc: "直接访问腾讯元宝官方网站，独家打通微信公众号生态与智能问答搜索。"
    },
    "xiaohongshu": {
      name: "小红书点点 官方版",
      url: "https://www.xiaohongshu.com/ai_chat",
      badge: "原厂直连 • 免 API 费",
      color: "text-rose-500 bg-rose-500/10 border-rose-500/20",
      desc: "直接访问小红书官方点点 AI，打通海量生活经验与真实好物种草笔记搜索。"
    },
    "haina": {
      name: "什么值得买·海纳 官方版",
      url: "https://ai.zhidemai.com/haina",
      badge: "原厂直连 • 免 API 费",
      color: "text-red-500 bg-red-500/10 border-red-500/20",
      desc: "直接访问什么值得买海纳消费助手，专注好价搜索、商品对比与选购决策。"
    },
    "openmaic": {
      name: "OpenMAIC 交互课堂",
      url: "https://open.maic.chat/",
      badge: "原厂直连 • 免 API 费",
      color: "text-cyan-500 bg-cyan-500/10 border-cyan-500/20",
      desc: "清华 OpenMAIC 开源多智能体交互课堂，生成多智能体沉浸式互动教学体验。"
    },
    "notebooklm": {
      name: "NotebookLM 官方版",
      url: "https://notebook.google.com",
      badge: "原厂直连 • 免 API 费",
      color: "text-amber-500 bg-amber-500/10 border-amber-500/20",
      desc: "Google 原生 AI 笔记与双播客研报助手。"
    },
    "longcat": {
      name: "LongCat AI 官方版",
      url: "https://longcat.chat/",
      badge: "原厂直连 • 免 API 费",
      color: "text-amber-500 bg-amber-500/10 border-amber-500/20",
      desc: "美团官方通用网页 AI 助手。"
    }
  };

  // 1. 优先提取当前 Agent 或当前 Session 绑定的真实动态 URL（绝对保真，绝不凭空篡改）
  const dynamicUrl = (
    currentAgent?.metadata?.url ||
    (currentAgent as any)?.url ||
    (currentSession as any)?.metadata?.url ||
    (currentSession as any)?.url
  ) as string | undefined;

  let currentConfig: { name: string; url: string; badge?: string; color?: string; desc: string } | null = null;

  // 2. 尝试从 Agent 实体真实 URL 构造
  if (dynamicUrl) {
    const rawName = currentAgent?.name || currentSession?.name || "官方 Web AI";
    const normalizedKey = (agentId || "").split("@")[0].toLowerCase();
    const preset = PRESET_CHATBOTS[normalizedKey];
    currentConfig = {
      name: preset?.name || `${rawName} 官方版`,
      url: dynamicUrl,
      badge: preset?.badge || "原厂直连 • 免 API 费",
      color: preset?.color || "text-primary bg-primary/10 border-primary/20",
      desc: currentAgent?.description || preset?.desc || `直接访问 ${rawName} 官方网站，畅享原生 AI 对话服务。`
    };
  }

  // 3. 若无动态 URL，尝试从静态预设字典按 ID/前缀匹配
  if (!currentConfig) {
    const normalizedKey = (agentId || "").split("@")[0].toLowerCase();
    const sessionKey = (sessionAgentId || "").split("@")[0].toLowerCase();
    currentConfig = PRESET_CHATBOTS[agentId] || PRESET_CHATBOTS[normalizedKey] || PRESET_CHATBOTS[sessionKey] || null;
  }

  // 4. 若仍未匹配，依据会话名或 Agent 名称进行精准分流（杜绝兜底硬写 DeepSeek 导致的张冠李戴）
  if (!currentConfig && (currentSession?.name || currentAgent?.name)) {
    const rawName = (currentSession?.name || currentAgent?.name || "").toLowerCase();
    if (rawName.includes("小红书") || rawName.includes("点点")) {
      currentConfig = PRESET_CHATBOTS["xiaohongshu"];
    } else if (rawName.includes("豆包")) {
      currentConfig = PRESET_CHATBOTS["doubao"];
    } else if (rawName.includes("元宝")) {
      currentConfig = PRESET_CHATBOTS["yuanbao"];
    } else if (rawName.includes("海纳") || rawName.includes("值得买")) {
      currentConfig = PRESET_CHATBOTS["haina"];
    } else if (rawName.includes("chatgpt") || rawName.includes("openai")) {
      currentConfig = PRESET_CHATBOTS["chatgpt"];
    } else if (rawName.includes("claude")) {
      currentConfig = PRESET_CHATBOTS["claude"];
    } else if (rawName.includes("kimi")) {
      currentConfig = PRESET_CHATBOTS["kimi"];
    } else if (rawName.includes("gemini")) {
      currentConfig = PRESET_CHATBOTS["gemini"];
    } else if (rawName.includes("千问") || rawName.includes("qwen")) {
      currentConfig = PRESET_CHATBOTS["qwen"];
    } else if (rawName.includes("openmaic")) {
      currentConfig = PRESET_CHATBOTS["openmaic"];
    } else if (rawName.includes("notebook")) {
      currentConfig = PRESET_CHATBOTS["notebooklm"];
    } else if (rawName.includes("longcat")) {
      currentConfig = PRESET_CHATBOTS["longcat"];
    } else if (rawName.includes("deepseek") && !rawName.includes("harness")) {
      currentConfig = PRESET_CHATBOTS["deepseek"];
    }
  }

  // 5. 最终保障：只有确实包含 deepseek 关键字的才分配 DeepSeek；非 DeepSeek 则保持自身名称，绝不盲目覆写
  if (!currentConfig) {
    const rawName = currentSession?.name || currentAgent?.name || "未知 Web AI";
    const isDeepSeek =
      agentId.toLowerCase().includes("deepseek") ||
      rawName.toLowerCase().includes("deepseek");

    if (isDeepSeek) {
      currentConfig = PRESET_CHATBOTS["deepseek"];
    } else {
      currentConfig = {
        name: rawName,
        url: dynamicUrl || "",
        badge: "官方 Web AI",
        color: "text-primary bg-primary/10 border-primary/20",
        desc: `访问 ${rawName} 官方网站。`
      };
    }
  }

  const handleOpenExternal = () => {
    window.open(currentConfig.url, "_blank", "noopener,noreferrer");
  };

  useEffect(() => {
    setIsLoading(true);

    // 超时自愈守护程序：加载 5 秒后，无论是否收到加载完毕事件，强制移除 Loading 遮罩
    // 确保绝对不让用户因网络超时卡死在 Loading 界面中，可以直接看到加载详情或网络报错
    const timer = setTimeout(() => {
      debugLog("[OfficialChatWindow] Loading timeout safeguard triggered, forcing off loading overlay.");
      setIsLoading(false);
    }, 5000);

    return () => clearTimeout(timer);
  }, [agentId]);

  const cleanupListenersRef = useRef<(() => void) | null>(null);

  const setupWebview = useCallback((node: any) => {
    if (cleanupListenersRef.current) {
      cleanupListenersRef.current();
      cleanupListenersRef.current = null;
    }
    webviewRef.current = node;
    if (!node) return;

    const onDomReady = () => setIsLoading(false);
    const onStartLoading = () => setIsLoading(true);
    const onStopLoading = () => setIsLoading(false);
    const onFailLoad = (e: any) => {
      // 过滤掉非主框架的加载失败，或者被中止（ERR_ABORTED: -3）的请求，避免在控制台报虚警
      if (!e.isMainFrame || e.errorCode === -3) {
        return;
      }
      console.warn("[Webview] Load failed:", e);
      setIsLoading(false);
    };
    const onCrashed = () => {
      console.error("[Webview] Webview process crashed");
      setIsLoading(false);
    };

    node.addEventListener("dom-ready", onDomReady);
    node.addEventListener("did-start-loading", onStartLoading);
    node.addEventListener("did-stop-loading", onStopLoading);
    node.addEventListener("did-fail-load", onFailLoad);
    node.addEventListener("crashed", onCrashed);

    cleanupListenersRef.current = () => {
      node.removeEventListener("dom-ready", onDomReady);
      node.removeEventListener("did-start-loading", onStartLoading);
      node.removeEventListener("did-stop-loading", onStopLoading);
      node.removeEventListener("did-fail-load", onFailLoad);
      node.removeEventListener("crashed", onCrashed);
    };
  }, []);

  useEffect(() => {
    return () => {
      if (cleanupListenersRef.current) {
        cleanupListenersRef.current();
        cleanupListenersRef.current = null;
      }
    };
  }, []);

  return (
    <div className="flex flex-col w-full h-full bg-premium-bg-main overflow-hidden relative">
      {/* 主页面渲染区 (全面屏 Full-bleed) */}
      <div className="flex-1 w-full min-h-0 relative bg-black/5">
        {!currentConfig.url ? (
          <div className="w-full h-full flex flex-col items-center justify-center p-8 text-center text-premium-text-secondary">
            <ShieldAlert className="w-12 h-12 text-amber-500/80 mb-3" />
            <h3 className="text-base font-bold text-premium-text-primary mb-1">{currentConfig.name}</h3>
            <p className="text-xs text-premium-text-tertiary">该智能体尚未配置官方访问网址 (URL)</p>
          </div>
        ) : isElectron && USE_NATIVE_VIEW && hasNativeViewApi() ? (
          /* ================= 新方案：原生 BrowserView 渲染原厂官网 + 本地采集（用户授权/仅本地） ================= */
          <NativeWebAgentView key={`${sessionId}-${currentConfig.url}`} agentId={agentId} url={currentConfig.url} title={currentConfig.name} />
        ) : isElectron ? (
          /* ================= 回退方案：<webview> 标签内嵌原厂官网 ================= */
          <div className="w-full h-full relative">
            <webview
              ref={setupWebview}
              key={`${sessionId}-${currentConfig.url}`}
              src={currentConfig.url}
              preload={preloadPath} // 👈 动态注入本地预加载绝对路径以启用双向协同通道
              partition={webAgentPartitionForUrl(currentConfig.url, agentId)}
              className="w-full h-full border-0"
              style={{ width: "100%", height: "100%" }}
              allowpopups="true"
            />

            {/* 精致的毛玻璃 Loading 遮罩 */}
            {isLoading && (
              <div className="absolute inset-0 flex items-center justify-center bg-premium-bg-main/60 backdrop-blur-md transition-all duration-300 pointer-events-none z-40">
                <div className="flex flex-col items-center gap-3.5 p-6 rounded-2xl bg-premium-bg-secondary/90 border border-premium-border/60 shadow-2xl max-w-xs text-center animate-in fade-in zoom-in-95 duration-200">
                  <div className="relative">
                    <RotateCw className="w-8 h-8 text-primary animate-spin" />
                    <div className="absolute inset-0 flex items-center justify-center">
                      <span className="w-2 h-2 bg-primary rounded-full animate-ping" />
                    </div>
                  </div>
                  <div className="space-y-1">
                    <h4 className="text-sm font-bold text-premium-text-primary">连接原生安全沙箱...</h4>
                    <p className="text-[10px] text-premium-text-tertiary leading-relaxed">
                      正在建立与 {currentConfig.name} 原厂网站的安全隔离会话，请稍候
                    </p>
                  </div>
                </div>
              </div>
            )}
          </div>
        ) : (
          /* ================= 浏览器模式：优雅的 Premium Fallback 提示页面 ================= */
          <div className="w-full h-full flex items-center justify-center p-4 sm:p-8 overflow-y-auto">
            <motion.div
              initial={{ opacity: 0, y: 15 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.4 }}
              className="max-w-xl w-full p-6 sm:p-8 rounded-3xl bg-premium-bg-secondary/80 border border-premium-border/60 shadow-2xl backdrop-blur-3xl text-center space-y-6 sm:space-y-8 relative overflow-hidden"
            >
              {/* 背景修饰性光晕 */}
              <div className="absolute -top-16 -right-16 w-36 h-36 rounded-full bg-primary/10 blur-3xl pointer-events-none" />
              <div className="absolute -bottom-16 -left-16 w-36 h-36 rounded-full bg-blue-500/10 blur-3xl pointer-events-none" />

              {/* 头部 Icon */}
              <div className="flex justify-center relative">
                <div className="w-20 h-20 rounded-2xl bg-premium-bg-main border border-premium-border flex items-center justify-center p-4 shadow-xl relative transform transition-transform hover:scale-105">
                  <AgentAvatar
                    agentId={agentId}
                    agentType={currentAgent?.type}
                    avatar={currentAgent?.avatar}
                    name={currentAgent?.name || currentConfig.name}
                    url={currentConfig.url}
                    size={48}
                    brandClassName="p-1"
                    textClassName="text-4xl select-none"
                  />
                  <span className="absolute -bottom-1.5 -right-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-amber-500 shadow-md">
                    <ShieldAlert className="w-3.5 h-3.5 text-white" />
                  </span>
                </div>
              </div>

              {/* 标题 & 描述 */}
              <div className="space-y-3">
                <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[10px] font-bold bg-amber-500/10 border border-amber-500/20 text-amber-500 tracking-wider">
                  ⚠️ 浏览器同源帧安全防护
                </div>
                <h3 className="text-xl sm:text-2xl font-extrabold tracking-tight text-premium-text-primary">
                  在 Eden 中直连官方 {currentConfig.name.split(" ")[0]}
                </h3>
                <p className="text-xs sm:text-sm text-premium-text-secondary leading-relaxed max-w-md mx-auto">
                  {currentConfig.desc}
                </p>
                <p className="text-[11px] text-premium-text-tertiary leading-relaxed bg-premium-bg-main/40 border border-premium-border/40 p-3 rounded-xl max-w-md mx-auto text-left">
                  💡 <strong>为什么在此处无法直接显示？</strong><br />
                  官方网站设置了极其严格的防护协议（<code>X-Frame-Options: deny</code>）。标准浏览器出于账号 and 隐私安全策略，<strong>100% 拒绝</strong>在网页框内以 iframe 形式加载此页面。
                </p>
              </div>

              {/* 三大优势 */}
              <div className="grid grid-cols-3 gap-3 text-left">
                <div className="p-3 rounded-xl border border-premium-border bg-premium-bg-main/30 space-y-1">
                  <div className="flex items-center gap-1 text-[11px] font-bold text-premium-text-primary">
                    <Zap className="w-3.5 h-3.5 text-primary shrink-0" />
                    <span>免 API 密钥</span>
                  </div>
                  <p className="text-[9px] text-premium-text-tertiary leading-relaxed">
                    直连官网，完全免费畅聊，彻底告别按 Token 付费。
                  </p>
                </div>
                <div className="p-3 rounded-xl border border-premium-border bg-premium-bg-main/30 space-y-1">
                  <div className="flex items-center gap-1 text-[11px] font-bold text-premium-text-primary">
                    <Cpu className="w-3.5 h-3.5 text-primary shrink-0" />
                    <span>独立沙箱</span>
                  </div>
                  <p className="text-[9px] text-premium-text-tertiary leading-relaxed">
                    在桌面版客户端内独立进程运行，完美防追踪隔离。
                  </p>
                </div>
                <div className="p-3 rounded-xl border border-premium-border bg-premium-bg-main/30 space-y-1">
                  <div className="flex items-center gap-1 text-[11px] font-bold text-premium-text-primary">
                    <Layout className="w-3.5 h-3.5 text-primary shrink-0" />
                    <span>完美融合</span>
                  </div>
                  <p className="text-[9px] text-premium-text-tertiary leading-relaxed">
                    保留 Eden 双栏优雅布局，无缝穿梭群聊与官网。
                  </p>
                </div>
              </div>

              {/* 动作按钮 */}
              <div className="flex flex-col sm:flex-row gap-3 justify-center items-center">
                <button
                  onClick={handleOpenExternal}
                  className="w-full sm:w-auto h-11 px-5 rounded-xl font-bold text-xs flex items-center justify-center gap-2 bg-primary text-primary-foreground shadow-lg shadow-primary/20 hover:opacity-90 active:scale-[0.98] transition-all shrink-0"
                >
                  <ExternalLink className="w-4 h-4" />
                  <span>直接在新窗口打开官网</span>
                </button>
                <button
                  onClick={() => alert("提示：请进入 Eden 项目根目录下的 /ahub-desktop 目录运行 'npm run build' 或 'npm run start'，即可启动完美内嵌 of 独立桌面端！")}
                  className="w-full sm:w-auto h-11 px-5 rounded-xl font-bold text-xs flex items-center justify-center gap-2 bg-premium-bg-main border border-premium-border/80 text-premium-text-secondary hover:text-premium-text-primary hover:bg-premium-bg-hover active:scale-[0.98] transition-all"
                >
                  <span>如何启动 Eden 桌面端？</span>
                </button>
              </div>
            </motion.div>
          </div>
        )}
      </div>
    </div>
  );
}
