import React, { useState, useEffect } from "react";
import { Clock, Loader2, CheckCircle2, AlertCircle, ChevronDown, ChevronUp, Cpu, Sparkles } from "lucide-react";
import { AgentAvatar } from "../common/AgentAvatar";

export interface AgentMailTaskData {
  jobId?: string;
  taskId: string;
  recipientAgentId?: string;
  recipientName?: string;
  recipientAvatar?: string;
  senderAgentId?: string;
  senderName?: string;
  status: "pending" | "leased" | "running" | "completed" | "failed" | "waiting_runtime" | "waiting_approval" | string;
  error?: string | null;
  subject?: string;
  capability?: string;
  resultSummary?: string | null;
  createdAt?: number;
  updatedAt?: number;
}

interface AgentMailTaskCardProps {
  task: AgentMailTaskData;
  sessionId?: string;
}

export function isAgentMailTaskMessage(message: any): boolean {
  if (!message) return false;
  if (message.type === "task_status" && message.metadata?.agentMailTask) return true;
  if (message.metadata?.agentMailTask?.taskId) return true;
  return false;
}

export const AgentMailTaskCard: React.FC<AgentMailTaskCardProps> = ({ task }) => {
  const [showDetail, setShowDetail] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);

  const status = task.status || "pending";
  const isRunning = status === "running" || status === "leased";
  const isCompleted = status === "completed";
  const isFailed = status === "failed" || status === "waiting_runtime" || status === "waiting_approval";

  useEffect(() => {
    if (!task.createdAt) return;
    const updateElapsed = () => {
      const now = Date.now();
      const startTime = typeof task.createdAt === "number" ? task.createdAt : Date.parse(String(task.createdAt));
      if (!isNaN(startTime)) {
        const sec = Math.max(0, Math.floor((now - startTime) / 1000));
        setElapsedSeconds(sec);
      }
    };
    updateElapsed();
    if (isRunning) {
      const timer = setInterval(updateElapsed, 1000);
      return () => clearInterval(timer);
    }
  }, [task.createdAt, isRunning]);

  const renderStatusBadge = () => {
    if (isRunning) {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20 animate-pulse">
          <Loader2 size={12} className="animate-spin text-blue-500" />
          正在执行中 ({elapsedSeconds}s)
        </span>
      );
    }
    if (isCompleted) {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
          <CheckCircle2 size={12} className="text-emerald-500" />
          已交付成果
        </span>
      );
    }
    if (isFailed) {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
          <AlertCircle size={12} className="text-rose-500" />
          执行异常中断
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20">
        <Clock size={12} className="text-amber-500" />
        排队等待中
      </span>
    );
  };

  return (
    <div className="w-full max-w-lg my-2 rounded-xl border border-border/70 bg-card/90 shadow-sm backdrop-blur-sm overflow-hidden transition-all duration-200 hover:border-border hover:shadow-md">
      {/* Header */}
      <div className="flex items-center justify-between px-3.5 py-2.5 bg-muted/40 border-b border-border/50 text-xs">
        <div className="flex items-center gap-1.5 text-muted-foreground font-medium">
          <Cpu size={14} className="text-primary" />
          <span>秘书协同派工单</span>
          <span className="text-muted-foreground/60 font-mono text-[10px]">#{task.taskId.slice(-8)}</span>
        </div>
        <div>{renderStatusBadge()}</div>
      </div>

      {/* Main Body */}
      <div className="p-3.5 space-y-3">
        {/* Worker Agent Row */}
        <div className="flex items-center gap-3">
          <div className="relative shrink-0 size-10 rounded-lg overflow-hidden border border-border/40 shadow-xs bg-muted/30">
            <AgentAvatar
              agentId={task.recipientAgentId || "worker"}
              avatar={task.recipientAvatar}
              name={task.recipientName || "专家 AI"}
              size={40}
              imageClassName="w-full h-full object-cover"
              textClassName="w-full h-full flex items-center justify-center text-xs font-semibold text-foreground/80"
            />
            {isRunning && (
              <span className="absolute bottom-0 right-0 size-2.5 rounded-full bg-blue-500 ring-2 ring-background animate-ping" />
            )}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="font-semibold text-sm text-foreground truncate">
                {task.recipientName || "专职 AI 专家"}
              </span>
              {task.capability && (
                <span className="text-[11px] px-1.5 py-0.5 rounded bg-primary/10 text-primary font-medium truncate max-w-[140px]">
                  {task.capability}
                </span>
              )}
            </div>
            <p className="text-xs text-muted-foreground truncate mt-0.5">
              任务：{task.subject || "垂直领域专项解析与执行"}
            </p>
          </div>
        </div>

        {/* Status Hint Box */}
        {isRunning && (
          <div className="rounded-lg bg-blue-500/5 border border-blue-500/15 p-2.5 flex items-center gap-2 text-xs text-blue-600 dark:text-blue-300">
            <Sparkles size={14} className="shrink-0 text-blue-500 animate-spin" />
            <span>专家正在后台高效调优、检索与计算，秘书全程跟进中...</span>
          </div>
        )}

        {isCompleted && (
          <div className="rounded-lg bg-emerald-500/5 border border-emerald-500/15 p-2.5 flex items-center justify-between gap-2 text-xs text-emerald-600 dark:text-emerald-300">
            <div className="flex items-center gap-2">
              <CheckCircle2 size={14} className="shrink-0 text-emerald-500" />
              <span>专家已完成交付，秘书正在综合提炼汇报...</span>
            </div>
            {task.resultSummary && (
              <button
                onClick={() => setShowDetail(!showDetail)}
                className="shrink-0 inline-flex items-center gap-1 text-[11px] text-emerald-600 dark:text-emerald-400 hover:underline cursor-pointer"
              >
                {showDetail ? "收起交付" : "查看成果"}
                {showDetail ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
              </button>
            )}
          </div>
        )}

        {isFailed && (
          <div className="rounded-lg bg-rose-500/5 border border-rose-500/15 p-2.5 text-xs text-rose-600 dark:text-rose-300 space-y-1">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 font-medium">
                <AlertCircle size={14} className="shrink-0 text-rose-500" />
                <span>工单执行异常中断</span>
              </div>
              {task.error && (
                <button
                  onClick={() => setShowDetail(!showDetail)}
                  className="inline-flex items-center gap-1 text-[11px] text-rose-600 dark:text-rose-400 hover:underline cursor-pointer"
                >
                  {showDetail ? "收起原因" : "异常详情"}
                  {showDetail ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                </button>
              )}
            </div>
            <p className="text-[11px] text-muted-foreground/90 pl-5">
              提示：秘书已介入异常感知，将为您自动切换备用专家或重试。
            </p>
          </div>
        )}

        {/* Collapsible Details Drawer */}
        {showDetail && (
          <div className="pt-2 border-t border-border/40 text-xs">
            {isFailed && task.error && (
              <div className="p-2 rounded bg-muted/60 font-mono text-[11px] text-rose-600 dark:text-rose-400 break-all max-h-36 overflow-y-auto">
                {task.error}
              </div>
            )}
            {isCompleted && task.resultSummary && (
              <div className="p-2.5 rounded bg-muted/60 text-[12px] text-foreground/90 leading-relaxed whitespace-pre-wrap max-h-48 overflow-y-auto border border-border/30">
                {task.resultSummary}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

