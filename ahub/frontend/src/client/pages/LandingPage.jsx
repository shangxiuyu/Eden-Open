/**
 * [INPUT]: 依赖 react-router-dom, framer-motion, lucide-react, 依赖 @/styles/eden-landing.css
 * [OUTPUT]: 对外导出 LandingPage 页面组件 (基于 Eden 产品深度理解与 Muse 工业级工匠标准)
 * [POS]: / 或 /landing 路由公开入口，无需登录
 * [PROTOCOL]: 符合 Muse Aesthetic Engine 工业级标准 (:focus-visible 键盘焦点环闭环、prefers-reduced-motion 无障碍兜底、去 AI 塑料味、无假红黄绿灯、微阶差光影)
 */

import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import {
  Sparkles,
  Terminal,
  Cpu,
  Layers,
  ShieldCheck,
  Zap,
  Boxes,
  MessageSquare,
  Play,
  CheckCircle2,
  ChevronDown,
  Github,
  Database,
  Radio,
  Bot,
  FileCode2,
  Code2,
  Mail,
  BookOpen,
  FolderTree,
  LayoutGrid,
  Send,
  Lock,
  Compass,
  ArrowUpRight,
  Workflow,
  CheckSquare,
  Square,
  FolderKanban,
  FileSpreadsheet,
  FileText,
  Share2,
  HardDrive
} from "lucide-react";
import { useAuthStore } from "@/store/authStore";
import "@/styles/eden-landing.css";

// 真实工作场景数据 (直陈事实，海明威短句)
const WORKSPACE_SCENARIOS = [
  {
    id: "blackboard-memo",
    title: "策划脑暴 · 会话黑板沉淀",
    summary: "聊完不迷失。核心结论与待办自动钉在右侧，换窗口也不丢。",
    cmd: "@调研小能手 抓取同类产品定价策略",
    messages: [
      {
        sender: "你",
        role: "user",
        text: "@调研小能手 抓取前三竞品的会员定价策略，让 @策划主笔 整理对比，待办钉在黑板上。"
      },
      {
        sender: "调研小能手",
        role: "agent",
        tag: "全网事实检索",
        text: "检索完毕。竞品 A 采用月度订阅制（$19/月），竞品 B 采用 Token 用量计费，竞品 C 采用功能阶梯定价。"
      },
      {
        sender: "策划主笔",
        role: "agent",
        tag: "方案结构提炼",
        text: "已结合我们的本地优先定位完成梳理。核心结论已同步更新至右侧黑板，并自动生成两项跟进待办。"
      },
      {
        sender: "会话黑板",
        role: "system",
        tag: "实时保存",
        text: "黑板已更新：定价策略分析表已生成。待办 1：周四复盘评审；待办 2：上线首月限时折扣。"
      }
    ],
    blackboard: {
      title: "定价策略分析与决策速记",
      items: [
        { done: true, text: "竞品 A/B/C 定价模式对比梳理" },
        { done: false, text: "周四下午 15:00 方案复盘评审" },
        { done: false, text: "拟定首月早鸟 8 折兑换码机制" }
      ],
      note: "结论：建议采用席位包月 + 算力弹性充值双轨制。"
    }
  },
  {
    id: "instant-miniapp",
    title: "需求落地 · 现场搓出排期小程序",
    summary: "产出不是一段死代码。现场生成可点击、可拖拽的看板应用。",
    cmd: "@应用助手 生成下周上线排期看板",
    messages: [
      {
        sender: "你",
        role: "user",
        text: "下周新版本要上线，帮我做个排期看板，我们要能在里面拖拽任务并打勾。"
      },
      {
        sender: "应用助手",
        role: "agent",
        tag: "轻应用沙箱",
        text: "收到需求。正在为你生成可视化轻应用【新版本上线排期看板】，即将挂载到右侧案头："
      },
      {
        sender: "系统运行时",
        role: "system",
        tag: "开箱即用",
        text: "轻应用已启动。右侧工作窗已展示交互看板，任务状态可随意拖动，离线也能实时保存。"
      }
    ],
    blackboard: {
      title: "上线排期看板 (轻应用运行中)",
      items: [
        { done: true, text: "核心业务链路压力测试" },
        { done: true, text: "Token 钱包多租户隔离验证" },
        { done: false, text: "全量构建并发布 V1.2.0 安装包" }
      ],
      note: "沙箱状态：本地离线运行中 • 帧率 60fps"
    }
  },
  {
    id: "agent-mail-relay",
    title: "多任务接力 · 小助手互相写信",
    summary: "AI 互相派工。主理人派发调研，文案组接力撰写，告别肉身传话。",
    cmd: "@主理人 启动技术周刊策划",
    messages: [
      {
        sender: "你",
        role: "user",
        text: "我们要发一篇技术周刊，让调研员和文案组分工搞定。"
      },
      {
        sender: "主理人",
        role: "agent",
        tag: "任务调度总线",
        text: "已向 @技术调研员 发送内部邮件：提取本周更新亮点。同时抄送 @主编 进行排期。"
      },
      {
        sender: "技术调研员",
        role: "agent",
        tag: "邮件回执",
        text: "邮件已回执。素材提炼完毕，已直接转发 @主编 邮箱，进入草稿排版流。"
      },
      {
        sender: "主编",
        role: "agent",
        tag: "成果交付",
        text: "草稿已排版完毕。已生成订阅号预览卡片，可直接推送到群聊或一键发布。"
      }
    ],
    blackboard: {
      title: "工单流转状态 (内部数字邮箱)",
      items: [
        { done: true, text: "任务 01：技术更新素材整理 (调研员已回执)" },
        { done: true, text: "任务 02：草稿排版与视觉插图 (主编已完成)" },
        { done: false, text: "任务 03：一键推送至订阅号专栏" }
      ],
      note: "调度审计：共产生 3 封内部数字邮件，零人工介入。"
    }
  }
];

