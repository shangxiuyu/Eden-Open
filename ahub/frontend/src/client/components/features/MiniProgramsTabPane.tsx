import React, { useState, useEffect, useMemo } from "react";
import { createPortal } from "react-dom";
import { useSearchParams } from "react-router-dom";
import {
  Package,
  Code,
  Download,
  CheckCircle,
  Cpu,
  Globe,
  Trash2,
  FolderOpen,
  Play,
  UploadCloud,
  User,
  Bot,
  Star,
  X,
  Tag,
  Pin,
  PinOff,
  Search,
  MoreHorizontal
} from "lucide-react";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import {
  getPinnedMiniPrograms,
  isMiniProgramPinned,
  MAX_PINNED_MINI_PROGRAMS,
  pinMiniProgram,
  unpinMiniProgram
} from "~/utils/pinnedMiniPrograms";
import { miniProgramIconSrc, miniProgramIconOnError } from "~/utils/miniProgramIcons";
import {
  buildStoreApps,
  fallbackStoreApps,
  isStoreAppUpdateAvailable,
  storeCategories,
  type StoreApp,
  type StoreCatalogItem
} from "~/utils/miniProgramStore";
import { MobileSearchButton } from "@/components/common/MobileSearchButton";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";

export const MAX_LOCAL_MINI_PROGRAMS = 30;
export const MAX_MARKET_MINI_PROGRAMS = 100;

// author 后端是 dict（{userId,name}），缺省为 {}。统一取其中的名字字符串，
// 直接渲染对象会触发 React #31（Objects are not valid as a React child）。
const authorLabel = (author: any): string =>
  (typeof author === "string" ? author : author?.name || author?.userId) || "";

interface MiniProgramsTabPaneProps {
  setMobileHeaderActions?: (node: React.ReactNode | null) => void;
}

