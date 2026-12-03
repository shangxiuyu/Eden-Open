import React, { useState, useEffect, useCallback } from "react";
import type { SidecarExtensionProps } from "../../../types/extension";
import { treeAPI } from "@/services/api";
import {
  Sparkles,
  Check,
  X,
  FileText,
  Folder,
  ChevronRight,
  ChevronDown,
  ExternalLink,
  Loader2,
  CheckCircle2,
  AlertCircle,
  ShieldCheck,
  BrainCircuit,
  Layers,
  ArrowRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useNavigate } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkBreaks from "remark-breaks";

/**
 * 规范化提炼文本格式：
 * 解决大模型有时将列表项（- 或 1.）、小标题或引用紧贴在上一句末尾导致 Markdown 解析为单行文本的问题
 */
function formatMarkdownContent(text: string): string {
  if (!text) return "";
  let formatted = text;
  // 1. 冒号/分号/句号后面紧跟的列表符号 (- )，自动补全换行
  formatted = formatted.replace(/([：:。；;])\s*-\s+/g, "$1\n- ");
  // 2. 冒号/分号/句号后面紧跟的有序列表符号 (1. 2. 3.)，自动补全换行
  formatted = formatted.replace(/([：:。；;])\s*(\d+\.\s+)/g, "$1\n$2");
  // 3. 句号/感叹号后面紧跟的加粗小标题 (**标题**)，自动独立成段
  formatted = formatted.replace(/([。！!？?])\s+(\*\*[^*]+\*\*)/g, "$1\n\n$2");
  // 4. 引用符号 (> ) 前自动补充换行
  formatted = formatted.replace(/([。！!？?])\s*>\s*/g, "$1\n\n> ");
  // 5. 常见非标准 bullet 符号 (• / ·) 规范化为标准 Markdown 列表符号 (- )
  formatted = formatted.replace(/^[•·]\s*/gm, "- ").replace(/([^\n])\s+[•·]\s+/g, "$1\n- ");
  return formatted;
}

