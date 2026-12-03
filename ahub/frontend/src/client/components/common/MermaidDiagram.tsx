import React, { Suspense, useEffect, useId, useMemo, useRef, useState } from "react";
import { CopyButton } from "./MarkdownView";
import { SyntaxHighlighter } from "./SyntaxHighlighter";
import type { XMindMindmapRef } from "./XMindMindmap";
import { detectMermaidDiagramType, isMermaidCode } from "./MermaidDetect";

const LazyXMindMindmap = React.lazy(() =>
  import("./XMindMindmap").then((m) => ({ default: m.XMindMindmap }))
);

export { detectMermaidDiagramType, isMermaidCode };
import {
  Eye,
  Code2,
  Maximize2,
  ZoomIn,
  ZoomOut,
  RotateCcw,
  Download,
  Workflow,
  Sparkles,
  AlertCircle,
} from "lucide-react";
import { cn } from "~/lib/utils";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "~/components/ui/dialog";

const ModalDialog = Dialog as any;
const ModalContent = DialogContent as any;
const ModalHeader = DialogHeader as any;
const ModalTitle = DialogTitle as any;

export interface MermaidDiagramProps {
  code: string;
  isDarkTheme?: boolean;
  className?: string;
}

const MERMAID_AESTHETIC_STYLES = `
/* ====== Eden High-End Mindmap Aesthetics ====== */
.mermaid-svg-wrapper svg {
  overflow: visible !important;
}

/* 1. Root Node: Elegant Indigo Pill/Circle with soft dimensional glow */
.mermaid-svg-wrapper .section-root circle,
.mermaid-svg-wrapper .section-root rect,
.mermaid-svg-wrapper .section-root polygon {
  fill: #4f46e5 !important;
  stroke: #4338ca !important;
  stroke-width: 2.5px !important;
  filter: drop-shadow(0 4px 14px rgba(79, 70, 229, 0.3)) !important;
}
.mermaid-svg-wrapper .section-root text,
.mermaid-svg-wrapper .section-root span {
  fill: #ffffff !important;
  color: #ffffff !important;
  font-weight: 600 !important;
  font-size: 14px !important;
  letter-spacing: 0.02em !important;
}

/* 2. Branch Edges: Replace clumsy 17px bars with delicate 2.25px organic lines */
.mermaid-svg-wrapper [class*="section-edge-"],
.mermaid-svg-wrapper [class*="edge-depth-"],
.mermaid-svg-wrapper .edge {
  stroke-width: 2.25px !important;
  stroke-linecap: round !important;
  stroke-linejoin: round !important;
  opacity: 0.88 !important;
}

/* 3. Node Cards: Modern rounded pills with subtle border & shadow */
.mermaid-svg-wrapper .mindmap-node rect {
  rx: 8px !important;
  ry: 8px !important;
  stroke-width: 1.5px !important;
  filter: drop-shadow(0 2px 5px rgba(0, 0, 0, 0.04)) !important;
}
.mermaid-svg-wrapper .mindmap-node text,
.mermaid-svg-wrapper .mindmap-node span {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Hiragino Sans GB", sans-serif !important;
  font-size: 13px !important;
  font-weight: 500 !important;
}

/* 4. Completely eliminate the harsh contrasting underlines inside nodes */
.mermaid-svg-wrapper .mindmap-node line {
  display: none !important;
}

/* 5. Harmonious Curated Pastel Palette (Light Mode) */
/* Section 0: Purple / Violet */
.mermaid-svg-wrapper .section-0 rect,
.mermaid-svg-wrapper .section-0 circle {
  fill: #f5f3ff !important;
  stroke: #8b5cf6 !important;
}
.mermaid-svg-wrapper .section-0 text,
.mermaid-svg-wrapper .section-0 span {
  fill: #6d28d9 !important;
  color: #6d28d9 !important;
}
.mermaid-svg-wrapper .section-edge-0 {
  stroke: #8b5cf6 !important;
}

/* Section 1: Sky / Azure Blue */
.mermaid-svg-wrapper .section-1 rect,
.mermaid-svg-wrapper .section-1 circle {
  fill: #f0f9ff !important;
  stroke: #0ea5e9 !important;
}
.mermaid-svg-wrapper .section-1 text,
.mermaid-svg-wrapper .section-1 span {
  fill: #0369a1 !important;
  color: #0369a1 !important;
}
.mermaid-svg-wrapper .section-edge-1 {
  stroke: #0ea5e9 !important;
}

/* Section 2: Emerald / Fresh Mint */
.mermaid-svg-wrapper .section-2 rect,
.mermaid-svg-wrapper .section-2 circle {
  fill: #ecfdf5 !important;
  stroke: #10b981 !important;
}
.mermaid-svg-wrapper .section-2 text,
.mermaid-svg-wrapper .section-2 span {
  fill: #047857 !important;
  color: #047857 !important;
}
.mermaid-svg-wrapper .section-edge-2 {
  stroke: #10b981 !important;
}

/* Section 3: Amber / Warm Honey */
.mermaid-svg-wrapper .section-3 rect,
.mermaid-svg-wrapper .section-3 circle {
  fill: #fffbeb !important;
  stroke: #f59e0b !important;
}
.mermaid-svg-wrapper .section-3 text,
.mermaid-svg-wrapper .section-3 span {
  fill: #b45309 !important;
  color: #b45309 !important;
}
.mermaid-svg-wrapper .section-edge-3 {
  stroke: #f59e0b !important;
}

/* Section 4: Rose / Coral */
.mermaid-svg-wrapper .section-4 rect,
.mermaid-svg-wrapper .section-4 circle {
  fill: #fff1f2 !important;
  stroke: #f43f5e !important;
}
.mermaid-svg-wrapper .section-4 text,
.mermaid-svg-wrapper .section-4 span {
  fill: #be123c !important;
  color: #be123c !important;
}
.mermaid-svg-wrapper .section-edge-4 {
  stroke: #f43f5e !important;
}

/* Section 5: Teal */
.mermaid-svg-wrapper .section-5 rect,
.mermaid-svg-wrapper .section-5 circle {
  fill: #f0fdfa !important;
  stroke: #14b8a6 !important;
}
.mermaid-svg-wrapper .section-5 text,
.mermaid-svg-wrapper .section-5 span {
  fill: #0f766e !important;
  color: #0f766e !important;
}
.mermaid-svg-wrapper .section-edge-5 {
  stroke: #14b8a6 !important;
}

/* 6. Dark Mode Palette: Sleek Translucent Glass Cards with Glow */
.dark .mermaid-svg-wrapper .section-root circle,
.dark .mermaid-svg-wrapper .section-root rect,
.dark .mermaid-svg-wrapper .section-root polygon {
  fill: #3730a3 !important;
  stroke: #6366f1 !important;
  filter: drop-shadow(0 4px 16px rgba(99, 102, 241, 0.45)) !important;
}

.dark .mermaid-svg-wrapper .section-0 rect,
.dark .mermaid-svg-wrapper .section-0 circle {
  fill: rgba(139, 92, 246, 0.16) !important;
  stroke: #a78bfa !important;
}
.dark .mermaid-svg-wrapper .section-0 text,
.dark .mermaid-svg-wrapper .section-0 span {
  fill: #ede9fe !important;
  color: #ede9fe !important;
}
.dark .mermaid-svg-wrapper .section-edge-0 {
  stroke: #a78bfa !important;
}

.dark .mermaid-svg-wrapper .section-1 rect,
.dark .mermaid-svg-wrapper .section-1 circle {
  fill: rgba(14, 165, 233, 0.16) !important;
  stroke: #38bdf8 !important;
}
.dark .mermaid-svg-wrapper .section-1 text,
.dark .mermaid-svg-wrapper .section-1 span {
  fill: #e0f2fe !important;
  color: #e0f2fe !important;
}
.dark .mermaid-svg-wrapper .section-edge-1 {
  stroke: #38bdf8 !important;
}

.dark .mermaid-svg-wrapper .section-2 rect,
.dark .mermaid-svg-wrapper .section-2 circle {
  fill: rgba(16, 185, 129, 0.16) !important;
  stroke: #34d399 !important;
}
.dark .mermaid-svg-wrapper .section-2 text,
.dark .mermaid-svg-wrapper .section-2 span {
  fill: #d1fae5 !important;
  color: #d1fae5 !important;
}
.dark .mermaid-svg-wrapper .section-edge-2 {
  stroke: #34d399 !important;
}

.dark .mermaid-svg-wrapper .section-3 rect,
.dark .mermaid-svg-wrapper .section-3 circle {
  fill: rgba(245, 158, 11, 0.16) !important;
  stroke: #fbbf24 !important;
}
.dark .mermaid-svg-wrapper .section-3 text,
.dark .mermaid-svg-wrapper .section-3 span {
  fill: #fef3c7 !important;
  color: #fef3c7 !important;
}
.dark .mermaid-svg-wrapper .section-edge-3 {
  stroke: #fbbf24 !important;
}

.dark .mermaid-svg-wrapper .section-4 rect,
.dark .mermaid-svg-wrapper .section-4 circle {
  fill: rgba(244, 63, 94, 0.16) !important;
  stroke: #fb7185 !important;
}
.dark .mermaid-svg-wrapper .section-4 text,
.dark .mermaid-svg-wrapper .section-4 span {
  fill: #ffe4e6 !important;
  color: #ffe4e6 !important;
}
.dark .mermaid-svg-wrapper .section-edge-4 {
  stroke: #fb7185 !important;
}

.dark .mermaid-svg-wrapper .section-5 rect,
.dark .mermaid-svg-wrapper .section-5 circle {
  fill: rgba(20, 184, 166, 0.16) !important;
  stroke: #2dd4bf !important;
}
.dark .mermaid-svg-wrapper .section-5 text,
.dark .mermaid-svg-wrapper .section-5 span {
  fill: #ccfbf1 !important;
  color: #ccfbf1 !important;
}
.dark .mermaid-svg-wrapper .section-edge-5 {
  stroke: #2dd4bf !important;
}

/* 7. Flowchart Refinements */
.mermaid-svg-wrapper .node rect,
.mermaid-svg-wrapper .node polygon {
  rx: 8px !important;
  ry: 8px !important;
  stroke-width: 1.5px !important;
  filter: drop-shadow(0 2px 4px rgba(0,0,0,0.05)) !important;
}
.mermaid-svg-wrapper .edgePath path {
  stroke-width: 1.75px !important;
}
`;

