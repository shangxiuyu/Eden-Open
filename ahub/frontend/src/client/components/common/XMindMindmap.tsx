import { useEffect, useRef, useState, useMemo, forwardRef, useImperativeHandle } from "react";
import { Transformer } from "markmap-lib";
import { Markmap } from "markmap-view";
import {
  Download,
  RotateCcw,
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

const transformer = new Transformer();

/**
 * 将 Mermaid 的 mindmap 语法转换为标准 Markdown 多级大纲
 */
export function mermaidMindmapToMarkdown(code: string): string {
  const lines = (code || "").trim().split("\n");
  const result: string[] = [];
  let minIndent = -1;
  let hasRoot = false;

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed || trimmed === "mindmap" || trimmed.startsWith("%%")) continue;

    const indentMatch = rawLine.match(/^(\s*)/);
    const indent = indentMatch ? indentMatch[1].length : 0;
    if (minIndent === -1) minIndent = indent;
    const relIndent = Math.max(0, indent - minIndent);
    const level = Math.floor(relIndent / 2);

    let clean = trimmed;
    clean = clean.replace(/^root\b\s*/, "");
    const shapeMatch = clean.match(
      /^(?:\(\((.+?)\)\)|\[(.+?)\]|\((.+?)\)|\{\{(.+?)\}\}|>(.+?)\]|(.+))$/
    );
    if (shapeMatch) {
      clean = (
        shapeMatch[1] ||
        shapeMatch[2] ||
        shapeMatch[3] ||
        shapeMatch[4] ||
        shapeMatch[5] ||
        shapeMatch[6] ||
        clean
      ).trim();
    }

    if (!hasRoot && level === 0) {
      result.push(`# ${clean}`);
      hasRoot = true;
    } else {
      const listLevel = hasRoot ? Math.max(0, level - 1) : level;
      result.push(`${"  ".repeat(listLevel)}- ${clean}`);
    }
  }

  // 兜底：如果没成功解析出任何条目，返回原文本
  return result.length > 0 ? result.join("\n") : code;
}

export interface XMindMindmapRef {
  fit: () => void;
  downloadSvg: () => void;
  openFullscreen: () => void;
}

export interface XMindMindmapProps {
  code: string;
  isDarkTheme?: boolean;
  className?: string;
  height?: number | string;
}

/**
 * 全屏弹窗内的独立导图视图，负责在弹窗展开动画完成后精准完成自适应居中渲染
 */
