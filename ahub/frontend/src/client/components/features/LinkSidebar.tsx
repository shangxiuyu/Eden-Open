import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  Copy,
  ExternalLink,
  Link as LinkIcon,
  Loader2,
  PanelLeftOpen,
  PanelRightOpen,
  Quote,
  RefreshCw,
  Star,
  X,
} from "lucide-react";
import { cn } from "~/lib/utils";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { DockedPanel } from "@/components/common/DockedPanel";

interface LinkSidebarProps {
  isOpen: boolean;
  url: string;
  title?: string;
  onClose: () => void;
  embedded?: boolean;
  dockSide?: "left" | "right";
  leftDockWidth?: number;
  onDockChange?: (side: "left" | "right") => void;
  onFavoriteSelection?: (payload: WebSelectionPayload) => void;
  onQuoteSelection?: (payload: WebSelectionPayload) => void;
}

function isElectronRuntime() {
  if (typeof window === "undefined") return false;
  if (window.ahubLinkPreview || window.ahubNativeView) return true;
  return (
    window.navigator.userAgent.toLowerCase().includes("electron") ||
    window.location.search.includes("preload=") ||
    window.location.hostname === "127.0.0.1"
  );
}

function getDisplayHost(url: string) {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

function getSafeUrl(url: string) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.toString() : "";
  } catch {
    return "";
  }
}

function isFrameBlockedUrl(url: string) {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return host === "github.com" || host.endsWith(".github.com");
  } catch {
    return false;
  }
}

export interface WebSelectionPayload {
  text: string;
  url: string;
  title?: string;
}

interface SelectionMenuState extends WebSelectionPayload {
  x: number;
  y: number;
}

interface PreviewErrorState {
  title: string;
  message: string;
  detail?: string;
}

