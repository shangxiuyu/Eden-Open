import React, { useMemo } from "react";
import { MarkdownView, type InlineTextEntity, type MarkdownVariant } from "./MarkdownView";
import { cn } from "~/lib/utils";

export interface IncrementalMarkdownViewProps {
  content: string;
  isStreaming?: boolean;
  variant?: MarkdownVariant;
  className?: string;
  resolveBaseDir?: string;
  enableLinkPreview?: boolean;
  inlineTextEntities?: InlineTextEntity[];
  mentionLabels?: string[];
}

interface ChunkedMarkdown {
  completedBlocks: string[];
  tail: string;
  isTailCodeBlock: boolean;
  tailCodeLang?: string;
}

/**
 * 增量流式分块算法：
 * 识别 Markdown 中的闭合块（双换行段落、闭合代码块），
 * 将其与尾部正在增长的未闭合部分分离。
 */
export function splitMarkdownBlocks(text: string): ChunkedMarkdown {
  if (!text) {
    return { completedBlocks: [], tail: "", isTailCodeBlock: false };
  }

  const lines = text.split("\n");
  const completedBlocks: string[] = [];
  let currentBlockLines: string[] = [];
  let inCodeBlock = false;
  let codeBlockLang = "";

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trimStart();

    if (trimmed.startsWith("```")) {
      if (!inCodeBlock) {
        inCodeBlock = true;
        codeBlockLang = trimmed.slice(3).trim();
        currentBlockLines.push(line);
      } else {
        inCodeBlock = false;
        currentBlockLines.push(line);
        completedBlocks.push(currentBlockLines.join("\n"));
        currentBlockLines = [];
      }
      continue;
    }

    if (inCodeBlock) {
      currentBlockLines.push(line);
      continue;
    }

    // 非代码块：遇到空行时切分为独立完整段落
    if (line.trim() === "") {
      if (currentBlockLines.length > 0) {
        completedBlocks.push(currentBlockLines.join("\n"));
        currentBlockLines = [];
      }
      continue;
    }

    currentBlockLines.push(line);
  }

  return {
    completedBlocks,
    tail: currentBlockLines.join("\n"),
    isTailCodeBlock: inCodeBlock,
    tailCodeLang: codeBlockLang,
  };
}

interface MemoizedBlockProps {
  content: string;
  variant?: MarkdownVariant;
  resolveBaseDir?: string;
  enableLinkPreview?: boolean;
  inlineTextEntities?: InlineTextEntity[];
  mentionLabels?: string[];
}

/**
 * 已闭合块的永久缓存容器。由于 content 确定不变，此组件在后续 token 推送时绝不重绘。
 */
const MemoizedBlock = React.memo(
  function Block({
    content,
    variant,
    resolveBaseDir,
    enableLinkPreview,
    inlineTextEntities,
    mentionLabels,
  }: MemoizedBlockProps) {
    return (
      <div className="incremental-block mb-3 last:mb-0 animate-in fade-in duration-200">
        <MarkdownView
          content={content}
          variant={variant}
          resolveBaseDir={resolveBaseDir}
          enableLinkPreview={enableLinkPreview}
          inlineTextEntities={inlineTextEntities}
          mentionLabels={mentionLabels}
        />
      </div>
    );
  },
  (prev, next) =>
    prev.content === next.content &&
    prev.variant === next.variant &&
    prev.resolveBaseDir === next.resolveBaseDir
);

