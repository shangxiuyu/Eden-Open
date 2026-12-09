import React, { useState, useMemo, useEffect } from "react";
import type { AwaitingUserQuestion } from "@/shared/types";
import {
  ShieldCheck,
  ShieldAlert,
  HelpCircle,
  Check,
  Send,
  ArrowRight,
  Sparkles,
  Bot,
  CheckSquare,
  Square,
  PenTool,
  Star,
  RotateCcw,
  Clock,
  UserCheck,
  AlertTriangle,
  Lock,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useMemoStore } from "../../../store/memoStore";
import { useEdenStore } from "../../../store/useEdenStore";
import { isSystemPlaceholderMemo } from "../../../utils/roomExtensionScope";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkBreaks from "remark-breaks";

export interface QuestionStickyCardProps {
  sessionId?: string;
  awaitingUserQuestion?: AwaitingUserQuestion | null;
  messages?: Array<any>;
  onClose?: () => void;
  className?: string;
  style?: React.CSSProperties;
}

interface QuestionOption {
  id: string;
  label: string;
  description?: string;
  isRecommended?: boolean;
}

type ApprovalCategory = "permission" | "decision" | "ask_user";

interface ParsedQuestion {
  title: string;
  detail?: string;
  options: QuestionOption[];
  isMultiSelect: boolean;
  category: ApprovalCategory;
  status?: string;
  decidedOption?: string;
  approvedBy?: string;
  feedback?: string;
  updatedAt?: number;
}