// Tree 个人知识树五层结构
const TREE_LEVELS = [
  {
    num: "01",
    name: "我是谁",
    desc: "人物档案、账号身份、表达偏好、长期目标。AI 从此认识你。",
    files: ["人物页.md", "账号与身份.md", "长期目标.md"]
  },
  {
    num: "02",
    name: "我知道什么",
    desc: "行业认知、概念字典、资料库、质量标准。为任务提供事实锚点。",
    files: ["内容质量标准.md", "行业竞品认知.md", "专业术语库.md"]
  },
  {
    num: "03",
    name: "我正在探索与创造",
    desc: "各业务项目的真实进展、关键决策与待办清单。上下文永不丢失。",
    files: ["项目概览.md", "架构决策日志.md", "待办与里程碑.md"]
  },
  {
    num: "04",
    name: "我如何工作",
    desc: "工作流 SOP、实战经验、避坑指南、常用工具链。固化最佳实践。",
    files: ["便签机制规范.md", "交付验收准则.md", "发布流程SOP.md"]
  },
  {
    num: "05",
    name: "来源与证据",
    desc: "原始聊天记录摘要、文件提取切片、网页快照。让结论可追溯。",
    files: ["会话记录提取.md", "网页研报快照.md", "用户反馈摘要.md"]
  }
];

// 5 大核心功能 Bento 数据
const BENTO_FEATURES = [
  {
    id: "blackboard",
    span: "col-span-12 lg:col-span-7",
    icon: Layers,
    iconColor: "text-[#818CF8]",
    iconBg: "bg-[rgba(99,102,241,0.12)]",
    badge: "案头常驻",
    title: "会话黑板与案头状态板",
    desc: "长对话容易迷失关键信息。Eden 让 AI 自动提取纪要与待办，固定钉在右侧工作板。随时修改，窗口关闭后依然完整保存。",
    meta: ["实时双向同步", "支持 Markdown 快照", "不占聊天主视线"]
  },
  {
    id: "miniapps",
    span: "col-span-12 lg:col-span-5",
    icon: Boxes,
    iconColor: "text-[#38BDF8]",
    iconBg: "bg-[rgba(56,189,248,0.12)]",
    badge: "原生沙箱",
    title: "现场运行的交互轻应用",
    desc: "AI 不仅能写代码，还能现场跑起应用。内置 Sheet 表格、Doc 文档、甘特图与自由画布，离线也可无缝操作。",
    meta: ["即刻可视化", "本地安全沙箱", "声明一次多端可用"]
  },
  {
    id: "tree",
    span: "col-span-12 lg:col-span-4",
    icon: FolderTree,
    iconColor: "text-[#34D399]",
    iconBg: "bg-[rgba(52,211,153,0.12)]",
    badge: "专属记忆",
    title: "个人知识树 Tree",
    desc: "告别每次开新对话都重新自我介绍。把业务认知沉淀为树状维基，AI 在后台按需查阅，越用越懂你的习惯。",
    meta: ["五层结构维基", "按需渐进读取", "永不患失忆症"]
  },
  {
    id: "mail",
    span: "col-span-12 lg:col-span-4",
    icon: Mail,
    iconColor: "text-[#FBBF24]",
    iconBg: "bg-[rgba(251,191,36,0.12)]",
    badge: "异步派工",
    title: "AI 内部数字邮箱",
    desc: "多助手不再挤在一个输入框抢话。通过数字邮箱互相发信、委派工单并汇报进度，复杂任务自动分步流转。",
    meta: ["异步解耦调度", "完整流转审计", "拒绝抢答混乱"]
  },
  {
    id: "publishing",
    span: "col-span-12 lg:col-span-4",
    icon: BookOpen,
    iconColor: "text-[#C084FC]",
    iconBg: "bg-[rgba(192,132,252,0.12)]",
    badge: "一键分享",
    title: "订阅号专栏与朋友圈",
    desc: "讨论成果一键排版为专栏长文，或精简为工作动态卡片。一键分享到群聊，让生产力成果清晰被看见。",
    meta: ["优美排版模板", "卡片式直达", "团队协同透明"]
  }
];

// 大白话常见问题
const FAQS = [
  {
    q: "不懂编程，我可以用 Eden 做日常办公吗？",
    a: "完全可以。Eden 专为日常办公打造。无论是整理会议待办、自动沉淀策划案，还是生成排期看板，只需要像在群里发消息一样用大白话描述即可。"
  },
  {
    q: "个人知识树 Tree 是怎么运作的？",
    a: "知识树相当于你的本地个人维基。你可以把工作方法、项目背景或生活偏好放进去。当你在聊天中需要时，AI 会在后台按需翻看，回答时自然结合你的实际背景。"
  },
  {
    q: "现场生成的轻应用需要联网才能跑吗？",
    a: "不需要。Eden 内置轻应用沙箱（包括 Sheet 表格、Doc 文档和排期看板等）。应用生成后完全运行在你的本地设备上，断网状态下也能正常点击、编辑和保存。"
  },
  {
    q: "AI 内部写信和普通发消息有什么区别？",
    a: "普通多模型对话通常在一个窗口里抢话，容易逻辑混乱。Eden 的小助手具备各自的数字邮箱，主理人可以给研究员派发具体任务邮件，研究员完成后回信，流程井井有条。"
  }
];