export const TreeSidecar: React.FC<SidecarExtensionProps> = ({
  sessionId,
}) => {
  const navigate = useNavigate();

  // 状态
  const [activeTab, setActiveTab] = useState<"pending" | "vault">("pending");
  const [loadingDistill, setLoadingDistill] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [distillError, setDistillError] = useState<string | null>(null);
  const [distillRun, setDistillRun] = useState<any | null>(null);
  const [processingId, setProcessingId] = useState<string | null>(null);

  // 本地树导航
  const [treeData, setTreeData] = useState<any[]>([]);
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(new Set(["01-我是谁", "03-我正在探索与创造"]));
  const [selectedDocPath, setSelectedDocPath] = useState<string | null>(null);
  const [selectedDocContent, setSelectedDocContent] = useState<string | null>(null);
  const [loadingDoc, setLoadingDoc] = useState(false);

  // 耗时计时器
  useEffect(() => {
    let timer: any = null;
    if (loadingDistill) {
      setElapsedSeconds(0);
      timer = setInterval(() => {
        setElapsedSeconds((prev) => prev + 1);
      }, 1000);
    } else {
      setElapsedSeconds(0);
    }
    return () => {
      if (timer) clearInterval(timer);
    };
  }, [loadingDistill]);

  // 1. 加载本地 Tree 文件树与历史提案
  const fetchTree = useCallback(async () => {
    try {
      const res = await treeAPI.get();
      if (res?.success && res.tree) {
        setTreeData(res.tree);
      }
      // 自动拉取当前会话最近的完整提案详情（listDistillRuns 仅返回摘要，需二次拉取详情）
      const runsRes = await treeAPI.listDistillRuns(10);
      if (runsRes?.success && Array.isArray(runsRes.runs) && runsRes.runs.length > 0) {
        const sessionRun = runsRes.runs.find(
          (r: any) => r.room_id === sessionId && r.status !== "rolled_back"
        );
        if (sessionRun?.id) {
          const detailRes = await treeAPI.getDistillRun(sessionRun.id);
          setDistillRun(detailRes?.success && detailRes.run ? detailRes.run : sessionRun);
        } else {
          setDistillRun(null);
        }
      } else {
        setDistillRun(null);
      }
    } catch (err) {
      console.error("[TreeSidecar] 加载 Tree 失败:", err);
    }
  }, [sessionId]);

  useEffect(() => {
    setSelectedDocPath(null);
    fetchTree();
  }, [fetchTree]);

  const [autoStatus, setAutoStatus] = useState<any>(null);

  const fetchAutoStatus = useCallback(async () => {
    if (!sessionId) return;
    try {
      const res = await treeAPI.getAutoDistillStatus(sessionId);
      if (res?.success) {
        setAutoStatus(res.status || null);
      }
    } catch {
      // ignore
    }
  }, [sessionId]);

  useEffect(() => {
    fetchAutoStatus();
    const timer = setInterval(fetchAutoStatus, 15000);
    return () => clearInterval(timer);
  }, [fetchAutoStatus]);

  // 2. 触发对当前会话的蒸馏提炼
  const triggerDistill = useCallback(async () => {
    if (!sessionId) return;
    setLoadingDistill(true);
    setDistillError(null);

    try {
      const res = await treeAPI.createDistillRun(sessionId, 100);
      if (res?.success && res.run) {
        setDistillRun(res.run);
        setActiveTab("pending");
      } else if (res?.error) {
        setDistillError(res.error);
      }
    } catch (err: any) {
      setDistillError(err?.message || "蒸馏服务请求失败");
    } finally {
      setLoadingDistill(false);
    }
  }, [sessionId]);

  // 取消或重置当前提炼状态
  const handleCancelDistill = () => {
    setLoadingDistill(false);
    setDistillError(null);
  };

  // 监听顶栏刷新事件
  useEffect(() => {
    const handleRefresh = (e: any) => {
      if (e.detail?.extensionId === "eden.builtin.tree") {
        triggerDistill();
      }
    };
    window.addEventListener("eden:extension:refresh", handleRefresh);
    return () => window.removeEventListener("eden:extension:refresh", handleRefresh);
  }, [triggerDistill]);

  // 3. 审阅采纳某一项提案 (Apply)
  const handleApplyCandidate = async (candidateId: string) => {
    if (!distillRun?.id) return;
    setProcessingId(candidateId);
    try {
      const res = await treeAPI.applyDistillRun(distillRun.id, [candidateId]);
      if (res?.success) {
        setDistillRun(res.run);
        fetchTree(); // 刷新本地树
        fetchAutoStatus();
      } else if (res?.error) {
        setDistillError(res.error);
      }
    } catch (err) {
      console.error("[TreeSidecar] 采纳提案失败:", err);
    } finally {
      setProcessingId(null);
    }
  };

  // 4. 拒绝某一项提案 (Reject)
  const handleRejectCandidate = async (candidateId: string) => {
    if (!distillRun?.id) return;
    setProcessingId(candidateId);
    try {
      const res = await treeAPI.rejectDistillCandidates(distillRun.id, [candidateId]);
      if (res?.success) {
        setDistillRun(res.run);
      } else if (res?.error) {
        setDistillError(res.error);
      }
    } catch (err) {
      console.error("[TreeSidecar] 拒绝提案失败:", err);
    } finally {
      setProcessingId(null);
    }
  };

  // 5. 点击查看本地文档
  const handleSelectFile = async (path: string) => {
    setSelectedDocPath(path);
    setLoadingDoc(true);
    try {
      const res = await treeAPI.getFile(path);
      if (res?.success && res.file) {
        const raw = res.file.content || "";
        const stripped = raw.replace(/^---\r?\n[\s\S]*?\r?\n---(?:\r?\n)*/, "");
        setSelectedDocContent(stripped);
        treeAPI.trackRead(path).catch(() => {});
      } else {
        setSelectedDocContent("# 未找到文件内容");
      }
    } catch (err) {
      setSelectedDocContent("# 加载文件失败");
    } finally {
      setLoadingDoc(false);
    }
  };

  const toggleFolder = (folderPath: string) => {
    setExpandedFolders((prev) => {
      const next = new Set(prev);
      if (next.has(folderPath)) {
        next.delete(folderPath);
      } else {
        next.add(folderPath);
      }
      return next;
    });
  };

  // 待审阅项列表过滤（优先按 page_patches 页面补丁审阅，兼容旧版 operations）
  const hasPagePatches =
    Array.isArray(distillRun?.page_patches) && distillRun.page_patches.length > 0;
  const rawReviewItems = hasPagePatches
    ? distillRun.page_patches
    : distillRun?.operations || [];
  const pendingOperations = rawReviewItems.filter((item: any) => item.state === "pending");
  const appliedOperations = rawReviewItems.filter((item: any) => item.state === "applied");

  const getKindBadge = (kind?: string) => {
    switch (kind) {
      case "decision":
        return { label: "💎 核心决议", class: "bg-blue-500/15 text-blue-400 border-blue-500/30" };
      case "profile_preference":
        return { label: "👤 个人偏好", class: "bg-purple-500/15 text-purple-400 border-purple-500/30" };
      case "concept":
      case "entity":
        return { label: "📚 概念实体", class: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30" };
      case "goal":
      case "task":
        return { label: "🎯 任务目标", class: "bg-amber-500/15 text-amber-400 border-amber-500/30" };
      default:
        return { label: "📝 知识沉淀", class: "bg-zinc-500/15 text-zinc-400 border-zinc-500/30" };
    }
  };

  // 递归渲染树节点（支持任意多层级子文件夹展开/折叠与文档阅读）
  const renderTreeNode = (node: any, depth: number = 0) => {
    const isFolder = node.type === "folder";
    const isExpanded = expandedFolders.has(node.path);
    const isSelected = selectedDocPath === node.path;
    const isTopLevel = depth === 0;

    return (
      <div key={node.path} className="space-y-0.5">
        <div
          onClick={() => {
            if (isFolder) {
              toggleFolder(node.path);
            } else {
              handleSelectFile(node.path);
            }
          }}
          className={cn(
            "flex items-center justify-between px-2 py-1.5 rounded-lg cursor-pointer transition-colors text-[11.5px] group select-none",
            isSelected
              ? "bg-primary/15 text-primary font-medium border border-primary/30"
              : "hover:bg-accent/60 text-foreground"
          )}
        >
          <div className="flex items-center gap-1.5 min-w-0 flex-1">
            {isFolder ? (
              <>
                <span className="text-muted-foreground group-hover:text-foreground transition-transform shrink-0">
                  {isExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                </span>
                <Folder
                  size={13}
                  className={cn(
                    "shrink-0 transition-colors",
                    isTopLevel ? "text-primary/80" : "text-amber-400"
                  )}
                />
              </>
            ) : (
              <>
                <span className="w-3 shrink-0" />
                <FileText size={12} className="text-muted-foreground shrink-0" />
              </>
            )}
            <span
              className={cn(
                "truncate",
                isTopLevel && isFolder ? "font-semibold text-foreground" : "font-normal"
              )}
            >
              {node.name}
            </span>
          </div>
        </div>

        {/* 文件夹展开时的子节点（多层级递归渲染） */}
        {isFolder && isExpanded && (
          <div className="pl-3.5 space-y-0.5 border-l border-border/40 ml-2.5">
            {!node.children || node.children.length === 0 ? (
              <div className="text-[10px] text-muted-foreground/60 py-1 pl-2">
                (空文件夹)
              </div>
            ) : (
              node.children.map((child: any) => renderTreeNode(child, depth + 1))
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="flex flex-col h-full bg-premium-bg-main text-premium-text-primary text-xs select-none">
      {/* 顶部二级导航：待审阅提案 vs 维基知识树 */}
      <div className="p-2.5 border-b border-premium-border/40 bg-premium-bg-secondary/40 flex items-center justify-between shrink-0">
        <div className="flex items-center gap-1 bg-premium-bg-secondary p-0.5 rounded-lg border border-premium-border/50">
          <button
            onClick={() => {
              setActiveTab("pending");
              setSelectedDocPath(null);
            }}
            className={cn(
              "px-2.5 py-1 rounded-md text-[11px] font-medium transition-all flex items-center gap-1.5",
              activeTab === "pending"
                ? "bg-primary text-primary-foreground shadow-xs font-semibold"
                : "text-premium-text-secondary hover:text-premium-text-primary"
            )}
          >
            <Sparkles size={12} />
            <span>待审提案</span>
            {pendingOperations.length > 0 && (
              <span className="size-4 rounded-full bg-amber-500/20 text-amber-400 border border-amber-500/40 text-[9px] font-bold flex items-center justify-center">
                {pendingOperations.length}
              </span>
            )}
          </button>
          <button
            onClick={() => {
              setActiveTab("vault");
              setSelectedDocPath(null);
            }}
            className={cn(
              "px-2.5 py-1 rounded-md text-[11px] font-medium transition-all flex items-center gap-1.5",
              activeTab === "vault"
                ? "bg-primary text-primary-foreground shadow-xs font-semibold"
                : "text-premium-text-secondary hover:text-premium-text-primary"
            )}
          >
            <Layers size={12} />
            <span>我的维基树</span>
          </button>
        </div>

        {/* 自动状态指示 */}
        <div className="flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 text-[10px] font-medium">
          <span className="size-1.5 rounded-full bg-emerald-500 animate-pulse" />
          <span>Adam 自动归档中</span>
        </div>
      </div>

      {/* 主工作区 */}
      <div className="flex-1 overflow-y-auto p-3 nice-scrollbar">
        {/* 自动静默沉淀状态小提示 */}
        {autoStatus?.last_summary && (
          <div className="mb-2.5 px-2.5 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/25 flex items-center justify-between gap-2 text-[11px] text-emerald-600 dark:text-emerald-400">
            <span className="flex items-center gap-1.5 truncate font-medium">
              <span className="size-1.5 rounded-full bg-emerald-500 shrink-0" />
              <span className="truncate">{autoStatus.last_summary}</span>
            </span>
            <span className="text-[10px] opacity-75 shrink-0">已自动归档</span>
          </div>
        )}

        {/* ===================== TAB 1: 待审阅提案 ===================== */}
        {activeTab === "pending" && (
          <div className="space-y-3">
            {/* 状态总览/空状态卡片 */}
            {!loadingDistill && pendingOperations.length === 0 && appliedOperations.length === 0 && (
              <div className="p-5 rounded-2xl border border-dashed border-premium-border/80 text-center space-y-3 bg-premium-bg-secondary/30 my-2">
                <div className="w-10 h-10 rounded-full bg-primary/10 text-primary flex items-center justify-center mx-auto">
                  <BrainCircuit className="size-5" />
                </div>
                <div className="space-y-1">
                  <div className="font-semibold text-xs text-foreground">
                    {distillRun ? "暂无新的维基提案" : "Tree 个人知识树由 Adam 自动护航"}
                  </div>
                  <p className="text-[11px] text-muted-foreground leading-relaxed px-2">
                    对话新增 4 条以上内容并安静一段空闲时间后，Adam 将自动增量提炼关键信息，先阅读已有维基页面再合并更新，杜绝重复写入。
                  </p>
                </div>
                <div className="pt-1 flex items-center justify-center gap-2">
                  <button
                    onClick={() => setActiveTab("vault")}
                    className="flex items-center gap-1 px-3 py-1.5 rounded-lg bg-primary text-primary-foreground text-xs font-medium hover:opacity-90 transition-opacity shadow-xs"
                  >
                    <Layers size={12} />
                    <span>浏览我的维基树</span>
                  </button>
                </div>
              </div>
            )}

            {/* 蒸馏进度展示卡片 */}
            {loadingDistill && (
              <div className="p-4 rounded-xl border border-primary/25 bg-primary/5 flex flex-col items-center justify-center text-center space-y-2.5 animate-in fade-in">
                <div className="relative flex items-center justify-center">
                  <Loader2 className="size-8 text-primary animate-spin" />
                  <span className="absolute inset-0 flex items-center justify-center text-[10px] font-bold text-primary font-mono">
                    {elapsedSeconds}s
                  </span>
                </div>

                <div className="space-y-1">
                  <div className="text-xs font-semibold text-foreground">
                    {elapsedSeconds < 8
                      ? "正在通读现有 Tree 知识树目录..."
                      : elapsedSeconds < 20
                      ? "正在对比并提炼会话新增事实..."
                      : "正在编排增量更新页面补丁..."}
                  </div>
                  <p className="text-[11px] text-muted-foreground leading-relaxed max-w-[240px]">
                    Adam 正在阅读现有维基并生成可回溯的页面增量补丁
                  </p>
                </div>

                <button
                  onClick={handleCancelDistill}
                  className="mt-2 text-[11px] px-3 py-1 rounded-full bg-premium-bg-hover hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
                >
                  取消等待
                </button>
              </div>
            )}

            {distillError && (
              <div className="p-3 rounded-xl bg-destructive/10 border border-destructive/20 text-destructive text-[11px] flex items-center gap-2">
                <AlertCircle size={14} className="shrink-0" />
                <span>{distillError}</span>
              </div>
            )}

            {/* 待审阅提案卡片列表 */}
            {pendingOperations.length > 0 && (
              <div className="space-y-2.5">
                <div className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wider flex items-center justify-between">
                  <span>待确认的维基更新提案 ({pendingOperations.length})</span>
                </div>

                {pendingOperations.map((op: any) => {
                  const kind = op.page_type || op.context_kind || op.atomic_items?.[0]?.context_kind;
                  const badge = getKindBadge(kind);
                  const isProcessing = processingId === op.id;
                  const previewMarkdown = op.draft_markdown || op.content || op.summary || "";
                  const firstQuote = op.evidence_refs?.[0]?.quote || op.evidence?.[0]?.quote;
                  const displayTitle = op.page_title || op.title || op.summary || "未命名提炼项";

                  return (
                    <div
                      key={op.id}
                      className="p-3 rounded-xl border border-premium-border/70 bg-premium-bg-secondary/50 hover:border-primary/40 transition-all space-y-2 shadow-xs"
                    >
                      {/* 标题行与徽标 */}
                      <div className="flex items-start justify-between gap-2">
                        <div className="space-y-0.5 min-w-0">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className={cn("text-[10px] px-1.5 py-0.2 rounded border font-medium", badge.class)}>
                              {badge.label}
                            </span>
                            <span className="font-semibold text-xs text-foreground truncate">
                              {displayTitle}
                            </span>
                            {Array.isArray(op.atomic_items) && op.atomic_items.length > 1 && (
                              <span className="text-[10px] text-muted-foreground">
                                ({op.atomic_items.length} 项合并)
                              </span>
                            )}
                          </div>
                          <div className="text-[10.5px] text-muted-foreground flex items-center gap-1">
                            <span>拟写入：</span>
                            <span className="font-mono text-[10px] text-foreground/80 truncate max-w-[200px]">
                              {op.target_path || "02-我知道什么/知识概览.md"}
                            </span>
                          </div>
                        </div>
                      </div>

                      {/* 提炼正文内容 */}
                      <div className="text-[11.5px] text-foreground/90 bg-background/50 p-2.5 rounded-lg border border-border/40 leading-relaxed select-text overflow-hidden">
                        <div className="prose prose-xs max-w-none break-words
                          prose-p:my-1 prose-p:leading-relaxed prose-p:text-[11.5px]
                          prose-headings:text-xs prose-headings:font-bold prose-headings:my-1.5 prose-headings:text-foreground
                          prose-ul:my-1 prose-ul:ps-3.5 prose-ul:list-disc
                          prose-ol:my-1 prose-ol:ps-3.5 prose-ol:list-decimal
                          prose-li:my-0.5 prose-li:leading-relaxed prose-li:text-[11.5px]
                          prose-strong:text-foreground prose-strong:font-semibold
                          prose-blockquote:my-1.5 prose-blockquote:border-l-2 prose-blockquote:border-primary/60 prose-blockquote:bg-muted/20 prose-blockquote:px-2 prose-blockquote:py-1 prose-blockquote:rounded-r prose-blockquote:text-muted-foreground prose-blockquote:not-italic
                          prose-code:text-[10px] prose-code:bg-muted prose-code:px-1 prose-code:py-0.2 prose-code:rounded prose-code:font-mono
                          [--tw-prose-body:var(--color-foreground)]
                          [--tw-prose-headings:var(--color-foreground)]
                          [--tw-prose-bold:var(--color-foreground)]
                          [--tw-prose-code:var(--color-foreground)]
                          [--tw-prose-links:var(--color-primary)]
                          [--tw-prose-quotes:var(--color-muted-foreground)]
                          [--tw-prose-bullets:var(--color-primary)]
                          [--tw-prose-counters:var(--color-primary)]
                        ">
                          <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                            {formatMarkdownContent(previewMarkdown)}
                          </ReactMarkdown>
                        </div>
                      </div>

                      {/* 证据来源引用 */}
                      {firstQuote && (
                        <div className="text-[10px] text-muted-foreground flex items-start gap-1 bg-muted/30 px-2 py-1 rounded">
                          <ShieldCheck size={11} className="shrink-0 text-emerald-400 mt-0.5" />
                          <span className="truncate">证据原文："{firstQuote}"</span>
                        </div>
                      )}

                      {/* 操作按钮组 */}
                      <div className="flex items-center justify-end gap-1.5 pt-1 border-t border-border/30">
                        <button
                          onClick={() => handleRejectCandidate(op.id)}
                          disabled={isProcessing}
                          className="px-2 py-1 rounded-md hover:bg-destructive/10 text-muted-foreground hover:text-destructive text-[10.5px] transition-colors flex items-center gap-1"
                        >
                          <X size={11} /> 丢弃
                        </button>
                        <button
                          onClick={() => handleApplyCandidate(op.id)}
                          disabled={isProcessing}
                          className="px-2.5 py-1 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-[10.5px] transition-all flex items-center gap-1 shadow-xs"
                        >
                          {isProcessing ? (
                            <Loader2 size={11} className="animate-spin" />
                          ) : (
                            <Check size={11} />
                          )}
                          <span>批准写入</span>
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* 已采纳记录 */}
            {appliedOperations.length > 0 && (
              <div className="pt-2 border-t border-border/40 space-y-2">
                <div className="text-[11px] font-semibold text-muted-foreground flex items-center gap-1">
                  <CheckCircle2 size={12} className="text-emerald-400" />
                  <span>本次已写入维基 ({appliedOperations.length})</span>
                </div>
                <div className="space-y-1.5">
                  {appliedOperations.map((op: any) => (
                    <div
                      key={op.id}
                      className="p-2 rounded-lg bg-emerald-500/5 border border-emerald-500/20 text-[11px] flex items-center justify-between text-muted-foreground"
                    >
                      <span className="truncate pr-2">{op.page_title || op.title || op.summary}</span>
                      <span className="text-[10px] text-emerald-400 shrink-0 font-medium">已入库</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* ===================== TAB 2: 我的维基树 ===================== */}
        {activeTab === "vault" && (
          <div className="space-y-3">
            {selectedDocPath ? (
              /* 单篇文档内嵌阅读视图 */
              <div className="space-y-2.5">
                <div className="flex items-center justify-between pb-2 border-b border-border">
                  <button
                    onClick={() => setSelectedDocPath(null)}
                    className="flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
                  >
                    <ChevronRight size={12} className="rotate-180" /> 返回目录
                  </button>
                  <span className="font-mono text-[10px] text-muted-foreground truncate max-w-[200px]">
                    {selectedDocPath}
                  </span>
                </div>

                {loadingDoc ? (
                  <div className="p-8 flex justify-center">
                    <Loader2 className="size-5 animate-spin text-primary" />
                  </div>
                ) : (
                  <div className="prose prose-sm dark:prose-invert max-w-none text-xs leading-relaxed p-2 rounded-lg bg-card/60 border border-border/50">
                    <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]}>
                      {selectedDocContent || ""}
                    </ReactMarkdown>
                  </div>
                )}
              </div>
            ) : (
              /* 树状目录视图 */
              <div className="space-y-2">
                <div className="text-[11px] font-semibold text-muted-foreground flex items-center justify-between">
                  <span>本地 Markdown 知识树</span>
                  <button
                    onClick={() => navigate("/tree")}
                    className="text-[10.5px] text-primary hover:underline flex items-center gap-0.5"
                  >
                    <span>全屏打开</span>
                    <ExternalLink size={10} />
                  </button>
                </div>

                <div className="p-2 rounded-xl border border-border/50 bg-card/40 space-y-1">
                  {treeData.map((node: any) => renderTreeNode(node, 0))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 底部直达完整 Tree 页面 */}
      <div className="p-2.5 border-t border-premium-border/40 bg-premium-bg-secondary/30 flex items-center justify-between shrink-0">
        <span className="text-[10px] text-muted-foreground">本地优先 · Markdown Wiki 资产</span>
        <button
          onClick={() => navigate("/tree")}
          className="text-[10.5px] font-medium text-primary hover:text-primary/80 flex items-center gap-1 transition-colors"
        >
          <span>进入 Tree 知识库</span>
          <ArrowRight size={11} />
        </button>
      </div>
    </div>
  );
};
