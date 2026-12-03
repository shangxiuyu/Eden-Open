import React, { useState, useEffect, useRef } from "react";
import {
  MessageSquare,
  AlertCircle,
  Copy,
  Check,
  Terminal,
  Loader2,
  Play,
} from "lucide-react";
import { harnessProfilesAPI } from "~/services/api/harnessProfiles";

export const HARNESS_CONVERSATION_SURFACE_PLUGIN_ID = "eden.harness-conversation";

interface HarnessConversationSurfaceProps {
  sessionId?: string;
  onExitSurface?: () => void;
  initialStatus?: "checking" | "connected" | "offline";
}

export function HarnessConversationSurface({
  onExitSurface,
  initialStatus = "checking",
}: HarnessConversationSurfaceProps) {
  const [targetUrl, setTargetUrl] = useState("http://127.0.0.1:3080");
  const [status, setStatus] = useState<"checking" | "connected" | "offline">(initialStatus);
  const [iframeKey, setIframeKey] = useState(0);
  const [copied, setCopied] = useState(false);
  const [startingService, setStartingService] = useState(false);
  const checkTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const checkConnection = async () => {
    setStatus("checking");
    try {
      const res = await harnessProfilesAPI.getWebUiStatus();
      if (res && res.running) {
        if (res.url) {
          setTargetUrl(res.url);
        }
        setStatus("connected");
      } else {
        setStatus("offline");
      }
    } catch {
      // 降级为 fetch 探活
      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 3500);
        await fetch(targetUrl, {
          mode: "no-cors",
          signal: controller.signal,
        });
        clearTimeout(timeoutId);
        setStatus("connected");
      } catch {
        setStatus("offline");
      }
    }
  };

  useEffect(() => {
    checkConnection();
    return () => {
      if (checkTimerRef.current) clearTimeout(checkTimerRef.current);
    };
  }, [iframeKey]);

  const handleReload = () => {
    setIframeKey((prev) => prev + 1);
    checkConnection();
  };

  const handleCopyCommand = () => {
    navigator.clipboard.writeText("dsh --profile web --port 3080");
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleOpenExternal = () => {
    window.open(targetUrl, "_blank", "noopener,noreferrer");
  };

  const handleAutoStartService = async () => {
    setStartingService(true);
    try {
      const res = await harnessProfilesAPI.startWebUi();
      if (!res.ok) {
        alert(`启动服务失败: ${res.error || "未知原因"}`);
        return;
      }
      if (res.url) {
        setTargetUrl(res.url);
      }
      handleReload();
    } catch (err: any) {
      alert(`启动服务异常: ${err?.message || err}`);
    } finally {
      setStartingService(false);
    }
  };

  return (
    <section className="absolute inset-0 z-10 flex min-h-0 flex-col bg-slate-50 dark:bg-[#0d1117] overflow-hidden text-slate-800 dark:text-slate-100">
      {/* 核心展示区 */}
      <div className="min-h-0 flex-1 relative w-full h-full">
        {status === "offline" ? (
          <div className="absolute inset-0 z-20 flex flex-col items-center justify-center p-6 text-center bg-slate-50/95 dark:bg-[#0d1117]/95 backdrop-blur-sm">
            <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-[#30363d] bg-white dark:bg-[#161b22] p-6 shadow-xl text-left">
              <div className="flex items-center gap-3 mb-4">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-500/10 text-amber-600 dark:bg-amber-500/20 dark:text-amber-400">
                  <AlertCircle className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                    DeepSeek Harness Web UI 服务未启动
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    无法连接至内置桌面端服务 {targetUrl}
                  </p>
                </div>
              </div>

              <div className="space-y-3 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                <p>
                  当前会话开启了原生 Web 视口（Surface），依赖 DeepSeek Harness 桌面客户端内置的 Web 服务（端口 3080）。
                </p>

                <div className="rounded-lg bg-slate-100 dark:bg-[#0d1117] p-3 border border-slate-200/80 dark:border-[#30363d]">
                  <div className="font-semibold text-slate-800 dark:text-slate-200 mb-1 flex items-center gap-1.5">
                    💡 您有两种使用方式：
                  </div>
                  <ul className="list-disc pl-4 space-y-1.5 text-slate-500 dark:text-slate-400">
                    <li>
                      <strong className="text-slate-700 dark:text-slate-300">直接对话（推荐）：</strong>
                      无需启动 3080 界面。点击下方「切回标准对话」，直接在伊甸园发送消息，系统会自动调用 DeepSeek Harness 进行响应。
                    </li>
                    <li>
                      <strong className="text-slate-700 dark:text-slate-300">启动原生界面：</strong>
                      点击下方「一键启动服务」拉起桌面端内置 Web 服务；如尚未安装 DeepSeek Harness，请先
                      <a
                        href="https://www.deepseek.com/harness/"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mx-1 font-medium text-blue-600 dark:text-blue-400 hover:underline"
                      >
                        前往官网下载安装包
                      </a>
                      ，或在终端运行：
                    </li>
                  </ul>
                  <div className="mt-2.5 flex items-center justify-between rounded bg-slate-200/70 dark:bg-[#161b22] px-2.5 py-1.5 font-mono text-[11px] text-slate-700 dark:text-slate-300">
                    <span className="flex items-center gap-1.5">
                      <Terminal className="h-3 w-3 text-slate-400" />
                      dsh --profile web --port 3080
                    </span>
                    <button
                      type="button"
                      onClick={handleCopyCommand}
                      className="flex items-center gap-1 text-[10px] text-blue-600 dark:text-blue-400 hover:underline"
                    >
                      {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                      {copied ? "已复制" : "复制"}
                    </button>
                  </div>
                </div>
              </div>

              <div className="mt-5 flex items-center justify-end gap-2.5 pt-2 border-t border-slate-100 dark:border-[#21262d]">
                <button
                  type="button"
                  onClick={handleReload}
                  className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-[#30363d] dark:text-slate-300 dark:hover:bg-[#21262d] transition-colors"
                >
                  重新尝试连接
                </button>
                <button
                  type="button"
                  disabled={startingService}
                  onClick={handleAutoStartService}
                  className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-emerald-500 transition-colors disabled:opacity-50"
                >
                  {startingService ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5 fill-current" />}
                  <span>{startingService ? "正在启动服务..." : "一键启动服务"}</span>
                </button>
                {onExitSurface && (
                  <button
                    type="button"
                    onClick={onExitSurface}
                    className="flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-blue-500 transition-colors"
                  >
                    <MessageSquare className="h-3.5 w-3.5" />
                    切回标准对话模式
                  </button>
                )}
              </div>
            </div>
          </div>
        ) : null}

        <iframe
          key={iframeKey}
          src={targetUrl}
          className="w-full h-full border-0 bg-white dark:bg-[#0d1117]"
          title="DeepSeek Harness Official UI"
          allow="clipboard-read; clipboard-write"
          onLoad={() => {
            // iframe 加载成功
            setStatus("connected");
          }}
        />
      </div>
    </section>
  );
}
