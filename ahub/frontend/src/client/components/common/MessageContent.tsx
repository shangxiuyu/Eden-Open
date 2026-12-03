import React from "react";
import { ChevronDown, ChevronUp, Terminal } from "lucide-react";
import { ToolBox } from "./ToolBox";
import { type InlineTextEntity } from "./MarkdownView";
import { IncrementalMarkdownView } from "./IncrementalMarkdownView";
import { cn } from "~/lib/utils";
import type { ToolCall, ToolResult, AwaitingUserQuestion } from "@shared/types";
import { useUiSettingsStore } from "~/store/uiSettingsStore";
import { isSilenceMarker, stripSilencePrefix } from "~/utils/silenceMarker";

interface MessageContentProps {
  content: string;
  reasoning?: string;
  isStreaming?: boolean;
  isUsingTool?: boolean;
  toolCalls?: ToolCall[];
  toolResults?: ToolResult[];
  awaitingUserQuestion?: AwaitingUserQuestion;
  variant?: "user" | "agent";
  metadata?: Record<string, any>;
  /** Session working dir — lets bare filenames render as resolvable file links. */
  resolveBaseDir?: string;
  inlineTextEntities?: InlineTextEntity[];
  mentionLabels?: string[];
  onCancel?: () => void;
}

const COLLAPSED_ANSWER_HEIGHT = 360;
const MINIMUM_COLLAPSE_TRIGGER_MULTIPLIER = 2;
const MINIMUM_COLLAPSIBLE_LINE_COUNT = 20;
const FALLBACK_ANSWER_LINE_HEIGHT = 20;

const DEFAULT_THINKING_PHRASES = [
  "正在思考...",
  "正在梳理上下文...",
  "正在分析关键信息...",
  "正在组织回答内容...",
  "正在推敲细节...",
];

export function LiveThinkingPhrase({
  className,
}: {
  reasoning?: string;
  className?: string;
}) {
  const [tickerIndex, setTickerIndex] = React.useState(0);

  React.useEffect(() => {
    const interval = setInterval(() => {
      setTickerIndex((prev) => (prev + 1) % DEFAULT_THINKING_PHRASES.length);
    }, 2000);
    return () => clearInterval(interval);
  }, []);

  const phraseText = DEFAULT_THINKING_PHRASES[tickerIndex];

  return (
    <span
      key={phraseText}
      className={cn(
        "truncate inline-block transition-all duration-300 animate-in fade-in slide-in-from-bottom-0.5",
        className
      )}
      title={phraseText}
    >
      {phraseText}
    </span>
  );
}

