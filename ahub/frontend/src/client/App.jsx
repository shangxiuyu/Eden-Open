/**
 * [INPUT]: 依赖 react-router-dom，依赖 @/components/layout、@/pages
 * [OUTPUT]: 对外提供 App 根组件
 * [POS]: src/ 的应用入口，配置路由和全局布局
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import { BrowserRouter, Routes, Route, useLocation, Navigate, useNavigate, useParams } from "react-router-dom";
import { AnimatePresence } from "framer-motion";
import { Loader2 } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Sidebar } from "@/components/layout/Sidebar";
import { useAuthStore, installAuthFetch } from "@/store/authStore";
import { useEdenStore } from "@/store/useEdenStore";
import { useUiSettingsStore } from "@/store/uiSettingsStore";
import { registerAuthSessionCleanup } from "@/services/authSessionLifecycle";
import { cn } from "@/lib/utils";
import { webSocketService } from "@/services/WebSocketService";
import { useSeedSync } from "@/hooks/useSeedSync";
import { workerTimer } from "@/utils/workerTimer";
import { ImagePreviewModal } from "@/components/common/ImagePreviewModal";
// import { BackgroundWebviewBridge } from "@/components/layout/BackgroundWebviewBridge";

// Install the bearer-token fetch interceptor before any component fires a
// request, so all /api/* calls carry the access token and auto-refresh on 401.
installAuthFetch();
registerAuthSessionCleanup(async () => {
  webSocketService.shutdown();
  await useEdenStore.getState().clearTenantState();
});

const lazyNamed = (loader, exportName) =>
  lazy(() => loader().then((module) => ({ default: module[exportName] })));

const DesignSystemPage = lazyNamed(() => import("@/pages/DesignSystemPage"), "DesignSystemPage");
const LandingPage = lazyNamed(() => import("@/pages/LandingPage"), "LandingPage");
const WeChatLayout = lazyNamed(() => import("@/components/layout/WeChatLayout"), "WeChatLayout");
const TimelinePage = lazyNamed(() => import("@/pages/TimelinePage"), "TimelinePage");
const AgentsPage = lazyNamed(() => import("@/pages/AgentsPage"), "AgentsPage");
const SkillsConfigPage = lazyNamed(() => import("@/pages/SkillsConfigPage"), "SkillsConfigPage");
const LoginPage = lazyNamed(() => import("@/pages/LoginPage"), "LoginPage");
const MinePage = lazyNamed(() => import("@/pages/MinePage"), "MinePage");
const AboutEdenPage = lazyNamed(() => import("@/pages/AboutEdenPage"), "AboutEdenPage");
const WalletPage = lazyNamed(() => import("@/pages/WalletPage"), "WalletPage");
const SeedPage = lazyNamed(() => import("@/pages/SeedPage"), "SeedPage");
const TreePage = lazyNamed(() => import("@/pages/TreePage"), "TreePage");
const AIHeartbeatPage = lazyNamed(() => import("@/pages/AIHeartbeatPage"), "AIHeartbeatPage");
const ModelsPage = lazyNamed(() => import("@/pages/ModelsPage"), "ModelsPage");
const McpsPage = lazyNamed(() => import("@/pages/McpsPage"), "McpsPage");
const MiniProgramsTabPane = lazyNamed(() => import("@/components/features/MiniProgramsTabPane"), "MiniProgramsTabPane");
const OfficialAccountPage = lazyNamed(() => import("@/components/features/OfficialAccountPage"), "OfficialAccountPage");
const MPRunnerPage = lazyNamed(() => import("@/components/features/MPRunnerPage"), "MPRunnerPage");

function AgentRouteRedirect() {
  const { id } = useParams();
  return <Navigate to={id ? `/agents?id=${encodeURIComponent(id)}` : "/agents"} replace />;
}

function RouteFallback() {
  return (
    <div className="min-h-[240px] w-full flex items-center justify-center bg-background text-muted-foreground">
      <Loader2 className="w-5 h-5 animate-spin" />
    </div>
  );
}

function SuspendedRoutes({ children }) {
  return <Suspense fallback={<RouteFallback />}>{children}</Suspense>;
}

function ProtectedRoute({ children }) {
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const ready = useAuthStore((state) => state.ready);
  const location = useLocation();

  // Wait for the silent refresh (bootstrap) to resolve before deciding, so a
  // returning user isn't bounced to /login while their session is restored.
  if (!ready) {
    return (
      <div className="min-h-screen w-full flex items-center justify-center bg-background text-muted-foreground">
        <Loader2 className="w-6 h-6 animate-spin" />
      </div>
    );
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return children;
}

function App() {
  return (
    <BrowserRouter>
      <AppContent />
    </BrowserRouter>
  );
}

import { MobileHeader } from "@/components/layout/MobileHeader";
import { MobileNav } from "@/components/layout/MobileNav";

import { useThemeStore } from "@/store/themeStore";

function AppContent() {
  const location = useLocation();
  const navigate = useNavigate();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const authToken = useAuthStore((state) => state.token);
  const [cloudAuthNotice, setCloudAuthNotice] = useState(null);
  const theme = useThemeStore((state) => state.theme);
  const themePreference = useThemeStore((state) => state.themePreference);
  const applySystemTheme = useThemeStore((state) => state.applySystemTheme);
  const activeSessionId = useEdenStore((state) => state.activeSessionId);
  const discoverSubpageOpen = useEdenStore((state) => state.discoverSubpageOpen);
  const isAboutEdenPage = location.pathname === "/about-eden";
  const isMiniProgramRunnerPage = location.pathname.startsWith("/mp-runner/");
  const isStandaloneMiniProgramRunnerPage =
    isMiniProgramRunnerPage &&
    new URLSearchParams(location.search).get("standalone") === "1";
  const isElectron =
    typeof window !== "undefined" &&
    Boolean(
      window.navigator?.userAgent?.toLowerCase().includes("electron") ||
      window.ahubDesktop
    );
  const isFullScreenMobilePage =
    isAboutEdenPage ||
    isMiniProgramRunnerPage ||
    ["/tree", "/seed", "/context", "/wallet", "/ai-heartbeat"].includes(location.pathname);

  useSeedSync();

  // On launch, try a silent re-login from the persisted refresh token so a
  // returning user skips the password prompt (only the first login needs it).
  useEffect(() => {
    useAuthStore.getState().bootstrap();
  }, []);

  // Initialize WebSocket connection & event-driven cloud group sync when authenticated
  useEffect(() => {
    if (!isAuthenticated) return;
    webSocketService.init();

    // 终极事件驱动同步：
    // - ok_push：本地后端已连上 VPS SSE 推送（cloud_groups_updated 经本地 WS 秒推），彻底停掉定时轮询；
    // - ok_poll：兼容尚未升级 /api/social/events 的旧版 VPS，平滑降级为 5s 低频兜底；
    // - unauthenticated：纯本地未登云端，静默停止，0 请求；
    // - token_expired：登录态过期，停止同步并弹一次轻提示；
    // - error：网络抖动按指数退避（4s → 8s → 16s → 32s → 60s）。
    let cancelled = false;
    let timerId = null;
    let inFlight = false;
    let pausedForAuth = false;
    let pushModeActive = false;
    let expiredNotified = false;
    let consecutiveFailures = 0;
    let lastSyncedAt = 0;
    const FALLBACK_POLL_MS = 5000;
    const ERROR_BASE_MS = 4000;
    const MAX_BACKOFF_MS = 60000;
    const FOCUS_RESYNC_MIN_INTERVAL_MS = 60000;

    const clearScheduled = () => {
      if (timerId !== null) {
        workerTimer.clearTimeout(timerId);
        timerId = null;
      }
    };

    const scheduleNext = (delayMs) => {
      if (cancelled) return;
      clearScheduled();
      timerId = workerTimer.setTimeout(runSync, delayMs);
    };

    const runSync = async () => {
      if (cancelled || inFlight) return;
      inFlight = true;
      let status = "error";
      try {
        status = await useEdenStore.getState().syncCloudGroups();
      } finally {
        inFlight = false;
      }
      if (cancelled) return;

      if (status === "unauthenticated" || status === "token_expired") {
        pausedForAuth = true;
        pushModeActive = false;
        clearScheduled();
        if (status === "token_expired" && !expiredNotified) {
          expiredNotified = true;
          setCloudAuthNotice("云端登录态已过期，已暂停云端群聊同步，请重新登录云端账号");
        }
        return;
      }

      pausedForAuth = false;
      if (status === "ok_push" || status === "ok_poll") {
        consecutiveFailures = 0;
        lastSyncedAt = Date.now();
        if (expiredNotified) {
          expiredNotified = false;
          setCloudAuthNotice(null);
        }
        if (status === "ok_push") {
          // 推送通道在线，彻底关闭定时轮询
          pushModeActive = true;
          clearScheduled();
        } else {
          pushModeActive = false;
          scheduleNext(FALLBACK_POLL_MS);
        }
      } else {
        pushModeActive = false;
        consecutiveFailures = Math.min(consecutiveFailures + 1, 4);
        const backoffMs = Math.min(MAX_BACKOFF_MS, ERROR_BASE_MS * Math.pow(2, consecutiveFailures - 1));
        scheduleNext(backoffMs);
      }
    };

    const handleResumeProbe = () => {
      if (cancelled) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      if (pausedForAuth) {
        runSync();
        return;
      }
      if (pushModeActive && Date.now() - lastSyncedAt >= FOCUS_RESYNC_MIN_INTERVAL_MS) {
        runSync();
      }
    };

    const handleExternalSyncSuccess = (e) => {
      if (cancelled) return;
      const pushActive = Boolean(e?.detail?.pushActive);
      pausedForAuth = false;
      consecutiveFailures = 0;
      lastSyncedAt = Date.now();
      if (expiredNotified) {
        expiredNotified = false;
        setCloudAuthNotice(null);
      }
      if (pushActive) {
        pushModeActive = true;
        clearScheduled();
      } else if (!pushModeActive && timerId === null) {
        scheduleNext(FALLBACK_POLL_MS);
      }
    };

    const handleCloudAuthExpired = () => {
      if (cancelled) return;
      pausedForAuth = true;
      pushModeActive = false;
      clearScheduled();
      if (!expiredNotified) {
        expiredNotified = true;
        setCloudAuthNotice("云端登录态已过期，已暂停云端群聊同步，请重新登录云端账号");
      }
    };

    window.addEventListener("focus", handleResumeProbe);
    document.addEventListener("visibilitychange", handleResumeProbe);
    window.addEventListener("eden:cloud-groups-synced", handleExternalSyncSuccess);
    window.addEventListener("eden:cloud-auth-expired", handleCloudAuthExpired);

    runSync();

    return () => {
      cancelled = true;
      clearScheduled();
      window.removeEventListener("focus", handleResumeProbe);
      document.removeEventListener("visibilitychange", handleResumeProbe);
      window.removeEventListener("eden:cloud-groups-synced", handleExternalSyncSuccess);
      window.removeEventListener("eden:cloud-auth-expired", handleCloudAuthExpired);
    };
  }, [isAuthenticated, authToken]);

  useEffect(() => {
    if (!cloudAuthNotice) return;
    const t = window.setTimeout(() => setCloudAuthNotice(null), 6000);
    return () => window.clearTimeout(t);
  }, [cloudAuthNotice]);

  useEffect(() => {
    window.ahubDesktop?.setRoute?.(location.pathname);
  }, [location.pathname]);

  useEffect(() => {
    const handleEdenNavigate = (e) => {
      const targetPath = e?.detail?.path;
      if (targetPath) {
        navigate(targetPath);
      }
    };
    window.addEventListener("eden:navigate", handleEdenNavigate);
    return () => window.removeEventListener("eden:navigate", handleEdenNavigate);
  }, [navigate]);

  // 登录页保留公开访问；应用入口统一进入聊天室。
  const isPublicPage = location.pathname === "/login";

  // Sync theme to body and root for global access (Dialogs, Portals, Tailwind dark, etc.)
  const mode = useThemeStore((state) => state.mode);
  useEffect(() => {
    // Remove old theme classes
    const classesToRemove = Array.from(document.body.classList).filter((c) =>
      c.startsWith("theme-")
    );
    classesToRemove.forEach((c) => {
      document.body.classList.remove(c);
      document.documentElement.classList.remove(c);
    });
    // Add new theme class
    document.body.classList.add(`theme-${theme}`);
    document.documentElement.classList.add(`theme-${theme}`);
    if (theme === "dark" || theme.startsWith("dark-")) {
      document.body.classList.add("dark");
      document.documentElement.classList.add("dark");
    } else {
      document.body.classList.remove("dark");
      document.documentElement.classList.remove("dark");
    }
  }, [theme]);

  useEffect(() => {
    if (mode !== "system" && themePreference !== "system") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const sync = () => applySystemTheme(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, [mode, themePreference, applySystemTheme]);

  // Sync font size to root html dataset
  const fontSize = useUiSettingsStore((state) => state.fontSize || "small");
  useEffect(() => {
    document.documentElement.dataset.fontSize = fontSize;
  }, [fontSize]);

  // 从小程序列表或分享入口新开的窗口只承载小程序本身，不复用 Eden 主导航。
  if (isStandaloneMiniProgramRunnerPage) {
    return (
      <div className="w-screen h-screen overflow-hidden bg-transparent text-foreground relative flex flex-col">
        {/* macOS 交通灯沉浸式窗口拖拽区域（绝对定位悬浮在顶部，透明不占位撑开黑条） */}
        {isElectron && (
          <div
            aria-hidden="true"
            className="absolute top-0 left-0 right-0 h-6 z-50 select-none pointer-events-none"
          >
            <div
              className="w-full h-full pointer-events-auto"
              style={{ WebkitAppRegion: "drag" }}
            />
          </div>
        )}
        <div className="w-full h-full min-h-0 flex flex-col relative">
          <AnimatePresence mode="wait">
            <SuspendedRoutes>
              <Routes location={location} key={`${location.pathname}${location.search}`}>
                <Route
                  path="/mp-runner/:sessionId/:appId"
                  element={<MPRunnerPage />}
                />
              </Routes>
            </SuspendedRoutes>
          </AnimatePresence>
        </div>
      </div>
    );
  }

  // 公众号文章深链阅读模式：从聊天卡片打开某一篇文章时隐藏全局侧边导航。
  if (location.pathname === "/articles" && new URLSearchParams(location.search).has("articleId")) {
    return (
      <div className="w-screen h-screen overflow-hidden bg-background text-foreground">
        <AnimatePresence mode="wait">
          <SuspendedRoutes>
            <Routes location={location} key={`${location.pathname}${location.search}`}>
              <Route
                path="/articles"
                element={
                  <ProtectedRoute>
                    <OfficialAccountPage />
                  </ProtectedRoute>
                }
              />
            </Routes>
          </SuspendedRoutes>
        </AnimatePresence>
      </div>
    );
  }

  // 官网首页完全公开，无需登录，根路径 /、/landing、/home 打开即为 MotherDuck 风格官网
  const isLandingPage =
    location.pathname === "/" ||
    location.pathname === "/landing" ||
    location.pathname === "/home";

  // 官网首页独立全屏展示，不挂内部侧边栏和工作台容器
  if (isLandingPage) {
    return (
      <div className="min-h-screen w-full bg-[#F4EFEA] text-[#2A2826]">
        <AnimatePresence mode="wait">
          <SuspendedRoutes>
            <LandingPage />
          </SuspendedRoutes>
        </AnimatePresence>
      </div>
    );
  }

  // 登录页只展示登录模块本体，不挂全局导航和页脚。
  if (isPublicPage) {
    return (
      <div className="h-screen w-screen overflow-hidden bg-transparent text-foreground transition-colors duration-300">
        <AnimatePresence mode="wait">
          <SuspendedRoutes>
            <Routes location={location} key={location.pathname}>
              <Route path="/login" element={<LoginPage />} />
            </Routes>
          </SuspendedRoutes>
        </AnimatePresence>
      </div>
    );
  }

  // 登录后的应用内页面布局
  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-background text-foreground transition-colors duration-300">
      {/* 桌面端側邊欄 - 移动端隐藏 */}
      <Sidebar className="hidden md:flex" />

      {/* 移动端 Header - 桌面端隐藏 - 仅在非详情页显示 */}
      {location.pathname === "/chatroom" && !activeSessionId && <MobileHeader />}

      <main className="flex-1 flex flex-col min-w-0 overflow-hidden h-screen">
        <div
          data-drag-scroll
          className={cn(
            "flex-1 min-h-0",
            isFullScreenMobilePage || location.pathname === "/agents" || location.pathname === "/timeline"
              ? "flex flex-col h-full overflow-hidden pb-0"
              : "overflow-y-auto pb-16 md:pb-0",
            location.pathname === "/chatroom" && activeSessionId ? "pb-0" : ""
          )}
        >
          <AnimatePresence mode="wait">
            <SuspendedRoutes>
              <Routes location={location} key={location.pathname}>
                <Route path="/" element={<LandingPage />} />
                <Route path="/landing" element={<LandingPage />} />
                <Route path="/home" element={<LandingPage />} />
                <Route path="/design-system" element={<DesignSystemPage />} />

                {/* 受保护路由 */}
                <Route
                  path="/chatroom"
                  element={
                    <ProtectedRoute>
                      <WeChatLayout />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/timeline"
                  element={
                    <ProtectedRoute>
                      <TimelinePage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/agents"
                  element={
                    <ProtectedRoute>
                      <AgentsPage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/agents/:id"
                  element={
                    <ProtectedRoute>
                      <AgentRouteRedirect />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/miniprograms"
                  element={
                    <ProtectedRoute>
                      <MiniProgramsTabPane />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/mp-runner/:sessionId/:appId"
                  element={<MPRunnerPage />}
                />
                <Route
                  path="/articles"
                  element={
                    <ProtectedRoute>
                      <OfficialAccountPage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/skills"
                  element={
                    <ProtectedRoute>
                      <SkillsConfigPage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/models"
                  element={
                    <ProtectedRoute>
                      <ModelsPage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/mcps"
                  element={
                    <ProtectedRoute>
                      <McpsPage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/mine"
                  element={
                    <ProtectedRoute>
                      <MinePage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/about-eden"
                  element={
                    <ProtectedRoute>
                      <AboutEdenPage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/wallet"
                  element={
                    <ProtectedRoute>
                      <WalletPage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/seed"
                  element={
                    <ProtectedRoute>
                      <SeedPage />
                    </ProtectedRoute>
                  }
                />
                {/* 旧路由保留，避免历史链接与书签失效 */}
                <Route path="/context" element={<Navigate to="/seed" replace />} />
                <Route
                  path="/tree"
                  element={
                    <ProtectedRoute>
                      <TreePage />
                    </ProtectedRoute>
                  }
                />
                <Route
                  path="/ai-heartbeat"
                  element={
                    <ProtectedRoute>
                      <AIHeartbeatPage />
                    </ProtectedRoute>
                  }
                />
              </Routes>
            </SuspendedRoutes>
          </AnimatePresence>
        </div>
      </main>

      {/* 移动端底部导航 - 桌面端隐藏；进入聊天详情或发现页二级子页面时隐藏 */}
      {!(location.pathname === "/chatroom" && activeSessionId) && !discoverSubpageOpen && !isFullScreenMobilePage && <MobileNav />}

      {/* 全局图片放大预览弹窗（Lightbox） */}
      <ImagePreviewModal />

      {/* 云端登录态过期一次性轻提示 */}
      {cloudAuthNotice && (
        <div
          role="status"
          className="fixed top-4 right-4 z-[9999] flex items-center gap-3 rounded-xl border border-amber-500/30 bg-background/95 px-4 py-2.5 text-sm text-foreground shadow-lg backdrop-blur"
        >
          <span>{cloudAuthNotice}</span>
          <button
            type="button"
            onClick={() => setCloudAuthNotice(null)}
            className="text-xs text-muted-foreground hover:text-foreground"
            aria-label="关闭提示"
          >
            ✕
          </button>
        </div>
      )}

      {/* 方案三：隐藏式网页背景桥接调度器 */}
      {/* {isAuthenticated && <BackgroundWebviewBridge />} */}
    </div>
  );
}

export default App;