function parseApprovalOrQuestion(q?: any): ParsedQuestion {
  if (!q) {
    return { title: "", options: [], isMultiSelect: false, category: "ask_user" };
  }

  let title = q.question || "";
  let detail: string | undefined = q.detail;
  let rawOptions: any[] = [];
  let isMultiSelect = false;
  let status: string | undefined = q.status;
  let decidedOption: string | undefined = q.decidedOption;
  let approvedBy: string | undefined = q.approvedBy;
  let feedback: string | undefined = q.feedback;
  let updatedAt: number | undefined = q.updatedAt;

  // 1. 尝试从 arguments 中解析 JSON 结构
  if (q.arguments) {
    try {
      const parsed = typeof q.arguments === "string" ? JSON.parse(q.arguments) : q.arguments;
      if (typeof parsed === "object" && parsed !== null) {
        if (parsed.question && typeof parsed.question === "string") {
          title = parsed.question;
        } else if (parsed.prompt && typeof parsed.prompt === "string") {
          title = parsed.prompt;
        }

        if (parsed.detail && typeof parsed.detail === "string") {
          detail = parsed.detail;
        } else if (parsed.description && typeof parsed.description === "string") {
          detail = parsed.description;
        }

        if (typeof parsed.isMultiSelect === "boolean") {
          isMultiSelect = parsed.isMultiSelect;
        } else if (typeof parsed.multiSelect === "boolean") {
          isMultiSelect = parsed.multiSelect;
        }

        if (Array.isArray(parsed.options)) {
          rawOptions = parsed.options;
        }

        if (Array.isArray(parsed.questions)) {
          const questionsList = parsed.questions;
          const titles: string[] = [];
          questionsList.forEach((item: any, idx: number) => {
            if (typeof item === "string") {
              titles.push(item);
            } else if (typeof item === "object" && item !== null) {
              const qText = item.question || item.prompt || item.text;
              if (qText) titles.push(questionsList.length > 1 ? `${idx + 1}. ${qText}` : qText);
              if (Array.isArray(item.options) && rawOptions.length === 0) {
                rawOptions = item.options;
              }
            }
          });
          if (titles.length > 0 && !title) {
            title = titles.join("\n");
          }
          if (rawOptions.length === 0 && questionsList.length >= 2) {
            rawOptions = questionsList.map((item: any) =>
              typeof item === "string" ? item : item.question || item.prompt || item.text || String(item)
            );
          }
        }

        if (parsed.status) status = parsed.status;
        if (parsed.decidedOption) decidedOption = parsed.decidedOption;
        if (parsed.approvedBy) approvedBy = parsed.approvedBy;
        if (parsed.feedback) feedback = parsed.feedback;
        if (parsed.updatedAt) updatedAt = parsed.updatedAt;
      }
    } catch {}
  }

  // 1.1 如果 detail 中包含 JSON 结构
  if (rawOptions.length === 0 && detail && detail.trim().startsWith("{") && detail.trim().endsWith("}")) {
    try {
      const parsed = JSON.parse(detail.trim());
      if (parsed.question) title = parsed.question;
      if (parsed.detail) detail = parsed.detail;
      if (Array.isArray(parsed.options)) rawOptions = parsed.options;
      if (parsed.status) status = parsed.status;
      if (parsed.decidedOption) decidedOption = parsed.decidedOption;
    } catch {}
  }

  // 2. 如果 title 或 detail 为 Markdown/自然语言文本，智能提取标题与选项并清洗正文
  const textToScan = [title, detail].filter(Boolean).join("\n");
  
  // 2.1 提取【标题】或 # 一级标题
  const titleMatch = textToScan.match(/(?:^|\n)\s*(?:#+\s*|【)([^】\n]+)(?:】)?/);
  if (titleMatch && titleMatch[1]) {
    const extractedTitle = titleMatch[1].trim();
    if (extractedTitle && extractedTitle !== "审批与决策记录" && extractedTitle !== "待审批事项") {
      title = extractedTitle;
    }
  }

  // 如果 title 依然是默认占位或空，设定友好默认值
  if (!title || title === "审批与决策记录" || title === "待审批事项") {
    title = "方案确认与决策";
  }

  // 2.2 尝试从文本行中提取选项（如 "A. xxx"、"B. xxx"、"1. xxx"、"2. xxx"）
  if (rawOptions.length === 0 && textToScan) {
    const lines = textToScan.split("\n");
    const extracted: string[] = [];

    lines.forEach((line) => {
      const trimmed = line.trim();
      const optionMatch = trimmed.match(/^([0-9]+[、.．)]|[A-Za-z][、.．)]|[-*•])\s+(.+)$/);
      if (optionMatch && optionMatch[2]) {
        const optText = optionMatch[2].trim();
        if (optText.startsWith("选项：") || optText.startsWith("选项:")) {
          const subOptions = optText.replace(/^选项[：:]\s*/, "").split(/\s*[/／]\s*|\s*;\s*|\s*；\s*/);
          if (subOptions.length >= 2) {
            extracted.push(...subOptions.map((s) => s.trim()));
          }
        } else if (!optText.startsWith("标题：") && !optText.startsWith("说明：") && !optText.startsWith("描述：") && !optText.startsWith("注意：")) {
          extracted.push(trimmed.replace(/^[-*•]\s*/, ""));
        }
      }
    });

    if (extracted.length >= 2) {
      rawOptions = extracted;
    }
  }

  // 2.3 清洗 detail 正文：去除重复出现的“审批与决策记录”、提取过的【标题】行、以及底部的选项行和“请回复 A / B”等提示语
  if (detail) {
    const cleanedLines = detail
      .split("\n")
      .filter((line) => {
        const trimmed = line.trim();
        if (!trimmed) return true;
        if (trimmed === "审批与决策记录" || trimmed === "待审批事项" || trimmed === "【审批与决策记录】") return false;
        if (trimmed === `【${title}】` || trimmed === title || trimmed === `# ${title}` || trimmed === `## ${title}`) return false;
        if (trimmed.startsWith("请回复") || trimmed.startsWith("请选择") || trimmed.startsWith("请在上方") || trimmed.startsWith("请在下方")) return false;
        // 如果已经被提取为下方按钮，则不需要在正文中冗余显示选项行
        if (rawOptions.length >= 2) {
          const isOptionLine = rawOptions.some((opt) => {
            const optStr = typeof opt === "string" ? opt : opt.label;
            return trimmed === optStr || trimmed.endsWith(optStr) || trimmed.startsWith(optStr);
          });
          if (isOptionLine) return false;
        }
        return true;
      });

    detail = cleanedLines.join("\n").trim();
  }

  const lowerTitle = (title + " " + (detail || "")).toLowerCase();
  
  // 识别场景类别：权限审批 vs 方案决策 vs 意图澄清
  let category: ApprovalCategory = "ask_user";
  if (
    lowerTitle.includes("权限") ||
    lowerTitle.includes("授权") ||
    lowerTitle.includes("高危") ||
    lowerTitle.includes("permission") ||
    lowerTitle.includes("authorize") ||
    lowerTitle.includes("approve") ||
    lowerTitle.includes("bash") ||
    lowerTitle.includes("执行命令") ||
    lowerTitle.includes("删除") ||
    lowerTitle.includes("delete")
  ) {
    category = "permission";
  } else if (
    lowerTitle.includes("方案") ||
    lowerTitle.includes("行程") ||
    lowerTitle.includes("路线") ||
    lowerTitle.includes("确认") ||
    lowerTitle.includes("架构") ||
    lowerTitle.includes("选型") ||
    lowerTitle.includes("决策") ||
    lowerTitle.includes("二选一") ||
    lowerTitle.includes("三选一") ||
    lowerTitle.includes("拍板") ||
    lowerTitle.includes("decision")
  ) {
    category = "decision";
  }

  // 3. 常见权限与审批二选一智能推断
  if (rawOptions.length === 0 && title && !status) {
    if (category === "permission") {
      rawOptions = ["✅ 批准执行并继续", "❌ 拒绝授权并终止"];
    } else if (
      lowerTitle.includes("是否") ||
      lowerTitle.includes("确认") ||
      lowerTitle.includes("确定") ||
      lowerTitle.includes("继续吗") ||
      lowerTitle.includes("proceed") ||
      lowerTitle.includes("continue") ||
      lowerTitle.includes("confirm")
    ) {
      rawOptions = ["确认方案并继续", "我再调整"];
    }
  }

  // 4. 将选项格式化为标准 QuestionOption，并识别 (建议) / (推荐)
  const options: QuestionOption[] = rawOptions.map((opt, idx) => {
    let label = "";
    let desc = "";
    let isRec = false;

    if (typeof opt === "string") {
      label = opt.trim();
    } else if (typeof opt === "object" && opt !== null) {
      label = String(opt.label || opt.text || opt.title || opt.value || "").trim();
      desc = String(opt.description || opt.desc || opt.detail || "").trim();
      isRec = !!opt.isRecommended || !!opt.recommended;
    }

    // 智能嗅探标签里的“(建议)”或“(推荐)”
    if (
      label.includes("建议") ||
      label.includes("推荐") ||
      label.toLowerCase().includes("recommended")
    ) {
      isRec = true;
    }

    return {
      id: `opt-${idx}`,
      label,
      description: desc,
      isRecommended: isRec,
    };
  });

  // 如果包含“多选”关键词
  if (!isMultiSelect && (title.includes("多选") || title.toLowerCase().includes("multiple"))) {
    isMultiSelect = true;
  }

  return { title, detail, options, isMultiSelect, category, status, decidedOption, approvedBy, feedback, updatedAt };
}


