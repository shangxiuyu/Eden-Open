import React, { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

export interface ContextCategoryItem {
  name: string;
  tokens: number;
  percentage: number;
}

export interface ContextUsageSnapshot {
  roomId: string;
  runtimeId: string;
  usedTokens: number;
  maxTokens: number;
  percentage: number;
  model?: string;
  categories: ContextCategoryItem[];
  updatedAt?: number;
}

interface ContextUsagePillProps {
  sessionId: string;
  isRunning?: boolean;
}

const ContextDropdownContent = DropdownMenuContent as React.ComponentType<
  React.PropsWithChildren<{
    align?: "start" | "center" | "end";
    sideOffset?: number;
    className?: string;
  }>
>;

function formatTokens(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return "0";
  if (tokens >= 1_000_000) {
    const val = tokens / 1_000_000;
    return `${val % 1 === 0 ? val.toFixed(0) : val.toFixed(1)}M`;
  }
  if (tokens >= 1_000) {
    const val = tokens / 1_000;
    return `${val >= 100 && Number.isInteger(val) ? val.toFixed(0) : val.toFixed(1).replace(/\.0$/, "")}k`;
  }
  return String(Math.round(tokens));
}

function formatPercentage(pct: number): string {
  if (!Number.isFinite(pct) || pct <= 0) return "0%";
  const rounded = Math.round(pct * 10) / 10;
  return `${rounded % 1 === 0 ? rounded.toFixed(0) : rounded.toFixed(1)}%`;
}

export function ContextUsagePill({ sessionId, isRunning = false }: ContextUsagePillProps) {
  const [usage, setUsage] = useState<ContextUsageSnapshot | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const prevRunningRef = useRef<boolean>(isRunning);

  const fetchUsage = useCallback(
    async (refresh = false) => {
      if (!sessionId) return;
      if (refresh) setRefreshing(true);
      try {
        const res = await fetch(
          `/api/local-runtime/rooms/${encodeURIComponent(sessionId)}/context-usage${refresh ? "?refresh=true" : ""}`,
          { credentials: "same-origin" }
        );
        if (!res.ok) return;
        const data = await res.json();
        const snap = data?.contextUsage ?? null;
        setUsage(snap);
      } catch {
        // Silent failure: context usage is purely informational.
      } finally {
        if (refresh) setRefreshing(false);
      }
    },
    [sessionId]
  );

  // Reset & load when switching rooms
  useEffect(() => {
    setUsage(null);
    void fetchUsage(false);
  }, [sessionId, fetchUsage]);

  // Poll gently while the agent is actively running
  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => {
      void fetchUsage(false);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [isRunning, fetchUsage]);

  // Re-fetch shortly after a turn finishes (picks up Claude's async get_context_usage)
  useEffect(() => {
    const wasRunning = prevRunningRef.current;
    prevRunningRef.current = isRunning;
    if (wasRunning && !isRunning) {
      const t1 = window.setTimeout(() => void fetchUsage(false), 450);
      const t2 = window.setTimeout(() => void fetchUsage(false), 1800);
      return () => {
        window.clearTimeout(t1);
        window.clearTimeout(t2);
      };
    }
  }, [isRunning, fetchUsage]);

  if (!usage || (usage.usedTokens <= 0 && usage.maxTokens <= 0)) {
    return null;
  }

  const pct =
    usage.percentage > 0
      ? Math.min(100, usage.percentage)
      : usage.maxTokens > 0
        ? Math.min(100, (usage.usedTokens / usage.maxTokens) * 100)
        : 0;

  const isDanger = pct >= 85;
  const isWarning = pct >= 70 && pct < 85;

  const barColorClass = isDanger
    ? "bg-rose-500"
    : isWarning
      ? "bg-amber-500"
      : "bg-zinc-900 dark:bg-zinc-100";

  const ringStrokeClass = isDanger
    ? "stroke-rose-500"
    : isWarning
      ? "stroke-amber-500"
      : "stroke-current";

  const radius = 5.5;
  const circumference = 2 * Math.PI * radius;
  const strokeDashoffset = circumference * (1 - pct / 100);

  const ratioLabel =
    usage.maxTokens > 0
      ? `${formatTokens(usage.usedTokens)}/${formatTokens(usage.maxTokens)}`
      : formatTokens(usage.usedTokens);

  const fallbackRows: ContextCategoryItem[] =
    usage.categories.length > 0
      ? usage.categories
      : usage.maxTokens > 0
        ? [
            {
              name: "Messages",
              tokens: usage.usedTokens,
              percentage: pct,
            },
            {
              name: "Free space",
              tokens: Math.max(0, usage.maxTokens - usage.usedTokens),
              percentage: Math.max(0, 100 - pct),
            },
          ]
        : [];

  return (
    <DropdownMenu
      onOpenChange={(open) => {
        if (open) {
          void fetchUsage(true);
        }
      }}
    >
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className={`flex size-6 shrink-0 items-center justify-center rounded-full transition-colors hover:bg-premium-bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 [-webkit-app-region:no-drag] ${
            isDanger
              ? "text-rose-500"
              : isWarning
                ? "text-amber-500"
                : "text-premium-text-secondary hover:text-premium-text-primary"
          }`}
          style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
          title={`上下文 ${ratioLabel} (${formatPercentage(pct)})`}
          aria-label={`查看上下文使用详情 ${ratioLabel}`}
        >
          <svg width="15" height="15" viewBox="0 0 16 16" className="-rotate-90 shrink-0">
            <circle
              cx="8"
              cy="8"
              r={radius}
              fill="none"
              strokeWidth="1.9"
              className="stroke-black/15 dark:stroke-white/20"
            />
            <circle
              cx="8"
              cy="8"
              r={radius}
              fill="none"
              strokeWidth="1.9"
              strokeLinecap="round"
              strokeDasharray={circumference}
              strokeDashoffset={strokeDashoffset}
              className={ringStrokeClass}
            />
          </svg>
        </button>
      </DropdownMenuTrigger>

      <ContextDropdownContent
        align="start"
        sideOffset={8}
        className="w-72 rounded-xl border border-premium-border/80 bg-white dark:bg-[#1f1f23] p-3.5 shadow-xl"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm font-medium text-premium-text-primary">上下文</span>
          <div className="flex items-center gap-1.5">
            <span className="text-xs font-medium tabular-nums text-premium-text-secondary">
              {ratioLabel}
            </span>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                void fetchUsage(true);
              }}
              className="flex size-5 items-center justify-center rounded text-premium-text-tertiary transition-colors hover:bg-premium-bg-hover hover:text-premium-text-primary"
              title="刷新上下文统计"
              aria-label="刷新上下文统计"
            >
              <RefreshCw size={11} className={refreshing ? "animate-spin" : ""} />
            </button>
          </div>
        </div>

        <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-black/10 dark:bg-white/15">
          <div
            className={`h-full rounded-full transition-all duration-300 ${barColorClass}`}
            style={{ width: `${Math.max(0, Math.min(100, pct))}%` }}
          />
        </div>

        {fallbackRows.length > 0 && (
          <div className="mt-3 space-y-1.5">
            {fallbackRows.map((item) => (
              <div
                key={item.name}
                className="flex items-center justify-between gap-3 text-xs"
                title={item.tokens > 0 ? `${item.tokens.toLocaleString()} tokens` : undefined}
              >
                <span className="truncate text-premium-text-primary">{item.name}</span>
                <span className="shrink-0 tabular-nums text-premium-text-secondary">
                  {formatPercentage(item.percentage)}
                </span>
              </div>
            ))}
          </div>
        )}

        {usage.model && (
          <div className="mt-3 border-t border-premium-border/60 pt-2 text-[11px] text-premium-text-tertiary truncate">
            {usage.model}
          </div>
        )}
      </ContextDropdownContent>
    </DropdownMenu>
  );
}
