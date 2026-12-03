import React, { useState, useEffect, useCallback, useMemo } from "react";
import {
  AlertCircle,
  Boxes,
  Brain,
  Calendar,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Cpu,
  Download,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Globe2,
  Languages,
  LayoutTemplate,
  ListTree,
  Loader2,
  Lock,
  Mic,
  PackageOpen,
  Palette,
  PanelsTopLeft,
  PlugZap,
  Presentation,
  Puzzle,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { piPluginsAPI, type PiPlugin } from "~/services/api/piPlugins";

interface PiPluginWorkspaceProps {
  onClose: () => void;
}

interface ProgressModalState {
  plugin: PiPlugin;
  action: "install" | "remove";
  phase: "running" | "success" | "error";
  percent: number;
  currentStepIndex: number;
  message: string;
  errorMessage?: string;
}

type CategoryFilter = "all" | "installed" | string;

const CATEGORY_META: Record<string, { label: string; icon: typeof Boxes }> = {
  "MCP 集成": { label: "MCP 扩展", icon: PlugZap },
  工作流: { label: "工作流协同", icon: ListTree },
  联网检索: { label: "联网与检索", icon: Globe2 },
  代码质量: { label: "代码与质量", icon: Cpu },
  办公协同: { label: "办公与文档", icon: FileText },
  创意多媒体: { label: "创意与设计", icon: Palette },
  前端与UI: { label: "前端与UI", icon: LayoutTemplate },
  生活效率: { label: "生活与效率", icon: Calendar },
  记忆: { label: "长期记忆", icon: Brain },
  安全: { label: "安全治理", icon: ShieldCheck },
};

const PLUGIN_TAGS: Record<string, string[]> = {
  "mcp-adapter": ["MCP协议", "工具按需发现", "生态互联"],
  subagents: ["多Agent协作", "任务委派", "并发执行"],
  "web-access": ["网页搜索", "内容提取", "实时资讯"],
  feynman: ["学术研究", "论文研读", "alphaXiv", "课题研判"],
  "background-tasks": ["后台并发", "长任务管理", "异步调度"],
  "billion-context": ["Token压缩", "超长会话", "成本降低"],
  lens: ["LSP诊断", "Lint反馈", "类型检查"],
  bigpowers: ["工程规范", "CleanCode", "架构设计"],
  "context-mode": ["场景隔离", "模式切换", "Prompt增强"],
  simplify: ["代码审查", "Git Diff分析", "精简优化"],
  "permission-system": ["安全审批", "策略网关", "沙箱防护"],
  "confluence-cli": ["Confluence", "企业Wiki", "文档同步"],
  betterwright: ["Playwright", "无头浏览器", "自动化测试"],
  "search-pro": ["学术研究", "多源聚合", "AI简报"],
  "pdf-reader": ["PDF研读", "长文精读", "OCR识别"],
  "excel-toolkit": ["Excel处理", "数据透视", "公式生成"],
  "mermaid-charts": ["流程图", "架构图", "时序图"],
  "feishu-office": ["飞书表格", "消息提醒", "云文档同步"],
  "ui-preview": ["组件沙箱", "实时热重载", "网页原型"],
  "notion-sync": ["Notion笔记", "任务看板", "知识沉淀"],
  "slide-deck": ["智演PPT", "大纲转幻灯片", "全屏演讲"],
  "image-gen": ["AI生图", "海报设计", "概念草图"],
  "hermes-memory": ["持久记忆", "SQLite检索", "隐私脱敏"],
  "figma-to-code": ["Figma还原", "设计稿转代码", "响应式"],
  "audio-transcribe": ["语音速记", "会议纪要", "录音转写"],
  "translator-pro": ["100+语种", "母语级润色", "专业术语"],
  "shadcn-catalog": ["Shadcn组件", "Radix原子", "动效模板"],
  "weather-travel": ["全球天气", "空气质量", "出行指南"],
  "echarts-dashboard": ["ECharts图表", "大屏看板", "Canvas可视化"],
  "git-workflow": ["分支管理", "PR审查", "Git协同"],
  "json-inspector": ["JSON格式化", "Schema校验", "数据比对"],
  "database-studio": ["SQL执行", "结构洞察", "数据调试"],
  "docker-runner": ["容器管理", "Compose编排", "镜像构建"],
  "api-tester": ["HTTP调试", "接口测试", "Mock联调"],
  "markdown-flow": ["排版优化", "多格式导出", "语法增强"],
  "prompt-studio": ["提示词工程", "评估对比", "模板微调"],
  "calendar-tasks": ["日程待办", "智能提醒", "时间管理"],
};

function getPluginIcon(category: string): typeof Boxes {
  return CATEGORY_META[category]?.icon || Puzzle;
}

function FilterPill({
  label,
  icon: Icon,
  count,
  active,
  onClick,
  highlight,
}: {
  label: string;
  icon?: typeof Boxes;
  count?: number;
  active: boolean;
  onClick: () => void;
  highlight?: "installed" | "official";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-all cursor-pointer select-none ${
        active
          ? "bg-primary text-primary-foreground shadow-xs font-semibold"
          : highlight === "installed"
          ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/20"
          : "bg-muted/60 text-muted-foreground hover:bg-muted hover:text-foreground"
      }`}
    >
      {Icon && <Icon className="h-3.5 w-3.5" />}
      <span>{label}</span>
      {typeof count === "number" && (
        <span
          className={`rounded-full px-1.5 py-0.2 text-[10px] leading-tight ${
            active
              ? "bg-primary-foreground/20 text-primary-foreground font-bold"
              : "bg-background/80 text-muted-foreground"
          }`}
        >
          {count}
        </span>
      )}
    </button>
  );
}

export function PiPluginWorkspace({ onClose }: PiPluginWorkspaceProps) {
  const [plugins, setPlugins] = useState<PiPlugin[]>([]);
  const [piVersion, setPiVersion] = useState("-");
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<PiPlugin | null>(null);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [detailPlugin, setDetailPlugin] = useState<PiPlugin | null>(null);
  const [progressModal, setProgressModal] = useState<ProgressModalState | null>(null);

  // 搜索与过滤状态
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedFilter, setSelectedFilter] = useState<CategoryFilter>("all");

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const catalog = await piPluginsAPI.list();
      setPlugins(catalog.packages);
      setPiVersion(catalog.piVersion);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "无法加载 Pi 插件目录");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (progressModal) {
        if (progressModal.phase !== "running") {
          setProgressModal(null);
        }
        return;
      }
      if (confirmingReset) setConfirmingReset(false);
      else if (confirming) setConfirming(null);
      else if (detailPlugin) setDetailPlugin(null);
      else onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [confirming, confirmingReset, detailPlugin, progressModal, onClose]);

  const executeReset = async () => {
    setConfirmingReset(false);
    setBusyId("reset-all");
    setError(null);
    setNotice(null);
    try {
      const catalog = await piPluginsAPI.reset();
      setPlugins(catalog.packages);
      setPiVersion(catalog.piVersion);
      setNotice(catalog.message || "已成功重置所有插件并恢复纯净状态。");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "重置 Pi 插件失败");
    } finally {
      setBusyId(null);
    }
  };

  const executeAction = async (plugin: PiPlugin) => {
    const isInstalling = !plugin.installed;
    setConfirming(null);
    setBusyId(plugin.id);
    setError(null);
    setNotice(null);

    // 开启当前页安装/卸载进度弹窗
    setProgressModal({
      plugin,
      action: isInstalling ? "install" : "remove",
      phase: "running",
      percent: 18,
      currentStepIndex: 0,
      message: isInstalling
        ? "正在解析扩展包元数据与系统环境..."
        : "正在解绑扩展功能与运行时链路...",
    });

    // 动态步进模拟推进
    const steps = isInstalling
      ? [
          { percent: 38, step: 1, message: "正在从官方源下载 Pi 扩展与依赖资源..." },
          { percent: 68, step: 2, message: "正在执行沙箱安全隔离自检与 Jiti 预编译..." },
          { percent: 88, step: 3, message: "正在注入运行时环境并挂载扩展接口..." },
        ]
      : [
          { percent: 45, step: 1, message: "正在清理本地扩展缓存与模块文件..." },
          { percent: 82, step: 2, message: "正在恢复运行时基线至纯净状态..." },
        ];

    let stepIdx = 0;
    const intervalTimer = window.setInterval(() => {
      if (stepIdx < steps.length) {
        const next = steps[stepIdx];
        setProgressModal((prev) =>
          prev && prev.phase === "running"
            ? {
                ...prev,
                percent: next.percent,
                currentStepIndex: next.step,
                message: next.message,
              }
            : prev
        );
        stepIdx++;
      }
    }, 450);

    try {
      const catalog = isInstalling
        ? await piPluginsAPI.install(plugin.id)
        : await piPluginsAPI.remove(plugin.id);

      window.clearInterval(intervalTimer);

      setProgressModal({
        plugin,
        action: isInstalling ? "install" : "remove",
        phase: "success",
        percent: 100,
        currentStepIndex: isInstalling ? 4 : 3,
        message: isInstalling
          ? `插件 ${plugin.name} 安装成功！`
          : `插件 ${plugin.name} 已成功卸载。`,
      });

      setPlugins(catalog.packages);
      setPiVersion(catalog.piVersion);
      setNotice(
        catalog.message ||
          (isInstalling
            ? `插件 ${plugin.name} 已装载并生效。`
            : `插件 ${plugin.name} 已卸载。`)
      );

      if (detailPlugin && detailPlugin.id === plugin.id) {
        setDetailPlugin({ ...detailPlugin, installed: isInstalling });
      }
    } catch (requestError) {
      window.clearInterval(intervalTimer);
      const errMsg = requestError instanceof Error ? requestError.message : "Pi 插件操作失败";
      setProgressModal({
        plugin,
        action: isInstalling ? "install" : "remove",
        phase: "error",
        percent: 65,
        currentStepIndex: stepIdx,
        message: isInstalling ? "安装失败" : "卸载失败",
        errorMessage: errMsg,
      });
      setError(errMsg);
    } finally {
      setBusyId(null);
    }
  };

  // 提取分类列表
  const categories = useMemo(() => {
    const set = new Set<string>();
    plugins.forEach((p) => {
      if (p.category) set.add(p.category);
    });
    return Array.from(set);
  }, [plugins]);

  const installedCount = useMemo(() => plugins.filter((p) => p.installed).length, [plugins]);

  // 过滤后的插件列表
  const filteredPlugins = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return plugins.filter((plugin) => {
      if (selectedFilter === "installed" && !plugin.installed) return false;
      if (selectedFilter !== "all" && selectedFilter !== "installed" && plugin.category !== selectedFilter) {
        return false;
      }
      if (!q) return true;
      const tags = PLUGIN_TAGS[plugin.id] || [];
      return (
        plugin.name.toLowerCase().includes(q) ||
        plugin.summary.toLowerCase().includes(q) ||
        plugin.id.toLowerCase().includes(q) ||
        plugin.source.toLowerCase().includes(q) ||
        tags.some((t) => t.toLowerCase().includes(q))
      );
    });
  }, [plugins, searchQuery, selectedFilter]);

  return (
    <div
      className="fixed inset-0 z-[150] flex items-center justify-center p-4 sm:p-6 bg-black/50 backdrop-blur-sm animate-in fade-in duration-150"
      onClick={(e) => {
        if (e.target === e.currentTarget && !progressModal) {
          onClose();
        }
      }}
      role="dialog"
      aria-modal="true"
      aria-label="Pi 插件治理中心"
    >
      {/* 弹窗主体 */}
      <div
        className="flex max-h-[85vh] w-[95vw] max-w-5xl h-[740px] flex-col rounded-xl border border-border bg-popover text-popover-foreground shadow-[0_24px_60px_-28px_rgba(0,0,0,0.45)] overflow-hidden animate-in zoom-in-95 duration-150"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 顶部 Header */}
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-border px-5 gap-3 bg-muted/20">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-foreground">
              <PackageOpen className="h-4 w-4" />
            </div>
            <div className="flex items-center gap-2 min-w-0">
              <h3 className="truncate text-base font-medium text-foreground">
                Pi 插件中心
              </h3>
              <Badge
                variant="outline"
                className="text-[11px] h-5 px-2 bg-primary/10 text-primary border-primary/20 font-medium"
              >
                <Sparkles className="mr-1 h-3 w-3" />
                Pi {piVersion} 运行时
              </Badge>
              <Badge
                variant="outline"
                className="text-[10px] h-5 px-2 bg-muted text-muted-foreground border-border"
              >
                已装载 {installedCount}/{plugins.length} 扩展
              </Badge>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {/* 访问 Pi 官方插件市场 */}
            <a
              href="https://pi.dev/packages"
              target="_blank"
              rel="noreferrer"
              title="访问 Pi 官方扩展生态市场 (pi.dev/packages)"
              className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border/80 bg-background/80 px-2.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground hover:border-foreground/30 transition-all cursor-pointer select-none"
            >
              <Globe2 className="h-3.5 w-3.5 text-primary" />
              <span>官方市场</span>
              <ExternalLink className="h-3 w-3 text-muted-foreground/60" />
            </a>

            {/* 顶格搜索框 */}
            <div className="relative flex items-center w-44 sm:w-56">
              <Search className="absolute left-2.5 h-3.5 w-3.5 text-muted-foreground pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="搜索 Pi 扩展、工具或标签..."
                className="h-8 w-full rounded-md border border-border bg-background pl-8 pr-7 text-xs text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary/30 transition-all"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery("")}
                  className="absolute right-2 text-muted-foreground hover:text-foreground cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              )}
            </div>

            {/* 故障自愈/重置按钮 */}
            <button
              type="button"
              onClick={() => setConfirmingReset(true)}
              disabled={loading || busyId !== null}
              title="当插件异常时，一键恢复默认纯净状态"
              className="inline-flex h-8 items-center gap-1 rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 text-xs font-medium text-amber-600 dark:text-amber-400 hover:bg-amber-500/20 disabled:opacity-50 transition-colors cursor-pointer"
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>自愈修复</span>
            </button>

            {/* 刷新按钮 */}
            <button
              type="button"
              onClick={() => void refresh()}
              disabled={loading || busyId !== null}
              title="刷新插件状态"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50 transition-colors cursor-pointer"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>

            {/* 关闭按钮 */}
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭"
              title="关闭 (Esc)"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* 快捷过滤胶囊栏 */}
        <div className="flex shrink-0 items-center gap-1.5 border-b border-border bg-muted/10 px-5 py-2 overflow-x-auto nice-scrollbar">
          <FilterPill
            label="全部插件"
            icon={Boxes}
            count={plugins.length}
            active={selectedFilter === "all"}
            onClick={() => setSelectedFilter("all")}
          />
          <FilterPill
            label="已启用"
            icon={Check}
            count={installedCount}
            active={selectedFilter === "installed"}
            onClick={() => setSelectedFilter("installed")}
            highlight="installed"
          />

          <div className="mx-1 h-3.5 w-px bg-border shrink-0" />

          {categories.map((cat) => {
            const meta = CATEGORY_META[cat] || { label: cat, icon: Puzzle };
            const Icon = meta.icon;
            const count = plugins.filter((p) => p.category === cat).length;
            return (
              <FilterPill
                key={cat}
                label={meta.label}
                icon={Icon}
                count={count}
                active={selectedFilter === cat}
                onClick={() => setSelectedFilter(selectedFilter === cat ? "all" : cat)}
              />
            );
          })}
        </div>

        {/* 主体插件平铺流 (3 列网格卡片) */}
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4 nice-scrollbar">
          {loading ? (
            <div className="flex h-60 flex-col items-center justify-center gap-2.5 text-xs text-muted-foreground">
              <Loader2 className="h-6 w-6 animate-spin text-primary" />
              <span>正在加载 Pi 插件市场...</span>
            </div>
          ) : (
            <>
              {error && (
                <div className="mb-3 flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-xs leading-5 text-destructive">
                  <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{error}</span>
                </div>
              )}
              {notice && (
                <div className="mb-3 flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs leading-5 text-emerald-600 dark:text-emerald-400">
                  <Check className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{notice}</span>
                </div>
              )}

              {filteredPlugins.length === 0 ? (
                <div className="flex h-44 flex-col items-center justify-center gap-2 text-xs text-muted-foreground">
                  <Boxes className="h-6 w-6 text-muted-foreground/40" />
                  <span>没有找到匹配的 Pi 插件</span>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                      <Sparkles className="h-3.5 w-3.5 text-primary" />
                      <span>精选官方与生态扩展 ({filteredPlugins.length})</span>
                      <span className="text-[10px] font-normal text-muted-foreground ml-1">
                        (原生免编译 · 基于 Jiti 引擎热插拔)
                      </span>
                    </div>
                    <div className="flex items-center gap-2.5 text-[11px] text-muted-foreground">
                      <span>已集成自检探针与安全降级保护</span>
                      <span>·</span>
                      <a
                        href="https://pi.dev/packages"
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-primary hover:underline font-medium"
                      >
                        <span>浏览 Pi 官方全量市场</span>
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
                    {filteredPlugins.map((plugin) => {
                      const Icon = getPluginIcon(plugin.category);
                      const isBusy = busyId === plugin.id;
                      const tags = PLUGIN_TAGS[plugin.id] || [];

                      return (
                        <div
                          key={plugin.id}
                          onClick={() => setDetailPlugin(plugin)}
                          className="group relative flex min-h-[185px] flex-col justify-between rounded-lg border border-border bg-card p-3.5 transition-all duration-200 hover:border-foreground/30 hover:shadow-xs cursor-pointer"
                        >
                          <div>
                            {/* 头部与标签 */}
                            <div className="flex items-start justify-between gap-2">
                              <div className="flex items-start gap-2.5 min-w-0">
                                <div className="flex h-8.5 w-8.5 shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-muted-foreground transition-colors group-hover:text-foreground">
                                  <Icon className="h-4 w-4" />
                                </div>
                                <div className="min-w-0 pt-0.5">
                                  <h4 className="truncate text-sm font-medium text-foreground">
                                    {plugin.name}
                                  </h4>
                                  <div className="mt-0.5 flex items-center gap-1.5 text-[10px] text-muted-foreground truncate">
                                    <span className="font-medium text-foreground/85 shrink-0">
                                      {plugin.category}
                                    </span>
                                    <span>·</span>
                                    <span className="truncate">{plugin.source}</span>
                                  </div>
                                </div>
                              </div>

                              {/* 官方标签 + 启用状态 + 下载量 */}
                              <div className="flex flex-col items-end gap-1 shrink-0">
                                {plugin.installed ? (
                                  <Badge className="h-4.5 border-none px-1.5 text-[10px] bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-medium">
                                    <Check className="mr-0.5 h-2.5 w-2.5" />
                                    已装载
                                  </Badge>
                                ) : !plugin.compatible ? (
                                  <Badge className="h-4.5 border-none px-1.5 text-[10px] bg-amber-500/10 text-amber-600 dark:text-amber-400 font-medium">
                                    版本不符
                                  </Badge>
                                ) : (
                                  <Badge className="h-4.5 border-none px-1.5 text-[10px] bg-primary/10 text-primary font-medium">
                                    可用
                                  </Badge>
                                )}
                                {plugin.downloads && (
                                  <span className="text-[10px] font-mono text-muted-foreground/80 flex items-center gap-0.5">
                                    <Download className="h-2.5 w-2.5 text-muted-foreground/60" />
                                    {plugin.downloads}
                                  </span>
                                )}
                              </div>
                            </div>

                            {/* 描述 */}
                            <p className="mt-2 text-xs leading-4.5 text-muted-foreground line-clamp-2">
                              {plugin.summary}
                            </p>

                            {/* 功能关键词胶囊 */}
                            {tags.length > 0 && (
                              <div className="mt-2.5 flex flex-wrap items-center gap-1">
                                {tags.map((tag) => (
                                  <span
                                    key={tag}
                                    className="rounded border border-border/70 bg-muted/40 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                                  >
                                    {tag}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>

                          {/* 底栏 */}
                          <div className="mt-3 flex items-center justify-between gap-2 border-t border-border/70 pt-2.5">
                            <span className="flex items-center gap-0.5 text-[11px] text-muted-foreground group-hover:text-primary transition-colors">
                              <span>查看权限详情</span>
                              <ChevronRight className="h-3 w-3 transition-transform group-hover:translate-x-0.5" />
                            </span>

                            <div
                              className="flex items-center gap-1.5 shrink-0"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <button
                                type="button"
                                disabled={isBusy || (!plugin.installed && !plugin.compatible)}
                                onClick={() => setConfirming(plugin)}
                                className={`inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 ${
                                  plugin.installed
                                    ? "border border-destructive/30 bg-destructive/10 text-destructive hover:bg-destructive/20"
                                    : "bg-primary text-primary-foreground hover:bg-primary/90 shadow-xs"
                                }`}
                              >
                                {isBusy ? (
                                  <>
                                    <Loader2 className="h-3 w-3 animate-spin" />
                                    <span>{progressModal?.plugin.id === plugin.id ? `${progressModal.percent}%` : "处理中"}</span>
                                  </>
                                ) : plugin.installed ? (
                                  <>
                                    <Trash2 className="h-3 w-3" />
                                    <span>移除</span>
                                  </>
                                ) : (
                                  <>
                                    <PlugZap className="h-3 w-3" />
                                    <span>安装</span>
                                  </>
                                )}
                              </button>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* 插件详情 Drawer / Dialog */}
      {detailPlugin && (
        <div
          className="fixed inset-0 z-[160] flex items-center justify-center bg-black/45 p-4 animate-in fade-in duration-100"
          onClick={(e) => {
            e.stopPropagation();
            setDetailPlugin(null);
          }}
          role="dialog"
          aria-modal="true"
          aria-label="插件详情"
        >
          <div
            className="w-full max-w-lg rounded-xl border border-border bg-popover text-popover-foreground p-5 shadow-2xl animate-in zoom-in-95 duration-100"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-border pb-3.5">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-foreground">
                  {React.createElement(getPluginIcon(detailPlugin.category), { className: "h-5 w-5" })}
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <h3 className="truncate text-base font-semibold text-foreground">
                      {detailPlugin.name}
                    </h3>
                    {detailPlugin.downloads && (
                      <span className="inline-flex items-center gap-0.5 rounded border border-border/80 bg-muted/60 px-1.5 py-0.5 text-[10px] font-mono text-muted-foreground">
                        <Download className="h-2.5 w-2.5" />
                        {detailPlugin.downloads}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {detailPlugin.category} · {detailPlugin.source}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDetailPlugin(null)}
                className="flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="my-4 space-y-3.5 text-xs text-muted-foreground">
              <div>
                <h4 className="font-medium text-foreground mb-1">功能介绍</h4>
                <p className="leading-5">{detailPlugin.summary}</p>
              </div>

              {detailPlugin.downloads && (
                <div>
                  <h4 className="font-medium text-foreground mb-1">市场热度</h4>
                  <p className="leading-5">
                    Pi 官方月下载量：<span className="font-mono font-medium text-foreground">{detailPlugin.downloads}</span>
                  </p>
                </div>
              )}

              <div>
                <h4 className="font-medium text-foreground mb-1">安全性与权限策略</h4>
                <div className="flex items-start gap-1.5 rounded-lg border border-amber-500/25 bg-amber-500/10 p-2.5 text-amber-700 dark:text-amber-300">
                  <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" />
                  <span className="leading-5">{detailPlugin.securityNote}</span>
                </div>
              </div>

              <div>
                <h4 className="font-medium text-foreground mb-1">来源包地址</h4>
                <a
                  href={detailPlugin.sourceUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-primary hover:underline"
                >
                  <span>{detailPlugin.sourceUrl}</span>
                  <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            </div>

            <div className="mt-5 flex items-center justify-between border-t border-border pt-3.5">
              <span className="text-[11px] text-muted-foreground">
                {detailPlugin.minimumPiVersion && `要求 Pi ≥ ${detailPlugin.minimumPiVersion}`}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setDetailPlugin(null)}
                  className="h-8 rounded-md px-3 text-xs text-muted-foreground hover:bg-muted hover:text-foreground cursor-pointer"
                >
                  关闭
                </button>
                <button
                  type="button"
                  disabled={busyId === detailPlugin.id || (!detailPlugin.installed && !detailPlugin.compatible)}
                  onClick={() => {
                    setDetailPlugin(null);
                    setConfirming(detailPlugin);
                  }}
                  className={`h-8 rounded-md px-3.5 text-xs font-medium cursor-pointer ${
                    detailPlugin.installed
                      ? "border border-destructive/30 bg-destructive/10 text-destructive hover:bg-destructive/20"
                      : "bg-primary text-primary-foreground hover:bg-primary/90"
                  }`}
                >
                  {detailPlugin.installed ? "移除插件" : "安装插件"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 确认安装 / 移除弹窗 */}
      {confirming && (
        <div
          className="fixed inset-0 z-[170] flex items-center justify-center bg-black/50 p-4 animate-in fade-in duration-100"
          onClick={(e) => e.stopPropagation()}
          role="alertdialog"
          aria-modal="true"
          aria-label="确认操作"
        >
          <div
            className="w-full max-w-md rounded-xl border border-border bg-popover p-5 text-popover-foreground shadow-2xl animate-in zoom-in-95 duration-100"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start gap-3">
              <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-500" />
              <div>
                <h3 className="font-semibold text-foreground">
                  确认{confirming.installed ? "移除" : "安装"}插件
                </h3>
                <p className="mt-2 text-xs leading-5 text-muted-foreground">
                  {confirming.name} 将在本机以 Pi 扩展形式执行代码。
                  {confirming.securityNote}
                </p>
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirming(null)}
                className="h-8 rounded-md px-3 text-xs text-muted-foreground hover:bg-muted hover:text-foreground cursor-pointer"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => void executeAction(confirming)}
                className="h-8 rounded-md bg-primary px-3.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 cursor-pointer"
              >
                确认{confirming.installed ? "移除" : "安装"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 确认故障自愈重置弹窗 */}
      {confirmingReset && (
        <div
          className="fixed inset-0 z-[170] flex items-center justify-center bg-black/50 p-4 animate-in fade-in duration-100"
          onClick={(e) => e.stopPropagation()}
          role="alertdialog"
          aria-modal="true"
          aria-label="确认重置"
        >
          <div
            className="w-full max-w-md rounded-xl border border-border bg-popover p-5 text-popover-foreground shadow-2xl animate-in zoom-in-95 duration-100"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start gap-3">
              <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-500" />
              <div>
                <h3 className="font-semibold text-foreground">重置并清空所有 Pi 插件</h3>
                <p className="mt-2 text-xs leading-5 text-muted-foreground">
                  这将清除本地插件配置目录并恢复为纯净默认状态。如果某个第三方扩展导致异常或闪退，此操作可一键重置自愈。
                </p>
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmingReset(false)}
                className="h-8 rounded-md px-3 text-xs text-muted-foreground hover:bg-muted hover:text-foreground cursor-pointer"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => void executeReset()}
                className="h-8 rounded-md bg-amber-600 px-3.5 text-xs font-medium text-white hover:bg-amber-700 cursor-pointer"
              >
                确认重置自愈
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 插件安装 / 卸载进度全屏浮层 (留在当前页面) */}
      {progressModal && (
        <div
          className="fixed inset-0 z-[180] flex items-center justify-center bg-black/60 backdrop-blur-xs p-4 animate-in fade-in duration-150"
          onClick={(e) => e.stopPropagation()}
          role="dialog"
          aria-modal="true"
          aria-label="操作进度"
        >
          <div
            className="w-full max-w-md rounded-2xl border border-border/80 bg-popover p-6 text-popover-foreground shadow-2xl animate-in zoom-in-95 duration-150"
            onClick={(e) => e.stopPropagation()}
          >
            {/* 头部：图标 + 标题 + 状态 */}
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="flex size-11 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/70 text-foreground">
                  {React.createElement(getPluginIcon(progressModal.plugin.category), {
                    className: "h-5 w-5",
                  })}
                </div>
                <div>
                  <h3 className="text-base font-semibold text-foreground">
                    {progressModal.action === "install" ? "正在安装" : "正在移除"} {progressModal.plugin.name}
                  </h3>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    {progressModal.plugin.category} · {progressModal.plugin.source}
                  </p>
                </div>
              </div>

              <div className="shrink-0 pt-1">
                {progressModal.phase === "running" && (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-2.5 py-1 text-xs font-mono font-medium text-primary">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    {progressModal.percent}%
                  </span>
                )}
                {progressModal.phase === "success" && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-600 dark:text-emerald-400">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    已完成
                  </span>
                )}
                {progressModal.phase === "error" && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-destructive/10 px-2.5 py-1 text-xs font-medium text-destructive">
                    <AlertCircle className="h-3.5 w-3.5" />
                    异常
                  </span>
                )}
              </div>
            </div>

            {/* 进度条与实时状态 */}
            <div className="mt-5 space-y-1.5">
              <div className="flex justify-between text-xs">
                <span className="text-muted-foreground font-medium truncate pr-2">
                  {progressModal.message}
                </span>
                <span className="font-mono text-muted-foreground shrink-0">
                  {progressModal.percent}%
                </span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className={`h-full transition-all duration-300 ease-out ${
                    progressModal.phase === "error"
                      ? "bg-destructive"
                      : progressModal.phase === "success"
                      ? "bg-emerald-500"
                      : "bg-primary"
                  }`}
                  style={{ width: `${progressModal.percent}%` }}
                />
              </div>
            </div>

            {/* 步骤条 Checklist */}
            <div className="mt-5 space-y-2 rounded-xl border border-border/60 bg-muted/30 p-3.5 text-xs">
              {(progressModal.action === "install"
                ? [
                    "解析扩展源与兼容性规格",
                    "从 Pi 官方镜像下载扩展与依赖资源",
                    "执行沙箱隔离自检与 Jiti 热装载",
                    "挂载扩展工具并注入会话能力",
                  ]
                : [
                    "解绑工具调用与运行时链路",
                    "清理本地模块文件与依赖缓存",
                    "恢复隔离基线并完成注销",
                  ]
              ).map((stepText, idx) => {
                const isDone =
                  progressModal.phase === "success" ||
                  progressModal.currentStepIndex > idx;
                const isCurrent =
                  progressModal.phase === "running" &&
                  progressModal.currentStepIndex === idx;

                return (
                  <div
                    key={stepText}
                    className={`flex items-center gap-2.5 transition-colors ${
                      isDone
                        ? "text-foreground"
                        : isCurrent
                        ? "text-primary font-medium"
                        : "text-muted-foreground/50"
                    }`}
                  >
                    <div
                      className={`flex h-4.5 w-4.5 shrink-0 items-center justify-center rounded-full text-[10px] ${
                        isDone
                          ? "bg-emerald-500 text-white dark:bg-emerald-600"
                          : isCurrent
                          ? "bg-primary text-primary-foreground animate-pulse"
                          : "border border-border bg-background text-muted-foreground"
                      }`}
                    >
                      {isDone ? (
                        <Check className="h-2.5 w-2.5 stroke-[3]" />
                      ) : isCurrent ? (
                        <Loader2 className="h-2.5 w-2.5 animate-spin" />
                      ) : (
                        <span>{idx + 1}</span>
                      )}
                    </div>
                    <span className="truncate">{stepText}</span>
                  </div>
                );
              })}
            </div>

            {/* 报错详情 */}
            {progressModal.phase === "error" && progressModal.errorMessage && (
              <div className="mt-3.5 rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive">
                <div className="font-medium mb-1">错误信息</div>
                <div className="line-clamp-3 text-[11px] leading-4 opacity-90">
                  {progressModal.errorMessage}
                </div>
              </div>
            )}

            {/* 底部操作栏 */}
            <div className="mt-6 flex justify-end gap-2.5">
              {progressModal.phase === "running" ? (
                <div className="text-[11px] text-muted-foreground flex items-center gap-1.5 py-1">
                  <Sparkles className="h-3.5 w-3.5 text-primary" />
                  <span>正在安全执行，请稍候...</span>
                </div>
              ) : progressModal.phase === "success" ? (
                <button
                  type="button"
                  onClick={() => setProgressModal(null)}
                  className="inline-flex h-8.5 items-center gap-1.5 rounded-lg bg-primary px-4 text-xs font-medium text-primary-foreground hover:bg-primary/90 shadow-sm cursor-pointer"
                >
                  <Check className="h-3.5 w-3.5" />
                  <span>完成，留在当前页面</span>
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={() => setProgressModal(null)}
                    className="h-8.5 rounded-lg px-3.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground cursor-pointer"
                  >
                    关闭
                  </button>
                  <button
                    type="button"
                    onClick={() => void executeAction(progressModal.plugin)}
                    className="inline-flex h-8.5 items-center gap-1.5 rounded-lg bg-primary px-4 text-xs font-medium text-primary-foreground hover:bg-primary/90 cursor-pointer"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    <span>重试</span>
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