export const QuestionStickyCard: React.FC<QuestionStickyCardProps> = ({
  sessionId,
  awaitingUserQuestion: propAwaitingQuestion,
  messages: propMessages,
  className,
  style,
}) => {
  // 自动从 memoStore 订阅持久化插件
  const persistedMemo = useMemoStore((state) =>
    sessionId ? state.getMemo(sessionId, "eden.builtin.question") : undefined
  );

  useEffect(() => {
    if (sessionId) {
      useMemoStore.getState().fetchMemos(sessionId);
    }
  }, [sessionId]);

  // 从会话消息中自动推断是否有待确认的 AI 提问
  const sessionMessages = useEdenStore((state) =>
    sessionId ? state.messages.get(sessionId) : undefined
  );
  const effectiveMessages = propMessages || sessionMessages;

  const currentAwaitingQuestion = useMemo(() => {
    if (propAwaitingQuestion) return propAwaitingQuestion;
    if (!effectiveMessages || effectiveMessages.length === 0) return null;
    for (let i = effectiveMessages.length - 1; i >= 0; i--) {
      const m: any = effectiveMessages[i];
      if (m?.isUser || m?.sender === "user") return null;
      if (m?.awaitingUserQuestion?.question) return m.awaitingUserQuestion;
    }
    return null;
  }, [propAwaitingQuestion, effectiveMessages]);

  // 合成当前有效的数据源：优先使用正在阻塞的动态提问，其次使用持久化插件数据
  const activeSource = useMemo(() => {
    if (currentAwaitingQuestion) {
      return currentAwaitingQuestion;
    }
    if (persistedMemo?.content) {
      const raw = persistedMemo.content.trim();
      if (!isSystemPlaceholderMemo(raw)) {
        if (raw.startsWith("{") && raw.endsWith("}")) {
          try {
            const parsed = JSON.parse(raw);
            return {
              question: parsed.question || parsed.prompt || parsed.title || "待审批事项",
              arguments: JSON.stringify(parsed),
              status: parsed.status,
              decidedOption: parsed.decidedOption,
              approvedBy: parsed.approvedBy,
              feedback: parsed.feedback,
              localRuntimeApprovalRequestId: parsed.localRuntimeApprovalRequestId,
              updatedAt: parsed.updatedAt || (persistedMemo.updatedAt ? persistedMemo.updatedAt * 1000 : undefined),
            };
          } catch {}
        }
        return {
          question: "审批与决策记录",
          detail: raw,
        };
      }
    }
    return null;
  }, [currentAwaitingQuestion, persistedMemo]);

  const parsed = useMemo(() => parseApprovalOrQuestion(activeSource), [activeSource]);
  const [customInput, setCustomInput] = useState("");
  const [showCustomInput, setShowCustomInput] = useState(false);
  const [selectedOptions, setSelectedOptions] = useState<Set<string>>(new Set());
  const [submittedAnswer, setSubmittedAnswer] = useState<string | null>(null);

  const handleSubmitAnswer = async (answerText: string) => {
    if (submittedAnswer) return;
    setSubmittedAnswer(answerText);

    const localRuntimeReqId: string | undefined = (activeSource as any)?.localRuntimeApprovalRequestId;
    const isDenied =
      answerText.includes("拒绝") ||
      answerText.includes("❌") ||
      answerText.toLowerCase().includes("deny");
    const isApproved = !isDenied;
    const allowAllForRoom = answerText.includes("全放行");

    if (localRuntimeReqId) {
      // Directly resolve the blocking backend InteractionGate instead of sending a chat message.
      try {
        await fetch(
          `/api/local-runtime/approvals/${encodeURIComponent(localRuntimeReqId)}/resolve`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              approve: isApproved,
              allow_all_for_room: allowAllForRoom,
              reason: answerText,
            }),
          }
        );
      } catch (err) {
        console.error("[QuestionStickyCard] Failed to resolve local runtime approval:", err);
      }
    } else {
      // 1. 触发全局提交事件通知当前活跃对话中的 AI
      window.dispatchEvent(
        new CustomEvent("eden:submit-answer", {
          detail: {
            answer: answerText,
            toolCallId: currentAwaitingQuestion?.toolCallId,
          },
        })
      );
    }

    // 2. 如果存在 sessionId，同时将审批结果持久化写入后端插件
    if (sessionId) {
      const updatedMemoObj = {
        question: parsed.title,
        detail: parsed.detail,
        status: isApproved ? "approved" : "rejected",
        decidedOption: answerText,
        approvedBy: "user",
        updatedAt: Date.now(),
      };
      useMemoStore.getState().saveMemoToServer(
        sessionId,
        "eden.builtin.question",
        JSON.stringify(updatedMemoObj, null, 2),
        "审批",
        "application/json",
        "overwrite"
      );
    }

    setTimeout(() => {
      setSubmittedAnswer(null);
      setSelectedOptions(new Set());
      setCustomInput("");
      setShowCustomInput(false);
    }, 1200);
  };

  // 单选点击
  const handleSingleSelect = (opt: QuestionOption) => {
    handleSubmitAnswer(opt.label);
  };

  // 多选切换
  const handleToggleMulti = (optLabel: string) => {
    setSelectedOptions((prev) => {
      const next = new Set(prev);
      if (next.has(optLabel)) {
        next.delete(optLabel);
      } else {
        next.add(optLabel);
      }
      return next;
    });
  };

  // 提交多选
  const handleSubmitMulti = () => {
    const chosen = Array.from(selectedOptions);
    if (customInput.trim()) {
      chosen.push(`其他：${customInput.trim()}`);
    }
    if (chosen.length === 0) return;
    handleSubmitAnswer(chosen.join("；"));
  };

  // 提交自定义输入
  const handleCustomSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const text = customInput.trim();
    if (!text) return;
    handleSubmitAnswer(text);
  };

  const isPermissionReq = parsed.category === "permission";
  const isDecisionReq = parsed.category === "decision";
  const isPending = !!currentAwaitingQuestion || (!parsed.status && !parsed.decidedOption && !!activeSource);

  return (
    <div
      style={style}
      className={cn(
        "h-full flex flex-col bg-background text-foreground select-none font-sans overflow-hidden",
        className
      )}
    >
      {/* 顶部状态横幅 */}
      <div className={cn(
        "px-3.5 py-2.5 border-b shrink-0 flex items-center justify-between transition-colors",
        isPending
          ? isPermissionReq
            ? "bg-rose-500/10 border-rose-500/25 text-rose-600 dark:text-rose-400"
            : "bg-amber-500/10 border-amber-500/25 text-amber-600 dark:text-amber-400"
          : "bg-muted/30 border-border/40 text-muted-foreground"
      )}>
        <div className="flex items-center gap-2 min-w-0">
          <div className={cn(
            "size-6 rounded-lg flex items-center justify-center shrink-0 text-white",
            isPending
              ? isPermissionReq ? "bg-rose-500" : "bg-amber-500"
              : "bg-muted-foreground/40"
          )}>
            {isPermissionReq ? <ShieldAlert size={14} /> : isDecisionReq ? <ShieldCheck size={14} /> : <HelpCircle size={14} />}
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="text-xs font-semibold truncate text-foreground">
                {isPermissionReq ? "权限审批通道" : isDecisionReq ? "决策裁决通道" : "人机审批与决策"}
              </span>
              {isPending && (
                <span className="size-1.5 rounded-full bg-amber-500 animate-ping shrink-0" />
              )}
            </div>
          </div>
        </div>

        <div className="shrink-0 text-[10.5px]">
          {isPending ? (
            <span className={cn(
              "px-2 py-0.5 rounded-full font-medium border",
              isPermissionReq
                ? "bg-rose-500/15 border-rose-500/30 text-rose-600 dark:text-rose-400"
                : "bg-amber-500/15 border-amber-500/30 text-amber-600 dark:text-amber-400"
            )}>
              待裁决
            </span>
          ) : parsed.status ? (
            <span className="px-2 py-0.5 rounded-full font-medium bg-emerald-500/10 border border-emerald-500/25 text-emerald-600 dark:text-emerald-400">
              已记录
            </span>
          ) : (
            <span className="text-muted-foreground/70">就绪</span>
          )}
        </div>
      </div>

      {/* 主体滚动区 */}
      <div className="flex-1 overflow-y-auto px-3.5 py-3 nice-scrollbar space-y-3">
        {activeSource ? (
          <>
            {/* 1. 核心请求/议题正文（无卡片背景，直接流畅展示） */}
            <div className="space-y-2 pb-1">
              <div className="flex items-center gap-1.5 text-[11.5px] font-semibold text-amber-600 dark:text-amber-400">
                <Bot size={13} />
                <span>{isPermissionReq ? "AI 权限申请内容：" : "AI 审批与确认请求："}</span>
              </div>
              
              <h4 className="text-[14px] font-semibold text-foreground leading-snug break-words">
                {parsed.title}
              </h4>

              {parsed.detail && (
                <div className="text-[12.5px] text-foreground/90 break-words leading-relaxed select-text font-sans pt-0.5 space-y-2 [&_p]:my-1.5 [&_ul]:list-disc [&_ul]:pl-4 [&_ol]:list-decimal [&_ol]:pl-4 [&_strong]:text-foreground [&_strong]:font-semibold [&_blockquote]:border-l-2 [&_blockquote]:border-amber-500/50 [&_blockquote]:pl-2.5 [&_blockquote]:text-muted-foreground [&_code]:bg-muted [&_code]:px-1 [&_code]:py-0.5 [&_code]:rounded [&_code]:text-[11.5px]">
                  <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                    {parsed.detail}
                  </ReactMarkdown>
                </div>
              )}
            </div>

            {/* 2. 审批结果记录卡片 (已执行裁决时) */}
            {(parsed.decidedOption || parsed.status) && (
              <div className="p-3.5 rounded-xl bg-muted/25 border border-border/60 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11.5px] font-semibold text-muted-foreground flex items-center gap-1">
                    <UserCheck size={12} className="text-primary" />
                    <span>审批执行结果</span>
                  </span>
                  <span className={cn(
                    "px-2 py-0.5 rounded-md text-[10.5px] font-bold inline-flex items-center gap-1",
                    parsed.status === "rejected"
                      ? "bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/30"
                      : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30"
                  )}>
                    {parsed.status === "rejected" ? <Lock size={11} /> : <Check size={11} />}
                    <span>{parsed.status === "rejected" ? "已拒绝授权" : "已批准通过"}</span>
                  </span>
                </div>

                <div className="text-xs font-semibold text-foreground bg-background p-2.5 rounded-lg border border-border/50 break-words leading-relaxed">
                  {parsed.decidedOption || (parsed.status === "rejected" ? "拒绝执行" : "批准执行")}
                </div>

                <div className="text-[10.5px] text-muted-foreground flex items-center justify-between pt-1 border-t border-border/30">
                  <span className="flex items-center gap-1">
                    <Clock size={11} />
                    <span>
                      {parsed.updatedAt ? new Date(parsed.updatedAt).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }) : "已记录"}
                    </span>
                  </span>

                  <button
                    type="button"
                    onClick={() => {
                      if (sessionId) {
                        useMemoStore.getState().saveMemoToServer(
                          sessionId,
                          "eden.builtin.question",
                          JSON.stringify({
                            question: parsed.title,
                            detail: parsed.detail,
                            options: parsed.options,
                            category: parsed.category,
                          }, null, 2),
                          "审批",
                          "application/json",
                          "overwrite"
                        );
                      }
                    }}
                    className="text-amber-600 dark:text-amber-400 hover:underline flex items-center gap-1 cursor-pointer font-medium"
                  >
                    <RotateCcw size={10.5} />
                    <span>重新裁决</span>
                  </button>
                </div>
              </div>
            )}

            {/* 3. 待决策选项组 */}
            {!parsed.decidedOption && !parsed.status && (
              <div className="space-y-2">
                <div className="text-[11px] font-semibold text-muted-foreground flex items-center justify-between">
                  <span>{parsed.isMultiSelect ? "请选择（可多选）" : "请做出裁决（单选）"}</span>
                  {parsed.isMultiSelect && (
                    <span className="text-[10.5px] text-amber-500 font-medium">
                      已选 {selectedOptions.size} 项
                    </span>
                  )}
                </div>

                {parsed.options.map((opt, idx) => {
                  const letter = String.fromCharCode(65 + idx);
                  const isCheckedMulti = selectedOptions.has(opt.label);
                  const isSingleChosen = submittedAnswer === opt.label;

                  return (
                    <div
                      key={opt.id || opt.label}
                      onClick={() => {
                        if (submittedAnswer) return;
                        if (parsed.isMultiSelect) {
                          handleToggleMulti(opt.label);
                        } else {
                          handleSingleSelect(opt);
                        }
                      }}
                      className={cn(
                        "w-full flex items-start gap-2.5 p-3 rounded-xl text-left transition-all border group cursor-pointer relative",
                        opt.isRecommended &&
                          !isSingleChosen &&
                          !isCheckedMulti &&
                          "border-amber-500/40 bg-amber-500/[0.04]",
                        isSingleChosen || isCheckedMulti
                          ? "bg-amber-500 text-white border-amber-500 shadow-sm font-medium"
                          : "bg-card hover:bg-amber-500/10 hover:border-amber-500/50 text-foreground border-border/70"
                      )}
                    >
                      {/* 序号或多选框 */}
                      <div className="mt-0.5 shrink-0">
                        {parsed.isMultiSelect ? (
                          isCheckedMulti ? (
                            <CheckSquare size={16} className="text-white" />
                          ) : (
                            <Square size={16} className="text-muted-foreground group-hover:text-amber-500" />
                          )
                        ) : (
                          <span
                            className={cn(
                              "size-5 rounded-md flex items-center justify-center text-[11px] font-bold shrink-0 transition-colors",
                              isSingleChosen
                                ? "bg-white/20 text-white"
                                : opt.isRecommended
                                ? "bg-amber-500 text-white font-bold"
                                : "bg-muted text-muted-foreground group-hover:bg-amber-500/20 group-hover:text-amber-600 dark:group-hover:text-amber-400"
                            )}
                          >
                            {letter}
                          </span>
                        )}
                      </div>

                      {/* 选项文本 */}
                      <div className="flex-1 min-w-0 pr-1">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-[12.5px] leading-relaxed break-words font-medium">
                            {opt.label}
                          </span>
                          {opt.isRecommended && (
                            <span
                              className={cn(
                                "px-1.5 py-0.2 rounded text-[10px] font-semibold shrink-0 inline-flex items-center gap-0.5",
                                isSingleChosen || isCheckedMulti
                                  ? "bg-white/20 text-white"
                                  : "bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30"
                              )}
                            >
                              <Star size={9.5} className="fill-current" />
                              <span>建议</span>
                            </span>
                          )}
                        </div>

                        {opt.description && (
                          <p
                            className={cn(
                              "text-[11px] mt-0.5 leading-normal",
                              isSingleChosen || isCheckedMulti
                                ? "text-white/85"
                                : "text-muted-foreground"
                            )}
                          >
                            {opt.description}
                          </p>
                        )}
                      </div>

                      {/* 右侧反馈指示 */}
                      <div className="shrink-0 mt-0.5">
                        {isSingleChosen ? (
                          <Check size={15} className="text-white" />
                        ) : !parsed.isMultiSelect ? (
                          <ArrowRight
                            size={13}
                            className="text-muted-foreground/40 group-hover:text-amber-500 group-hover:translate-x-0.5 transition-all"
                          />
                        ) : null}
                      </div>
                    </div>
                  );
                })}

                {/* 其他方案 / 自定义输入折叠栏 */}
                <div
                  onClick={() => setShowCustomInput((prev) => !prev)}
                  className={cn(
                    "w-full flex items-center justify-between p-2.5 rounded-xl border text-xs cursor-pointer transition-all",
                    showCustomInput
                      ? "border-primary/40 bg-primary/5 text-primary"
                      : "border-dashed border-border/70 hover:border-border hover:bg-muted/30 text-muted-foreground"
                  )}
                >
                  <div className="flex items-center gap-2">
                    <PenTool size={13} />
                    <span className="font-medium">
                      {showCustomInput ? "收起补充输入" : "其他方案（手动输入想法）"}
                    </span>
                  </div>
                  <span className="text-[10.5px] opacity-70">
                    {showCustomInput ? "收起" : "展开"}
                  </span>
                </div>

                {/* 展开的自定义输入区域 */}
                {showCustomInput && !submittedAnswer && (
                  <form onSubmit={handleCustomSubmit} className="p-3 bg-muted/20 border border-border/60 rounded-xl space-y-2 animate-in fade-in duration-150">
                    <div className="text-[11px] font-medium text-foreground/80">
                      输入你的个性化决策或补充指示：
                    </div>
                    <textarea
                      rows={2}
                      value={customInput}
                      onChange={(e) => setCustomInput(e.target.value)}
                      placeholder="在此输入具体指令或调整方案..."
                      className="w-full resize-none bg-background border border-border/70 rounded-lg p-2.5 text-xs text-foreground placeholder:text-muted-foreground/60 outline-none focus:border-amber-500/50 focus:ring-1 focus:ring-amber-500/20 leading-relaxed select-text"
                      autoFocus
                    />
                    {!parsed.isMultiSelect && (
                      <div className="flex justify-end">
                        <button
                          type="submit"
                          disabled={!customInput.trim()}
                          className="px-3 py-1.5 rounded-lg bg-amber-500 text-white text-xs font-medium flex items-center gap-1 hover:bg-amber-600 active:scale-95 disabled:opacity-40 disabled:pointer-events-none transition-all shadow-xs"
                        >
                          <span>提交意见</span>
                          <Send size={11} />
                        </button>
                      </div>
                    )}
                  </form>
                )}

                {/* 多选模式提交按钮 */}
                {parsed.isMultiSelect && !submittedAnswer && (
                  <div className="pt-2 flex items-center justify-between">
                    <span className="text-[11.5px] text-muted-foreground">
                      已选中 <strong className="text-amber-500 font-bold">{selectedOptions.size}</strong> 项
                    </span>
                    <button
                      type="button"
                      onClick={handleSubmitMulti}
                      disabled={selectedOptions.size === 0 && !customInput.trim()}
                      className="px-4 py-1.5 rounded-xl bg-amber-500 text-white text-xs font-semibold hover:bg-amber-600 active:scale-95 disabled:opacity-40 disabled:pointer-events-none transition-all shadow-xs flex items-center gap-1.5"
                    >
                      <span>确认提交</span>
                      <Send size={12} />
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* 提交成功后的反馈条 */}
            {submittedAnswer && (
              <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center gap-2 animate-in fade-in duration-150">
                <Check size={14} className="shrink-0" />
                <span className="truncate">已提交决策：「{submittedAnswer}」</span>
              </div>
            )}
          </>
        ) : (
          /* 空状态 */
          <div className="flex flex-col items-center justify-center py-16 px-4 text-center space-y-2.5">
            <div className="size-12 rounded-2xl bg-amber-500/10 text-amber-500 flex items-center justify-center mb-1">
              <ShieldCheck size={24} />
            </div>
            <div className="text-sm font-semibold text-foreground">暂无待审批或确认项</div>
            <p className="text-xs text-muted-foreground/80 leading-relaxed max-w-[260px]">
              当 AI 执行敏感操作、高危工具调用或需要向你请示裁决时，此插件将实时挂起并引导你一键决断。
            </p>
          </div>
        )}
      </div>

      {/* 底部极简状态条 */}
      <div className="h-8 px-3.5 border-t border-border/30 bg-muted/10 text-[10.5px] text-muted-foreground/70 flex items-center justify-between shrink-0 select-none">
        <span className="flex items-center gap-1.5">
          <ShieldCheck size={12} className="text-amber-500/80" />
          <span>Eden 安全审批与人机决策通道</span>
        </span>
        <span className="font-mono text-[10px]">
          {isPending ? "等待决断" : parsed.status ? "已裁决" : "就绪"}
        </span>
      </div>
    </div>
  );
};

export const ApprovalSidecar = QuestionStickyCard;