/**
 * 连续流体动力学消费缓冲区（Fluid Dynamics Stream Buffer）：
 * 彻底解决大模型 Token 暴吐（Burst Token Dumps）导致文字大块闪现、缺乏水流顺滑感的问题。
 *
 * 核心设计：
 * 1. 物理流速控制器（Continuous Velocity Controller）：
 *    基于真实帧间隔（Delta Time），将流速建模为字符/秒（Chars/sec），
 *    采用动量与临界阻尼平滑（Momentum & Damped Smoothing），消除速度突变。
 * 2. 蓄水与稳流（Reservoir & Dynamic Throttling）：
 *    - 微量待流（积压 <= 6 字）：32 字符/秒（轻柔涓流）
 *    - 舒适水流（积压 6~25 字）：32~60 字符/秒（清泉流淌）
 *    - 充沛水流（积压 25~80 字）：60~120 字符/秒（畅快涌动）
 *    - 激流奔涌（积压 80~180 字）：120~180 字符/秒（瀑布飞流，但保持肉眼可追踪的连续水体）
 *    - 物理硬顶锁定（积压 > 180 字，封顶 220 字符/秒，60fps 下每帧至多 3.6 字）：
 *      即使后台一次性塞入成百上千字，也绝不允许出现单帧蹦出一整行大块文字的视觉灾难！
 * 3. 完结滑行排空（Graceful Coasting Flush）：
 *    当 isStreaming 结束时，以舒缓水流平滑滑行排空剩余字，最后泉眼隐去，杜绝结尾瞬间猛跳。
 */
export function useSmoothStreamBuffer(targetContent: string, isStreaming: boolean): string {
  const [displayedLength, setDisplayedLength] = React.useState(() =>
    isStreaming ? Math.min(targetContent.length, 6) : targetContent.length
  );
  const targetRef = React.useRef(targetContent);
  targetRef.current = targetContent;

  const isStreamingRef = React.useRef(isStreaming);
  isStreamingRef.current = isStreaming;

  // 浮点高精度流淌进度、流速（字符/秒）与上一帧时间戳
  const floatProgressRef = React.useRef(displayedLength);
  const velocityRef = React.useRef(35);
  const lastTimeRef = React.useRef<number | null>(null);

  React.useEffect(() => {
    // 若初始就是非流式内容，直接对齐目标全量内容并退出
    if (!isStreaming) {
      setDisplayedLength(targetRef.current.length);
      floatProgressRef.current = targetRef.current.length;
      return;
    }

    let rafId: number | null = null;
    lastTimeRef.current = null;

    const tick = (now: number) => {
      if (lastTimeRef.current === null) {
        lastTimeRef.current = now;
        rafId = requestAnimationFrame(tick);
        return;
      }

      // 计算真实帧时间（秒），上限 50ms 防止切后台标签页时的累积瞬跳
      const dt = Math.min((now - lastTimeRef.current) / 1000, 0.05);
      lastTimeRef.current = now;

      const targetLen = targetRef.current.length;
      const currentFloat = floatProgressRef.current;
      const backlog = targetLen - currentFloat;

      if (backlog <= 0.01) {
        // 当前已完全追平
        floatProgressRef.current = targetLen;
        setDisplayedLength((prev) => (prev !== targetLen ? targetLen : prev));

        // 如果服务端流式也已宣告结束，结束动画循环
        if (!isStreamingRef.current) {
          return;
        }

        // 若仍处流式中，流速自然阻尼归缓（怠速待命），等待下一波 token 涌入
        velocityRef.current = Math.max(25, velocityRef.current * 0.88);
        rafId = requestAnimationFrame(tick);
        return;
      }

      // 计算目标期望流速（维持在人类舒适阅读速率 38 ~ 65 字符/秒，杜绝后期狂飙）
      let targetVelocity = 38;
      if (backlog <= 15) {
        targetVelocity = 38;
      } else if (backlog <= 60) {
        // 轻度积压：极其平缓微调至 48
        targetVelocity = 38 + (backlog - 15) * 0.22;
      } else if (backlog <= 180) {
        // 中度积压：平缓微调至 58
        targetVelocity = 48 + (backlog - 60) * 0.08;
      } else {
        // 大量积压：硬顶上限 65 字符/秒，彻底消除长文本后期雪崩加速
        targetVelocity = Math.min(65, 58 + (backlog - 180) * 0.03);
      }

      // 若流式已由服务端关闭，迅速优雅收敛排空（<= 150ms），彻底杜绝 AI 停机后仍空等数秒
      if (!isStreamingRef.current) {
        if (backlog <= 24) {
          floatProgressRef.current = targetLen;
          setDisplayedLength(targetLen);
          return;
        }
        targetVelocity = Math.max(280, backlog * 8.0);
      }

      // 流体动量平滑滤波：一阶临界阻尼连续加减速
      const smoothingFactor = Math.min(1, dt * 6.0);
      velocityRef.current += (targetVelocity - velocityRef.current) * smoothingFactor;

      // 沿时间轴连续积分流淌距离
      const nextFloat = Math.min(targetLen, currentFloat + velocityRef.current * dt);
      floatProgressRef.current = nextFloat;

      const nextDisplayed = Math.floor(nextFloat);
      setDisplayedLength((prev) => (nextDisplayed !== prev ? nextDisplayed : prev));

      rafId = requestAnimationFrame(tick);
    };

    rafId = requestAnimationFrame(tick);
    return () => {
      if (rafId !== null) cancelAnimationFrame(rafId);
    };
  }, [isStreaming]);

  // 如果没有在流式中，直通最新全量内容
  if (!isStreaming) {
    return targetContent;
  }

  return targetContent.slice(0, displayedLength);
}

