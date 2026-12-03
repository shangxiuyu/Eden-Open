import { useState, useEffect, useMemo, useRef } from "react";
import {
  ChevronDown,
  ChevronRight,
  Loader2,
  Check,
  AlertCircle,
  Square,
  Terminal,
  FileText,
  FileCode,
  Sparkles,
  Copy,
  CheckCheck,
  X,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { cn } from "~/lib/utils";
import type { ToolCall, ToolResult, AwaitingUserQuestion } from "@shared/types";

export interface AgentProcessTraceProps {
  toolCalls?: ToolCall[];
  toolResults?: ToolResult[];
  isExecuting?: boolean;
  /** Resolved reasoning/thinking text. */
  reasoning?: string;
  /** Status label for the reasoning row, e.g. "思考中" / "正在输出" / "已思考". */
  reasoningLabel?: string;
  /** User preference: when false, the "已思考" reasoning module is hidden. */
  showReasoning?: boolean;
  /** User preference: when false, tool calls are collapsed by default. */
  showToolCalls?: boolean;
  isStreaming?: boolean;
  awaitingUserQuestion?: AwaitingUserQuestion;
  onCancel?: () => void;
  startTime?: number;
  className?: string;
}

export type ActionType =
  | "file_read"
  | "file_edit"
  | "command"
  | "search"
  | "task"
  | "agent"
  | "thinking"
  | "generic";

export interface ParsedAction {
  id: string;
  type: ActionType;
  verb: string;
  title: string;
  friendlyLabel?: string;
  lineRange?: string;
  filename?: string;
  command?: string;
  argsRaw: string;
  resultRaw?: string;
  isError?: boolean;
  isRunning?: boolean;
}

export function FileTypeIcon({
  filename,
  className = "w-3.5 h-3.5",
}: {
  filename: string;
  className?: string;
}) {
  const ext = (filename.split(".").pop() || "").toLowerCase();

  if (ext === "js" || ext === "mjs" || ext === "cjs") {
    return (
      <span
        className={cn(
          "inline-flex items-center justify-center w-3.5 h-3.5 rounded-[3px] bg-[#f7df1e]/15 text-[#eab308] border border-[#f7df1e]/40 font-mono text-[8.5px] font-bold leading-none select-none shrink-0",
          className
        )}
        title="JavaScript"
      >
        JS
      </span>
    );
  }

  if (ext === "ts") {
    return (
      <span
        className={cn(
          "inline-flex items-center justify-center w-3.5 h-3.5 rounded-[3px] bg-[#3178c6]/15 text-[#38bdf8] border border-[#3178c6]/40 font-mono text-[8.5px] font-bold leading-none select-none shrink-0",
          className
        )}
        title="TypeScript"
      >
        TS
      </span>
    );
  }

  if (ext === "tsx" || ext === "jsx") {
    return (
      <svg
        className={cn("w-3.5 h-3.5 text-sky-400 shrink-0", className)}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
      >
        <title>React</title>
        <ellipse cx="12" cy="12" rx="10" ry="4.5" transform="rotate(30 12 12)" />
        <ellipse cx="12" cy="12" rx="10" ry="4.5" transform="rotate(90 12 12)" />
        <ellipse cx="12" cy="12" rx="10" ry="4.5" transform="rotate(150 12 12)" />
        <circle cx="12" cy="12" r="2" fill="currentColor" />
      </svg>
    );
  }

  if (ext === "py" || ext === "pyw") {
    return (
      <span
        className={cn(
          "inline-flex items-center justify-center w-3.5 h-3.5 rounded-[3px] bg-emerald-500/15 text-emerald-400 border border-emerald-500/40 font-mono text-[8.5px] font-bold leading-none select-none shrink-0",
          className
        )}
        title="Python"
      >
        PY
      </span>
    );
  }

  if (ext === "json") {
    return (
      <span
        className={cn(
          "inline-flex items-center justify-center w-3.5 h-3.5 rounded-[3px] bg-amber-500/15 text-amber-400 border border-amber-500/40 font-mono text-[8.5px] font-bold leading-none select-none shrink-0",
          className
        )}
        title="JSON"
      >
        {"{}"}
      </span>
    );
  }

  if (ext === "sh" || ext === "bash" || ext === "zsh") {
    return <Terminal className={cn("text-emerald-400 shrink-0", className)} />;
  }

  if (ext === "md" || ext === "markdown") {
    return <FileText className={cn("text-sky-300 shrink-0", className)} />;
  }

  if (ext === "html" || ext === "css" || ext === "scss" || ext === "vue") {
    return <FileCode className={cn("text-orange-400 shrink-0", className)} />;
  }

  return <FileText className={cn("text-muted-foreground shrink-0", className)} />;
}

function summarizeArgs(raw: string): string {
  if (!raw) return "";
  let obj: any;
  try {
    obj = JSON.parse(raw);
  } catch {
    return raw.length > 60 ? raw.slice(0, 60) + "…" : raw;
  }
  if (obj == null || typeof obj !== "object") return String(obj ?? "");
  const keys = [
    "toolSummary",
    "description",
    "query",
    "q",
    "command",
    "CommandLine",
    "cmd",
    "path",
    "Path",
    "file_path",
    "filePath",
    "pattern",
    "name",
    "prompt",
  ];
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim()) {
      return v.length > 70 ? v.slice(0, 70) + "…" : v;
    }
  }
  return "";
}

