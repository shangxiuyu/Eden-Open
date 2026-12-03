import React, { useState, useEffect, useRef, useMemo } from "react";
import type { TaskCardModel } from "./taskSidecarHelpers";
import { useEdenStore } from "../../../store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { MessageContent } from "../../common/MessageContent";
import { AgentAvatar } from "../../common/AgentAvatar";
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  MessageSquare,
  Send,
  User,
  Bot,
  RotateCw,
  Square,
  CheckSquare,
  ListTodo,
  ArrowRight,
} from "lucide-react";
import { cn } from "@/lib/utils";

interface TaskDetailedCardProps {
  task: TaskCardModel;
  isExpanded: boolean;
  isSingleCard?: boolean;
  isSoleExpanded?: boolean;
  onToggleExpand: () => void;
  onToggleStepCheckbox?: (stepRawIndex?: number) => void;
  onOpenInMainWindow?: (sessionId: string) => void;
}

export const TaskDetailedCard: React.FC<TaskDetailedCardProps> = ({
  task,
  isExpanded,
  isSingleCard = false,
  isSoleExpanded = false,
  onToggleExpand,
  onToggleStepCheckbox,
  onOpenInMainWindow,
}) => {
  const sessionId = task.sessionId;
  const sessionRunningStates = useEdenStore((state) => state.sessionRunningStates);
  const currentUser = useEdenStore((state) => state.currentUser);
  const agents = useEdenStore((state) => state.agents);

  // 获取秘书 Agent 信息
  const secretaryAgent = useMemo(() => {
    return (
      agents.find(
        (a) =>
          a.id === "secretary" ||
          a.name === "秘书" ||
          (a as any).displayName === "秘书" ||
          a.id?.toLowerCase().includes("secretary")
      ) || null
    );
  }, [agents]);

  // 1. 卡片内部 Tab 状态：默认为 "todo" (任务清单待办)，可选 "chat" (详细对话协作)
  const [cardTab, setCardTab] = useState<"todo" | "chat">("todo");

  // 2. 获取该专项任务房间的消息流
  const messages = useEdenStore((state) =>
    sessionId ? state.messages.get(sessionId) : undefined
  );

  const [isLoadingMessages, setIsLoadingMessages] = useState(false);
  const [quickInput, setQuickInput] = useState("");
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // 展开且消息为空时，自动拉取历史消息
  useEffect(() => {
    if (isExpanded && sessionId) {
      if (!messages || messages.length === 0) {
        setIsLoadingMessages(true);
        wsClient.getMessageHistory(sessionId);
        const timer = setTimeout(() => setIsLoadingMessages(false), 800);
        return () => clearTimeout(timer);
      }
    }
  }, [isExpanded, sessionId]);

  // 3. 判断当前任务是否正在运行/流式吐字
  const isRunning = useMemo(() => {
    if (task.status === "running") return true;
    if (sessionId && sessionRunningStates.get(sessionId)) return true;
    const lastMsg = messages?.[messages.length - 1];
    return Boolean(lastMsg?.isStreaming);
  }, [task.status, sessionId, sessionRunningStates, messages]);

  // 4. 待办完成度统计
  const stepStats = useMemo(() => {
    const total = task.steps.length;
    const completed = task.steps.filter((s) => s.checked).length;
    const percent = total > 0 ? Math.round((completed / total) * 100) : 0;
    return { total, completed, percent };
  }, [task.steps]);

  // 当切换到 chat 且正在流式输出时平滑滚动到底部
  useEffect(() => {
    if (cardTab === "chat" && messagesEndRef.current) {
      if (typeof messagesEndRef.current.scrollIntoView === "function") {
        messagesEndRef.current.scrollIntoView({ behavior: "smooth" });
      }
    }
  }, [cardTab, messages, isRunning]);

  // 5. 快捷追问/向专家追加指示
  const handleSendQuickMessage = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!quickInput.trim() || !sessionId) return;

    const content = quickInput.trim();
    setQuickInput("");

    const formattedContent =
      task.agentName && !content.startsWith(`@${task.agentName}`)
        ? `@${task.agentName} ${content}`
        : content;

    wsClient.sendMessage({
      sessionId,
      content: formattedContent,
      senderName: currentUser?.displayName || currentUser?.name || "User",
    } as any);
  };

  // 刷新当前房间消息
  const handleRefreshChat = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (sessionId) {
      setIsLoadingMessages(true);
      wsClient.getMessageHistory(sessionId);
      setTimeout(() => setIsLoadingMessages(false), 600);
    }
  };

  // 判断当前卡片是否应当撑满剩余所有垂直高度（单卡片展开，或多卡片中唯一展开者）
  const shouldFillHeight = isExpanded && (isSingleCard || isSoleExpanded);

  return (
    <div
      className={cn(
        "rounded-lg border transition-all duration-200 overflow-hidden bg-card text-card-foreground shadow-xs flex flex-col",
        shouldFillHeight ? "h-full flex-1 min-h-0" : "",
        isExpanded && !shouldFillHeight ? "min-h-[380px]" : "",
        isRunning
          ? "border-primary/40 ring-1 ring-primary/25 shadow-md"
          : "border-border/60 hover:border-border/90"
      )}
    >
      {/* 
        卡片头部 (Task Card Header)
        点击可折叠/展开
      */}
      <div
        onClick={onToggleExpand}
        className={cn(
          "px-3.5 py-3 flex items-center justify-between gap-2.5 cursor-pointer select-none transition-colors",
          isExpanded ? "bg-muted/20 border-b border-border/30" : "hover:bg-muted/15"
        )}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          {/* 专家圆形头像 */}
          <div className="relative size-7 rounded-full bg-primary/10 border border-primary/20 text-primary flex items-center justify-center text-xs font-bold shrink-0 overflow-hidden shadow-xs">
            {task.agentAvatar ? (
              <img
                src={task.agentAvatar}
                alt={task.agentName}
                className="size-full object-cover"
              />
            ) : (
              <span>{(task.agentName || "AI")[0]?.toUpperCase()}</span>
            )}
            {/* 运行状态呼吸小点 */}
            {isRunning && (
              <span className="absolute -top-0.5 -right-0.5 size-2 rounded-full bg-amber-400 ring-2 ring-background animate-ping" />
            )}
          </div>

          {/* 任务标题与专家标签 */}
          <div className="min-w-0 flex flex-col">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[11px] font-semibold text-primary px-1.5 py-0.2 rounded bg-primary/10">
                @{task.agentName}
              </span>
              <span className="text-xs font-bold text-foreground truncate max-w-[200px]">
                {task.title}
              </span>
            </div>
            {stepStats.total > 0 && (
              <span className="text-[10px] text-muted-foreground mt-0.5">
                待办进度: {stepStats.completed}/{stepStats.total} 项完成
              </span>
            )}
          </div>
        </div>

        {/* 右侧：状态徽章、在主窗口打开、折叠箭头 */}
        <div className="flex items-center gap-2 shrink-0">
          {isRunning ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-amber-500/10 text-amber-500 border border-amber-500/20 shadow-xs">
              <span className="size-1.5 rounded-full bg-amber-500 animate-pulse" />
              <span>正在执行中...</span>
            </span>
          ) : task.status === "completed" ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-emerald-500/10 text-emerald-600 border border-emerald-500/20 shadow-xs">
              <CheckCircle2 size={11} />
              <span>已交付</span>
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-muted text-muted-foreground border border-border/40">
              <span>待执行</span>
            </span>
          )}

          {sessionId && onOpenInMainWindow && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onOpenInMainWindow(sessionId);
              }}
              className="p-1 rounded-md text-muted-foreground hover:text-primary hover:bg-muted transition-colors"
              title="在主聊天室全屏打开此专项任务"
            >
              <ExternalLink size={12} />
            </button>
          )}

          <div className="text-muted-foreground/70">
            {isExpanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          </div>
        </div>
      </div>

      {/* 
        卡片展开主体 (Card Body)
      */}
      {isExpanded && (
        <div
          className={cn(
            "p-3 bg-background/50 flex flex-col gap-2.5 overflow-hidden",
            shouldFillHeight ? "flex-1 min-h-0" : ""
          )}
        >
          {/* 
            卡片内部分段 Tab 切换器：
            [ 📋 任务清单待办 (默认) ] vs [ 💬 详细对话协作 ]
          */}
          <div className="flex items-center rounded-lg bg-muted/50 p-1 border border-border/40 gap-1 select-none shrink-0">
            <button
              type="button"
              onClick={() => setCardTab("todo")}
              className={cn(
                "flex-1 flex items-center justify-center gap-1.5 py-1.5 rounded-md text-xs font-medium transition-all",
                cardTab === "todo"
                  ? "bg-background text-foreground shadow-xs font-semibold"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              <ListTodo size={13} className={cardTab === "todo" ? "text-primary" : ""} />
              <span>任务清单待办</span>
              {stepStats.total > 0 && (
                <span
                  className={cn(
                    "text-[10px] px-1.5 py-0.2 rounded-full font-mono font-medium",
                    stepStats.percent === 100
                      ? "bg-emerald-500/10 text-emerald-600"
                      : "bg-muted text-muted-foreground"
                  )}
                >
                  {stepStats.completed}/{stepStats.total}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => setCardTab("chat")}
              className={cn(
                "flex-1 flex items-center justify-center gap-1.5 py-1.5 rounded-md text-xs font-medium transition-all relative",
                cardTab === "chat"
                  ? "bg-background text-foreground shadow-xs font-semibold"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              <MessageSquare size={13} className={cardTab === "chat" ? "text-primary" : ""} />
              <span>详细对话协作</span>
              {isRunning && (
                <span className="size-1.5 rounded-full bg-amber-400 animate-pulse shrink-0" />
              )}
              {messages && messages.length > 0 && (
                <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-muted text-muted-foreground font-mono">
                  {messages.length}
                </span>
              )}
            </button>
          </div>

          {/* 
            视图 A：任务清单待办列表 (默认呈现)
          */}
          {cardTab === "todo" ? (
            <div
              className={cn(
                "rounded-lg p-3 bg-muted/20 border border-border/40 flex flex-col gap-2.5 overflow-hidden",
                shouldFillHeight ? "flex-1 min-h-0" : ""
              )}
            >
              <div className="flex items-center justify-between text-[11px] shrink-0">
                <div className="flex items-center gap-1.5 font-semibold text-foreground/90">
                  <CheckCircle2
                    size={13}
                    className={stepStats.percent === 100 ? "text-emerald-500" : "text-primary"}
                  />
                  <span>待办执行进度</span>
                </div>
                <div className="flex items-center gap-2">
                  <div className="w-16 h-1.5 rounded-full bg-muted overflow-hidden">
                    <div
                      className="h-full bg-emerald-500 rounded-full transition-all duration-300"
                      style={{ width: `${stepStats.percent}%` }}
                    />
                  </div>
                  <span className="font-mono text-[10.5px] text-muted-foreground font-semibold">
                    {stepStats.percent}%
                  </span>
                </div>
              </div>

              {/* 逐项待办列表 */}
              {task.steps.length > 0 ? (
                <div
                  className={cn(
                    "space-y-1.5 pt-0.5",
                    shouldFillHeight ? "flex-1 min-h-0 overflow-y-auto nice-scrollbar pr-0.5" : ""
                  )}
                >
                  {task.steps.map((step, idx) => (
                    <div
                      key={step.id || idx}
                      className="flex items-start gap-2 text-xs leading-relaxed group"
                    >
                      <button
                        type="button"
                        onClick={() => onToggleStepCheckbox?.(step.rawIndex)}
                        className={cn(
                          "mt-0.5 shrink-0 transition-colors",
                          step.checked ? "text-emerald-500" : "text-muted-foreground/60 hover:text-foreground"
                        )}
                        title={step.checked ? "标记为未完成" : "标记为已完成"}
                      >
                        {step.checked ? <CheckSquare size={13} /> : <Square size={13} />}
                      </button>
                      <span
                        className={cn(
                          "flex-1 text-[11.5px]",
                          step.checked
                            ? "text-muted-foreground/70 line-through decoration-muted-foreground/40"
                            : "text-foreground/90 font-medium"
                        )}
                      >
                        {step.text}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="py-2 text-center text-xs text-muted-foreground">
                  暂无独立待办清单
                </div>
              )}

              {/* 底部引导切换至详细对话 */}
              <div className="pt-2 border-t border-border/20 flex items-center justify-between text-[11px] text-muted-foreground shrink-0 mt-auto">
                <span>想看完整推演过程与研报？</span>
                <button
                  type="button"
                  onClick={() => setCardTab("chat")}
                  className="inline-flex items-center gap-1 text-primary hover:underline font-medium cursor-pointer"
                >
                  <span>查看详细对话协作</span>
                  <ArrowRight size={11} />
                </button>
              </div>
            </div>
          ) : (
            /* 
              视图 B：秘书与该 AI 详细对话沟通协作 (点击 Tab 切换查看)
            */
            <div className={cn("flex flex-col gap-2 overflow-hidden", shouldFillHeight ? "flex-1 min-h-0" : "")}>
              <div className="flex items-center justify-between pt-0.5 pb-0.5 px-0.5 shrink-0">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                  <MessageSquare size={12} className="text-primary" />
                  <span>详细对话记录</span>
                </div>
                {sessionId && (
                  <button
                    type="button"
                    onClick={handleRefreshChat}
                    className="text-[10.5px] text-muted-foreground hover:text-primary flex items-center gap-1 transition-colors"
                    title="刷新房间对话"
                  >
                    <RotateCw
                      size={11}
                      className={isLoadingMessages ? "animate-spin text-primary" : ""}
                    />
                    <span>刷新</span>
                  </button>
                )}
              </div>

              {/* 对话消息流 */}
              <div
                className={cn(
                  "space-y-2.5 overflow-y-auto nice-scrollbar pr-1 select-text",
                  shouldFillHeight ? "flex-1 min-h-0" : "max-h-[460px]"
                )}
              >
                {isLoadingMessages && (!messages || messages.length === 0) ? (
                  <div className="flex flex-col items-center justify-center py-8 text-muted-foreground space-y-1.5">
                    <RotateCw className="size-4 animate-spin text-primary" />
                    <span className="text-[11px]">正在接入专家对话现场...</span>
                  </div>
                ) : messages && messages.length > 0 ? (
                  <>
                    {messages.map((msg, index) => {
                      const isDispatcher =
                        msg.isUser ||
                        msg.sender === "user" ||
                        msg.senderId === "WebUser" ||
                        msg.senderName?.includes("秘书") ||
                        msg.senderName?.includes("User");

                      const isLastMsg = index === messages.length - 1;

                      return (
                        <div key={msg.id || index} className="space-y-1.5">
                          {/* 发送者标签与时间 */}
                          <div className="flex items-center justify-between text-[10.5px] text-muted-foreground px-0.5">
                            <div className="flex items-center gap-1.5">
                              {isDispatcher ? (
                                <>
                                  {/* 秘书专属头像 */}
                                  <div className="size-4 rounded-full bg-rose-500/15 text-rose-500 flex items-center justify-center text-[9px] font-bold overflow-hidden shrink-0 border border-rose-500/30">
                                    <AgentAvatar
                                      agentId={secretaryAgent?.id || "secretary"}
                                      avatar={secretaryAgent?.avatar}
                                      name={secretaryAgent?.displayName || secretaryAgent?.name || "秘书"}
                                      size={16}
                                    />
                                  </div>
                                  <span className="font-semibold text-foreground/90">
                                    {secretaryAgent?.displayName || secretaryAgent?.name || "秘书"}
                                  </span>
                                  <span className="text-[9.5px] px-1.5 py-0.2 rounded bg-rose-500/10 text-rose-500 font-medium">
                                    派工要求
                                  </span>
                                </>
                              ) : (
                                <>
                                  {/* 专家专属头像 */}
                                  <div className="size-4 rounded-full bg-emerald-500/15 text-emerald-600 flex items-center justify-center text-[9px] font-bold overflow-hidden shrink-0 border border-emerald-500/30">
                                    {task.agentAvatar ? (
                                      <img
                                        src={task.agentAvatar}
                                        alt={task.agentName}
                                        className="size-full object-cover"
                                      />
                                    ) : (
                                      <span>{(task.agentName || "AI")[0]?.toUpperCase()}</span>
                                    )}
                                  </div>
                                  <span className="font-semibold text-primary">
                                    @{task.agentName}
                                  </span>
                                  <span className="text-[9.5px] px-1.5 py-0.2 rounded bg-emerald-500/10 text-emerald-600 font-medium">
                                    专家成果交付
                                  </span>
                                </>
                              )}
                            </div>
                            <span className="font-mono text-[9px] text-muted-foreground/60">
                              {msg.timestamp
                                ? new Date(msg.timestamp).toLocaleTimeString("zh-CN", {
                                  hour: "2-digit",
                                  minute: "2-digit",
                                })
                                : ""}
                            </span>
                          </div>

                          {/* 消息正文气泡：深色模式下去除边框，采用高对比度文字 */}
                          <div
                            className={cn(
                              "rounded-lg p-3 text-xs leading-relaxed break-words",
                              isDispatcher
                                ? "bg-muted/40 dark:bg-white/[0.04] text-foreground"
                                : "bg-muted/20 dark:bg-white/[0.02] text-foreground"
                            )}
                          >
                            <MessageContent
                              content={msg.content || ""}
                              reasoning={msg.reasoning}
                              isStreaming={isLastMsg && msg.isStreaming}
                              isUsingTool={msg.isUsingTool}
                              toolCalls={msg.toolCalls}
                              toolResults={msg.toolResults}
                              variant="agent"
                            />
                          </div>
                        </div>
                      );
                    })}
                    <div ref={messagesEndRef} className="h-1" />
                  </>
                ) : (
                  <div className="flex flex-col items-center justify-center py-6 text-center space-y-1 text-muted-foreground">
                    <MessageSquare size={18} className="text-muted-foreground/40" />
                    <p className="text-[11px]">该专项房间已就绪，等待对话接入</p>
                  </div>
                )}
              </div>

              {/* 快捷追问输入条 */}
              {sessionId && (
                <div className="pt-2 border-t border-border/30 shrink-0 mt-auto">
                  <form onSubmit={handleSendQuickMessage} className="flex items-center gap-1.5">
                    <input
                      type="text"
                      value={quickInput}
                      onChange={(e) => setQuickInput(e.target.value)}
                      placeholder={`向 @${task.agentName} 补充要求或追问...`}
                      className="flex-1 bg-background text-foreground text-xs px-2.5 py-1.5 rounded-md border border-border/50 outline-none focus:ring-1 focus:ring-primary placeholder:text-muted-foreground/50 select-text"
                    />
                    <button
                      type="submit"
                      disabled={!quickInput.trim()}
                      className={cn(
                        "p-1.5 rounded-md text-primary-foreground text-xs transition-colors shrink-0 flex items-center justify-center",
                        quickInput.trim()
                          ? "bg-primary hover:bg-primary/90 shadow-xs cursor-pointer"
                          : "bg-muted text-muted-foreground/40 cursor-not-allowed"
                      )}
                      title="发送给专家"
                    >
                      <Send size={11} />
                    </button>
                  </form>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