export function LandingPage() {
  const navigate = useNavigate();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);

  // 场景 Tab 切换
  const [activeTab, setActiveTab] = useState(0);
  const currentScenario = WORKSPACE_SCENARIOS[activeTab];

  // 右侧双模式预览：blackboard(便签黑板) vs applet(轻应用)
  const [rightViewMode, setRightViewMode] = useState("blackboard");

  // 待办勾选状态与事件模拟
  const [checklist, setChecklist] = useState(currentScenario.blackboard.items);
  const [simulatedEvents, setSimulatedEvents] = useState([]);
  const [activeFaq, setActiveFaq] = useState(null);

  const handleSelectTab = (idx) => {
    setActiveTab(idx);
    setSimulatedEvents([]);
    setChecklist(WORKSPACE_SCENARIOS[idx].blackboard.items);
  };

  const handleToggleTodo = (index) => {
    setChecklist((prev) =>
      prev.map((item, i) => (i === index ? { ...item, done: !item.done } : item))
    );
  };

  const handleEnterApp = () => {
    if (isAuthenticated) {
      navigate("/chat");
    } else {
      navigate("/login");
    }
  };

  const handleSimulateRelay = () => {
    const timestamp = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const newEvent = {
      sender: "工作流调度总线",
      role: "system",
      tag: "即时热更",
      text: `[${timestamp}] 收到现场测试信号：已触发轻应用状态热重载与黑板快照校验。`
    };
    setSimulatedEvents((prev) => [...prev.slice(-1), newEvent]);
  };

  return (
    <div className="min-h-screen bg-[#030712] text-[#F8FAFC] relative overflow-hidden font-sans selection:bg-[#6366F1] selection:text-white">
      {/* 深曜石 1px 工匠网格背景 */}
      <div className="absolute inset-0 obs-grid-pattern pointer-events-none opacity-40" />

      {/* 顶部微发光导轨 */}
      <div className="absolute top-0 left-0 right-0 h-[1px] bg-gradient-to-r from-transparent via-[#6366F1]/50 to-transparent pointer-events-none" />

      {/* ══════════════════════════════════════════════════════════════════════
          1. 顶部深曜石工匠导航条
          ══════════════════════════════════════════════════════════════════════ */}
      <header className="sticky top-0 z-40 w-full backdrop-blur-md bg-[#030712]/85 border-b border-[rgba(255,255,255,0.08)] transition-colors">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          {/* Logo */}
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-[#6366F1] text-white flex items-center justify-center font-bold text-sm shadow-[0_0_14px_rgba(99,102,241,0.5)]">
              E
            </div>
            <div className="flex items-center gap-2">
              <span className="font-semibold text-sm tracking-tight text-[#F8FAFC]">
                Eden AI
              </span>
              <span className="obs-badge obs-badge-indigo text-[11px] py-0.5 px-2">
                本地多智能体工作台
              </span>
            </div>
          </div>

          {/* 导航锚点 */}
          <nav className="hidden md:flex items-center gap-8 text-[13px] font-medium text-[#94A3B8]">
            <a href="#workbench" className="hover:text-[#F8FAFC] transition-colors">
              全景工作台
            </a>
            <a href="#pillars" className="hover:text-[#F8FAFC] transition-colors">
              四大技术支柱
            </a>
            <a href="#tree-section" className="hover:text-[#F8FAFC] transition-colors">
              知识树 Tree
            </a>
            <a href="#features" className="hover:text-[#F8FAFC] transition-colors">
              五大案头武器
            </a>
            <a href="#contrast" className="hover:text-[#F8FAFC] transition-colors">
              体验对决
            </a>
            <a href="#faq" className="hover:text-[#F8FAFC] transition-colors">
              常见问答
            </a>
          </nav>

          {/* 右侧行动区域 */}
          <div className="flex items-center gap-3">
            <a
              href="https://github.com/shangxiuyu/Eden-AI"
              target="_blank"
              rel="noreferrer"
              className="obs-btn-secondary py-2 px-3 text-xs hidden sm:inline-flex"
            >
              <Github className="w-4 h-4" />
              <span>开源代码</span>
            </a>
            <button
              onClick={handleEnterApp}
              className="obs-btn-primary py-2 px-4 text-xs font-medium"
            >
              <span>{isAuthenticated ? "进入工作台" : "立即使用"}</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </header>

      {/* ══════════════════════════════════════════════════════════════════════
          2. 首屏 HERO：居中宏大高张力排印 + 沉浸式宽幅全景工作台
          ══════════════════════════════════════════════════════════════════════ */}
      <section className="relative pt-16 pb-12 px-6 max-w-7xl mx-auto z-10 text-center">
        <div className="inline-flex items-center gap-2 mb-6">
          <span className="obs-badge obs-badge-emerald">
            <span className="obs-ping obs-ping-emerald" />
            100% 本地优先存储
          </span>
          <span className="obs-badge obs-badge-subtle">
            多专长智能体接力协作
          </span>
        </div>

        <h1 className="text-4xl sm:text-6xl font-bold tracking-tight text-[#F8FAFC] max-w-4xl mx-auto leading-[1.12]">
          做事情，<br />
          <span className="bg-gradient-to-r from-[#818CF8] via-[#A5B4FC] to-[#38BDF8] bg-clip-text text-transparent">
            不用你当传话筒。
          </span>
        </h1>

        <p className="text-[#94A3B8] text-base sm:text-lg max-w-2xl mx-auto mt-5 leading-relaxed">
          把「单聊一个 AI」升级成「一个房间里多个专长 Agent 协同完成任务」。查全网竞品、理落地方案、实时把待办钉在黑板、随手搓出排期看板，所有数据留在你的本地机器。
        </p>

        <div className="pt-6 flex items-center justify-center gap-4 flex-wrap">
          <button
            onClick={handleEnterApp}
            className="obs-btn-primary text-sm px-6 py-3 shadow-[0_0_24px_rgba(99,102,241,0.35)]"
          >
            <span>开启个人工作台</span>
            <ArrowUpRight className="w-4 h-4" />
          </button>
          <a
            href="#pillars"
            className="obs-btn-secondary text-sm px-5 py-3"
          >
            <span>查看系统四大支柱</span>
          </a>
        </div>

        {/* 核心指标 */}
        <div className="pt-10 max-w-2xl mx-auto grid grid-cols-3 gap-6 text-center border-t border-[rgba(255,255,255,0.08)] mt-10">
          <div>
            <div className="text-2xl font-bold text-[#F8FAFC] font-mono">0.38s</div>
            <div className="text-xs text-[#64748B] mt-1">本地热重载响应</div>
          </div>
          <div>
            <div className="text-2xl font-bold text-[#F8FAFC] font-mono">0%</div>
            <div className="text-xs text-[#64748B] mt-1">私有数据云端截流</div>
          </div>
          <div>
            <div className="text-2xl font-bold text-[#F8FAFC] font-mono">100%</div>
            <div className="text-xs text-[#64748B] mt-1">物理资产本地所有</div>
          </div>
        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════════════════
          宽幅沉浸式全景工作台 (SPLIT-CONSOLE WORKBENCH)
          左：助手名录 | 中：协作消息流 | 右：双模态黑板与交互小程序
          ══════════════════════════════════════════════════════════════════════ */}
      <section id="workbench" className="px-6 max-w-7xl mx-auto z-10 relative pb-20">
        <div className="obs-card overflow-hidden bg-[#0A0E1A] border border-[rgba(255,255,255,0.1)] shadow-[0_20px_50px_rgba(0,0,0,0.6)]">
          
          {/* 工作台顶部工具条 (纯净微阶差，无假红黄绿圆点) */}
          <div className="px-4 py-3 bg-[#0F1422] border-b border-[rgba(255,255,255,0.08)] flex items-center justify-between flex-wrap gap-3">
            <div className="flex items-center gap-3">
              <span className="w-2 h-2 rounded-full bg-[#10B981]" />
              <span className="text-xs font-semibold text-[#F8FAFC] tracking-wide">
                EDEN WORKBENCH
              </span>
              <span className="text-xs text-[#64748B] font-mono">
                ROOM://MULTI-AGENT-MATRIX
              </span>
            </div>

            {/* 场景切换 Pill */}
            <div className="flex items-center gap-1 bg-[#050811] p-1 rounded-lg border border-[rgba(255,255,255,0.06)]">
              {WORKSPACE_SCENARIOS.map((scenario, idx) => (
                <button
                  key={scenario.id}
                  onClick={() => handleSelectTab(idx)}
                  className={`text-xs px-3 py-1.5 rounded-md font-medium transition-all ${
                    activeTab === idx
                      ? "bg-[#1E293B] text-[#F8FAFC] shadow-sm"
                      : "text-[#94A3B8] hover:text-[#F8FAFC]"
                  }`}
                >
                  {scenario.title.split("·")[0].trim()}
                </button>
              ))}
            </div>

            {/* 现场模拟接力按钮 */}
            <button
              onClick={handleSimulateRelay}
              className="obs-btn-secondary text-xs py-1.5 px-3 h-7 text-[#A5B4FC]"
            >
              <Play className="w-3 h-3 text-[#6366F1]" />
              <span>现场模拟接力</span>
            </button>
          </div>

          {/* 三栏全景布局 */}
          <div className="grid grid-cols-1 lg:grid-cols-12 min-h-[480px]">
            
            {/* 左栏 (2.5 列)：助手名录与数字邮箱 */}
            <div className="lg:col-span-3 border-b lg:border-b-0 lg:border-r border-[rgba(255,255,255,0.08)] bg-[#070B14] p-4 space-y-4">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[#64748B] flex items-center justify-between">
                <span>房间助手名录</span>
                <span className="obs-badge obs-badge-subtle text-[10px] py-0 px-1">4 专长待命</span>
              </div>
              
              <div className="space-y-2">
                {[
                  { name: "调研小能手", role: "全网事实检索与抓取", color: "bg-[#0284C7]" },
                  { name: "策划主笔", role: "方案架构提炼与梳理", color: "bg-[#10B981]" },
                  { name: "应用助手", role: "轻应用沙箱即刻生成", color: "bg-[#6366F1]" },
                  { name: "主理人", role: "任务调度与内部信箱", color: "bg-[#F59E0B]" }
                ].map((agent, i) => (
                  <div
                    key={i}
                    className="p-2.5 rounded-lg bg-[#0F1524] border border-[rgba(255,255,255,0.04)] flex items-center justify-between text-xs"
                  >
                    <div className="flex items-center gap-2.5">
                      <div className={`w-2 h-2 rounded-full ${agent.color}`} />
                      <div>
                        <div className="font-medium text-[#F8FAFC]">{agent.name}</div>
                        <div className="text-[10px] text-[#64748B]">{agent.role}</div>
                      </div>
                    </div>
                    <span className="text-[10px] text-[#10B981] font-mono">READY</span>
                  </div>
                ))}
              </div>

              {/* 调度机制说明 */}
              <div className="pt-3 border-t border-[rgba(255,255,255,0.06)]">
                <div className="text-[11px] font-semibold text-[#64748B] mb-1.5 flex items-center gap-1.5">
                  <Cpu className="w-3.5 h-3.5 text-[#6366F1]" />
                  <span>隐形导演调度 (Orchestrator)</span>
                </div>
                <div className="text-xs p-2 rounded bg-[#0A0F1D] border border-[rgba(255,255,255,0.04)] text-[#94A3B8] leading-relaxed">
                  通过裁决机制决定下一个发言者，避免多 Agent 互相 @ 陷入无限死循环。
                </div>
              </div>
            </div>

            {/* 中栏 (5.5 列)：流式推演过程 */}
            <div className="lg:col-span-5 p-5 flex flex-col justify-between bg-[#0A0E1A] border-b lg:border-b-0 lg:border-r border-[rgba(255,255,255,0.08)]">
              <div className="space-y-3 overflow-y-auto max-h-[390px] pr-1">
                <AnimatePresence mode="wait">
                  <motion.div
                    key={activeTab}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.18 }}
                    className="space-y-3"
                  >
                    {currentScenario.messages.map((msg, i) => (
                      <div
                        key={i}
                        className={`p-3.5 rounded-lg border text-xs leading-relaxed ${
                          msg.role === "user"
                            ? "bg-[#111827] border-[rgba(255,255,255,0.08)] ml-6 text-[#F8FAFC]"
                            : msg.role === "system"
                            ? "bg-[rgba(245,158,11,0.08)] border-[rgba(245,158,11,0.2)] mr-6 text-[#FCD34D]"
                            : "bg-[#0E1526] border-[rgba(255,255,255,0.06)] mr-6 text-[#F8FAFC]"
                        }`}
                      >
                        <div className="flex items-center justify-between mb-1.5">
                          <span className="font-semibold text-[11px] text-[#F8FAFC]">
                            {msg.sender}
                          </span>
                          {msg.tag && (
                            <span className="obs-badge obs-badge-subtle text-[10px] py-0 px-1.5">
                              {msg.tag}
                            </span>
                          )}
                        </div>
                        <p>{msg.text}</p>
                      </div>
                    ))}

                    {/* 模拟热更新事件 */}
                    {simulatedEvents.map((evt, idx) => (
                      <motion.div
                        key={`sim-${idx}`}
                        initial={{ opacity: 0, scale: 0.98, y: 6 }}
                        animate={{ opacity: 1, scale: 1, y: 0 }}
                        className="p-3.5 rounded-lg bg-[rgba(16,185,129,0.1)] border border-[rgba(16,185,129,0.25)] text-xs text-[#6EE7B7]"
                      >
                        <div className="flex items-center justify-between mb-1">
                          <span className="font-semibold text-[11px]">{evt.sender}</span>
                          <span className="obs-badge obs-badge-emerald text-[10px] py-0 px-1.5">{evt.tag}</span>
                        </div>
                        <p>{evt.text}</p>
                      </motion.div>
                    ))}
                  </motion.div>
                </AnimatePresence>
              </div>

              {/* 模拟输入条 */}
              <div className="mt-4 pt-3 border-t border-[rgba(255,255,255,0.06)] flex items-center justify-between text-xs text-[#64748B] font-mono">
                <div className="flex items-center gap-2">
                  <Terminal className="w-3.5 h-3.5 text-[#6366F1]" />
                  <span>{currentScenario.cmd}</span>
                </div>
                <div className="flex items-center gap-1 text-[11px] text-[#10B981]">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>协同推流中</span>
                </div>
              </div>
            </div>

            {/* 右栏 (4 列)：双模态案头窗口 (黑板 vs 原生轻应用) */}
            <div className="lg:col-span-4 bg-[#070B14] p-5 flex flex-col justify-between">
              <div>
                {/* 视图切换 Header */}
                <div className="flex items-center justify-between mb-4">
                  <div className="flex items-center gap-1 bg-[#0A0F1D] p-1 rounded-lg border border-[rgba(255,255,255,0.06)]">
                    <button
                      onClick={() => setRightViewMode("blackboard")}
                      className={`text-xs px-2.5 py-1 rounded font-medium transition-all ${
                        rightViewMode === "blackboard"
                          ? "bg-[#1E293B] text-[#F8FAFC]"
                          : "text-[#64748B] hover:text-[#94A3B8]"
                      }`}
                    >
                      会话黑板
                    </button>
                    <button
                      onClick={() => setRightViewMode("applet")}
                      className={`text-xs px-2.5 py-1 rounded font-medium transition-all ${
                        rightViewMode === "applet"
                          ? "bg-[#1E293B] text-[#F8FAFC]"
                          : "text-[#64748B] hover:text-[#94A3B8]"
                      }`}
                    >
                      轻应用沙箱
                    </button>
                  </div>
                  <span className="obs-badge obs-badge-emerald text-[10px] py-0 px-1.5">
                    实时把手激活
                  </span>
                </div>

                {/* 模式 A：会话黑板 */}
                {rightViewMode === "blackboard" && (
                  <div className="p-4 rounded-xl bg-[#0F1524] border border-[rgba(255,255,255,0.08)] space-y-3">
                    <div className="text-xs font-bold text-[#F8FAFC]">
                      {currentScenario.blackboard.title}
                    </div>

                    <div className="space-y-2 pt-1">
                      {checklist.map((item, idx) => (
                        <button
                          key={idx}
                          onClick={() => handleToggleTodo(idx)}
                          className="w-full text-left flex items-start gap-2.5 p-2 rounded-lg bg-[#070B14] border border-[rgba(255,255,255,0.04)] hover:border-[rgba(255,255,255,0.12)] transition-colors text-xs group"
                        >
                          {item.done ? (
                            <CheckSquare className="w-4 h-4 text-[#10B981] flex-shrink-0 mt-0.5" />
                          ) : (
                            <Square className="w-4 h-4 text-[#64748B] group-hover:text-[#F8FAFC] flex-shrink-0 mt-0.5" />
                          )}
                          <span className={item.done ? "line-through text-[#64748B]" : "text-[#F8FAFC]"}>
                            {item.text}
                          </span>
                        </button>
                      ))}
                    </div>

                    <div className="pt-2 text-[11px] text-[#94A3B8] border-t border-[rgba(255,255,255,0.06)] leading-relaxed">
                      💡 {currentScenario.blackboard.note}
                    </div>
                  </div>
                )}

                {/* 模式 B：原生轻应用沙箱交互 */}
                {rightViewMode === "applet" && (
                  <div className="p-4 rounded-xl bg-[#0F1524] border border-[rgba(255,255,255,0.08)] space-y-3">
                    <div className="flex items-center justify-between text-xs font-bold text-[#F8FAFC]">
                      <span>上线排期看板 (Mini-Program)</span>
                      <span className="text-[10px] text-[#38BDF8] font-mono">ANA SANDBOX</span>
                    </div>

                    {/* 看板列 */}
                    <div className="space-y-2 pt-1">
                      <div className="p-2.5 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">
                        <div className="flex items-center justify-between text-[11px] text-[#94A3B8] mb-1">
                          <span>待推进 (TODO)</span>
                          <span>2 项</span>
                        </div>
                        <div className="text-xs text-[#F8FAFC] font-medium">全量发布 V1.2.0 安装包</div>
                      </div>

                      <div className="p-2.5 rounded bg-[#070B14] border border-[rgba(16,185,129,0.2)]">
                        <div className="flex items-center justify-between text-[11px] text-[#10B981] mb-1">
                          <span>已就绪 (DONE)</span>
                          <span>✓ 100%</span>
                        </div>
                        <div className="text-xs text-[#F8FAFC] font-medium">Token 钱包跨租户隔离验证</div>
                      </div>
                    </div>

                    <div className="pt-2 text-[11px] text-[#64748B] border-t border-[rgba(255,255,255,0.06)]">
                      可在沙箱中自由拖拽操作，断网状态下也能本地持久化。
                    </div>
                  </div>
                )}
              </div>

              {/* 底部存储状态 */}
              <div className="pt-4 text-[11px] text-[#64748B] flex items-center justify-between border-t border-[rgba(255,255,255,0.06)] mt-4">
                <span>状态快照已写入</span>
                <span className="font-mono text-[#10B981]">SQLITE WAL</span>
              </div>
            </div>

          </div>

        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════════════════
          3. 系统四大核心支柱 (THE FOUR PILLARS OF EDEN)
          彻底取代旧版黑方块，还原产品设计文档中的立体四层
          ══════════════════════════════════════════════════════════════════════ */}
      <section id="pillars" className="py-24 px-6 max-w-7xl mx-auto z-10 relative">
        <div className="text-center max-w-2xl mx-auto mb-16 space-y-3">
          <div className="inline-flex items-center gap-2">
            <span className="obs-badge obs-badge-indigo">
              四大技术支柱
            </span>
          </div>
          <h2 className="text-3xl sm:text-4xl font-bold tracking-tight text-[#F8FAFC]">
            伊甸园系统全景立体分层
          </h2>
          <p className="text-[#94A3B8] text-sm leading-relaxed">
            从顶层交互轻应用到底层物理存储。四层清晰解耦，数据完全归属用户。
          </p>
        </div>

        {/* 垂直分层阶梯卡片 */}
        <div className="max-w-4xl mx-auto space-y-4">
          
          {/* Layer 4: APPLET RUNTIME */}
          <div className="tier-layer-card p-6 bg-[#0E1526] border border-[#38BDF8]/30">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-3">
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 rounded-lg bg-[#38BDF8]/20 flex items-center justify-center text-[#38BDF8]">
                  <Boxes className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-bold text-[#F8FAFC]">
                    顶层 · APPLET RUNTIME (原生轻应用沙箱)
                  </div>
                  <div className="text-xs text-[#64748B]">
                    可运行轻应用 • 声明一次多端 fan-out • 标准 MCP 接口
                  </div>
                </div>
              </div>
              <span className="obs-badge obs-badge-cyan text-xs self-start sm:self-auto">
                直接交付可用软件
              </span>
            </div>
            <p className="text-xs text-[#94A3B8] leading-relaxed mb-4">
              AI 不再只给死代码。在沙箱内现场跑起可拖拽看板、Sheet 表格与自由白板。既是用户的交付物，也能作为工具被其他 AI 反向调用。
            </p>
            <div className="flex flex-wrap gap-2 text-xs font-mono text-[#7DD3FC]">
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">Sheet 电子表格</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">Doc 案头工作底稿</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">甘特排期看板</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">Excalidraw 画布</span>
            </div>
          </div>

          {/* Layer 3: BLACKBOARD CONTEXT */}
          <div className="tier-layer-card p-6 bg-[#121024] border border-[#818CF8]/30">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-3">
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 rounded-lg bg-[#818CF8]/20 flex items-center justify-center text-[#818CF8]">
                  <Layers className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-bold text-[#F8FAFC]">
                    中层 · BLACKBOARD CONTEXT (会话黑板与上下文)
                  </div>
                  <div className="text-xs text-[#64748B]">
                    共享状态板 • 内存锁快照 • 自动提炼纪要与待办
                  </div>
                </div>
              </div>
              <span className="obs-badge obs-badge-indigo text-xs self-start sm:self-auto">
                告别翻找聊天记录
              </span>
            </div>
            <p className="text-xs text-[#94A3B8] leading-relaxed mb-4">
              把流式文字转化为结构化产出。AI 往黑板写（贡献成果）、从黑板读（获取背景），核心结论永远钉在右侧，窗口关闭也不丢失。
            </p>
            <div className="flex flex-wrap gap-2 text-xs font-mono text-[#A5B4FC]">
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">会话待办钉板</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">决策纪要提炼</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">Task 专项工单</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">右侧把手自动激活</span>
            </div>
          </div>

          {/* Layer 2: MULTI-AGENT MATRIX */}
          <div className="tier-layer-card p-6 bg-[#0E1B18] border border-[#34D399]/30">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-3">
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 rounded-lg bg-[#34D399]/20 flex items-center justify-center text-[#34D399]">
                  <Cpu className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-bold text-[#F8FAFC]">
                    中层 · MULTI-AGENT MATRIX (多智能体协同矩阵)
                  </div>
                  <div className="text-xs text-[#64748B]">
                    群聊协作室 • 隐形导演调度 • 内部数字邮箱流转
                  </div>
                </div>
              </div>
              <span className="obs-badge obs-badge-emerald text-xs self-start sm:self-auto">
                一个房间协作接力
              </span>
            </div>
            <p className="text-xs text-[#94A3B8] leading-relaxed mb-4">
              像群聊一样的协作室。在同一个房间里 @DeepSeek 分析推理、@Claude 撰写文案、@ClaudeCode 写代码。导演系统自动调度，杜绝无限死循环。
            </p>
            <div className="flex flex-wrap gap-2 text-xs font-mono text-[#6EE7B7]">
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">RoomOrchestrator 调度</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">Agent Mail 异步发信</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">外部 Agent 动态插拔</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">统一 LLM 配置网关</span>
            </div>
          </div>

          {/* Layer 1: 100% LOCAL STORAGE & TREE */}
          <div className="tier-layer-card p-6 bg-[#1A140E] border border-[#F59E0B]/30">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-3">
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 rounded-lg bg-[#F59E0B]/20 flex items-center justify-center text-[#F59E0B]">
                  <Database className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-bold text-[#F8FAFC]">
                    底层 · 100% LOCAL STORAGE & TREE (物理资产与知识树)
                  </div>
                  <div className="text-xs text-[#64748B]">
                    SQLite WAL 本地存储 • 五层 Wiki 知识树 • 数据锁在本地
                  </div>
                </div>
              </div>
              <span className="obs-badge obs-badge-amber text-xs self-start sm:self-auto">
                100% 数据归属自己
              </span>
            </div>
            <p className="text-xs text-[#94A3B8] leading-relaxed mb-4">
              商业方案、会话历史、项目代码全部保存在你的本地硬盘中。接入 Tree 知识树，越用越懂你的习惯，换会话永不失忆。
            </p>
            <div className="flex flex-wrap gap-2 text-xs font-mono text-[#FCD34D]">
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">SQLite 关系数据库</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">Tree 五层维基系统</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">本地项目文件挂载</span>
              <span className="px-2.5 py-1 rounded bg-[#070B14] border border-[rgba(255,255,255,0.06)]">零云端隐私泄露</span>
            </div>
          </div>

        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════════════════
          4. 个人知识树 TREE 深度解析专区 (CONTEXT 终局之战)
          ══════════════════════════════════════════════════════════════════════ */}
      <section id="tree-section" className="py-24 px-6 max-w-7xl mx-auto z-10 relative">
        <div className="text-center max-w-2xl mx-auto mb-16 space-y-3">
          <div className="inline-flex items-center gap-2">
            <span className="obs-badge obs-badge-emerald">
              个人专属知识树
            </span>
          </div>
          <h2 className="text-3xl sm:text-4xl font-bold tracking-tight text-[#F8FAFC]">
            Tree —— 用户自有的本地 LLM Wiki
          </h2>
          <p className="text-[#94A3B8] text-sm leading-relaxed">
            下一场竞争是 Context 竞争。模型在商品化，而 Context 随时间复利。它属于你，不属于任何一家 AI。
          </p>
        </div>

        {/* Tree 五层 Wiki 展示卡片 */}
        <div className="grid grid-cols-1 md:grid-cols-5 gap-4 max-w-6xl mx-auto">
          {TREE_LEVELS.map((level, idx) => (
            <div
              key={idx}
              className="obs-card p-5 bg-[#0A0E1A] border border-[rgba(255,255,255,0.08)] flex flex-col justify-between"
            >
              <div>
                <div className="flex items-center justify-between mb-3 text-xs font-mono">
                  <span className="text-[#10B981] font-bold">{level.num}</span>
                  <span className="text-[#64748B]">FOLDER</span>
                </div>
                <div className="text-base font-bold text-[#F8FAFC] mb-2">
                  {level.name}
                </div>
                <p className="text-xs text-[#94A3B8] leading-relaxed mb-4">
                  {level.desc}
                </p>
              </div>

              <div className="space-y-1 pt-3 border-t border-[rgba(255,255,255,0.06)] text-[11px] font-mono text-[#64748B]">
                {level.files.map((f, i) => (
                  <div key={i} className="truncate">
                    • {f}
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>

        <div className="mt-8 text-center text-xs text-[#64748B]">
          新 AI 接入时第一句话就知道你是谁，冷启动归零。
        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════════════════
          5. 五大核心案头能力 (BENTO GRID 错落工匠魔方)
          ══════════════════════════════════════════════════════════════════════ */}
      <section id="features" className="py-24 px-6 max-w-7xl mx-auto z-10 relative">
        <div className="text-center max-w-2xl mx-auto mb-16 space-y-3">
          <div className="inline-flex items-center gap-2">
            <span className="obs-badge obs-badge-indigo">
              五大案头能力
            </span>
          </div>
          <h2 className="text-3xl sm:text-4xl font-bold tracking-tight text-[#F8FAFC]">
            围绕真实工作打造的五项武器
          </h2>
          <p className="text-[#94A3B8] text-sm leading-relaxed">
            不卖弄生僻算法名词。每一项能力，都为了解决日常工作中的真实摩擦力。
          </p>
        </div>

        {/* Bento Grid 错落网格 */}
        <div className="grid grid-cols-12 gap-6">
          {BENTO_FEATURES.map((feat) => {
            const Icon = feat.icon;
            return (
              <div
                key={feat.id}
                className={`${feat.span} obs-card obs-card-interactive p-8 flex flex-col justify-between bg-[#0A0E1A] border border-[rgba(255,255,255,0.08)]`}
              >
                <div>
                  <div className="flex items-center justify-between mb-5">
                    <div className={`w-10 h-10 rounded-lg ${feat.iconBg} flex items-center justify-center`}>
                      <Icon className={`w-5 h-5 ${feat.iconColor}`} />
                    </div>
                    <span className="obs-badge obs-badge-subtle text-xs">
                      {feat.badge}
                    </span>
                  </div>
                  <h3 className="text-xl font-bold text-[#F8FAFC] mb-2 tracking-tight">
                    {feat.title}
                  </h3>
                  <p className="text-sm text-[#94A3B8] leading-relaxed mb-6">
                    {feat.desc}
                  </p>
                </div>
                <div className="pt-4 border-t border-[rgba(255,255,255,0.06)] flex flex-wrap gap-2">
                  {feat.meta.map((item, idx) => (
                    <span
                      key={idx}
                      className="text-[11px] font-medium text-[#94A3B8] bg-[#111726] px-2.5 py-1 rounded border border-[rgba(255,255,255,0.04)]"
                    >
                      {item}
                    </span>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════════════════
          6. 体验对决：双控制台对比 (THE CONTRAST CONSOLE)
          ══════════════════════════════════════════════════════════════════════ */}
      <section id="contrast" className="py-24 px-6 max-w-7xl mx-auto z-10 relative">
        <div className="text-center max-w-2xl mx-auto mb-16 space-y-3">
          <div className="inline-flex items-center gap-2">
            <span className="obs-badge obs-badge-indigo">
              体验对决
            </span>
          </div>
          <h2 className="text-3xl sm:text-4xl font-bold tracking-tight text-[#F8FAFC]">
            传统单模型对话框 vs Eden 协同工作台
          </h2>
          <p className="text-[#94A3B8] text-sm leading-relaxed">
            从“人形搬运工”到“从容掌控者”的真实转变。
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8 max-w-5xl mx-auto">
          
          {/* 左侧：传统单模型对话框 */}
          <div className="obs-card p-6 bg-[#0B0A0E] border border-[rgba(244,63,94,0.25)] space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-[rgba(255,255,255,0.06)]">
              <span className="text-xs font-semibold text-[#F43F5E] flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-[#F43F5E]" />
                传统单聊天框模式
              </span>
              <span className="text-[11px] text-[#64748B] font-mono">FRICTION HIGH</span>
            </div>

            <div className="space-y-3 text-xs text-[#94A3B8]">
              <div className="p-3 rounded-lg bg-[#140F13] border border-[rgba(244,63,94,0.1)]">
                <div className="font-semibold text-[#F8FAFC] mb-1">复制粘贴地狱</div>
                <div>每天对着对话框复制粘贴 50 次，在 ChatGPT、Claude 和 DeepSeek 之间来回搬运 Prompt。</div>
              </div>
              <div className="p-3 rounded-lg bg-[#140F13] border border-[rgba(244,63,94,0.1)]">
                <div className="font-semibold text-[#F8FAFC] mb-1">结论失踪与健忘</div>
                <div>聊了半小时，最终决策淹没在上百条记录里；新开窗口还要重新做一次自我介绍。</div>
              </div>
              <div className="p-3 rounded-lg bg-[#140F13] border border-[rgba(244,63,94,0.1)]">
                <div className="font-semibold text-[#F8FAFC] mb-1">吐出死代码</div>
                <div>AI 给了一堆代码，还要自己找运行环境、配置依赖，产出是死的，无法即刻使用。</div>
              </div>
            </div>
          </div>

          {/* 右侧：Eden 协同工作台 */}
          <div className="obs-card p-6 bg-[#081119] border border-[rgba(16,185,129,0.3)] shadow-[0_0_30px_rgba(16,185,129,0.08)] space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-[rgba(255,255,255,0.06)]">
              <span className="text-xs font-semibold text-[#10B981] flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-[#10B981]" />
                Eden 协同工作台模式
              </span>
              <span className="text-[11px] text-[#10B981] font-mono">FLOW SEAMLESS</span>
            </div>

            <div className="space-y-3 text-xs text-[#94A3B8]">
              <div className="p-3 rounded-lg bg-[#0C1A1A] border border-[rgba(16,185,129,0.15)]">
                <div className="font-semibold text-[#F8FAFC] mb-1 flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-[#10B981]" />
                  <span>多 Agent 在同一房间自动接力</span>
                </div>
                <div>主理人派工，调研员查资料，写手接力撰写。你不用当二传手，中间过程零干预。</div>
              </div>
              <div className="p-3 rounded-lg bg-[#0C1A1A] border border-[rgba(16,185,129,0.15)]">
                <div className="font-semibold text-[#F8FAFC] mb-1 flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-[#10B981]" />
                  <span>黑板钉办与 Tree 永久记忆</span>
                </div>
                <div>结论自动钉在右侧工作板；业务认知沉淀为本地知识树，AI 越用越懂你的习惯。</div>
              </div>
              <div className="p-3 rounded-lg bg-[#0C1A1A] border border-[rgba(16,185,129,0.15)]">
                <div className="font-semibold text-[#F8FAFC] mb-1 flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-[#10B981]" />
                  <span>现场生成可运行轻应用</span>
                </div>
                <div>直接在沙箱跑起 Sheet 表格、排期看板与文档，能点击拖拽，断网也能离线保存。</div>
              </div>
            </div>
          </div>

        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════════════════
          7. 常见问答 (FAQ ACCORDION)
          ══════════════════════════════════════════════════════════════════════ */}
      <section id="faq" className="py-24 px-6 max-w-4xl mx-auto z-10 relative">
        <div className="text-center max-w-xl mx-auto mb-14 space-y-3">
          <div className="inline-flex items-center gap-2">
            <span className="obs-badge obs-badge-indigo">
              疑虑解答
            </span>
          </div>
          <h2 className="text-3xl sm:text-4xl font-bold tracking-tight text-[#F8FAFC]">
            常见问题大白话解答
          </h2>
          <p className="text-[#94A3B8] text-sm leading-relaxed">
            关于使用门槛、数据安全与核心机制的直接回答。
          </p>
        </div>

        <div className="space-y-3">
          {FAQS.map((faq, idx) => {
            const isOpen = activeFaq === idx;
            return (
              <div
                key={idx}
                className="obs-card overflow-hidden bg-[#0A0E1A] border border-[rgba(255,255,255,0.08)] transition-all"
              >
                <button
                  onClick={() => setActiveFaq(isOpen ? null : idx)}
                  className="w-full py-4 px-6 text-left flex items-center justify-between text-sm font-semibold text-[#F8FAFC] hover:text-[#818CF8] transition-colors"
                >
                  <span>{faq.q}</span>
                  <ChevronDown
                    className={`w-4 h-4 text-[#64748B] transition-transform duration-200 ${
                      isOpen ? "rotate-180 text-[#818CF8]" : ""
                    }`}
                  />
                </button>
                {isOpen && (
                  <div className="px-6 pb-4 pt-1 text-xs text-[#94A3B8] leading-relaxed border-t border-[rgba(255,255,255,0.04)] bg-[#070B14]">
                    {faq.a}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════════════════
          8. 底部行动与页脚
          ══════════════════════════════════════════════════════════════════════ */}
      <footer className="border-t border-[rgba(255,255,255,0.08)] bg-[#030712] py-16 px-6 z-10 relative">
        <div className="max-w-7xl mx-auto flex flex-col md:flex-row items-center justify-between gap-8">
          <div className="space-y-2 text-center md:text-left">
            <div className="flex items-center justify-center md:justify-start gap-2.5">
              <div className="w-7 h-7 rounded-md bg-[#6366F1] text-white flex items-center justify-center font-bold text-sm">
                E
              </div>
              <span className="font-bold text-base text-[#F8FAFC]">Eden AI</span>
            </div>
            <p className="text-xs text-[#64748B]">
              用户的个人多智能体协作工作台 • 100% 本地优先物理资产
            </p>
          </div>

          <div className="flex items-center gap-4">
            <a
              href="https://github.com/shangxiuyu/Eden-AI"
              target="_blank"
              rel="noreferrer"
              className="obs-btn-secondary text-xs py-2 px-3.5"
            >
              <Github className="w-4 h-4" />
              <span>GitHub</span>
            </a>
            <button
              onClick={handleEnterApp}
              className="obs-btn-primary text-xs py-2 px-4"
            >
              <span>{isAuthenticated ? "进入工作台" : "立即使用"}</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        <div className="max-w-7xl mx-auto mt-10 pt-6 border-t border-[rgba(255,255,255,0.06)] text-center text-xs text-[#475569]">
          Designed under Muse Aesthetic Engine • Linear-Dark Archetype
        </div>
      </footer>
    </div>
  );
}
export default LandingPage;