function CollapsibleAnswer({
  children,
  isStreaming,
  enabled,
}: {
  children: React.ReactNode;
  isStreaming?: boolean;
  enabled?: boolean;
}) {
  const storeEnabled = useUiSettingsStore((s) => s.collapseLongMessages ?? false);
  const isEnabled = enabled !== undefined ? enabled : storeEnabled;
  const contentRef = React.useRef<HTMLDivElement>(null);
  const scrollPositionRef = React.useRef<{ container: HTMLElement; top: number } | null>(null);
  const [isLongAnswer, setIsLongAnswer] = React.useState(false);
  const [isExpanded, setIsExpanded] = React.useState(false);

  React.useLayoutEffect(() => {
    if (!isEnabled) {
      setIsLongAnswer(false);
      return;
    }
    const contentElement = contentRef.current;
    // Measuring every streamed token forces a layout pass on the entire chat.
    // The answer cannot collapse while it is streaming, so wait until it is
    // complete before starting the observer.
    if (!contentElement || isStreaming) return;

    const updateAnswerLength = () => {
      const rawLineHeight = window.getComputedStyle(contentElement).lineHeight;
      const lineHeight = Number.parseFloat(rawLineHeight);
      const lineHeightPx = Number.isFinite(lineHeight) ? lineHeight : FALLBACK_ANSWER_LINE_HEIGHT;
      // The decision threshold and the collapsed height are intentionally
      // different: only offer collapsing when enough content would actually be
      // hidden. Require at least one additional preview-height of content so
      // headings and paragraph spacing do not make short answers collapsible.
      const minimumCollapsibleHeight = Math.max(
        COLLAPSED_ANSWER_HEIGHT * MINIMUM_COLLAPSE_TRIGGER_MULTIPLIER,
        lineHeightPx * MINIMUM_COLLAPSIBLE_LINE_COUNT
      );

      setIsLongAnswer(contentElement.getBoundingClientRect().height > minimumCollapsibleHeight + 1);
    };

    updateAnswerLength();
    const observer = new ResizeObserver(updateAnswerLength);
    observer.observe(contentElement);
    return () => observer.disconnect();
  }, [isStreaming, isEnabled]);

  if (!isEnabled) {
    return <div className="min-w-0">{children}</div>;
  }

  // Keep an in-progress answer visible as it arrives. Completed answers only
  // collapse once they are substantially longer than the preview.
  const canCollapse = isLongAnswer && !isStreaming;
  const isCollapsed = canCollapse && !isExpanded;

  const preserveMessageListScrollPosition = (source: HTMLElement) => {
    const container = source.closest<HTMLElement>(".chat-message-scrollbar");
    if (container) {
      scrollPositionRef.current = { container, top: container.scrollTop };
    }
  };

  React.useLayoutEffect(() => {
    const scrollPosition = scrollPositionRef.current;
    if (!scrollPosition) return;

    scrollPositionRef.current = null;
    scrollPosition.container.scrollTop = scrollPosition.top;

    // Scroll anchoring may be applied after React commits the expanded content.
    // Repeat once on the next frame so the reader stays on the same line.
    const frame = window.requestAnimationFrame(() => {
      scrollPosition.container.scrollTop = scrollPosition.top;
    });
    return () => window.cancelAnimationFrame(frame);
  }, [isExpanded]);

  const handleCollapsedContentClick = (event: React.MouseEvent<HTMLDivElement>) => {
    if (!isCollapsed || window.getSelection()?.toString()) return;

    const target = event.target;
    if (
      target instanceof Element
      && target.closest("a, button, input, select, textarea, summary, [role='button'], [contenteditable='true']")
    ) {
      return;
    }

    preserveMessageListScrollPosition(event.currentTarget);
    setIsExpanded(true);
  };

  const handleToggleExpanded = (event: React.MouseEvent<HTMLButtonElement>) => {
    preserveMessageListScrollPosition(event.currentTarget);
    setIsExpanded((expanded) => !expanded);
  };

  return (
    <div className="min-w-0">
      <div
        className={isCollapsed ? "max-h-[360px] overflow-hidden cursor-pointer" : undefined}
        onClick={isCollapsed ? handleCollapsedContentClick : undefined}
      >
        <div ref={contentRef}>{children}</div>
      </div>
      {canCollapse && (
        <div className="mt-2 flex justify-end">
          <button
            type="button"
            onClick={handleToggleExpanded}
            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:text-primary/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 rounded-sm"
            aria-expanded={isExpanded}
          >
            {isExpanded ? "收起" : "展开全文"}
            {isExpanded ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
          </button>
        </div>
      )}
    </div>
  );
}

function MessageContentComponent({
  content,
  reasoning,
  isStreaming,
  isUsingTool,
  toolCalls,
  toolResults,
  awaitingUserQuestion,
  variant = "agent",
  metadata,
  resolveBaseDir,
  inlineTextEntities,
  mentionLabels,
  onCancel,
}: MessageContentProps) {
  const showThinking = useUiSettingsStore((s) => s.showThinking);
  const showToolCalls = useUiSettingsStore((s) => s.showToolCalls);

  const isTerminal = metadata?.type === "terminal" || metadata?.type === "terminal_result" || metadata?.type === "terminal_error";
  const isError = metadata?.type === "terminal_error" || metadata?.is_error;

  if (isSilenceMarker(content, { partial: isStreaming })) {
    return null;
  }

  const processedContent = React.useMemo(() => {
    if (!content) return content;
    let processed = content;

    // 0. Extract <think> tags and everything inside them safely
    processed = processed.replace(/<think>[\s\S]*?(?:<\/think>|$)/gi, "").replace(/<\/think>/gi, "").trim();

    processed = processed.replace(/<\/?final>/gi, "");
    processed = stripSilencePrefix(processed);

    // Filter leading English CoT monologue (e.g. `User sent "1". I need more context...`)
    processed = processed.replace(/^(User sent [^\n]+|The user (asks|sent|is asking)[^\n]+|Let me check[^\n]+)\n*/i, "").trim();

    // Normalize standalone bold section titles (e.g. `**三、一条硬纪律**` or `**【核心观点】**`) to Markdown headings
    processed = processed.replace(/(^|\n)[ \t]*\*\*([一二三四五六七八九十\d]+[、.．\s][^\n*]{2,80}|[【\[][^\n*]{2,80}[】\]])\*\*[ \t]*(?=\n|$)/g, "$1\n### $2\n");

    // Normalize standalone Chinese numbered section titles (e.g. `一、现状诊断`) to Markdown headings
    processed = processed.replace(/(^|\n)[ \t]*([一二三四五六七八九十]+[、.．][^\n]{2,60})[ \t]*(?=\n|$)/g, "$1\n### $2\n");

    // Fix headings safely without breaking anchors or multi-level headings
    processed = processed.replace(/(^|\n)(#{1,6})([^\s#\n])/g, "$1$2 $3");
    processed = processed.replace(/([。！？!?])\s*(#{1,6}\s+[^\n]+)/g, "$1\n\n$2");

    // Filter stray dangling backtick lines left by marker leakage (e.g. \n\n`)
    processed = processed.replace(/(^|\n)[ \t]*`{1,2}[ \t]*(?=\n|$)/g, "$1");
    // Only strip incomplete trailing backtick when streaming is finished to avoid cursor flickering
    if (!isStreaming && processed.endsWith("`") && !processed.endsWith("```")) {
      const tickCount = (processed.match(/`/g) || []).length;
      if (tickCount % 2 === 1) {
        processed = processed.slice(0, -1).trimEnd();
      }
    }

    return processed;
  }, [content, isStreaming]);

  const hasToolActivity = (toolCalls && toolCalls.length > 0) || (toolResults && toolResults.length > 0);
  const isToolFinished = !isUsingTool && !awaitingUserQuestion;
  const visibleToolActivity = showToolCalls || !isToolFinished ? hasToolActivity : false;
  if (
    !processedContent?.trim() &&
    !isUsingTool &&
    !isStreaming &&
    !content.includes("<think>") &&
    !reasoning &&
    !awaitingUserQuestion
  ) {
    if (hasToolActivity) {
      if (!visibleToolActivity) {
        return null;
      }
    } else {
      if (variant === "agent") {
        return (
          <div className="text-xs text-muted-foreground/60 italic py-1 select-none">
            （未生成回复内容）
          </div>
        );
      }
      return null;
    }
  }

  // Resolve reasoning text: prefer the structured prop, else parse <think> tags from content.
  let currentReasoning = reasoning;
  if (!currentReasoning) {
    const thinkMatch = content.match(/<think>([\s\S]*?)(?:<\/think>|$)/i);
    if (thinkMatch) currentReasoning = thinkMatch[1].trim();
  }
  // Status label for the reasoning row; undefined => no reasoning row at all.
  const reasoningLabel = (currentReasoning || isUsingTool)
    ? (isStreaming && !processedContent ? "思考中" : (isStreaming ? "正在输出" : "已思考"))
    : undefined;

  const toolBoxWillRender =
    visibleToolActivity ||
    (!!currentReasoning && showThinking) ||
    Boolean(isUsingTool);

  // 严禁产生任何空白 DOM：如果既无处理后正文、ToolBox 也不渲染、无终端且无交互提问，彻底返回 null
  if (!processedContent?.trim() && !toolBoxWillRender && !isTerminal && !awaitingUserQuestion) {
    return null;
  }

  return (
    <div className="text-sm break-words overflow-hidden min-w-0 max-w-full">
      {/* Unified process panel (thinking + tool calls), above the answer */}
      <ToolBox
        reasoning={currentReasoning}
        reasoningLabel={reasoningLabel}
        showReasoning={showThinking}
        showToolCalls={showToolCalls}
        toolCalls={toolCalls}
        toolResults={toolResults}
        isExecuting={isUsingTool}
        isStreaming={isStreaming}
        awaitingUserQuestion={awaitingUserQuestion}
        onCancel={onCancel}
      />
      {isTerminal ? (
        <div className="my-3 rounded-xl overflow-hidden border border-white/10 bg-[#0d1117] shadow-lg animate-in fade-in slide-in-from-top-1 duration-300 ring-1 ring-white/5">
          <div className="flex items-center gap-2 px-4 py-2 bg-white/[0.03] border-b border-white/[0.05]">
            <div className="flex gap-1.5">
              <div className="w-2.5 h-2.5 rounded-full bg-red-400/20 border border-red-400/10" />
              <div className="w-2.5 h-2.5 rounded-full bg-yellow-400/20 border border-yellow-400/10" />
              <div className="w-2.5 h-2.5 rounded-full bg-green-400/20 border border-green-400/10" />
            </div>
            <div className="h-3 w-[1px] bg-white/10 mx-1" />
            <div className="flex items-center gap-1.5 opacity-50">
              <Terminal size={10} />
              <span className="text-[9px] font-mono uppercase tracking-widest font-bold">PTY SESSION</span>
            </div>
          </div>
          <pre className={cn(
            "p-4 font-mono text-[13px] leading-relaxed whitespace-pre-wrap selection:bg-emerald-500/20 scrollbar-thin scrollbar-thumb-white/10 scrollbar-track-transparent",
            isError ? "text-red-400/90" : "text-emerald-500/90"
          )}>
            {content}
          </pre>
        </div>
      ) : (
        <>
          {!processedContent && !isStreaming && !isUsingTool && !currentReasoning && !hasToolActivity && !awaitingUserQuestion && variant === "agent" && (
            <div className="text-xs text-muted-foreground/60 italic py-1 select-none">
              （未生成回复内容）
            </div>
          )}

          {processedContent && (
            variant === "agent" ? (
              <CollapsibleAnswer isStreaming={isStreaming}>
                <IncrementalMarkdownView
                  content={processedContent}
                  isStreaming={isStreaming}
                  variant={variant}
                  resolveBaseDir={resolveBaseDir}
                  enableLinkPreview
                  inlineTextEntities={inlineTextEntities}
                  mentionLabels={mentionLabels}
                />
              </CollapsibleAnswer>
            ) : (
              <IncrementalMarkdownView
                content={processedContent}
                isStreaming={isStreaming}
                variant={variant}
                resolveBaseDir={resolveBaseDir}
                enableLinkPreview
                inlineTextEntities={inlineTextEntities}
                mentionLabels={mentionLabels}
              />
            )
          )}
        </>
      )}
    </div>
  );
}

export const MessageContent = React.memo(MessageContentComponent);