function FullscreenXMindView({
  markdownContent,
  basicColors,
  isDarkTheme,
}: {
  markdownContent: string;
  basicColors: string[];
  isDarkTheme: boolean;
}) {
  const svgRef = useRef<SVGSVGElement>(null);
  const mmRef = useRef<Markmap | null>(null);

  const handleFit = () => {
    mmRef.current?.fit();
  };

  const handleDownloadSvg = () => {
    const svgEl = svgRef.current;
    if (!svgEl) return;
    try {
      const serializer = new XMLSerializer();
      let source = serializer.serializeToString(svgEl);
      if (!source.match(/^<svg[^>]+xmlns="http:\/\/www\.w3\.org\/2000\/svg"/)) {
        source = source.replace(/^<svg/, '<svg xmlns="http://www.w3.org/2000/svg"');
      }
      const blob = new Blob([source], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `思维导图_全屏_${Date.now()}.svg`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (e) {
      console.error("下载 SVG 失败", e);
    }
  };

  useEffect(() => {
    const svgEl = svgRef.current;
    if (!svgEl) return;

    let mm: Markmap | null = null;
    let cancelled = false;

    const renderMap = () => {
      if (cancelled) return;
      if (!svgEl.clientWidth || !svgEl.clientHeight) return;
      try {
        const { root } = transformer.transform(markdownContent);
        if (!mm) {
          mm = Markmap.create(
            svgEl,
            {
              color: (node: any) => {
                const depth = node.state?.depth || 0;
                return basicColors[depth % basicColors.length];
              },
              duration: 200,
              spacingHorizontal: 80,
              spacingVertical: 8,
              paddingX: 24,
              autoFit: true,
              pan: true,
              zoom: true,
            },
            root
          );
          mmRef.current = mm;
        } else {
          mm.setData(root);
        }
        mm.fit();
      } catch (err) {
        console.warn("[FullscreenXMindView] 渲染失败:", err);
      }
    };

    const ro = new ResizeObserver(() => {
      renderMap();
    });
    ro.observe(svgEl.parentElement || svgEl);

    // 弹窗展开关键帧逐级重试触发渲染，确保弹窗完成过渡动画后 100% 出现画面
    [40, 120, 240, 450].forEach((ms) => setTimeout(renderMap, ms));

    return () => {
      cancelled = true;
      ro.disconnect();
      mm?.destroy();
      mmRef.current = null;
    };
  }, [markdownContent, basicColors]);

  return (
    <>
      <ModalHeader className="px-5 py-3 border-b border-border/60 flex flex-row items-center justify-between shrink-0 m-0 space-y-0">
        <ModalTitle className="text-sm font-semibold flex items-center gap-2 text-foreground">
          <span>思维导图 — XMind 树状全屏浏览</span>
        </ModalTitle>
        <div className="flex items-center gap-2 pr-6">
          <button
            type="button"
            onClick={handleFit}
            className="inline-flex items-center gap-1 px-2.5 py-1 text-xs rounded-md border border-border bg-muted/60 hover:bg-muted text-foreground transition-colors cursor-pointer"
          >
            <RotateCcw size={12} /> 居中适应
          </button>
          <button
            type="button"
            onClick={handleDownloadSvg}
            className="inline-flex items-center gap-1 px-2.5 py-1 text-xs rounded-md border border-border bg-muted/60 hover:bg-muted text-foreground transition-colors cursor-pointer"
          >
            <Download size={12} /> 导出 SVG
          </button>
        </div>
      </ModalHeader>

      <div
        className="flex-1 min-h-0 w-full h-full relative overflow-hidden"
        style={{
          backgroundImage: isDarkTheme
            ? "radial-gradient(rgba(255, 255, 255, 0.08) 1px, transparent 1px)"
            : "radial-gradient(rgba(0, 0, 0, 0.06) 1px, transparent 1px)",
          backgroundSize: "20px 20px",
        }}
      >
        <svg
          ref={svgRef}
          className="w-full h-full block cursor-grab active:cursor-grabbing"
          style={{
            fontFamily:
              '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Hiragino Sans GB", sans-serif',
          }}
        />
      </div>
    </>
  );
}

export const XMindMindmap = forwardRef<XMindMindmapRef, XMindMindmapProps>(function XMindMindmap(
  {
    code,
    isDarkTheme = false,
    className,
    height = 360,
  },
  ref
) {
  const svgRef = useRef<SVGSVGElement>(null);
  const markmapInstanceRef = useRef<Markmap | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);

  // XMind 经典基础色系：克制、极简、商务感，杜绝高饱和荧光彩虹色
  const basicColors = useMemo(
    () =>
      isDarkTheme
        ? ["#60a5fa", "#94a3b8", "#38bdf8", "#818cf8"]
        : ["#2563eb", "#64748b", "#0284c7", "#475569"],
    [isDarkTheme]
  );

  const markdownContent = useMemo(() => {
    return code.trim().startsWith("mindmap")
      ? mermaidMindmapToMarkdown(code)
      : code;
  }, [code]);

  const handleFit = () => {
    markmapInstanceRef.current?.fit();
  };

  const handleDownloadSvg = () => {
    const svgEl = svgRef.current;
    if (!svgEl) return;
    try {
      const serializer = new XMLSerializer();
      let source = serializer.serializeToString(svgEl);
      if (!source.match(/^<svg[^>]+xmlns="http:\/\/www\.w3\.org\/2000\/svg"/)) {
        source = source.replace(/^<svg/, '<svg xmlns="http://www.w3.org/2000/svg"');
      }
      const blob = new Blob([source], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `思维导图_${Date.now()}.svg`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (e) {
      console.error("下载 SVG 失败", e);
    }
  };

  useImperativeHandle(
    ref,
    () => ({
      fit: handleFit,
      downloadSvg: handleDownloadSvg,
      openFullscreen: () => setIsFullscreen(true),
    }),
    []
  );

  // 主视窗渲染
  useEffect(() => {
    const svgEl = svgRef.current;
    if (!svgEl) return;

    let mm: Markmap | null = markmapInstanceRef.current;
    let cancelled = false;

    const renderMainMap = () => {
      if (cancelled) return;
      if (!svgEl.clientWidth || !svgEl.clientHeight) return;
      try {
        const { root } = transformer.transform(markdownContent);
        if (!mm) {
          mm = Markmap.create(
            svgEl,
            {
              color: (node: any) => {
                const depth = node.state?.depth || 0;
                return basicColors[depth % basicColors.length];
              },
              duration: 250,
              spacingHorizontal: 70,
              spacingVertical: 6,
              paddingX: 18,
              autoFit: true,
              pan: true,
              zoom: true,
            },
            root
          );
          markmapInstanceRef.current = mm;
        } else {
          mm.setData(root);
        }
        mm.fit();
      } catch (err) {
        console.warn("[XMindMindmap] 渲染失败:", err);
      }
    };

    const ro = new ResizeObserver(() => {
      renderMainMap();
    });
    ro.observe(svgEl.parentElement || svgEl);

    [40, 100, 200].forEach((ms) => setTimeout(renderMainMap, ms));

    return () => {
      cancelled = true;
      ro.disconnect();
    };
  }, [markdownContent, basicColors]);

  return (
    <div
      className={cn(
        "xmind-mindmap-root relative w-full overflow-hidden rounded-lg bg-card/40 border border-border/60 select-none",
        className
      )}
    >
      {/* 极简网格画布背景 */}
      <div
        className="w-full relative"
        style={{
          height: typeof height === "number" ? `${height}px` : height,
          backgroundImage: isDarkTheme
            ? "radial-gradient(rgba(255, 255, 255, 0.08) 1px, transparent 1px)"
            : "radial-gradient(rgba(0, 0, 0, 0.06) 1px, transparent 1px)",
          backgroundSize: "16px 16px",
        }}
      >
        <svg
          ref={svgRef}
          className="w-full h-full block cursor-grab active:cursor-grabbing"
          style={{
            fontFamily:
              '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Hiragino Sans GB", sans-serif',
          }}
        />

        {/* 顶部居中小贴士 */}
        <div className="absolute top-2 left-3 pointer-events-none text-[10px] text-muted-foreground/60">
          💡 支持滚轮缩放 / 拖拽平移 / 点击圆圈折叠子节点
        </div>
      </div>

      {/* 全屏大图模式 */}
      <ModalDialog open={isFullscreen} onOpenChange={setIsFullscreen}>
        <ModalContent className="max-w-[94vw] h-[88vh] p-0 flex flex-col overflow-hidden bg-card/95 backdrop-blur-2xl border-border/80">
          {isFullscreen && (
            <FullscreenXMindView
              markdownContent={markdownContent}
              basicColors={basicColors}
              isDarkTheme={isDarkTheme}
            />
          )}
        </ModalContent>
      </ModalDialog>
    </div>
  );
});