export const MiniProgramsTabPane: React.FC<MiniProgramsTabPaneProps> = ({
  setMobileHeaderActions = undefined,
}) => {
  const [activeSubTab, setActiveSubTab] = useState<"local" | "shared">("local");
  const [searchQuery, setSearchQuery] = useState("");
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [activeCategory, setActiveCategory] = useState("全部");
  const [selectedMarketApp, setSelectedMarketApp] = useState<StoreApp | null>(null);
  const [downloadedApps, setDownloadedApps] = useState<string[]>([]);
  const [deployStatus, setDeployStatus] = useState<string | null>(null);
  const [activeMenuAppId, setActiveMenuAppId] = useState<string | null>(null);
  const [activeMenuAnchor, setActiveMenuAnchor] = useState<DOMRect | null>(null);
  const [, setPinnedVersion] = useState(0);
  const [searchParams, setSearchParams] = useSearchParams();

  const miniPrograms = useEdenStore((state) => state.miniPrograms);
  const activeSessionId = useEdenStore((state) => state.activeSessionId);
  const sessions = useEdenStore((state) => state.sessions);

  // Fetch mini-programs list from backend when page mounts
  useEffect(() => {
    wsClient.getMiniPrograms();
  }, []);

  useEffect(() => {
    if (!setMobileHeaderActions) return undefined;
    setMobileHeaderActions(
      <div className="flex items-center gap-1">
        <MobileSearchButton
          onClick={() => setMobileSearchOpen((open) => !open)}
          active={mobileSearchOpen || !!searchQuery}
          label="搜索小程序"
        />
      </div>
    );
    return () => setMobileHeaderActions(null);
  }, [setMobileHeaderActions, mobileSearchOpen, searchQuery]);

  // Global click to close dropdown menus
  useEffect(() => {
    const handleGlobalClick = () => {
      setActiveMenuAppId(null);
      setActiveMenuAnchor(null);
    };
    window.addEventListener("click", handleGlobalClick);
    return () => window.removeEventListener("click", handleGlobalClick);
  }, []);

  useEffect(() => {
    if (!activeMenuAppId) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setActiveMenuAppId(null);
        setActiveMenuAnchor(null);
      }
    };
    const onScroll = () => {
      setActiveMenuAppId(null);
      setActiveMenuAnchor(null);
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
    };
  }, [activeMenuAppId]);

  const activeMenuPlacement = useMemo(() => {
    if (!activeMenuAnchor) return null;
    const width = 176;
    const viewportWidth = typeof window !== "undefined" ? window.innerWidth : 0;
    const viewportHeight = typeof window !== "undefined" ? window.innerHeight : 0;
    const gap = 8;
    const spaceBelow = viewportHeight - activeMenuAnchor.bottom;
    const spaceAbove = activeMenuAnchor.top;
    const openUp = spaceBelow < 176 && spaceAbove > spaceBelow;
    const left = Math.max(12, Math.min(activeMenuAnchor.right - width, viewportWidth - width - 12));
    const top = openUp
      ? Math.max(12, activeMenuAnchor.top - 8 - 136)
      : Math.min(viewportHeight - 12, activeMenuAnchor.bottom + gap);
    return {
      left,
      top,
      openUp,
    };
  }, [activeMenuAnchor]);

  // The store list is the published catalog, enriched with the storefront copy
  // in utils/miniProgramStore. Until it answers -- and if it never does -- those
  // listings are the store, so the tab is never empty.
  const [storeApps, setStoreApps] = useState<StoreApp[]>(() => fallbackStoreApps());
  const [storeSource, setStoreSource] = useState<"loading" | "cloud" | "fallback">("loading");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch("/api/miniprograms/store");
        const data = await res.json().catch(() => ({}));
        const items: StoreCatalogItem[] = Array.isArray(data?.items) ? data.items : [];
        const merged = buildStoreApps(items);
        if (cancelled) return;
        if (merged.length > 0) {
          setStoreApps(merged);
          setStoreSource("cloud");
        } else {
          setStoreSource("fallback");
        }
      } catch (err) {
        console.error("[MiniProgramsTabPane] store catalog fetch failed:", err);
        if (!cancelled) setStoreSource("fallback");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const marketCategories = useMemo(() => storeCategories(storeApps), [storeApps]);

  const isLocalAtLimit = miniPrograms.length >= MAX_LOCAL_MINI_PROGRAMS;

  const handleDownload = async (app: StoreApp, forceUpdate = false) => {
    const localApp = miniPrograms.find((p) => p.id === app.id);
    const isInstalled = downloadedApps.includes(app.id) || Boolean(localApp);
    if (isInstalled && !forceUpdate) {
      openMiniProgram(app.id);
      return;
    }

    if (!isInstalled && isLocalAtLimit) {
      setDeployStatus(`个人小程序数量已达到上限（最多 ${MAX_LOCAL_MINI_PROGRAMS} 个），请先删除部分本地小程序后再获取部署。`);
      return;
    }

    // A hosted app is never downloaded: acquiring it writes a shortcut into the
    // user's own mini-programs, and its UI keeps being served from its host.
    setDeployStatus(
      forceUpdate
        ? `正在将「${app.name}」更新到 v${app.version}（保留本地数据）...`
        : app.remote
          ? `正在将「${app.name}」添加到我的小程序...`
          : `正在将「${app.name}」安装部署至本地小程序工作区...`
    );

    try {
      // A hosted app is added as a shortcut rather than downloaded, and with no
      // catalog published the backend has nothing to build that shortcut from.
      // These are the same fields this card was rendered from, and the backend
      // only falls back to them when there is no catalog at all.
      const body: Record<string, any> = { appId: app.id };
      if (forceUpdate) {
        body.force = true;
      }
      if (app.remote) {
        body.name = app.name;
        body.description = app.description;
        body.version = app.version;
        body.author = app.author;
        body.entryUrl = app.entryUrl;
      }
      const res = await fetch("/api/miniprograms/install", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data?.success) {
        setDownloadedApps((prev) => (prev.includes(app.id) ? prev : [...prev, app.id]));
        setDeployStatus(
          forceUpdate
            ? `成功！「${app.name}」已更新至 v${app.version}（本地数据已保留）。`
            : app.remote
              ? `成功！「${app.name}」已添加到我的小程序。`
              : `成功！「${app.name}」已安装部署完毕，随时可在本地小程序中打开与二创。`
        );
        wsClient.getMiniPrograms();
        setTimeout(() => {
          setDeployStatus(null);
        }, 3000);
      } else {
        setDeployStatus(data?.error || `获取「${app.name}」失败，请检查网络后重试。`);
        setTimeout(() => {
          setDeployStatus(null);
        }, 4000);
      }
    } catch (err: any) {
      console.error("[MiniProgramsTabPane] install failed:", err);
      setDeployStatus(`获取「${app.name}」失败: ${err?.message || "网络异常"}`);
      setTimeout(() => {
        setDeployStatus(null);
      }, 4000);
    }
  };

  const filteredLocalApps = miniPrograms.filter(
    (app) => fuzzyMatchFields([app.name, app.id], searchQuery)
  );

  // 小程序商场（共享应用）限制最多 100 个
  const visibleSharedApps = useMemo(() => {
    return storeApps.slice(0, MAX_MARKET_MINI_PROGRAMS);
  }, [storeApps]);

  const filteredSharedApps = useMemo(() => {
    return visibleSharedApps.filter((app) => {
      const matchesCategory = activeCategory === "全部" || app.category === activeCategory;
      const matchesQuery = fuzzyMatchFields(
        [app.name, app.description, authorLabel(app.author), app.category, ...(app.tags || [])],
        searchQuery
      );
      return matchesCategory && matchesQuery;
    });
  }, [visibleSharedApps, activeCategory, searchQuery]);

  const openLocalPath = async (path?: string) => {
    if (!path) return;
    try {
      const res = await fetch(`/api/fs/open?path=${encodeURIComponent(path)}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data?.success === false) {
        setDeployStatus(data?.error || "打开文件失败");
        setTimeout(() => setDeployStatus(null), 2500);
      }
    } catch (e) {
      console.error("[MiniProgramsTabPane] failed to open local path", e);
      setDeployStatus("打开文件失败");
      setTimeout(() => setDeployStatus(null), 2500);
    }
  };

  const openMiniProgram = (appId: string) => {
    const app = miniPrograms.find((p) => p.id === appId);
    const remoteUrl = app?.url || app?.remoteUrl;
    const isRemote = (app?.appMode === "remote" || !!remoteUrl) && !app?.hasBackend;

    if (isRemote && remoteUrl && typeof (window as any).ahubDesktop?.openMiniProgram === "function") {
      (window as any).ahubDesktop
        .openMiniProgram(appId, remoteUrl, app?.name || appId)
        .catch((err: any) => {
          console.error("[MiniProgramsTabPane] openMiniProgram via desktop failed, falling back:", err);
          const fallbackSessId = activeSessionId || (sessions && sessions.length > 0 ? sessions[0].id : "default-session");
          window.open(
            `/mp-runner/${encodeURIComponent(fallbackSessId)}/${encodeURIComponent(appId)}?standalone=1`,
            "_blank"
          );
        });
      return;
    }

    const sessId = activeSessionId || (sessions && sessions.length > 0 ? sessions[0].id : "default-session");
    window.open(
      `/mp-runner/${encodeURIComponent(sessId)}/${encodeURIComponent(appId)}?standalone=1`,
      "_blank"
    );
  };

  useEffect(() => {
    const appId = searchParams.get("appId");
    if (!appId || miniPrograms.length === 0) return;
    if (!miniPrograms.some((app) => app.id === appId)) return;
    openMiniProgram(appId);
    setSearchParams({}, { replace: true });
  }, [miniPrograms, searchParams, setSearchParams]);

  const handleUploadToMarket = (app: any) => {
    setDeployStatus(`“${app.name || app.id}”上传到应用市场功能即将开放`);
    setTimeout(() => setDeployStatus(null), 2500);
  };

  const togglePinToSidebar = (app: any) => {
    const appId = app.id;
    const appName = app.name || app.id;
    if (!appId) return;

    if (isMiniProgramPinned(appId)) {
      unpinMiniProgram(appId);
      setDeployStatus(`已从侧边导航移除“${appName}”`);
    } else {
      const currentPinnedApps = getPinnedMiniPrograms();
      const willReplaceOldest = currentPinnedApps.length >= MAX_PINNED_MINI_PROGRAMS;
      pinMiniProgram({
        id: appId,
        name: appName,
        icon: miniProgramIconSrc(app)
      });
      setDeployStatus(
        willReplaceOldest
          ? `已固定“${appName}”，侧边导航最多保留 ${MAX_PINNED_MINI_PROGRAMS} 个`
          : `已固定“${appName}”到侧边导航`
      );
    }
    setPinnedVersion((value) => value + 1);
    setTimeout(() => setDeployStatus(null), 2500);
  };

  const localAppAudience = (app: any) => {
    const exposure = app.exposure || "agent-allowed";
    return exposure === "human-only"
      ? { label: "人", Icon: User, className: "text-[var(--color-accent)]" }
      : { label: "AI", Icon: Bot, className: "text-[var(--color-primary)]" };
  };

  return (
    <div className="mini-programs-page flex h-full w-full flex-col overflow-hidden bg-[var(--color-background)] px-4 pb-4 pt-3 sm:px-6 sm:pb-6 md:px-8 md:pt-5">
      {/* Header and toolbar */}
      <div
        className="mb-4 flex flex-col gap-3 border-b border-[var(--color-border)] pb-4 md:flex-row md:items-center md:justify-between md:gap-6 select-none [-webkit-app-region:drag]"
        style={{ WebkitAppRegion: "drag" } as React.CSSProperties}
      >
        <div className="flex flex-wrap items-center gap-4">
          <div className="hidden min-w-0 items-center gap-2.5 md:flex">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] text-[var(--color-primary)] pointer-events-none select-none">
              <Package className="h-4 w-4" />
            </span>
            <h1 className="truncate text-xl font-medium text-[var(--color-foreground)] pointer-events-none select-none">小程序</h1>
          </div>

          <div
            className="flex w-fit self-start rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)]/60 p-0.5 [-webkit-app-region:no-drag]"
            style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
          >
            <button
              onClick={() => setActiveSubTab("local")}
              className={`h-8 rounded-md px-3 text-xs font-medium transition-colors [-webkit-app-region:no-drag] ${activeSubTab === "local"
                  ? "bg-[var(--color-card)] text-[var(--color-foreground)] shadow-sm"
                  : "text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]"
                }`}
              style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
            >
              本地 <span className={`ml-1 tabular-nums ${isLocalAtLimit ? "text-amber-600 font-semibold dark:text-amber-400" : "opacity-60"}`}>{miniPrograms.length}/{MAX_LOCAL_MINI_PROGRAMS}</span>
            </button>
            <button
              onClick={() => setActiveSubTab("shared")}
              className={`h-8 rounded-md px-3 text-xs font-medium transition-colors [-webkit-app-region:no-drag] ${activeSubTab === "shared"
                  ? "bg-[var(--color-card)] text-[var(--color-foreground)] shadow-sm"
                  : "text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]"
                }`}
              style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
            >
              小程序商场 <span className="ml-1 tabular-nums opacity-60">{visibleSharedApps.length}/{MAX_MARKET_MINI_PROGRAMS}</span>
            </button>
          </div>
        </div>

        <div
          className={`relative w-full md:w-72 [-webkit-app-region:no-drag] ${setMobileHeaderActions
              ? mobileSearchOpen
                ? ""
                : "hidden md:block"
              : ""
            }`}
          style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
        >
          <input
            type="text"
            placeholder="搜索小程序..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="h-9 w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] pl-9 pr-8 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-primary/40 focus:ring-2 focus:ring-primary/10 [-webkit-app-region:no-drag]"
            style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
          />
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--color-muted-foreground)] pointer-events-none" />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery("")}
              className="absolute right-2.5 top-1/2 flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-muted)] hover:text-[var(--color-foreground)] [-webkit-app-region:no-drag]"
              style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
              title="清除"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Notification banner for deploy/downloads */}
      {deployStatus && (
        <div className="mb-5 flex items-center gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] px-3 py-2.5 text-xs text-[var(--color-foreground)]">
          <Cpu className="h-4 w-4 text-[var(--color-primary)]" />
          <span>{deployStatus}</span>
        </div>
      )}

      {/* Primary Scroll Area */}
      <div className="flex-1 overflow-y-auto pr-1 nice-scrollbar">
        {activeSubTab === "local" ? (
          filteredLocalApps.length > 0 ? (
            <div>
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-xs font-medium text-[var(--color-muted-foreground)]">本地小程序</h2>
                <span
                  title={`当前 ${filteredLocalApps.length} 个，上限 ${MAX_LOCAL_MINI_PROGRAMS} 个`}
                  className={`text-[11px] tabular-nums ${isLocalAtLimit ? "text-amber-600 font-medium dark:text-amber-400" : "text-[var(--color-muted-foreground)]"
                    }`}
                >
                  {filteredLocalApps.length}/{MAX_LOCAL_MINI_PROGRAMS}
                </span>
              </div>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                {filteredLocalApps.map((app) => {
                  const audience = localAppAudience(app);
                  const AudienceIcon = audience.Icon;
                  const authorName = authorLabel(app.author);
                  const isPinned = isMiniProgramPinned(app.id);
                  const isRemote = app.appMode === "remote" || !!app.url || !!app.remoteUrl;
                  return (
                    <div
                      key={app.id}
                      className={`mini-program-card relative flex min-h-[172px] flex-col justify-between rounded-[10px] p-4 pb-3 transition-colors duration-200 ${isPinned ? "mini-program-card--featured" : ""}`}
                    >
                      <div>
                        <div className="mb-3 flex items-center justify-between gap-2">
                          <div className="flex items-center gap-3 min-w-0">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[var(--color-muted)]">
                              <img
                                src={miniProgramIconSrc(app)}
                                alt=""
                                onError={miniProgramIconOnError(app)}
                                className="w-full h-full object-cover"
                              />
                            </div>
                            <div className="min-w-0">
                              <h3 className="truncate text-sm font-medium text-[var(--color-foreground)]">
                                {app.name}
                              </h3>
                              <span className="mt-0.5 inline-flex items-center gap-1 text-[10px] text-[var(--color-muted-foreground)]">
                                {isRemote ? (
                                  <span className="inline-flex items-center gap-0.5 text-blue-500 font-medium">
                                    <Globe className="w-2.5 h-2.5" />
                                    在线云端
                                  </span>
                                ) : (
                                  authorName || "本地开发"
                                )}
                                <span>·</span>
                                <span>v{app.version || "1.0.0"}</span>
                              </span>
                            </div>
                          </div>
                          <div className="flex shrink-0 items-center gap-1">
                            {isPinned && (
                              <span className="rounded-md bg-[var(--color-muted)] px-1.5 py-1 text-[9px] font-medium text-[var(--color-muted-foreground)]">
                                已固定
                              </span>
                            )}
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                const nextActive = activeMenuAppId === app.id ? null : app.id;
                                if (!nextActive) {
                                  setActiveMenuAppId(null);
                                  setActiveMenuAnchor(null);
                                  return;
                                }
                                setActiveMenuAppId(nextActive);
                                setActiveMenuAnchor((e.currentTarget as HTMLButtonElement).getBoundingClientRect());
                              }}
                              aria-expanded={activeMenuAppId === app.id}
                              className="flex h-7 w-7 items-center justify-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-muted)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20"
                              title="更多操作"
                              aria-label={`${app.name} 更多操作`}
                            >
                              <MoreHorizontal className="h-4 w-4" />
                            </button>
                          </div>
                        </div>

                        <p className="mb-3 line-clamp-2 text-xs leading-5 text-[var(--color-muted-foreground)]">
                          {app.description || "暂无描述内容。用户和智能体都可以在会话中操作该小程序的状态。"}
                        </p>
                      </div>

                      <div className="mt-auto flex items-center justify-between gap-3 border-t border-[var(--color-border)] pt-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <span className={`flex items-center gap-1.5 text-[10px] font-medium ${audience.className}`}>
                            <AudienceIcon className="w-3.5 h-3.5" />
                            {audience.label} 可用
                          </span>
                        </div>

                        <button
                          type="button"
                          onClick={() => openMiniProgram(app.id)}
                          className="flex h-7 w-7 items-center justify-center rounded-md border border-[var(--color-primary)]/25 bg-[var(--color-primary)]/10 text-[var(--color-primary)] transition-colors hover:bg-[var(--color-primary)]/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20"
                          title={`启动 ${app.name}`}
                          aria-label={`启动 ${app.name}`}
                        >
                          <Play className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[var(--color-border)] bg-[var(--color-card)] p-12 text-center">
              <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] text-[var(--color-muted-foreground)]">
                <Code className="w-7 h-7" />
              </div>
              <h3 className="mb-1.5 text-sm font-medium text-[var(--color-foreground)]">未检测到本地开发的小程序</h3>
              <p className="text-xs text-[var(--color-muted-foreground)] max-w-sm leading-relaxed mb-5">
                请在本地项目根目录下，使用 Ahub CLI 命令生成开发脚手架目录。
              </p>
              <div className="max-w-xs rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] px-4 py-2.5 font-mono text-[10px] text-[var(--color-muted-foreground)]">
                ahub mp create my-app
              </div>
            </div>
          )
        ) : (
          <div className="space-y-5">
            <div className="flex items-center justify-between border-b border-[var(--color-border)]">
              <div className="flex items-center gap-5 overflow-x-auto nice-scrollbar">
                {marketCategories.map((category) => (
                  <button
                    key={category}
                    type="button"
                    onClick={() => setActiveCategory(category)}
                    className={`h-9 whitespace-nowrap border-b-2 px-0.5 text-xs font-medium transition-colors ${activeCategory === category
                        ? "border-[var(--color-primary)] text-[var(--color-foreground)]"
                        : "border-transparent text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]"
                      }`}
                  >
                    {category}
                  </button>
                ))}
              </div>
              <div className="flex shrink-0 items-center gap-2 px-2">
                {storeSource === "loading" && (
                  <span className="text-[10px] text-[var(--color-muted-foreground)]">同步目录中…</span>
                )}
                <span
                  title={`当前筛选 ${filteredSharedApps.length} 个，商场上限 ${MAX_MARKET_MINI_PROGRAMS} 个`}
                  className="text-[11px] tabular-nums text-[var(--color-muted-foreground)]"
                >
                  {filteredSharedApps.length}/{MAX_MARKET_MINI_PROGRAMS}
                </span>
              </div>
            </div>

            {filteredSharedApps.length > 0 ? (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                {filteredSharedApps.map((app) => {
                  const localApp = miniPrograms.find((p) => p.id === app.id);
                  const isDownloaded = downloadedApps.includes(app.id) || Boolean(localApp);
                  const hasUpdate = Boolean(
                    localApp && !app.remote && isStoreAppUpdateAvailable(localApp.version, app.version)
                  );
                  return (
                    <div
                      key={app.id}
                      onClick={() => setSelectedMarketApp(app)}
                      className="mini-program-card flex min-h-[196px] cursor-pointer flex-col justify-between rounded-lg p-4 transition-colors duration-200 focus-within:border-[var(--color-primary)]/40"
                    >
                      <div>
                        <div className="mb-3 flex items-center justify-between gap-2">
                          <div className="flex items-center gap-3 min-w-0">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[var(--color-muted)]">
                              <img
                                src={miniProgramIconSrc(app)}
                                alt=""
                                onError={miniProgramIconOnError(app)}
                                className="w-full h-full object-cover"
                              />
                            </div>
                            <div className="min-w-0">
                              <h3 className="truncate text-sm font-medium text-[var(--color-foreground)]">
                                {app.name}
                              </h3>
                              <span className="mt-0.5 inline-block text-[10px] text-[var(--color-muted-foreground)]">
                                {authorLabel(app.author) || "未知"} · v{app.version}
                              </span>
                            </div>
                          </div>
                          {app.rating > 0 && (
                            <div className="flex shrink-0 items-center gap-1 text-[10px] font-medium text-amber-600">
                              <Star className="w-3.5 h-3.5 fill-current" />
                              {app.rating.toFixed(1)}
                            </div>
                          )}
                        </div>

                        <p className="mb-3 line-clamp-2 text-xs leading-5 text-[var(--color-muted-foreground)]">
                          {app.description}
                        </p>
                        <div className="flex flex-wrap gap-1.5 mb-4">
                          {app.builtin && (
                            <span className="flex h-6 items-center rounded-md border border-[var(--color-primary)]/30 bg-[var(--color-primary)]/10 px-2 text-[10px] font-semibold text-[var(--color-primary)]">
                              系统内置
                            </span>
                          )}
                          <span className="flex h-6 items-center gap-1 rounded-md bg-[var(--color-muted)] px-2 text-[10px] font-medium text-[var(--color-foreground)]">
                            <Tag className="w-3 h-3" />
                            {app.category}
                          </span>
                          {app.tags.filter((t) => t !== "系统内置").slice(0, 2).map((tag) => (
                            <span
                              key={tag}
                              className="h-6 rounded-md border border-[var(--color-border)] px-2 text-[10px] font-medium text-[var(--color-muted-foreground)]"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="mt-auto flex items-center justify-between border-t border-[var(--color-border)] pt-3">
                        <div className="flex items-center gap-1">
                          <Globe className="w-3.5 h-3.5 text-[var(--color-muted-foreground)]" />
                          <span className="text-[10px] font-semibold text-[var(--color-muted-foreground)]">
                            {app.downloads ? `${app.downloads} 次获取` : "新上架"}
                          </span>
                        </div>

                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleDownload(app, hasUpdate);
                          }}
                          disabled={isDownloaded && !hasUpdate}
                          className={`flex h-8 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-colors ${isDownloaded && !hasUpdate
                              ? "bg-[var(--color-muted)] text-[var(--color-muted-foreground)] cursor-not-allowed"
                              : !isDownloaded && isLocalAtLimit
                                ? "border border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400 hover:bg-amber-500/15"
                                : "bg-[var(--color-primary)] text-[var(--color-primary-foreground)] hover:brightness-95"
                            }`}
                        >
                          {hasUpdate ? (
                            <>
                              <Download className="w-3.5 h-3.5" />
                              <span>更新到 v{app.version}</span>
                            </>
                          ) : isDownloaded ? (
                            <>
                              <CheckCircle className="w-3.5 h-3.5 text-emerald-500" />
                              <span>{app.remote ? "已添加" : app.builtin ? "系统内置" : "已获取部署"}</span>
                            </>
                          ) : isLocalAtLimit ? (
                            <>
                              <Download className="w-3.5 h-3.5" />
                              <span>个人已达上限</span>
                            </>
                          ) : (
                            <>
                              {app.remote ? <Globe className="w-3.5 h-3.5" /> : <Download className="w-3.5 h-3.5" />}
                              <span>{app.remote ? "添加到我的" : "获取并部署"}</span>
                            </>
                          )}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[var(--color-border)] bg-[var(--color-card)] p-12 text-center">
                <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] text-[var(--color-muted-foreground)]">
                  <Package className="w-7 h-7" />
                </div>
                <h3 className="mb-1.5 text-sm font-medium text-[var(--color-foreground)]">没有匹配的小程序</h3>
                <p className="text-xs text-[var(--color-muted-foreground)] max-w-sm leading-relaxed">
                  换一个分类或搜索词再试试。
                </p>
              </div>
            )}
          </div>
        )}
      </div>

      {selectedMarketApp && (() => {
        const localApp = miniPrograms.find((p) => p.id === selectedMarketApp.id);
        const modalDownloaded = downloadedApps.includes(selectedMarketApp.id) || Boolean(localApp);
        const modalHasUpdate = Boolean(
          localApp && !selectedMarketApp.remote && isStoreAppUpdateAvailable(localApp.version, selectedMarketApp.version)
        );
        return (
          <MarketAppDetailModal
            app={selectedMarketApp}
            isDownloaded={modalDownloaded}
            hasUpdate={modalHasUpdate}
            isLocalAtLimit={isLocalAtLimit}
            onClose={() => setSelectedMarketApp(null)}
            onDownload={(app) => handleDownload(app, modalHasUpdate)}
          />
        );
      })()}

      {typeof document !== "undefined" && activeMenuAppId && activeMenuAnchor && createPortal(
        <>
          <div className="fixed inset-0 z-[90]" onMouseDown={() => { setActiveMenuAppId(null); setActiveMenuAnchor(null); }} />
          <div
            className={`fixed z-[100] w-44 bg-[var(--color-card)] border border-[var(--color-border)] rounded-xl shadow-lg py-1 animate-in fade-in duration-100 ${activeMenuPlacement?.openUp ? "slide-in-from-bottom-1" : "slide-in-from-top-1"
              }`}
            style={{
              left: activeMenuPlacement?.left ?? 12,
              top: activeMenuPlacement?.top ?? 12,
            }}
            onMouseDown={(e) => e.stopPropagation()}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              onClick={() => {
                const appId = activeMenuAppId;
                setActiveMenuAppId(null);
                setActiveMenuAnchor(null);
                if (appId) openMiniProgram(appId);
              }}
              className="w-full text-left px-3 py-2 text-xs text-[var(--color-foreground)] hover:bg-[var(--color-muted)] flex items-center gap-2 transition-colors font-medium"
            >
              <Play className="w-3.5 h-3.5" />
              <span>启动应用</span>
            </button>
            <button
              onClick={() => {
                const appId = activeMenuAppId;
                const app = miniPrograms.find((item) => item.id === appId);
                setActiveMenuAppId(null);
                setActiveMenuAnchor(null);
                if (app && window.confirm(`确定要永久删除本地小程序“${app.name || app.id}”及其所有文件吗？此操作无法恢复。`)) {
                  unpinMiniProgram(app.id);
                  setPinnedVersion((value) => value + 1);
                  wsClient.deleteMiniProgram(app.id);
                }
              }}
              className="w-full text-left px-3 py-2 text-xs text-rose-600 hover:bg-[var(--color-muted)] flex items-center gap-2 transition-colors font-medium"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>删除</span>
            </button>
            {miniPrograms.find((item) => item.id === activeMenuAppId)?.path && (
              <button
                onClick={() => {
                  const appId = activeMenuAppId;
                  const app = miniPrograms.find((item) => item.id === appId);
                  setActiveMenuAppId(null);
                  setActiveMenuAnchor(null);
                  if (app?.path) openLocalPath(app.path);
                }}
                className="w-full text-left px-3 py-2 text-xs text-[var(--color-foreground)] hover:bg-[var(--color-muted)] flex items-center gap-2 transition-colors font-medium"
              >
                <FolderOpen className="w-3.5 h-3.5" />
                <span>打开源码目录 (二创)</span>
              </button>
            )}
            {(miniPrograms.find((item) => item.id === activeMenuAppId)?.url ||
              miniPrograms.find((item) => item.id === activeMenuAppId)?.remoteUrl) && (
                <button
                  onClick={() => {
                    const appId = activeMenuAppId;
                    const app = miniPrograms.find((item) => item.id === appId);
                    setActiveMenuAppId(null);
                    setActiveMenuAnchor(null);
                    const target = app?.url || app?.remoteUrl;
                    if (target) window.open(target, "_blank", "noopener,noreferrer");
                  }}
                  className="w-full text-left px-3 py-2 text-xs text-[var(--color-foreground)] hover:bg-[var(--color-muted)] flex items-center gap-2 transition-colors font-medium"
                >
                  <Globe className="w-3.5 h-3.5" />
                  <span>在浏览器打开</span>
                </button>
              )}
            <button
              onClick={() => {
                const appId = activeMenuAppId;
                const app = miniPrograms.find((item) => item.id === appId);
                setActiveMenuAppId(null);
                setActiveMenuAnchor(null);
                if (app) togglePinToSidebar(app);
              }}
              className="w-full text-left px-3 py-2 text-xs text-[var(--color-foreground)] hover:bg-[var(--color-muted)] flex items-center gap-2 transition-colors font-medium"
            >
              {isMiniProgramPinned(activeMenuAppId) ? (
                <PinOff className="w-3.5 h-3.5" />
              ) : (
                <Pin className="w-3.5 h-3.5" />
              )}
              <span>{isMiniProgramPinned(activeMenuAppId) ? "取消固定" : "固定到侧边导航"}</span>
            </button>
            <button
              onClick={() => {
                const app = miniPrograms.find((item) => item.id === activeMenuAppId);
                setActiveMenuAppId(null);
                setActiveMenuAnchor(null);
                if (app) handleUploadToMarket(app);
              }}
              className="w-full text-left px-3 py-2 text-xs text-[var(--color-foreground)] hover:bg-[var(--color-muted)] flex items-center gap-2 transition-colors font-medium"
            >
              <UploadCloud className="w-3.5 h-3.5" />
              <span>上传到应用市场</span>
            </button>
          </div>
        </>,
        document.body
      )}
    </div>
  );
};

interface MarketAppDetailModalProps {
  app: StoreApp;
  isDownloaded: boolean;
  hasUpdate?: boolean;
  isLocalAtLimit?: boolean;
  onClose: () => void;
  onDownload: (app: StoreApp) => void;
}

const MarketAppDetailModal: React.FC<MarketAppDetailModalProps> = ({
  app,
  isDownloaded,
  hasUpdate = false,
  isLocalAtLimit = false,
  onClose,
  onDownload
}) => {
  return (
    <div
      className="fixed inset-0 z-50 bg-black/35 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl max-h-[88vh] overflow-hidden rounded-2xl bg-[var(--color-card)] border border-[var(--color-border)] shadow-2xl flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-4 border-b border-[var(--color-border)] flex items-start justify-between gap-4">
          <div className="flex items-start gap-3 min-w-0">
            <div className="w-12 h-12 rounded-xl bg-[var(--color-muted)] border border-[var(--color-border)] flex items-center justify-center shrink-0 overflow-hidden">
              <img
                src={miniProgramIconSrc(app)}
                alt=""
                onError={miniProgramIconOnError(app)}
                className="w-full h-full object-cover"
              />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 min-w-0">
                <h2 className="text-lg font-extrabold text-[var(--color-foreground)] truncate">
                  {app.name}
                </h2>
                <span className="h-6 px-2 rounded-md bg-[var(--color-muted)] border border-[var(--color-border)] text-[10px] font-mono text-[var(--color-muted-foreground)] shrink-0 flex items-center">
                  v{app.version}
                </span>
                {app.builtin && (
                  <span className="h-6 px-2 rounded-md bg-[var(--color-primary)]/10 border border-[var(--color-primary)]/30 text-[10px] font-semibold text-[var(--color-primary)] shrink-0 flex items-center">
                    系统内置
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2 mt-1.5 text-[10px] font-semibold text-[var(--color-muted-foreground)]">
                <span>{authorLabel(app.author) || "未知"}</span>
                <span className="w-1 h-1 rounded-full bg-[var(--color-border)]" />
                <span>{app.category}</span>
                {app.rating > 0 && (
                  <>
                    <span className="w-1 h-1 rounded-full bg-[var(--color-border)]" />
                    <span className="flex items-center gap-1 text-amber-600">
                      <Star className="w-3.5 h-3.5 fill-current" />
                      {app.rating.toFixed(1)}
                    </span>
                  </>
                )}
                {app.downloads && (
                  <>
                    <span className="w-1 h-1 rounded-full bg-[var(--color-border)]" />
                    <span>下载量 {app.downloads}</span>
                  </>
                )}
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="w-8 h-8 rounded-lg flex items-center justify-center text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)] hover:bg-[var(--color-muted)] transition-colors shrink-0"
            title="关闭"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto nice-scrollbar p-5 space-y-6">
          <div>
            <p className="text-sm leading-relaxed text-[var(--color-foreground)]">
              {app.summary}
            </p>
            <div className="flex flex-wrap gap-1.5 mt-3">
              {app.tags.map((tag) => (
                <span
                  key={tag}
                  className="h-6 px-2 rounded-md bg-[var(--color-muted)] border border-[var(--color-border)] text-[10px] font-bold text-[var(--color-muted-foreground)]"
                >
                  {tag}
                </span>
              ))}
            </div>
          </div>

          <section>
            <h3 className="text-xs font-extrabold text-[var(--color-foreground)] mb-3">界面预览与实机截图</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
              {app.screenshots.map((shot, index) => {
                const imgSrc = shot.image || `/mp/${app.id}/assets/${shot.id}.png`;
                return (
                  <div
                    key={shot.id}
                    className="group flex flex-col rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] overflow-hidden shadow-sm transition-all hover:shadow-md hover:border-[var(--color-primary)]/40"
                  >
                    <div className="relative aspect-[16/10] w-full bg-[var(--color-muted)] overflow-hidden border-b border-[var(--color-border)]/60">
                      <img
                        src={imgSrc}
                        alt={shot.title}
                        className="w-full h-full object-cover object-top transition-transform duration-300 group-hover:scale-105"
                        onError={(e) => {
                          const target = e.currentTarget as HTMLImageElement;
                          if (!target.src.includes("screenshot-1.png")) {
                            target.src = `/mp/${app.id}/assets/screenshot-1.png`;
                          } else {
                            target.style.display = "none";
                          }
                        }}
                      />
                      <div className="absolute top-2 left-2 px-1.5 py-0.5 rounded bg-black/60 backdrop-blur-md text-[9px] font-mono font-bold text-white">
                        0{index + 1}
                      </div>
                    </div>
                    <div className="p-3">
                      <h4 className="text-xs font-bold text-[var(--color-foreground)] line-clamp-1">{shot.title}</h4>
                      <p className="text-[11px] leading-relaxed text-[var(--color-muted-foreground)] mt-1 line-clamp-2">{shot.caption}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          <div className="space-y-5">
            <section>
              <h3 className="text-xs font-extrabold text-[var(--color-foreground)] mb-3">开放能力与交互接口 (API)</h3>
              <div className="border border-[var(--color-border)] rounded-xl overflow-hidden bg-[var(--color-background)]">
                {app.actions && app.actions.length > 0 ? (
                  app.actions.map((action, index) => (
                    <div
                      key={action.name}
                      className={`p-3 ${index > 0 ? "border-t border-[var(--color-border)]" : ""}`}
                    >
                      <div className="text-xs font-bold text-[var(--color-foreground)] font-mono text-[var(--color-primary)]">
                        {action.name}
                      </div>
                      <p className="text-[11px] text-[var(--color-muted-foreground)] mt-1 leading-relaxed">
                        {action.description}
                      </p>
                    </div>
                  ))
                ) : (
                  <div className="p-4 text-center text-xs text-[var(--color-muted-foreground)]">
                    沉浸式纯界面应用，支持双向交互与本地数据存储
                  </div>
                )}
              </div>
            </section>
          </div>
        </div>

        <div className="px-5 py-4 border-t border-[var(--color-border)] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-[11px] font-medium text-[var(--color-muted-foreground)] min-w-0">
            <span className="inline-block w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0" />
            <span className="truncate">
              {app.remote ? "云端托管 · 添加后在我的小程序中打开" : app.builtin ? "系统原生内置 · 开箱即用 · 源码随时二次创作" : "支持本地离线秒开 · 源码随时二次创作"}
            </span>
          </div>
          <button
            type="button"
            onClick={() => onDownload(app)}
            disabled={isDownloaded && !hasUpdate}
            className={`text-xs font-bold px-4 py-2 rounded-lg flex items-center gap-1.5 transition-all ${isDownloaded && !hasUpdate
                ? "bg-[var(--color-muted)] text-[var(--color-muted-foreground)] cursor-not-allowed"
                : !isDownloaded && isLocalAtLimit
                  ? "border border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400 hover:bg-amber-500/15"
                  : "bg-[var(--color-primary)] text-[var(--color-primary-foreground)] hover:brightness-95 hover:shadow-sm active:scale-95"
              }`}
          >
            {hasUpdate ? (
              <>
                <Download className="w-3.5 h-3.5" />
                <span>更新到 v{app.version}</span>
              </>
            ) : isDownloaded ? (
              <>
                <CheckCircle className="w-3.5 h-3.5 text-emerald-500" />
                <span>{app.remote ? "已添加" : app.builtin ? "系统内置 (已就绪)" : "已获取部署"}</span>
              </>
            ) : isLocalAtLimit ? (
              <>
                <Download className="w-3.5 h-3.5" />
                <span>个人已达上限（最多 30 个）</span>
              </>
            ) : (
              <>
                {app.remote ? <Globe className="w-3.5 h-3.5" /> : <Download className="w-3.5 h-3.5" />}
                <span>{app.remote ? "添加到我的" : "获取并部署"}</span>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