export function LinkSidebar({
  isOpen,
  url,
  title,
  onClose,
  embedded = false,
  dockSide = "right",
  leftDockWidth,
  onDockChange,
  onFavoriteSelection,
  onQuoteSelection,
}: LinkSidebarProps) {
  const nativePreviewHostRef = useRef<HTMLDivElement | null>(null);
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [copied, setCopied] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [previewError, setPreviewError] = useState<PreviewErrorState | null>(null);
  const [currentUrl, setCurrentUrl] = useState("");
  const [showFullUrl, setShowFullUrl] = useState(false);
  const [iframeKey, setIframeKey] = useState(0);
  const [canGoBack, setCanGoBack] = useState(false);
  const [canGoForward, setCanGoForward] = useState(false);
  const [selectionMenu, setSelectionMenu] = useState<SelectionMenuState | null>(null);
  const isLeftDock = dockSide === "left";
  const safeUrl = useMemo(() => getSafeUrl(url), [url]);
  const displayUrl = currentUrl || safeUrl || url;
  const host = useMemo(() => getDisplayHost(displayUrl), [displayUrl]);
  const isElectron = isElectronRuntime();
  const mustAvoidIframe = safeUrl ? isFrameBlockedUrl(safeUrl) : false;
  const nativePreviewMode = useMemo<"link" | "agent" | null>(() => {
    if (!isElectron || typeof window === "undefined") return null;
    if (window.ahubLinkPreview) return "link";
    if (window.ahubNativeView) return "agent";
    return null;
  }, [isElectron]);
  const useNativePreview = !!nativePreviewMode;

  useEffect(() => {
    if (safeUrl && !isElectron) setIsLoading(true);
  }, [safeUrl, isElectron]);

  useEffect(() => {
    setCurrentUrl(safeUrl);
    setIsLoading(!!safeUrl);
    setPreviewError(null);
    setShowFullUrl(false);
    setCanGoBack(false);
    setCanGoForward(false);
    setSelectionMenu(null);
  }, [safeUrl]);

  useEffect(() => {
    if (!selectionMenu) return;
    const close = () => setSelectionMenu(null);
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && close();
    window.addEventListener("mousedown", close);
    window.addEventListener("scroll", close, true);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("keydown", onKey);
    };
  }, [selectionMenu]);

  const openSelectionMenu = (payload: SelectionMenuState) => {
    const text = payload.text.trim();
    if (!text) return;
    const MENU_W = 148;
    const MENU_H = 132;
    setSelectionMenu({
      ...payload,
      text,
      url: payload.url || displayUrl,
      title: payload.title || title || host,
      x: Math.max(12, Math.min(payload.x, window.innerWidth - MENU_W - 12)),
      y: Math.max(12, Math.min(payload.y, window.innerHeight - MENU_H - 12)),
    });
  };

  useEffect(() => {
    if (nativePreviewMode !== "link" || !window.ahubLinkPreview?.onEvent) return;
    return window.ahubLinkPreview.onEvent((payload: any) => {
      if (!payload) return;
      if (payload.url) setCurrentUrl(payload.url);
      setCanGoBack(!!payload.canGoBack);
      setCanGoForward(!!payload.canGoForward);

      if (payload.type === "loading") {
        setSelectionMenu(null);
        setPreviewError(null);
        setIsLoading(true);
        return;
      }
      if (payload.type === "loaded" || payload.type === "navigate" || payload.type === "title" || payload.type === "attached") {
        setIsLoading(false);
        return;
      }
      if (payload.type === "error") {
        setSelectionMenu(null);
        setPreviewError({
          title: "内嵌预览加载失败",
          message: "这个网页没有在 Eden 的原生预览里成功打开，可以刷新重试，或用右上角按钮在浏览器打开。",
          detail: payload.errorDescription
            ? `${payload.errorDescription}${payload.errorCode ? ` (${payload.errorCode})` : ""}`
            : payload.url || displayUrl,
        });
        setIsLoading(false);
        return;
      }
      if (payload.type === "gone") {
        setSelectionMenu(null);
        setPreviewError({
          title: "内嵌预览进程已退出",
          message: "网页预览进程异常退出了，可以刷新重试，或在浏览器中打开。",
          detail: payload.reason || displayUrl,
        });
        setIsLoading(false);
        return;
      }
      if (payload.type === "selection-action" && payload.text) {
        const selection = {
          text: String(payload.text).trim(),
          url: payload.url || displayUrl,
          title: payload.title || title || host,
        };
        if (!selection.text) return;
        if (payload.action === "quote") {
          onQuoteSelection?.(selection);
        } else if (payload.action === "favorite") {
          onFavoriteSelection?.(selection);
        }
        return;
      }
      // Older desktop processes emitted a renderer-side selection menu here.
      // That DOM overlay cannot sit above BrowserView, so it hid the native
      // webpage and looked like a white screen. Current desktop builds use an
      // Electron Menu and selection-action events instead.
      if (payload.type === "selection-menu") return;
    });
  }, [displayUrl, host, nativePreviewMode, onFavoriteSelection, onQuoteSelection, title]);

  useEffect(() => {
    if (!useNativePreview || !safeUrl || !isOpen) return;
    const api = nativePreviewMode === "link" ? window.ahubLinkPreview : window.ahubNativeView;
    const el = nativePreviewHostRef.current;
    if (!api || !el) return;

    const measure = () => {
      const r = el.getBoundingClientRect();
      return { x: r.left, y: r.top, width: r.width, height: r.height };
    };

    if (nativePreviewMode === "link") {
      window.ahubLinkPreview?.attach?.(safeUrl, measure());
    } else {
      window.ahubNativeView?.attach?.(safeUrl, measure(), {
        agentId: "link-preview",
        agentName: "链接预览",
      });
      setIsLoading(false);
    }

    const samples: [number, number][] = [
      [0.5, 0.5], [0.12, 0.12], [0.88, 0.12], [0.12, 0.88], [0.88, 0.88],
      [0.5, 0.12], [0.5, 0.88], [0.12, 0.5], [0.88, 0.5],
    ];
    const isCovered = (b: { x: number; y: number; width: number; height: number }) => {
      if (b.width < 2 || b.height < 2) return false;
      for (const [fx, fy] of samples) {
        const x = b.x + b.width * fx;
        const y = b.y + b.height * fy;
        let top: Element | null = null;
        try { top = document.elementFromPoint(x, y); } catch { continue; }
        if (!top) continue;
        if (top === el || el.contains(top) || top.contains(el)) continue;
        return true;
      }
      return false;
    };

    let rafId = 0;
    let last = "";
    const loop = () => {
      const b = measure();
      // 选区菜单自带一个 fixed 全屏点击遮罩。它是我们自己的交互层，
      // 不代表网页预览真的被其它面板覆盖；否则 BrowserView 会被误移到屏幕外，
      // 表现为右键菜单还在，但网页正文变成空白。
      const covered = isCovered(b);
      const effective = covered
        ? { x: -100000, y: -100000, width: b.width, height: b.height }
        : b;
      const key = `${covered ? "H" : "S"}|${Math.round(effective.x)}|${Math.round(effective.y)}|${Math.round(effective.width)}|${Math.round(effective.height)}`;
      if (key !== last) {
        last = key;
        api.setBounds?.(effective);
      }
      rafId = requestAnimationFrame(loop);
    };
    rafId = requestAnimationFrame(loop);

    return () => {
      cancelAnimationFrame(rafId);
      try { api.detach?.(); } catch {}
    };
  }, [dockSide, isOpen, nativePreviewMode, safeUrl, useNativePreview]);

  useEffect(() => {
    const onExternalRefresh = () => {
      if (!isOpen || !safeUrl) return;
      handleRefresh();
    };
    window.addEventListener("eden:link-preview:refresh", onExternalRefresh);
    return () => window.removeEventListener("eden:link-preview:refresh", onExternalRefresh);
  }, [isOpen, safeUrl, nativePreviewMode, useNativePreview]);

  useEffect(() => {
    const detach = () => {
      try {
        window.ahubLinkPreview?.detach?.();
        window.ahubNativeView?.detach?.();
      } catch {}
    };
    window.addEventListener("pagehide", detach);
    window.addEventListener("beforeunload", detach);
    return () => {
      window.removeEventListener("pagehide", detach);
      window.removeEventListener("beforeunload", detach);
    };
  }, []);

  const handleCopy = async () => {
    if (!displayUrl) return;
    try {
      await navigator.clipboard.writeText(displayUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch (err) {
      console.error("Failed to copy link", err);
    }
  };

  const handleExternalOpen = () => {
    if (!displayUrl) return;
    window.open(displayUrl, "_blank", "noopener,noreferrer");
  };

  const handleBack = () => {
    if (nativePreviewMode === "link") {
      window.ahubLinkPreview?.goBack?.();
      return;
    }
    if (isElectron) {
      return;
    }
    try {
      iframeRef.current?.contentWindow?.history.back();
    } catch {
      // Cross-origin iframes may reject history access; the button becomes a no-op.
    }
  };

  const handleForward = () => {
    if (nativePreviewMode === "link") {
      window.ahubLinkPreview?.goForward?.();
      return;
    }
    if (isElectron) {
      return;
    }
    try {
      iframeRef.current?.contentWindow?.history.forward();
    } catch {
      // Cross-origin iframes may reject history access; the button becomes a no-op.
    }
  };

  const handleRefresh = () => {
    setPreviewError(null);
    if (nativePreviewMode === "link") {
      setIsLoading(true);
      window.ahubLinkPreview?.reload?.();
      return;
    }
    if (nativePreviewMode === "agent") {
      window.ahubNativeView?.attach?.(safeUrl, {
        x: nativePreviewHostRef.current?.getBoundingClientRect().left || 0,
        y: nativePreviewHostRef.current?.getBoundingClientRect().top || 0,
        width: nativePreviewHostRef.current?.getBoundingClientRect().width || 0,
        height: nativePreviewHostRef.current?.getBoundingClientRect().height || 0,
      }, {
        agentId: "link-preview",
        agentName: "链接预览",
      });
      return;
    }
    if (isElectron) return;
    setIsLoading(true);
    setIframeKey((key) => key + 1);
  };

  const readIframeSelection = () => {
    try {
      return iframeRef.current?.contentWindow?.getSelection?.()?.toString().trim() || "";
    } catch {
      return "";
    }
  };

  const handleFrameContextMenu = (event: React.MouseEvent) => {
    if (isElectron) return;
    const text = readIframeSelection();
    if (!text) return;
    event.preventDefault();
    openSelectionMenu({
      text,
      url: displayUrl,
      title: title || host,
      x: event.clientX,
      y: event.clientY,
    });
  };

  const handleSelectionFavorite = () => {
    if (!selectionMenu) return;
    onFavoriteSelection?.({
      text: selectionMenu.text,
      url: selectionMenu.url,
      title: selectionMenu.title,
    });
    setSelectionMenu(null);
  };

  const handleSelectionQuote = () => {
    if (!selectionMenu) return;
    onQuoteSelection?.({
      text: selectionMenu.text,
      url: selectionMenu.url,
      title: selectionMenu.title,
    });
    setSelectionMenu(null);
  };

  const handleSelectionCopy = async () => {
    if (!selectionMenu) return;
    try {
      await navigator.clipboard.writeText(selectionMenu.text);
    } catch (err) {
      console.error("Failed to copy selected text", err);
    }
    setSelectionMenu(null);
  };

  const content = (
    <>
      {!embedded && (
      <div
        className="h-14 px-3 flex items-center gap-2 bg-premium-bg-main/80 backdrop-blur-md border-b border-premium-border/50 shrink-0"
      >
              <div className="flex items-center gap-0.5 shrink-0">
                <MobileBackButton
                  onClick={handleBack}
                  disabled={isElectron && !canGoBack}
                  label="后退"
                  className="h-8 w-8 text-muted-foreground hover:text-foreground disabled:opacity-35"
                  iconClassName="h-4 w-4"
                />
                <button
                  type="button"
                  onClick={handleForward}
                  disabled={isElectron && !canGoForward}
                  title="前进"
                  className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent disabled:opacity-35 disabled:hover:bg-transparent transition-colors"
                >
                  <ArrowRight size={17} />
                </button>
                <button
                  type="button"
                  onClick={handleRefresh}
                  disabled={!safeUrl}
                  title="刷新"
                  className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent disabled:opacity-35 disabled:hover:bg-transparent transition-colors"
                >
                  <RefreshCw size={16} className={cn(isLoading && "animate-spin")} />
                </button>
              </div>

              <div
                title={displayUrl}
                className="flex-1 min-w-0 h-8 px-3 rounded-xl border border-premium-border/60 bg-background/70 hover:bg-background transition-colors flex items-center gap-2"
              >
                <button
                  type="button"
                  onClick={() => setShowFullUrl((v) => !v)}
                  className="flex items-center gap-2 min-w-0 flex-1 text-left"
                >
                  <LinkIcon size={14} className="shrink-0 text-primary" />
                  <span className="truncate text-[13px] font-medium text-premium-text-primary">
                    {showFullUrl ? displayUrl : host || "链接预览"}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={handleExternalOpen}
                  disabled={!safeUrl}
                  title="在浏览器打开"
                  className="w-7 h-7 -mr-1 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent disabled:opacity-40 transition-colors shrink-0"
                >
                  <ExternalLink size={16} />
                </button>
              </div>

              <div className="flex items-center gap-0.5 shrink-0">
                <button
                  type="button"
                  onClick={handleCopy}
                  disabled={!safeUrl}
                  title="复制链接"
                  className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent disabled:opacity-40 transition-colors"
                >
                  {copied ? <Check size={17} /> : <Copy size={17} />}
                </button>
                {!embedded && onDockChange && (
                  <button
                    type="button"
                    onClick={() => onDockChange(isLeftDock ? "right" : "left")}
                    title={isLeftDock ? "停靠到右侧" : "停靠到左侧"}
                    className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
                  >
                    {isLeftDock ? <PanelRightOpen size={17} /> : <PanelLeftOpen size={17} />}
                  </button>
                )}
                {!embedded && (
                  <button
                    type="button"
                    onClick={onClose}
                    title="关闭"
                    className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
                  >
                    <X size={18} />
                  </button>
                )}
              </div>
            </div>
      )}

            <div className="flex-1 min-h-0 relative bg-white" onContextMenu={handleFrameContextMenu}>
              {!safeUrl ? (
                <div className="h-full flex flex-col items-center justify-center gap-3 p-6 text-center bg-premium-bg-main">
                  <AlertCircle size={32} className="text-amber-500" />
                  <div>
                    <div className="text-sm font-semibold text-premium-text-primary">无法预览这个链接</div>
                    <div className="mt-1 text-xs text-premium-text-tertiary break-all">{url}</div>
                  </div>
                </div>
              ) : isElectron || mustAvoidIframe ? (
                <>
                  {useNativePreview ? (
                    <div ref={nativePreviewHostRef} className="w-full h-full bg-white" />
                  ) : (
                    <div className="h-full flex flex-col items-center justify-center gap-3 p-6 text-center bg-premium-bg-main">
                      <AlertCircle size={32} className="text-amber-500" />
                      <div>
                        <div className="text-sm font-semibold text-premium-text-primary">当前桌面端没有原生预览通道</div>
                        <div className="mt-1 text-xs leading-relaxed text-premium-text-tertiary">
                          这个网站禁止 iframe 嵌入，需要 Eden 原生预览通道才能在侧边栏打开。
                        </div>
                      </div>
                    </div>
                  )}
                  {isLoading && !previewError && (
                    <div className="absolute inset-0 z-10 flex items-center justify-center bg-background/80 text-premium-text-tertiary">
                      <Loader2 size={22} className="animate-spin" />
                    </div>
                  )}
                </>
              ) : (
                <>
                  {isLoading && (
                    <div className="absolute inset-0 z-10 flex items-center justify-center bg-background/80 text-premium-text-tertiary">
                      <Loader2 size={22} className="animate-spin" />
                    </div>
                  )}
                  <iframe
                    ref={iframeRef}
                    key={`${safeUrl}-${iframeKey}`}
                    title={title || safeUrl}
                    src={safeUrl}
                    sandbox="allow-scripts allow-popups allow-forms allow-same-origin"
                    onLoad={() => setIsLoading(false)}
                    className={cn("w-full h-full border-0 bg-white", isLoading && "opacity-0")}
                  />
                </>
              )}
              {previewError && (
                <div className="absolute inset-0 z-20 flex items-center justify-center bg-premium-bg-main/95 p-6 text-center">
                  <div className="max-w-sm space-y-4">
                    <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-500/10 text-amber-500">
                      <AlertCircle size={26} />
                    </div>
                    <div className="space-y-1.5">
                      <div className="text-sm font-semibold text-premium-text-primary">
                        {previewError.title}
                      </div>
                      <div className="text-xs leading-relaxed text-premium-text-secondary">
                        {previewError.message}
                      </div>
                      {previewError.detail && (
                        <div className="break-all text-[11px] text-premium-text-tertiary">
                          {previewError.detail}
                        </div>
                      )}
                    </div>
                    <div className="flex items-center justify-center gap-2">
                      <button
                        type="button"
                        onClick={handleRefresh}
                        className="h-9 px-3 rounded-lg border border-premium-border/70 text-xs font-semibold text-premium-text-secondary hover:text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                      >
                        刷新重试
                      </button>
                      <button
                        type="button"
                        onClick={handleExternalOpen}
                        className="h-9 px-3 rounded-lg bg-primary text-primary-foreground text-xs font-semibold hover:opacity-90 transition-opacity"
                      >
                        在浏览器打开
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>

            {safeUrl && (
              <div className="px-4 py-2 border-t border-premium-border/50 bg-premium-bg-main/80 text-[11px] text-premium-text-tertiary">
                若网站禁止内嵌显示，可用右上角按钮在浏览器打开。
              </div>
            )}

            {selectionMenu && (
              <>
                <div
                  className="fixed inset-0 z-[119]"
                  onMouseDown={() => setSelectionMenu(null)}
                />
                <div
                  className="fixed z-[120] w-[148px] py-1.5 rounded-xl bg-popover/95 backdrop-blur-xl border border-premium-border shadow-2xl animate-in fade-in zoom-in-95 duration-150"
                  style={{ left: selectionMenu.x, top: selectionMenu.y }}
                  onMouseDown={(event) => event.stopPropagation()}
                  onClick={(event) => event.stopPropagation()}
                >
                  <button
                    type="button"
                    onClick={handleSelectionCopy}
                    className="w-full flex items-center gap-2.5 px-3 py-2 text-sm text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Copy size={15} className="text-premium-text-secondary" />
                    复制
                  </button>
                  <button
                    type="button"
                    onClick={handleSelectionQuote}
                    className="w-full flex items-center gap-2.5 px-3 py-2 text-sm text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Quote size={15} className="text-premium-text-secondary" />
                    引用
                  </button>
                  <button
                    type="button"
                    onClick={handleSelectionFavorite}
                    className="w-full flex items-center gap-2.5 px-3 py-2 text-sm text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Star size={15} className="text-yellow-500" fill="currentColor" />
                    收藏
                  </button>
                </div>
              </>
            )}
    </>
  );

  if (embedded) {
    if (!isOpen) return null;
    return (
      <div className="h-full w-full min-h-0 flex flex-col bg-background overflow-hidden">
        {content}
      </div>
    );
  }

  return (
    <DockedPanel
      isOpen={isOpen}
      mode={dockSide}
      onClose={onClose}
      leftDockWidth={leftDockWidth}
      storageKey="edenLinkSidebarWidth"
      defaultWidth={760}
      minWidth={420}
      maxWidthRatio={0.96}
    >
      {content}
    </DockedPanel>
  );
}
