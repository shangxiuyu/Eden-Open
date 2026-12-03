import React from "react";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import {
  CheckCircle2,
  Clock,
  Zap,
  AlertCircle,
  ArrowUpRight,
  Sparkles,
} from "lucide-react";
import { cn } from "@/lib/utils";

export interface UnifiedTaskItem {
  id: string;
  title: string;
  agentId?: string;
  agentName: string;
  agentAvatar?: string;
  agentType?: string;
  agentUrl?: string;
  capability?: string;
  status: "pending" | "running" | "completed" | "failed";
  statusText?: string;
  error?: string;
  intent?: string;
  expectedOutput?: string;
  summary?: string;
  sessionId?: string;
  createdAt?: number;
  updatedAt?: number;
  source: "mail_task" | "task_session" | "memo_item";
  rawIndex?: number;
}

export interface TaskItemCardProps {
  task: UnifiedTaskItem;
  onEnterSession?: (sessionId: string) => void;
  onToggleCheckbox?: (rawIndex: number) => void;
  className?: string;
}

function formatTaskTime(timestamp?: number): string {
  if (!timestamp) return "";
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return "";

  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const yesterdayStart = todayStart - 24 * 60 * 60 * 1000;
  const time = date.getTime();

  if (time >= todayStart) {
    return date.toLocaleTimeString("zh-CN", {
      hour: "2-digit",
      minute: "2-digit",
    });
  }
  if (time >= yesterdayStart) {
    return "昨天";
  }
  return `${date.getMonth() + 1}/${date.getDate()}`;
}

export const TaskItemCard: React.FC<TaskItemCardProps> = ({
  task,
  onEnterSession,
  onToggleCheckbox,
  className,
}) => {
  const statusConfig = {
    completed: {
      border: "border-emerald-500/25 dark:border-emerald-500/30",
      badge: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/25",
      icon: CheckCircle2,
      label: task.statusText || "已完成",
    },
    running: {
      border: "border-blue-500/30 dark:border-blue-500/40 shadow-xs ring-1 ring-blue-500/15",
      badge: "bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/25 animate-pulse",
      icon: Zap,
      label: task.statusText || "执行中",
    },
    pending: {
      border: "border-border/60 hover:border-border",
      badge: "bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/25",
      icon: Clock,
      label: task.statusText || "排队中",
    },
    failed: {
      border: "border-rose-500/25 dark:border-rose-500/30",
      badge: "bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/25",
      icon: AlertCircle,
      label: task.statusText || "异常",
    },
  }[task.status];

  const StatusIcon = statusConfig.icon;

  return (
    <div
      className={cn(
        "group relative flex flex-col p-3 rounded-xl bg-card border transition-all duration-200 hover:shadow-sm",
        statusConfig.border,
        className
      )}
    >
      {/* 头部：专家身份与状态胶囊 */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div className="size-6 rounded-md overflow-hidden bg-muted/40 border border-border/40 shrink-0 flex items-center justify-center">
            <AgentAvatar
              agentId={task.agentId}
              agentType={task.agentType}
              avatar={task.agentAvatar}
              name={task.agentName}
              url={task.agentUrl}
              size={24}
              imageClassName="w-full h-full object-cover block"
              textClassName="w-full h-full flex items-center justify-center text-[11px] font-medium text-muted-foreground"
            />
          </div>
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-xs font-semibold text-foreground truncate">
              {task.agentName.startsWith("@") ? task.agentName : `@${task.agentName}`}
            </span>
            {task.capability && (
              <span className="text-[10px] px-1.5 py-0.2 rounded bg-muted/70 text-muted-foreground/80 font-mono shrink-0 truncate max-w-[110px]">
                {task.capability}
              </span>
            )}
          </div>
        </div>

        {/* 状态徽标 */}
        <div
          className={cn(
            "flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-medium shrink-0",
            statusConfig.badge
          )}
        >
          <StatusIcon size={11} className={task.status === "running" ? "animate-bounce" : ""} />
          <span>{statusConfig.label}</span>
        </div>
      </div>

      {/* 中部：任务标题 */}
      <h4 className="text-[13px] font-semibold text-foreground leading-snug tracking-tight mt-2 mb-1 break-words">
        {task.title}
      </h4>

      {/* 意图与诉求（浅灰色说明） */}
      {task.intent && (
        <p className="text-[11.5px] text-muted-foreground leading-relaxed line-clamp-3 mb-1.5">
          {task.intent}
        </p>
      )}

      {/* 成果摘要卡片（任务交付完成后展示高光结论） */}
      {task.status === "completed" && task.summary && (
        <div className="my-1.5 p-2 rounded-lg bg-emerald-500/5 dark:bg-emerald-950/25 border-l-2 border-emerald-500 text-xs">
          <div className="flex items-center gap-1 text-[10.5px] font-semibold text-emerald-600 dark:text-emerald-400 mb-0.5">
            <Sparkles size={11} />
            <span>核心成果速览</span>
          </div>
          <p className="text-[11.5px] text-foreground/90 leading-relaxed font-sans whitespace-pre-wrap">
            {task.summary}
          </p>
        </div>
      )}

      {/* 报错详情（异常时清晰展现原因） */}
      {task.status === "failed" && task.error && (
        <div className="my-1.5 p-2 rounded-lg bg-rose-500/5 dark:bg-rose-950/25 border-l-2 border-rose-500 text-xs">
          <div className="flex items-center gap-1 text-[10.5px] font-semibold text-rose-600 dark:text-rose-400 mb-0.5">
            <AlertCircle size={11} />
            <span>执行异常中断</span>
          </div>
          <p className="text-[11px] text-rose-600/90 dark:text-rose-400/90 font-mono leading-relaxed">
            {task.error}
          </p>
        </div>
      )}

      {/* 底部信息栏与操作按钮 */}
      <div className="mt-2 pt-2 border-t border-border/30 flex items-center justify-between text-[10.5px] text-muted-foreground/70">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="font-mono">{formatTaskTime(task.updatedAt || task.createdAt)}</span>
          {task.id.startsWith("task_") ? (
            <span className="font-mono text-[9.5px] bg-muted/60 px-1 py-0.2 rounded text-muted-foreground truncate max-w-[100px]">
              #{task.id.slice(0, 14)}
            </span>
          ) : task.source === "task_session" ? (
            <span className="text-[9.5px] px-1 py-0.2 rounded bg-indigo-500/10 text-indigo-500 font-medium shrink-0">
              专项会话
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {task.sessionId && onEnterSession && (
            <button
              type="button"
              onClick={() => onEnterSession(task.sessionId!)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-primary/10 text-primary hover:bg-primary/20 text-[11px] font-medium transition-colors"
            >
              <span>进入现场</span>
              <ArrowUpRight size={11} />
            </button>
          )}

          {task.rawIndex !== undefined && onToggleCheckbox && (
            <button
              type="button"
              onClick={() => onToggleCheckbox(task.rawIndex!)}
              className="px-2 py-0.5 text-[10.5px] text-muted-foreground hover:text-foreground transition-colors"
            >
              {task.status === "completed" ? "重置" : "标记完成"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};