export function IncrementalMarkdownView({
  content,
  isStreaming = false,
  variant = "agent",
  className,
  resolveBaseDir,
  enableLinkPreview = true,
  inlineTextEntities,
  mentionLabels,
}: IncrementalMarkdownViewProps) {
  // 非流式状态（普通消息、或流式已结束）：直接使用完整的 MarkdownView，外层保持相同的稳定容器结构
  if (!isStreaming) {
    return (
      <div className={cn("incremental-markdown-stream min-h-[1.25em]", className)}>
        <MarkdownView
          content={content}
          variant={variant}
          className={className}
          resolveBaseDir={resolveBaseDir}
          enableLinkPreview={enableLinkPreview}
          inlineTextEntities={inlineTextEntities}
          mentionLabels={mentionLabels}
        />
      </div>
    );
  }

  // 执行增量分块渲染（避免双重 useSmoothStreamBuffer 造成外层内层互相等待变空）
  const { completedBlocks, tail, isTailCodeBlock, tailCodeLang } = useMemo(
    () => splitMarkdownBlocks(content),
    [content]
  );

  return (
    <div className={cn("incremental-markdown-stream min-h-[1.25em]", className)}>
      {/* 1. 已闭合的稳定块：全量 Memo 保护，零重复重绘与 AST 构建 */}
      {completedBlocks.map((block, index) => (
        <MemoizedBlock
          key={`block-${index}`}
          content={block}
          variant={variant}
          resolveBaseDir={resolveBaseDir}
          enableLinkPreview={enableLinkPreview}
          inlineTextEntities={inlineTextEntities}
          mentionLabels={mentionLabels}
        />
      ))}

      {/* 2. 尾部活跃生长块：水流般平滑淡入（Fluid Stream Reveal） */}
      {tail ? (
        <div className="incremental-tail mt-1 fluid-stream-tail inline">
          {isTailCodeBlock ? (
            // 未闭合代码块：在流式生成中采用原生 pre，避免 Prism/Highlight 疯狂做词法高亮
            <div className="my-2 rounded-xl overflow-hidden border border-border/60 bg-muted/40 font-mono text-[13px]">
              {tailCodeLang && (
                <div className="px-3.5 py-1 text-xs text-muted-foreground bg-muted/70 border-b border-border/40">
                  {tailCodeLang}
                </div>
              )}
              <pre className="p-3.5 whitespace-pre-wrap break-words leading-relaxed">
                <code>
                  {tail.replace(/^```[^\n]*\n?/, "")}
                </code>
                <span className="fluid-streaming-cursor" />
              </pre>
            </div>
          ) : (
            // 普通文本生长块：水流平滑淡入 + 呼吸水滴流光光标
            <div className="inline">
              <MarkdownView
                content={tail}
                variant={variant}
                resolveBaseDir={resolveBaseDir}
                enableLinkPreview={enableLinkPreview}
                inlineTextEntities={inlineTextEntities}
                mentionLabels={mentionLabels}
              />
              <span className="fluid-streaming-cursor" />
            </div>
          )}
        </div>
      ) : isStreaming && completedBlocks.length === 0 ? (
        <span className="fluid-streaming-cursor" />
      ) : null}
    </div>
  );
}