function parseToolCall(call: ToolCall, result?: ToolResult, isRunning?: boolean): ParsedAction {
  let parsedArgs: any = {};
  try {
    parsedArgs = typeof call.arguments === "string" ? JSON.parse(call.arguments) : call.arguments || {};
  } catch {
    parsedArgs = { raw: call.arguments };
  }

  const rawName = (call.name || "").toLowerCase();
  const argsRaw = typeof call.arguments === "string" ? call.arguments : JSON.stringify(call.arguments || {});
  const resultRaw = result?.content || "";
  const isErr = !!result?.isError;

  // 1. Task management
  if (rawName.includes("task") || parsedArgs.Action === "kill" || parsedArgs.Action === "cancel") {
    const action = String(parsedArgs.Action || "").toLowerCase();
    const taskDesc = parsedArgs.description || parsedArgs.toolSummary || parsedArgs.TaskId || parsedArgs.Prompt || "task";
    if (action === "kill" || rawName.includes("kill")) {
      return {
        id: call.id,
        type: "task",
        verb: "Killed task",
        title: taskDesc,
        friendlyLabel: "终止任务",
        argsRaw,
        resultRaw,
        isError: isErr,
        isRunning,
      };
    }
    if (action === "cancel" || rawName.includes("cancel")) {
      return {
        id: call.id,
        type: "task",
        verb: "Canceled task",
        title: taskDesc,
        friendlyLabel: "取消任务",
        argsRaw,
        resultRaw,
        isError: isErr,
        isRunning,
      };
    }
    return {
      id: call.id,
      type: "task",
      verb: "Ran task",
      title: taskDesc,
      friendlyLabel: "运行任务",
      argsRaw,
      resultRaw,
      isError: isErr,
      isRunning,
    };
  }

  // 2. Command / Terminal
  if (
    rawName.includes("bash") ||
    rawName.includes("shell") ||
    rawName.includes("command") ||
    rawName.includes("exec") ||
    rawName.includes("terminal")
  ) {
    let summary = parsedArgs.toolSummary || parsedArgs.description;
    let cmd = parsedArgs.command || parsedArgs.CommandLine || parsedArgs.cmd || "";
    if (typeof cmd === "string") {
      const m = cmd.match(/^\/bin\/(?:zsh|bash)\s+-lc?\s+['"]([\s\S]+)['"]$/);
      if (m) cmd = m[1];
    }

    let verb = "Ran";
    let title = "";

    if (summary && typeof summary === "string") {
      summary = summary.trim();
      if (/^(ran|run|check|killed|canceled|search)/i.test(summary)) {
        const parts = summary.split(" ");
        verb = parts[0].charAt(0).toUpperCase() + parts[0].slice(1).toLowerCase();
        if (verb === "Run") verb = "Ran";
        title = parts.slice(1).join(" ");
      } else {
        title = summary;
      }
    } else if (cmd) {
      title = cmd.length > 70 ? cmd.slice(0, 70) + "…" : cmd;
    } else {
      title = "command";
    }

    return {
      id: call.id,
      type: "command",
      verb,
      title,
      friendlyLabel: "执行命令",
      command: typeof cmd === "string" ? cmd : undefined,
      argsRaw,
      resultRaw,
      isError: isErr,
      isRunning,
    };
  }

  // 3. File Read / Inspection
  if (
    rawName.includes("read") ||
    rawName === "cat" ||
    rawName === "open" ||
    rawName.includes("fileread")
  ) {
    const rawPath = parsedArgs.Path || parsedArgs.path || parsedArgs.file_path || parsedArgs.filePath || parsedArgs.file || "";
    const filename = rawPath ? String(rawPath).split(/[/\\]/).pop() || rawPath : "file";

    let lineRange = "";
    const start = parsedArgs.StartLine ?? parsedArgs.start_line ?? parsedArgs.line;
    const end = parsedArgs.EndLine ?? parsedArgs.end_line;
    if (start != null && end != null) {
      lineRange = `#L${start}-${end}`;
    } else if (start != null) {
      lineRange = `#L${start}`;
    } else if (parsedArgs.offset != null) {
      lineRange = `#L${parsedArgs.offset}`;
    }

    return {
      id: call.id,
      type: "file_read",
      verb: "Analyzed",
      title: filename,
      friendlyLabel: "读取文件",
      lineRange,
      filename,
      argsRaw,
      resultRaw,
      isError: isErr,
      isRunning,
    };
  }

  // 4. File Edit / Write
  if (
    rawName.includes("edit") ||
    rawName.includes("write") ||
    rawName.includes("patch") ||
    rawName.includes("create")
  ) {
    const rawPath = parsedArgs.Path || parsedArgs.path || parsedArgs.file_path || parsedArgs.filePath || "";
    const filename = rawPath ? String(rawPath).split(/[/\\]/).pop() || rawPath : "file";
    const isCreate = rawName.includes("create") || parsedArgs.Overwrite === false;

    return {
      id: call.id,
      type: "file_edit",
      verb: isCreate ? "Created" : "Edited",
      title: filename,
      friendlyLabel: isCreate ? "创建文件" : "编辑文件",
      filename,
      argsRaw,
      resultRaw,
      isError: isErr,
      isRunning,
    };
  }

  // 5. Code Search
  if (
    rawName.includes("grep") ||
    rawName.includes("glob") ||
    rawName.includes("search_code") ||
    rawName.includes("ripgrep") ||
    rawName.includes("find_by_name")
  ) {
    const query = parsedArgs.query || parsedArgs.pattern || parsedArgs.q || "";
    const path = parsedArgs.path ? String(parsedArgs.path).split(/[/\\]/).pop() : "codebase";
    const desc = query ? `search for ${query} in ${path}` : `search in ${path}`;

    return {
      id: call.id,
      type: "search",
      verb: "Ran",
      title: desc,
      friendlyLabel: "搜索代码",
      argsRaw,
      resultRaw,
      isError: isErr,
      isRunning,
    };
  }

  // 6. Web Search
  if (
    rawName.includes("web") ||
    rawName.includes("fetch") ||
    rawName.includes("search")
  ) {
    const query = parsedArgs.query || (Array.isArray(parsedArgs.queries) ? parsedArgs.queries.join(", ") : "") || parsedArgs.url || "";
    return {
      id: call.id,
      type: "search",
      verb: "Ran search for",
      title: query ? `${query}` : "web info",
      friendlyLabel: "搜索网页",
      argsRaw,
      resultRaw,
      isError: isErr,
      isRunning,
    };
  }

  // 7. Subagent invocation
  if (rawName.includes("agent") || rawName.includes("dispatch")) {
    const target = parsedArgs.Role || parsedArgs.TypeName || parsedArgs.name || "agent";
    return {
      id: call.id,
      type: "agent",
      verb: "Invoked agent",
      title: target,
      friendlyLabel: "调用 Agent",
      argsRaw,
      resultRaw,
      isError: isErr,
      isRunning,
    };
  }

  // Fallback generic tool
  return {
    id: call.id,
    type: "generic",
    verb: "Ran",
    title: `${call.name} ${summarizeArgs(argsRaw)}`,
    friendlyLabel: call.name || "工具",
    argsRaw,
    resultRaw,
    isError: isErr,
    isRunning,
  };
}

function getCategorySummary(actions: ParsedAction[], hasReasoning: boolean): string {
  const hasFiles = actions.some((a) => a.type === "file_read" || a.type === "file_edit");
  const hasCommands = actions.some((a) => a.type === "command" || a.type === "task");
  const hasSearches = actions.some((a) => a.type === "search");

  if (hasFiles && hasCommands) {
    return "Explored files, ran commands";
  }
  if (hasFiles && hasSearches) {
    return "Explored files, searched codebase";
  }
  if (hasFiles) {
    const count = actions.filter((a) => a.type === "file_read" || a.type === "file_edit").length;
    return count > 1 ? `Explored ${count} files` : "Explored files";
  }
  if (hasCommands) {
    const count = actions.filter((a) => a.type === "command" || a.type === "task").length;
    return count > 1 ? `Ran ${count} commands` : "Ran commands";
  }
  if (hasSearches) {
    return "Searched codebase & web";
  }
  if (hasReasoning) {
    return "Reasoning and thought process";
  }
  return "Executed tools and actions";
}

function formatDuration(seconds: number): string {
  if (seconds <= 0) return "1s";
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  if (m >= 60) {
    const h = Math.floor(m / 60);
    const remM = m % 60;
    return `${h}h ${remM}m`;
  }
  return s > 0 ? `${m}m ${s}s` : `${m}m`;
}

export function AgentProcessTrace({
  toolCalls = [],
  toolResults = [],
  isExecuting,
  reasoning,
  reasoningLabel,
  showReasoning = true,
  showToolCalls = false,
  isStreaming = false,
  awaitingUserQuestion,
  onCancel,
  startTime,
  className,
}: AgentProcessTraceProps) {
  // Collapsed by default as requested: "默认是折叠的"
  // When showToolCalls is explicitly true in settings, start expanded.
  const [isExpanded, setIsExpanded] = useState(() => showToolCalls);
  const [isCategoryExpanded, setIsCategoryExpanded] = useState(true);
  const [expandedItemId, setExpandedItemId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Duration tracking
  const mountTimeRef = useRef<number>(startTime || Date.now());
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(() => {
    if (startTime) {
      return Math.max(1, Math.round((Date.now() - startTime) / 1000));
    }
    return 1;
  });

  const rawCalls = toolCalls ?? [];
  const rawResults = toolResults ?? [];
  const resultFor = (id: string) => rawResults.find((r) => r.toolCallId === id);
  const hasUnfinishedCalls = rawCalls.length > 0 && rawCalls.some((c) => !resultFor(c.id));
  const running =
    Boolean(isExecuting) || (isExecuting === undefined && isStreaming && hasUnfinishedCalls);
  const isFinished = !running && !awaitingUserQuestion;

  useEffect(() => {
    if (isFinished) return;
    const interval = setInterval(() => {
      const sec = Math.max(1, Math.round((Date.now() - mountTimeRef.current) / 1000));
      setElapsedSeconds(sec);
    }, 1000);
    return () => clearInterval(interval);
  }, [isFinished]);

  const hasReasoning = !!(reasoning && reasoning.trim() && showReasoning);
  const hasTools = rawCalls.length > 0;
  // Working status is only active while calling/executing tools, never during pure text streaming.
  const isActive = running;

  // Sync expanded state if showToolCalls preference changes
  useEffect(() => {
    if (showToolCalls && isFinished) {
      setIsExpanded(true);
    }
  }, [showToolCalls, isFinished]);

  // Parse all tool calls (MUST be called before any early return to obey React hooks rules)
  const parsedActions = useMemo<ParsedAction[]>(() => {
    return rawCalls.map((call) => {
      const res = resultFor(call.id);
      const isCallRunning = awaitingUserQuestion?.toolCallId === call.id || (running && !res);
      return parseToolCall(call, res, isCallRunning);
    });
  }, [rawCalls, rawResults, running, awaitingUserQuestion]);

  const errorCount = parsedActions.filter((a) => a.isError).length;

  // The latest active or completed action for live header preview
  const currentAction = parsedActions.length > 0
    ? ([...parsedActions].reverse().find((a) => a.isRunning) || parsedActions[parsedActions.length - 1])
    : undefined;

  let latestActionSummary = "";
  if (currentAction) {
    const lineTag = currentAction.lineRange ? ` ${currentAction.lineRange}` : "";
    latestActionSummary = `${currentAction.verb} ${currentAction.title}${lineTag}`;
  } else if (hasReasoning) {
    latestActionSummary = reasoningLabel || "Thinking...";
  } else if (running) {
    latestActionSummary = "正在调用工具…";
  }

  const categorySummary = getCategorySummary(parsedActions, hasReasoning);

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const durationStr = formatDuration(elapsedSeconds);

  // When finished and user has showToolCalls=false, if there are no tool calls or no reasoning, hide completely
  if (isFinished && !hasTools && !hasReasoning) {
    return null;
  }
  // When finished with showToolCalls disabled and no reasoning, hide module
  if (isFinished && !showToolCalls && !hasReasoning) {
    return null;
  }
  if (!isActive && !hasTools && !hasReasoning) {
    return null;
  }

  return (
    <div
      className={cn(
        "my-1 text-sm font-sans select-none transition-all duration-200 min-w-0 max-w-full",
        className
      )}
    >
      {/* Level 1: Main Collapsible Header (Worked for 3m ∨) */}
      <div
        role="button"
        tabIndex={0}
        onClick={() => setIsExpanded((prev) => !prev)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setIsExpanded((prev) => !prev);
          }
        }}
        className={cn(
          "inline-flex items-center gap-2 py-1 px-1 -ml-1 rounded-md text-[13px] transition-colors cursor-pointer text-muted-foreground hover:text-foreground group max-w-full overflow-hidden",
          isExpanded && "text-foreground font-medium"
        )}
      >
        {/* Status icon */}
        {isActive ? (
          <Loader2 size={13} className="text-primary animate-spin shrink-0" />
        ) : errorCount > 0 ? (
          <AlertCircle size={13} className="text-destructive shrink-0" />
        ) : (
          <Check size={13} className="text-emerald-500/80 shrink-0" />
        )}

        {/* Duration text */}
        <span className="font-medium shrink-0">
          {isActive ? `Working for ${durationStr}` : `Worked for ${durationStr}`}
        </span>

        {/* Live single-line preview when collapsed while running */}
        {!isExpanded && currentAction && (
          <>
            <span className="text-muted-foreground/30 shrink-0 select-none">·</span>
            <span className="truncate text-xs text-muted-foreground/80 max-w-[280px] sm:max-w-[420px]">
              {isExecuting && (
                <span className="sr-only">正在调用 {currentAction.friendlyLabel} {currentAction.title}</span>
              )}
              {latestActionSummary}
            </span>
          </>
        )}

        {errorCount > 0 && (
          <span className="text-[11px] font-medium text-destructive shrink-0 bg-destructive/10 px-1.5 py-0.2 rounded">
            {errorCount} 失败
          </span>
        )}

        {/* Accordion Chevron */}
        <ChevronDown
          size={14}
          className={cn(
            "shrink-0 transition-transform duration-200 text-muted-foreground/60 group-hover:text-foreground ml-0.5",
            isExpanded && "rotate-180"
          )}
        />
      </div>

      {/* Expanded Accordion Body (Image 2 style) */}
      {isExpanded && (
        <div className="mt-1 mb-2 pt-1 pb-1 animate-in fade-in slide-in-from-top-1 duration-200 space-y-1">
          {/* Level 2: Category Summary Header (Explored files, ran commands ∨) */}
          <div
            role="button"
            tabIndex={0}
            onClick={() => setIsCategoryExpanded((prev) => !prev)}
            className="flex items-center gap-1.5 py-0.5 pl-3 text-[12.5px] text-muted-foreground/90 hover:text-foreground cursor-pointer transition-colors group select-none"
          >
            <span>{categorySummary}</span>
            <ChevronDown
              size={13}
              className={cn(
                "transition-transform duration-200 text-muted-foreground/50 group-hover:text-foreground",
                !isCategoryExpanded && "-rotate-90"
              )}
            />
          </div>

          {/* Level 3: Individual Step Items */}
          {isCategoryExpanded && (
            <div className="space-y-0.5 pl-4 pt-0.5">
              {/* Optional Reasoning step */}
              {hasReasoning && (
                <div key="__reasoning_step__" className="space-y-1">
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() =>
                      setExpandedItemId((prev) =>
                        prev === "__reasoning__" ? null : "__reasoning__"
                      )
                    }
                    className="flex items-center gap-2 py-1 px-2 rounded-md hover:bg-muted/50 cursor-pointer text-[12.5px] text-muted-foreground hover:text-foreground transition-colors group"
                  >
                    <Sparkles size={13} className="text-muted-foreground/70 shrink-0" />
                    <span className="text-muted-foreground">Thought through</span>
                    <span className="font-medium text-foreground/90">context & approach</span>
                    <span className="flex-1" />
                    <ChevronRight
                      size={12}
                      className={cn(
                        "text-muted-foreground/40 group-hover:text-foreground transition-transform shrink-0",
                        expandedItemId === "__reasoning__" && "rotate-90 text-foreground"
                      )}
                    />
                  </div>

                  {expandedItemId === "__reasoning__" && (
                    <div className="mx-2 mb-2 p-3 rounded-lg border border-border/60 bg-muted/30 text-xs text-muted-foreground leading-relaxed animate-in fade-in max-h-60 overflow-y-auto">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{reasoning}</ReactMarkdown>
                    </div>
                  )}
                </div>
              )}

              {/* Tool action steps */}
              {parsedActions.map((action) => {
                const isStepExpanded = expandedItemId === action.id;

                return (
                  <div key={action.id} className="space-y-1">
                    <div
                      role="button"
                      tabIndex={0}
                      onClick={() =>
                        setExpandedItemId((prev) => (prev === action.id ? null : action.id))
                      }
                      className={cn(
                        "flex items-center gap-2 py-1 px-2 rounded-md hover:bg-muted/50 cursor-pointer text-[12.5px] transition-colors group",
                        action.isError
                          ? "text-destructive"
                          : "text-muted-foreground hover:text-foreground"
                      )}
                    >
                      {/* Verb */}
                      <span className="text-muted-foreground/80 shrink-0">{action.verb}</span>

                      {/* File Icon if file_read or file_edit */}
                      {action.filename && (
                        <FileTypeIcon filename={action.filename} className="shrink-0" />
                      )}

                      {/* Title / Target */}
                      <span
                        className={cn(
                          "truncate font-mono text-[12px]",
                          action.filename || action.command
                            ? "text-foreground/90 font-medium"
                            : "text-foreground/80"
                        )}
                        title={action.friendlyLabel ? `${action.friendlyLabel}: ${action.title}` : action.title}
                      >
                        {action.title}
                        {action.friendlyLabel && (
                          <span className="sr-only"> ({action.friendlyLabel})</span>
                        )}
                      </span>

                      {/* Line range tag if present (#L1-19) */}
                      {action.lineRange && (
                        <span className="text-muted-foreground/60 font-mono text-[11px] shrink-0">
                          {action.lineRange}
                        </span>
                      )}

                      <span className="flex-1" />

                      {/* Status indicator on right */}
                      {action.isRunning ? (
                        <Loader2 size={12} className="text-primary animate-spin shrink-0" />
                      ) : action.isError ? (
                        <AlertCircle size={12} className="text-destructive shrink-0" />
                      ) : (
                        <ChevronRight
                          size={12}
                          className={cn(
                            "text-muted-foreground/40 group-hover:text-foreground transition-transform shrink-0",
                            isStepExpanded && "rotate-90 text-foreground"
                          )}
                        />
                      )}
                    </div>

                    {/* Step details drawer */}
                    {isStepExpanded && (
                      <div className="mx-2 mb-2 p-2.5 rounded-lg border border-border/70 bg-[#0d1117] text-[#c9d1d9] font-mono text-[11px] relative animate-in fade-in slide-in-from-top-1 duration-150">
                        {/* Top action bar: copy & close */}
                        <div className="flex items-center justify-between pb-1.5 mb-2 border-b border-white/10 text-muted-foreground">
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/80">
                            {action.verb} {action.friendlyLabel || action.type}
                          </span>
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                handleCopy(
                                  action.id,
                                  action.command || action.resultRaw || action.argsRaw
                                );
                              }}
                              className="p-1 rounded hover:bg-white/10 text-muted-foreground hover:text-white transition-colors"
                              title="复制内容"
                            >
                              {copiedId === action.id ? (
                                <CheckCheck size={12} className="text-emerald-400" />
                              ) : (
                                <Copy size={12} />
                              )}
                            </button>
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setExpandedItemId(null);
                              }}
                              className="p-1 rounded hover:bg-white/10 text-muted-foreground hover:text-white transition-colors"
                            >
                              <X size={12} />
                            </button>
                          </div>
                        </div>

                        {/* Command line if present */}
                        {action.command && (
                          <div className="mb-2">
                            <div className="text-[10px] text-muted-foreground uppercase mb-0.5">
                              Command
                            </div>
                            <pre className="p-2 rounded bg-black/40 text-emerald-400 whitespace-pre-wrap break-all overflow-x-auto selection:bg-emerald-500/20">
                              $ {action.command}
                            </pre>
                          </div>
                        )}

                        {/* Arguments */}
                        <div className="mb-2">
                          <div className="text-[10px] text-muted-foreground uppercase mb-0.5">
                            Parameters
                          </div>
                          <pre className="p-2 rounded bg-black/40 text-zinc-300 whitespace-pre-wrap break-all max-h-40 overflow-y-auto selection:bg-primary/20">
                            {action.argsRaw || "—"}
                          </pre>
                        </div>

                        {/* Result / Output */}
                        {action.resultRaw && (
                          <div>
                            <div
                              className={cn(
                                "text-[10px] uppercase mb-0.5",
                                action.isError ? "text-destructive font-semibold" : "text-muted-foreground"
                              )}
                            >
                              {action.isError ? "Error Output" : "Execution Output"}
                            </div>
                            <pre
                              className={cn(
                                "p-2 rounded bg-black/40 whitespace-pre-wrap break-all max-h-52 overflow-y-auto selection:bg-primary/20",
                                action.isError ? "text-destructive" : "text-zinc-200"
                              )}
                            >
                              {action.resultRaw}
                            </pre>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Backward compatibility: ToolBox aliases to AgentProcessTrace */
export const ToolBox = AgentProcessTrace;