export function MermaidDiagram({
  code,
  isDarkTheme = false,
  className,
}: MermaidDiagramProps) {
  const [activeTab, setActiveTab] = useState<"preview" | "code">("preview");
  const [svgHtml, setSvgHtml] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [isRendering, setIsRendering] = useState<boolean>(true);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [zoom, setZoom] = useState<number>(1);
  const xmindRef = useRef<XMindMindmapRef>(null);
  const rawId = useId();
  const safeId = useMemo(
    () => `mermaid_${rawId.replace(/[^a-zA-Z0-9_-]/g, "_")}_${Math.random().toString(36).slice(2, 7)}`,
    [rawId]
  );

  const { typeLabel, typeKey } = useMemo(() => detectMermaidDiagramType(code), [code]);

  useEffect(() => {
    let isCancelled = false;

    if (typeKey === "mindmap") {
      setIsRendering(false);
      return;
    }

    const renderSvg = async () => {
      setIsRendering(true);
      setError(null);

      try {
        const mermaidModule = await import("mermaid");
        const mermaid = mermaidModule.default;

        mermaid.initialize({
          startOnLoad: false,
          theme: isDarkTheme ? "dark" : "neutral",
          securityLevel: "loose",
          fontFamily:
            'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", sans-serif',
          themeVariables: isDarkTheme
            ? {
                darkMode: true,
                background: "transparent",
                primaryColor: "#3b82f6",
                primaryBorderColor: "#60a5fa",
                primaryTextColor: "#f8fafc",
                lineColor: "#94a3b8",
                textColor: "#f1f5f9",
                mainBkg: "#1e293b",
                nodeBorder: "#3b82f6",
                clusterBkg: "#0f172a",
                titleColor: "#f8fafc",
                edgeLabelBackground: "#1e293b",
                git0: "#4f46e5",
                gitBranchLabel0: "#ffffff",
                cScale0: "#8b5cf6",
                cScale1: "#0ea5e9",
                cScale2: "#10b981",
                cScale3: "#f59e0b",
                cScale4: "#f43f5e",
                cScale5: "#14b8a6",
              }
            : {
                darkMode: false,
                background: "transparent",
                primaryColor: "#2563eb",
                primaryBorderColor: "#1d4ed8",
                primaryTextColor: "#0f172a",
                lineColor: "#64748b",
                textColor: "#0f172a",
                mainBkg: "#f8fafc",
                nodeBorder: "#2563eb",
                clusterBkg: "#f1f5f9",
                titleColor: "#0f172a",
                edgeLabelBackground: "#ffffff",
                git0: "#4f46e5",
                gitBranchLabel0: "#ffffff",
                cScale0: "#8b5cf6",
                cScale1: "#0ea5e9",
                cScale2: "#10b981",
                cScale3: "#f59e0b",
                cScale4: "#f43f5e",
                cScale5: "#14b8a6",
              },
        });

        // 异步渲染 SVG
        const renderId = `${safeId}_${Date.now()}`;
        const { svg } = await mermaid.render(renderId, code.trim());

        if (!isCancelled) {
          setSvgHtml(svg);
          setError(null);
        }
      } catch (err: any) {
        if (!isCancelled) {
          console.warn("[MermaidDiagram] 解析图表警告:", err);
          setError(err?.message || "图表语法解析失败");
          // 渲染失败时清除 mermaid 临时注入到 body 的孤立 DOM
          try {
            const strayElements = document.querySelectorAll(
              `[id^="d${safeId}"], [id^="${safeId}"]`
            );
            strayElements.forEach((el) => {
              if (!el.closest(".mermaid-diagram-container")) {
                el.remove();
              }
            });
          } catch {
            // ignore cleanup failure
          }
        }
      } finally {
        if (!isCancelled) {
          setIsRendering(false);
        }
      }
    };

    renderSvg();

    return () => {
      isCancelled = true;
    };
  }, [code, isDarkTheme, safeId, typeKey]);

  const handleDownloadSvg = () => {
    if (!svgHtml) return;
    try {
      const blob = new Blob([svgHtml], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${typeLabel}_${Date.now()}.svg`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (e) {
      console.error("下载 SVG 失败", e);
    }
  };

  return (
    <div
      className={cn(
        "mermaid-diagram-container not-prose relative group my-4 max-w-full min-w-0 rounded-xl overflow-hidden border border-border bg-card/60 shadow-xs",
        className
      )}
    >
      {/* 顶部工具栏 */}
      <div className="flex items-center justify-between px-3 py-2 bg-muted/70 backdrop-blur-xs border-b border-border/80 gap-2">
        {/* 左侧：图表类别标识 */}
        <div className="flex items-center gap-1.5">
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-semibold bg-primary/10 text-primary border border-primary/20">
            <Workflow size={12} className="shrink-0 text-primary" />
            <span>{typeKey === "mindmap" ? "思维导图 (XMind)" : typeLabel}</span>
          </span>
          {isRendering && typeKey !== "mindmap" && (
            <span className="text-[11px] text-muted-foreground animate-pulse flex items-center gap-1">
              <Sparkles size={11} /> 渲染中...
            </span>
          )}
        </div>

        {/* 右侧：模式切换 & 操作按钮 */}
        <div className="flex items-center gap-1.5">
          {/* 图表 / 源码 切换 Tab */}
          <div className="flex items-center rounded-lg bg-black/5 dark:bg-white/10 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setActiveTab("preview")}
              className={cn(
                "px-2 py-1 rounded-md transition-all flex items-center gap-1 font-medium cursor-pointer",
                activeTab === "preview"
                  ? "bg-background text-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              )}
              title="切换为可视化图表"
            >
              <Eye size={12} /> 图表
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("code")}
              className={cn(
                "px-2 py-1 rounded-md transition-all flex items-center gap-1 font-medium cursor-pointer",
                activeTab === "code"
                  ? "bg-background text-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              )}
              title="查看原始 Mermaid 代码"
            >
              <Code2 size={12} /> 源码
            </button>
          </div>

          {/* 预览模式下的辅助工具（统一位于顶部工具栏，与流程图完全一致） */}
          {activeTab === "preview" && (
            <div className="flex items-center gap-1 pl-1 border-l border-border/60">
              {typeKey === "mindmap" ? (
                <>
                  <button
                    type="button"
                    onClick={() => xmindRef.current?.fit()}
                    className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                    title="自适应居中"
                  >
                    <RotateCcw size={13} />
                  </button>
                  <button
                    type="button"
                    onClick={() => xmindRef.current?.downloadSvg()}
                    className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                    title="导出为 SVG 矢量图"
                  >
                    <Download size={13} />
                  </button>
                  <button
                    type="button"
                    onClick={() => xmindRef.current?.openFullscreen()}
                    className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                    title="全屏放大查看"
                  >
                    <Maximize2 size={13} />
                  </button>
                </>
              ) : (
                svgHtml && !error && (
                  <>
                    <button
                      type="button"
                      onClick={() => setZoom((z) => Math.min(z + 0.15, 2.5))}
                      className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                      title="放大"
                    >
                      <ZoomIn size={13} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setZoom((z) => Math.max(z - 0.15, 0.5))}
                      className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                      title="缩小"
                    >
                      <ZoomOut size={13} />
                    </button>
                    {zoom !== 1 && (
                      <button
                        type="button"
                        onClick={() => setZoom(1)}
                        className="h-7 px-1.5 text-[10px] flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                        title="重置缩放"
                      >
                        <RotateCcw size={11} className="mr-0.5" /> 100%
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={handleDownloadSvg}
                      className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                      title="导出为 SVG 矢量图"
                    >
                      <Download size={13} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setIsFullscreen(true)}
                      className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/80 transition-colors cursor-pointer"
                      title="全屏放大查看"
                    >
                      <Maximize2 size={13} />
                    </button>
                  </>
                )
              )}
            </div>
          )}

          {/* 复制代码按钮 */}
          <CopyButton
            content={code}
            className="h-7 w-7 border-border/60 bg-transparent hover:bg-muted text-muted-foreground hover:text-foreground"
          />
        </div>
      </div>

      {/* 主体内容 */}
      <div className="relative min-h-[90px] w-full">
        {activeTab === "preview" ? (
          typeKey === "mindmap" ? (
            <div className="p-2 sm:p-3">
              <Suspense
                fallback={
                  <div className="min-h-[140px] flex items-center justify-center text-xs text-muted-foreground animate-pulse">
                    正在加载思维导图引擎...
                  </div>
                }
              >
                <LazyXMindMindmap ref={xmindRef} code={code} isDarkTheme={isDarkTheme} />
              </Suspense>
            </div>
          ) : (
            <div>
              {error ? (
              <div className="p-4 flex flex-col items-center justify-center gap-2 text-center text-xs text-muted-foreground bg-muted/20">
                <AlertCircle size={18} className="text-amber-500 shrink-0" />
                <div>
                  <p className="font-medium text-foreground">
                    图表语法解析暂未就绪或存在格式问题
                  </p>
                  <p className="text-[11px] text-muted-foreground/80 mt-0.5">
                    已自动切换或点击右上方「源码」查看文本
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setActiveTab("code")}
                  className="mt-1 px-3 py-1 rounded-md text-xs font-medium bg-muted hover:bg-muted/80 border border-border text-foreground transition-colors cursor-pointer"
                >
                  查看源代码
                </button>
              </div>
            ) : svgHtml ? (
              <div
                className="p-4 sm:p-6 overflow-x-auto overflow-y-hidden max-w-full flex justify-center items-center bg-muted/15 dark:bg-black/25 relative"
                style={{
                  backgroundImage:
                    "radial-gradient(rgba(148, 163, 184, 0.18) 1px, transparent 1px)",
                  backgroundSize: "16px 16px",
                }}
              >
                <style>{MERMAID_AESTHETIC_STYLES}</style>
                <div
                  style={{
                    transform: `scale(${zoom})`,
                    transformOrigin: "center center",
                    transition: "transform 0.15s ease-out",
                  }}
                  className="mermaid-svg-wrapper flex justify-center items-center max-w-full [&>svg]:max-w-full [&>svg]:h-auto py-2"
                  dangerouslySetInnerHTML={{ __html: svgHtml }}
                />
              </div>
            ) : (
              <div className="p-8 flex items-center justify-center text-xs text-muted-foreground gap-2">
                <Sparkles size={14} className="animate-spin text-primary" />
                <span>正在加载并渲染图表...</span>
              </div>
            )}
          </div>
        )
      ) : (
        <div className="max-w-full overflow-x-auto">
            <Suspense
              fallback={
                <pre className="m-0 p-3 text-[13px] whitespace-pre-wrap break-words">
                  {code}
                </pre>
              }
            >
              <SyntaxHighlighter
                language="markdown"
                isDarkTheme={isDarkTheme}
                PreTag="div"
                wrapLongLines
                customStyle={{
                  margin: 0,
                  padding: "14px 16px",
                  fontSize: 13,
                  lineHeight: 1.6,
                  maxWidth: "100%",
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-word",
                  overflowWrap: "anywhere",
                }}
                codeTagProps={{
                  style: {
                    fontFamily:
                      "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-word",
                    overflowWrap: "anywhere",
                  },
                }}
              >
                {code}
              </SyntaxHighlighter>
            </Suspense>
          </div>
        )}
      </div>

      {/* 全屏放大查看弹窗 */}
      <ModalDialog open={isFullscreen} onOpenChange={setIsFullscreen}>
        <ModalContent className="max-w-[92vw] sm:max-w-[90vw] md:max-w-[85vw] h-[85vh] p-0 flex flex-col overflow-hidden bg-card/95 backdrop-blur-xl border-border/80">
          <ModalHeader className="px-5 py-3 border-b border-border/60 flex flex-row items-center justify-between shrink-0 m-0 space-y-0">
            <ModalTitle className="text-base font-semibold flex items-center gap-2">
              <Workflow size={16} className="text-primary" />
              <span>{typeLabel} — 全屏可视化预览</span>
            </ModalTitle>
            <div className="flex items-center gap-2 pr-6">
              <button
                type="button"
                onClick={handleDownloadSvg}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 text-xs rounded-md border border-border bg-muted/60 hover:bg-muted text-foreground transition-colors cursor-pointer"
              >
                <Download size={13} /> 导出 SVG
              </button>
            </div>
          </ModalHeader>

          <div
            className="flex-1 overflow-auto p-6 flex items-center justify-center bg-muted/15 dark:bg-black/25 relative"
            style={{
              backgroundImage:
                "radial-gradient(rgba(148, 163, 184, 0.18) 1px, transparent 1px)",
              backgroundSize: "20px 20px",
            }}
          >
            <style>{MERMAID_AESTHETIC_STYLES}</style>
            <div
              className="mermaid-svg-wrapper max-w-full max-h-full flex items-center justify-center [&>svg]:max-w-full [&>svg]:max-h-full [&>svg]:h-auto"
              dangerouslySetInnerHTML={{ __html: svgHtml }}
            />
          </div>
        </ModalContent>
      </ModalDialog>
    </div>
  );
}
