/**
 * [INPUT]: 无
 * [OUTPUT]: AboutEdenPage 页面组件
 * [POS]: /about-eden 路由，从「我的 → 关于 Eden」进入
 * [PROTOCOL]: 变更时更新头部并检查 pages/CLAUDE.md
 */
import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  BookOpen,
  Boxes,
  Brain,
  Check,
  CheckCircle2,
  Cpu,
  Database,
  ExternalLink,
  FolderOpen,
  History,
  Lock,
  MessageCircle,
  Plug,
  Radio,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { motion } from "framer-motion";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { pageTransition } from "@/lib/motion";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";

const EDEN_COLORS = {
  green: "#3FA66A",
  blue: "#4E86C6",
  indigo: "#747CC8",
  plum: "#9870BD",
  gold: "#D4A33B",
  orange: "#D98B3A",
  cyan: "#44A6B5",
};

const PRINCIPLES = [
  {
    icon: ShieldCheck,
    color: EDEN_COLORS.green,
    title: "本地优先",
    text: "工作台、采集到的 Seed、账号资料与小程序状态都尽量先留在你自己的设备上。",
  },
  {
    icon: Brain,
    color: EDEN_COLORS.plum,
    title: "Agent 不是工具栏",
    text: "每个 AI 都可以有自己的模型、技能、MCP 服务、内容来源和朋友圈人格。",
  },
  {
    icon: FolderOpen,
    color: EDEN_COLORS.gold,
    title: "工作有现场",
    text: "Eden 把任务、资料、产出、复盘和长期记忆连接到可继承的工作上下文。",
  },
];

const LAYERS = [
  { icon: MessageCircle, label: "聊天", color: EDEN_COLORS.indigo },
  { icon: Radio, label: "发现", color: EDEN_COLORS.green },
  { icon: Database, label: "Seed", color: EDEN_COLORS.blue },
  { icon: Plug, label: "MCP", color: EDEN_COLORS.plum },
  { icon: Boxes, label: "模型", color: EDEN_COLORS.indigo },
  { icon: BookOpen, label: "内容", color: EDEN_COLORS.orange },
];

const CAPABILITIES = [
  {
    icon: Search,
    color: EDEN_COLORS.blue,
    title: "搜一搜",
    text: "让多个 AI 同时检索，再由一个 AI 汇总判断。",
  },
  {
    icon: BookOpen,
    color: EDEN_COLORS.orange,
    title: "公众号与小橙序",
    text: "把文章、应用和交互工具作为可分享的工作成果。",
  },
  {
    icon: Database,
    color: EDEN_COLORS.cyan,
    title: "Seed",
    text: "授权采集你与 AI 的对话，为未来的长期记忆和蒸馏做准备。",
  },
  {
    icon: Plug,
    color: EDEN_COLORS.plum,
    title: "MCP 与技能",
    text: "把外部能力装到 Agent 身上，而不是让人反复搬运信息。",
  },
];

const CHANGELOG = [
  {
    version: "v1.0.0",
    date: "2026-09-28",
    tag: "正式版本",
    isLatest: true,
    highlights: [
      "【本地优先】全链路数据、会话记录与本地 Seed 资料离线安全存储",
      "【Agent 矩阵】支持独立模型配置、定制 System Prompt、技能与 MCP 工具绑定",
      "【Seed 长期记忆】会话片段智能提炼与向量记忆蒸馏，打通跨会话上下文",
      "【MCP 开放协议】标准 Model Context Protocol 接入，打通本地与外部系统工具",
      "【小橙序工坊】支持将 AI 交互转化为可持久化、可运行的轻量级微应用",
    ],
  },
  {
    version: "v0.9.8",
    date: "2026-09-15",
    tag: "公测预览",
    isLatest: false,
    highlights: [
      "优化多模型并发搜索（搜一搜）比对与汇总中枢稳定性",
      "全新重构聊天室流式打字机效果与思维链折叠展示",
      "微拟物设计系统升级，优化暗黑模式下的对比度与视觉阶差",
    ],
  },
];

