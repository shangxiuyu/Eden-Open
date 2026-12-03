import React, { useEffect, useImperativeHandle, useRef, useState } from "react";
import { Play, RefreshCw, AlertCircle } from "lucide-react";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { useMiniProgramAgentInviteGateway } from "~/components/common/MiniProgramAgentInviteGateway";
import { useMiniProgramOpenGateway } from "~/components/common/useMiniProgramOpenGateway";
import { miniProgramIconSrc } from "~/utils/miniProgramIcons";
import { NativeWebHost } from "~/components/common/NativeWebHost";

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const debugLog = (...args: unknown[]) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

const STARTUP_STAGES = [
  "正在唤醒小程序运行沙箱...",
  "正在分配本地网络通信端口...",
  "正在装载数据与通信协议...",
  "正在同步会话上下文与状态...",
  "即将就绪，正在准备渲染界面...",
];

const STARTUP_STATUS_POLL_MS = 2000;
const STARTUP_TIMEOUT_MS = 15000;

export interface MiniProgramRunnerFrameHandle {
  refresh: () => void;
}

interface MiniProgramRunnerFrameProps {
  appId: string;
  sessionId: string;
  className?: string;
  missingClassName?: string;
  loadingText?: string;
}

export const MiniProgramRunnerFrame = React.forwardRef<MiniProgramRunnerFrameHandle, MiniProgramRunnerFrameProps>(
  ({ appId, sessionId, className = "", missingClassName = "", loadingText = "正在初始化沙箱运行容器..." }, ref) => {
    const iframeRef = useRef<HTMLIFrameElement>(null);
    const [isLoading, setIsLoading] = useState(true);
    const [isStarting, setIsStarting] = useState(false);
    const [startTimedOut, setStartTimedOut] = useState(false);
    const [stageIndex, setStageIndex] = useState(0);

    const miniPrograms = useEdenStore((state) => state.miniPrograms);
    const miniProgramStates = useEdenStore((state) => state.miniProgramStates);
    const mpRuntimeStatus = useEdenStore((state) => state.mpRuntimeStatus);

    const app = miniPrograms.find((p) => p.id === appId);
    const appState = miniProgramStates[appId] || {};
    const runtime = mpRuntimeStatus[appId] || app?.runtime || null;
    const isRunning = runtime?.status === "running";
    const hasBackend = !!app?.hasBackend;
    const serveUi = !!app?.serveUi;
    const iconSrc = miniProgramIconSrc(app);

    const { handleMiniProgramMessage, inviteGateway } = useMiniProgramAgentInviteGateway({
      iframeRef,
      sessionId,
      appId,
      appName: app?.name,
      appDescription: app?.description,
      appAvatar: app?.avatar || app?.icon || app?.coverImage,
      appVersion: app?.version,
    });

    const { handleMiniProgramMessage: handleOpenGatewayMessage, cashierModal } = useMiniProgramOpenGateway({
      iframeRef,
      appId,
      appName: app?.name,
      appIcon: iconSrc,
    });

    const syncAppContext = React.useCallback(() => {
      if (!sessionId || !appId) return;
      wsClient.getMiniPrograms();
      wsClient.getMiniProgramState(sessionId, appId);
      wsClient.getMpRuntimeStatus(appId);
    }, [sessionId, appId]);

    const requestStart = React.useCallback(() => {
      if (!appId) return;
      setStartTimedOut(false);
      setIsStarting(true);
      wsClient.startMiniProgram(appId);
    }, [appId]);

    useEffect(() => {
      setIsStarting(false);
      setStartTimedOut(false);
      syncAppContext();
    }, [syncAppContext]);

    useEffect(() => {
      return () => {
        if (sessionId && appId && app?.resetStateOnClose) {
          wsClient.syncMiniProgramState(sessionId, appId, {});
        }
      };
    }, [sessionId, appId, app?.resetStateOnClose]);

    useEffect(() => {
      if (!appId || !hasBackend || isRunning || isStarting || startTimedOut || runtime?.status === "error") return;
      requestStart();
    }, [appId, hasBackend, isRunning, isStarting, startTimedOut, runtime?.status, requestStart]);

    // Recover automatically if WebSocket reconnects while waiting for startup.
    useEffect(() => {
      if (typeof wsClient.subscribeConnection !== "function") return;
      let prevConnected: boolean | null = null;
      return wsClient.subscribeConnection((connected) => {
        const reconnected = prevConnected === false && connected;
        prevConnected = connected;
        if (!reconnected) return;
        syncAppContext();
        if (appId && hasBackend && !isRunning && !startTimedOut && runtime?.status !== "error") {
          setIsStarting(true);
          wsClient.startMiniProgram(appId);
        }
      });
    }, [appId, hasBackend, isRunning, startTimedOut, runtime?.status, syncAppContext]);

    // Poll status and enforce a bounded startup wait so lost pushes never lock the UI.
    useEffect(() => {
      if (!appId || !hasBackend || isRunning || !isStarting) return;
      const pollTimer = setInterval(() => {
        wsClient.getMpRuntimeStatus(appId);
      }, STARTUP_STATUS_POLL_MS);
      const timeoutTimer = setTimeout(() => {
        setIsStarting(false);
        setStartTimedOut(true);
      }, STARTUP_TIMEOUT_MS);
      return () => {
        clearInterval(pollTimer);
        clearTimeout(timeoutTimer);
      };
    }, [appId, hasBackend, isRunning, isStarting]);

    const [cacheBuster, setCacheBuster] = useState(() => Date.now());

    // Cycle through stage messages when starting
    useEffect(() => {
      if (!isStarting) {
        setStageIndex(0);
        return;
      }
      const interval = setInterval(() => {
        setStageIndex((prev) => (prev + 1) % STARTUP_STAGES.length);
      }, 2400);
      return () => clearInterval(interval);
    }, [isStarting]);

    const handleRefresh = React.useCallback(() => {
      setIsLoading(true);
      setCacheBuster(Date.now());
      if (window.ahubNativeView?.reload) {
        window.ahubNativeView.reload(true);
      }
      if (iframeRef.current) {
        try {
          iframeRef.current.contentWindow?.location?.reload();
        } catch (_) { }
      }
    }, []);

    useImperativeHandle(ref, () => ({ refresh: handleRefresh }), [handleRefresh]);

    useEffect(() => {
      const handleReloadEvent = (e: Event) => {
        const customEvent = e as CustomEvent<{ appId?: string }>;
        if (!customEvent.detail?.appId || customEvent.detail.appId === appId) {
          if (!app || (hasBackend && !isRunning)) {
            syncAppContext();
            if (hasBackend && !isRunning) {
              requestStart();
            }
            return;
          }
          handleRefresh();
        }
      };
      window.addEventListener("ahub:reload-mini-program", handleReloadEvent);
      return () => window.removeEventListener("ahub:reload-mini-program", handleReloadEvent);
    }, [appId, hasBackend, isRunning, handleRefresh, syncAppContext, requestStart]);

    useEffect(() => {
      if (isRunning) {
        setStartTimedOut(false);
        if (isStarting) {
          setIsStarting(false);
          handleRefresh();
        }
        return;
      }
      if (runtime?.status === "error" && isStarting) {
        setIsStarting(false);
      }
    }, [isRunning, isStarting, runtime?.status, handleRefresh]);

    const handleStart = () => {
      requestStart();
    };

    useEffect(() => {
      const handleIframeMessage = (event: MessageEvent) => {
        if (event.source !== iframeRef.current?.contentWindow) return;

        const data = event.data;
        if (!data || typeof data !== "object") return;
        if (handleMiniProgramMessage(data)) return;
        if (handleOpenGatewayMessage(data)) return;

        if (data.method === "syncState" && data.params) {
          debugLog("[MiniProgramRunner] State sync from iframe:", data.params.state);
          wsClient.syncMiniProgramState(sessionId, appId, data.params.state);
        }

        if (data.method === "emitAction" && data.params) {
          const { action, data: actionData, targetSessionId } = data.params;
          debugLog(`[MiniProgramRunner] Action emitted from iframe: ${action}`, actionData);
          wsClient.emitMiniProgramAction(sessionId, appId, action, actionData, targetSessionId);
        }
      };

      window.addEventListener("message", handleIframeMessage);
      return () => window.removeEventListener("message", handleIframeMessage);
    }, [sessionId, appId, handleMiniProgramMessage]);

    useEffect(() => {
      if (iframeRef.current && iframeRef.current.contentWindow && !isLoading) {
        debugLog("[MiniProgramRunner] Syncing state to iframe");
        iframeRef.current.contentWindow.postMessage(
          {
            method: "syncState",
            params: { state: appState },
          },
          "*"
        );
      }
    }, [appState, isLoading]);

    const remoteTargetUrl = app?.url || app?.remoteUrl;
    const isRemote = (app?.appMode === "remote" || !!remoteTargetUrl) && !hasBackend;

    const buildRemoteUrlWithCacheBuster = (url: string) => {
      try {
        const parsed = new URL(url, window.location.href);
        parsed.searchParams.set("_t", String(cacheBuster));
        return parsed.toString();
      } catch {
        return url.includes("?") ? `${url}&_t=${cacheBuster}` : `${url}?_t=${cacheBuster}`;
      }
    };

    const appUrl = serveUi
      ? (isRunning && runtime?.port ? `http://127.0.0.1:${runtime.port}/` : "")
      : isRemote && remoteTargetUrl
        ? buildRemoteUrlWithCacheBuster(remoteTargetUrl)
        : `/mp/${appId}/index.html?_t=${cacheBuster}`;

    const isElectron =
      typeof window !== "undefined" &&
      (window.navigator?.userAgent?.includes("Electron") ||
        !!(window as any).electron ||
        !!(window as any).ahubDesktop);

    const handleIframeLoad = () => {
      setIsLoading(false);
      if (iframeRef.current && (iframeRef.current as any).contentWindow) {
        debugLog("[MiniProgramRunner] Iframe loaded, pushing initial state");
        (iframeRef.current as any).contentWindow.postMessage(
          {
            method: "syncState",
            params: { state: appState },
          },
          "*"
        );
      }
    };

    useEffect(() => {
      const el = iframeRef.current as any;
      const onReady = () => handleIframeLoad();
      if (el) {
        el.addEventListener?.("dom-ready", onReady);
        el.addEventListener?.("did-stop-loading", onReady);
        el.addEventListener?.("did-finish-load", onReady);
      }
      // 安全超时兜底：避免外部站点因三方脚本或慢速网络长时间卡在 loading 遮罩
      const fallbackTimer = setTimeout(() => {
        setIsLoading(false);
      }, 2500);

      return () => {
        clearTimeout(fallbackTimer);
        if (el) {
          el.removeEventListener?.("dom-ready", onReady);
          el.removeEventListener?.("did-stop-loading", onReady);
          el.removeEventListener?.("did-finish-load", onReady);
        }
      };
    }, [appUrl]);

    if (!app) {
      return (
        <div className={`relative flex h-full w-full flex-col items-center justify-center bg-background p-6 text-center text-muted-foreground ${missingClassName}`}>
          <div className="absolute -top-16 -left-16 h-64 w-64 rounded-full bg-primary/5 blur-3xl pointer-events-none" />
          <div className="absolute -bottom-16 -right-16 h-64 w-64 rounded-full bg-accent/5 blur-3xl pointer-events-none" />
          <div className="relative z-10 flex flex-col items-center rounded-2xl bg-card/60 p-8 border border-border/50 shadow-xl backdrop-blur-xl max-w-sm">
            <RefreshCw className="mb-4 h-8 w-8 animate-spin text-primary" />
            <div className="text-sm font-medium text-foreground">正在寻找小程序与会话...</div>
            <div className="mt-1 text-xs text-muted-foreground">{appId}</div>
          </div>
        </div>
      );
    }

    return (
      <div className={`relative h-full w-full min-h-0 flex flex-col overflow-hidden bg-background ${className}`}>
        {hasBackend && !isRunning ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-background px-6 text-center text-foreground overflow-hidden">
            {/* Theme-adaptive ambient background glow */}
            <div className="absolute -top-24 -left-24 h-80 w-80 rounded-full bg-primary/10 blur-3xl pointer-events-none animate-pulse" />
            <div className="absolute -bottom-24 -right-24 h-80 w-80 rounded-full bg-accent/10 blur-3xl pointer-events-none animate-pulse" style={{ animationDelay: "1.2s" }} />

            {/* Elevated glassmorphism card */}
            <div className="relative z-10 flex flex-col items-center p-8 max-w-sm w-full rounded-3xl bg-card/75 backdrop-blur-2xl border border-border/60 shadow-2xl">
              {/* App Icon Area */}
              <div className="relative flex items-center justify-center">
                {isStarting && (
                  <div className="absolute -inset-3 rounded-[28px] border-2 border-dashed border-primary/35 animate-[spin_24s_linear_infinite]" />
                )}
                <div className="relative h-20 w-20 rounded-2xl bg-card/90 border border-border/80 shadow-md p-2 flex items-center justify-center overflow-hidden">
                  <img
                    src={iconSrc}
                    alt={app.name || appId}
                    className="h-full w-full object-contain rounded-xl"
                  />
                </div>
              </div>

              {/* App Name and Info */}
              <h3 className="mt-5 text-base font-bold text-foreground tracking-tight line-clamp-1">
                {app.name || appId}
              </h3>
              <p className="mt-1 text-xs text-muted-foreground line-clamp-1 max-w-[240px]">
                {app.summary || app.description || "全栈智能体小程序"}
              </p>

              {/* Starting State: Dynamic Phase Stream & Inset Progress Bar */}
              {isStarting ? (
                <div className="mt-6 flex flex-col items-center w-full">
                  <div className="h-5 flex items-center justify-center text-xs font-medium text-primary transition-opacity duration-300">
                    {STARTUP_STAGES[stageIndex]}
                  </div>

                  {/* Micro-skeuomorphic Inset Progress Bar */}
                  <div className="w-52 h-1.5 bg-muted/60 rounded-full overflow-hidden mt-3 relative shadow-inner">
                    <div className="absolute inset-y-0 w-1/2 bg-gradient-to-r from-primary/50 via-primary to-accent rounded-full animate-[progress-slide_2s_infinite_ease-in-out]" />
                  </div>
                </div>
              ) : runtime?.status !== "error" ? (
                /* Not started / Timed out / Manual start CTA */
                <div className="mt-6 flex flex-col items-center gap-3 w-full">
                  <p className="text-xs text-muted-foreground">
                    {startTimedOut ? "唤醒超时，未收到运行状态回执，请点击重试" : "该全栈小程序需先启动后端沙箱服务"}
                  </p>
                  <button
                    onClick={handleStart}
                    className="flex h-10 items-center justify-center gap-2 rounded-xl bg-primary px-6 text-sm font-bold text-primary-foreground shadow-lg shadow-primary/20 hover:brightness-110 active:scale-95 transition-all cursor-pointer"
                  >
                    <Play size={15} className="fill-current" />
                    <span>{startTimedOut ? "重新唤醒" : "启动小程序"}</span>
                  </button>
                </div>
              ) : null}

              {/* Error State Banner & Retry */}
              {runtime?.status === "error" && (
                <div className="mt-5 flex flex-col items-center gap-2 w-full p-3 rounded-xl bg-destructive/10 border border-destructive/20 text-destructive text-xs">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <AlertCircle size={14} />
                    <span>启动遇到问题</span>
                  </div>
                  <div className="max-w-[240px] break-words text-[11px] opacity-90">
                    {runtime?.error || "服务启动异常，请检查网络或依赖配置"}
                  </div>
                  <button
                    onClick={handleStart}
                    className="mt-1 px-4 py-1.5 rounded-lg bg-destructive/20 hover:bg-destructive/30 text-destructive font-bold text-xs transition-colors cursor-pointer"
                  >
                    重试启动
                  </button>
                </div>
              )}
            </div>
          </div>
        ) : isRemote && isElectron ? (
          <NativeWebHost
            key={`${appId}-${appUrl}`}
            url={appUrl}
            meta={{
              agentId: appId,
              agentName: app?.name || appId,
              avatar: iconSrc,
              isMiniProgram: true,
              appId,
              reloadOnAttach: true,
            }}
          />
        ) : (
          <iframe
            ref={iframeRef}
            id="mp-iframe"
            src={appUrl}
            sandbox="allow-scripts allow-forms allow-popups allow-same-origin allow-modals allow-downloads allow-popups-to-escape-sandbox"
            className="block h-full w-full flex-1 border-none"
            style={{ width: "100%", height: "100%", minHeight: "100%" }}
            onLoad={handleIframeLoad}
          />
        )}

        {isLoading && !isRemote && !serveUi && (!hasBackend || isRunning) && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-background/85 backdrop-blur-md text-foreground z-10 pointer-events-none">
            <div className="relative flex items-center justify-center">
              <div className="h-10 w-10 rounded-full border-2 border-primary/20 border-t-primary animate-spin" />
            </div>
            <span className="text-xs font-medium tracking-wider text-muted-foreground">{loadingText}</span>
          </div>
        )}
        {inviteGateway}
        {cashierModal}
      </div>
    );
  }
);

MiniProgramRunnerFrame.displayName = "MiniProgramRunnerFrame";