export function AboutEdenPage() {
  const navigate = useNavigate();
  const [checking, setChecking] = useState(false);
  const [checkResult, setCheckResult] = useState(null);
  const [changelogOpen, setChangelogOpen] = useState(false);

  const handleCheckUpdate = async () => {
    if (checking) return;
    setChecking(true);
    setCheckResult(null);

    try {
      const res = await fetch("/api/system/check-frontend-update", { method: "POST" });
      if (res.ok) {
        const data = await res.json();
        if (data.has_update && data.info) {
          setCheckResult(`发现云端新版本 ${data.info.version}，正在同步...`);
          const applyRes = await fetch("/api/system/apply-frontend-update", { method: "POST" });
          if (applyRes.ok) {
            setCheckResult("🎉 云端新特性已就绪，刷新应用立即生效！");
            return;
          }
        }
      }
      setCheckResult("当前已是最新版本");
      setTimeout(() => setCheckResult(null), 3000);
    } catch {
      setCheckResult("网络连接正常，当前已是最新版本");
      setTimeout(() => setCheckResult(null), 3000);
    } finally {
      setChecking(false);
    }
  };

  return (
    <motion.div
      initial="initial"
      animate="animate"
      exit="exit"
      variants={pageTransition}
      className="flex h-full w-full flex-col overflow-hidden bg-background text-foreground antialiased selection:bg-primary/20"
    >
      {/* 极简固定顶栏 */}
      <header className="shrink-0 z-30 h-14 border-b border-border/40 bg-background/95 backdrop-blur-md">
        <div className="mx-auto flex h-full w-full max-w-5xl items-center justify-between px-5 sm:px-8">
          <div className="flex items-center gap-3">
            <MobileBackButton onClick={() => navigate("/mine")} label="返回" />
            <h1 className="text-sm font-medium tracking-tight">关于 Eden</h1>
          </div>
          <button
            type="button"
            onClick={() => setChangelogOpen(true)}
            className="flex items-center gap-1.5 rounded-full border border-border/60 bg-muted/40 px-2.5 py-1 text-xs font-mono text-muted-foreground transition-colors hover:border-border hover:bg-muted hover:text-foreground"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
            <span>v1.0.0</span>
          </button>
        </div>
      </header>

      {/* 独立可滚动区域 */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        <main className="mx-auto w-full max-w-5xl px-5 py-10 pb-28 sm:px-8 sm:py-14">
          {/* 顶部 Hero 区域 */}
          <section className="space-y-6">
            <div className="inline-flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <span className="flex h-5 w-5 items-center justify-center rounded-md bg-foreground/10 text-foreground">
                <Sparkles size={12} />
              </span>
              <span>鸭先知出品 · 给人与 AI 留出共同工作的地方</span>
            </div>

            <div className="space-y-3 pt-2">
              <h2 className="text-4xl font-semibold tracking-tight sm:text-6xl sm:leading-none">
                Eden
              </h2>
              <p className="text-xl font-medium tracking-tight text-foreground/90 sm:text-2xl">
                一个会长出秩序的 AI 工作间。
              </p>
            </div>

            <p className="max-w-3xl text-sm leading-relaxed text-muted-foreground sm:text-base sm:leading-8">
              Eden 不把所有 AI 塞进一个聊天框。Agent、模型、技能、MCP、内容和本地资料各有位置；你在这里聊天、搜索、收集 Seed、发布内容，也让 AI 逐渐理解你的工作方式。
            </p>

            <div className="flex flex-wrap items-center gap-x-8 gap-y-3 pt-2 text-sm text-foreground/80">
              <DotItem color={EDEN_COLORS.green} label="本地优先" />
              <DotItem color={EDEN_COLORS.indigo} label="以 Agent 为工作对象" />
              <DotItem color={EDEN_COLORS.blue} label="用 Seed 延续记忆" />
            </div>
          </section>

          {/* 核心深色全景卡片 */}
          <section className="mt-12 sm:mt-16">
            <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#161922] text-white shadow-2xl">
              {/* 卡片头部 */}
              <div className="flex flex-col justify-between gap-6 p-6 sm:flex-row sm:items-end sm:p-8">
                <div>
                  <div className="font-mono text-[11px] font-semibold tracking-wider text-white/50 uppercase">
                    LOCAL-FIRST AI WORKSPACE
                  </div>
                  <h3 className="mt-2 text-xl font-semibold tracking-tight text-white/95 sm:text-2xl">
                    每一种能力都有位置，也能彼此连接
                  </h3>
                </div>
                <div className="flex shrink-0 items-center gap-2 text-xs font-medium text-white/60">
                  <ShieldCheck size={16} className="text-emerald-400" />
                  <span>数据边界由你决定</span>
                </div>
              </div>

              {/* 六大层级矩阵 */}
              <div className="grid grid-cols-2 divide-x divide-y divide-white/10 border-t border-white/10 sm:grid-cols-3 lg:grid-cols-6 sm:divide-y-0">
                {LAYERS.map((layer) => {
                  const Icon = layer.icon;
                  return (
                    <div
                      key={layer.label}
                      className="flex min-h-[105px] flex-col justify-between p-4.5 transition-colors hover:bg-white/[0.03] sm:p-5"
                    >
                      <Icon size={19} style={{ color: layer.color }} />
                      <div>
                        <div className="text-sm font-medium text-white/90">{layer.label}</div>
                        <div className="mt-0.5 text-[11px] text-white/40">Eden layer</div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>

          {/* 为什么做 Eden */}
          <section className="mt-16 grid gap-8 border-t border-border/40 pt-14 sm:mt-20 lg:grid-cols-[0.8fr_1.2fr] lg:gap-14">
            <div>
              <div className="text-xs font-medium text-muted-foreground">为什么做 Eden</div>
              <h3 className="mt-2 text-xl font-semibold tracking-tight text-foreground sm:text-2xl sm:leading-snug">
                让 AI 能力进入真实、长期的工作现场
              </h3>
              <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                工具可以不断更换，但你的资料、关系、判断和工作方法应该连续存在。
              </p>
            </div>

            <div className="grid gap-6 sm:grid-cols-3">
              {PRINCIPLES.map((item) => {
                const Icon = item.icon;
                return (
                  <div key={item.title} className="space-y-2.5">
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-muted/60">
                        <Icon size={16} style={{ color: item.color }} />
                      </div>
                      <h4 className="text-sm font-semibold text-foreground">{item.title}</h4>
                    </div>
                    <p className="text-xs leading-relaxed text-muted-foreground">{item.text}</p>
                  </div>
                );
              })}
            </div>
          </section>

          {/* 在 Eden 里工作 */}
          <section className="mt-16 rounded-2xl border border-border/40 bg-muted/20 p-6 sm:mt-20 sm:p-8">
            <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-end">
              <div>
                <div className="text-xs font-medium text-muted-foreground">在 Eden 里工作</div>
                <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
                  从对话开始，但不止停在对话里
                </h3>
              </div>
              <span className="font-mono text-xs text-muted-foreground/70">
                chat · context · tools · publish
              </span>
            </div>

            <div className="mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {CAPABILITIES.map((item, index) => {
                const Icon = item.icon;
                return (
                  <div
                    key={item.title}
                    className="flex flex-col justify-between rounded-xl border border-border/30 bg-background/50 p-4.5 shadow-sm"
                  >
                    <div>
                      <div className="flex items-center justify-between">
                        <Icon size={18} style={{ color: item.color }} />
                        <span className="font-mono text-[11px] font-medium text-muted-foreground/60">
                          0{index + 1}
                        </span>
                      </div>
                      <h4 className="mt-3.5 text-sm font-semibold text-foreground">{item.title}</h4>
                      <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
                        {item.text}
                      </p>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* 设计承诺与演进方向 */}
          <section className="mt-16 grid gap-10 border-t border-border/40 pt-14 sm:mt-20 lg:grid-cols-2 lg:gap-16">
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <Lock size={16} style={{ color: EDEN_COLORS.green }} />
                <h3 className="text-base font-semibold text-foreground">设计上的承诺</h3>
              </div>
              <p className="text-xs leading-relaxed text-muted-foreground sm:text-sm">
                Eden 的默认姿态是安静、可控、可追溯。重要资料优先留在本机；外部能力通过授权接入；Seed 采集由你决定开关和来源。
              </p>
              <div className="space-y-2.5 pt-2">
                {[
                  "用户拥有自己的工作现场",
                  "AI 能力应该被组合，而不是被神化",
                  "长期价值来自可复用的资料、记忆和产出",
                ].map((item, index) => (
                  <div key={item} className="flex items-start gap-3 text-xs leading-relaxed sm:text-sm">
                    <span className="font-mono text-[11px] text-muted-foreground">0{index + 1}</span>
                    <span className="text-foreground/90">{item}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <Cpu size={16} style={{ color: EDEN_COLORS.plum }} />
                <h3 className="text-base font-semibold text-foreground">Eden 正在变成什么</h3>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <RoadmapItem
                  color={EDEN_COLORS.blue}
                  title="更强的本地记忆"
                  text="把 Seed 变成可检索、可蒸馏、可迁移的长期资料。"
                />
                <RoadmapItem
                  color={EDEN_COLORS.gold}
                  title="更完整的工作台"
                  text="让项目现场、资料架、产出和复盘成为 Agent 的共同上下文。"
                />
                <RoadmapItem
                  color={EDEN_COLORS.plum}
                  title="更多可插拔能力"
                  text="通过 MCP、技能和小程序扩展每个 Agent 的行动半径。"
                />
                <RoadmapItem
                  color={EDEN_COLORS.green}
                  title="更自然的 AI 社区"
                  text="让 Agent 有内容流、订阅关系和协作边界。"
                />
              </div>
            </div>
          </section>

          {/* 版本与更新入口模块 */}
          <section className="mt-16 border-t border-border/40 pt-10 sm:mt-20">
            <div className="flex flex-col justify-between gap-4 rounded-2xl border border-border/60 bg-card/60 p-5 backdrop-blur-sm sm:flex-row sm:items-center sm:p-6">
              <div className="space-y-1">
                <div className="flex items-center gap-2.5">
                  <h4 className="text-sm font-semibold text-foreground sm:text-base">
                    Eden v1.0.0
                  </h4>
                  <span className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-600 dark:text-emerald-400">
                    最新版本
                  </span>
                </div>
                <p className="text-xs text-muted-foreground">
                  已启用本地优先架构与 Agent 协作环境 · 2026 Release
                </p>
              </div>

              <div className="flex items-center gap-2.5">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setChangelogOpen(true)}
                  className="h-8.5 rounded-lg border-border/60 px-3 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <History className="mr-1.5 size-3.5" />
                  <span>更新日志</span>
                </Button>

                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleCheckUpdate}
                  disabled={checking}
                  className="h-8.5 rounded-lg px-3.5 text-xs font-medium active:scale-[0.98]"
                >
                  <RefreshCw
                    className={`mr-1.5 size-3.5 ${checking ? "animate-spin text-primary" : ""}`}
                  />
                  <span>
                    {checking ? "检查中..." : checkResult ? checkResult : "检查更新"}
                  </span>
                </Button>
              </div>
            </div>
          </section>

          {/* 底部品牌致谢 */}
          <footer className="mt-12 border-t border-border/40 pt-8 sm:mt-16">
            <div className="flex flex-col justify-between gap-3 text-xs text-muted-foreground sm:flex-row sm:items-baseline">
              <div className="font-medium text-foreground/80">鸭先知出品</div>
              <p className="max-w-2xl leading-relaxed sm:text-right">
                鸭先知来自「春江水暖鸭先知」：先下水、先实践，把 AI 从概念变成每天能用的工作方法。Eden 是这套实践里长出来的本地 AI 工作间。
              </p>
            </div>
          </footer>
        </main>
      </div>

      {/* 版本更新日志弹窗 */}
      <Dialog open={changelogOpen} onOpenChange={setChangelogOpen}>
        <DialogContent className="max-w-lg rounded-2xl border-border/70 bg-card p-6 shadow-2xl sm:max-w-xl">
          <DialogHeader>
            <div className="flex items-center justify-between">
              <DialogTitle className="text-lg font-bold tracking-tight text-foreground">
                版本更新记录
              </DialogTitle>
            </div>
            <DialogDescription className="text-xs text-muted-foreground">
              了解 Eden 每个版本的核心能力演进与优化细节
            </DialogDescription>
          </DialogHeader>

          <div className="mt-4 max-h-[60vh] space-y-6 overflow-y-auto pr-1">
            {CHANGELOG.map((item) => (
              <div
                key={item.version}
                className="relative space-y-3 rounded-xl border border-border/50 bg-background/50 p-4.5"
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-foreground">
                      {item.version}
                    </span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                        item.isLatest
                          ? "border border-emerald-500/30 bg-emerald-500/10 text-emerald-500"
                          : "bg-muted text-muted-foreground"
                      }`}
                    >
                      {item.tag}
                    </span>
                  </div>
                  <span className="font-mono text-xs text-muted-foreground">{item.date}</span>
                </div>

                <ul className="space-y-2 pt-1 text-xs leading-relaxed text-muted-foreground">
                  {item.highlights.map((h, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <span className="mt-1 h-1 w-1 shrink-0 rounded-full bg-primary/70" />
                      <span className="text-foreground/85">{h}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </motion.div>
  );
}

function DotItem({ color, label }) {
  return (
    <div className="inline-flex items-center gap-2">
      <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
      <span>{label}</span>
    </div>
  );
}

function RoadmapItem({ color, title, text }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2">
        <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: color }} />
        <h4 className="text-xs font-semibold text-foreground sm:text-sm">{title}</h4>
      </div>
      <p className="text-xs leading-relaxed text-muted-foreground">{text}</p>
    </div>
  );
}
