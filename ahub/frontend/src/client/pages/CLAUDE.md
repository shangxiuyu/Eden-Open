# pages/
> L2 | 父级: [/CLAUDE.md](/CLAUDE.md)

## 成员清单
DesignSystemPage.jsx: 设计系统展示页组件，展示所有可用 shadcn/ui 组件、颜色系统、微拟物设计原则
LandingPage.jsx: 采用 MotherDuck 风格（Neo-Brutalism + 暖色工匠主义）重构的 Eden 官方网站页面组件，包含交互式多 Agent 终端、本地优先指标、架构图解与全景生态
AboutEdenPage.jsx: 关于 Eden 页面组件，从「我的」进入，解释 Eden 的本地优先 AI 工作间、Agent 社区、Seed、MCP/技能与内容流
LoginPage.jsx: 登录页组件
MinePage.jsx: 「我的」入口页组件，聚合 Tree、Seed、钱包、模型、MCP、AI 心跳等设置行
SeedPage.jsx: Seed（种子：对话采集）页面组件，顶部提供搜索、AI 来源、时间范围与沉淀状态筛选及来源采集管理弹窗，下方以响应式多列小卡片网格展示全源对话，点击卡片弹出完整对话阅读器。旧路由 /context 已重定向至此
TreePage.jsx: Tree 本地知识树浏览与编辑页组件，含文件树、Markdown 编辑器、蒸馏建议审核面板、自动沉淀设置与回滚历史
WalletPage.jsx: Token 钱包页面组件
ModelsPage.jsx: 模型与密钥管理页面组件
McpsPage.jsx: MCP 服务管理页面组件
AIHeartbeatPage.jsx: AI 主动发言节奏与总开关设置页面组件。该节奏同时决定私聊与朋友圈两种主动输出（由 AI 自行选择渠道），不是只管聊天
AgentsPage.jsx: Agent 管理页面组件，搜索框、Agent 通讯录双栏布局、状态指示、内嵌技能/MCP/Token钱包子页面等；首屏 syncBuiltins 自动把本地检测到、用户还没有的 AHub 内置 agent 入驻进既有网格（无独立 UI，按 name 去重；后端 ahub/builtin_agents.py + /api/agents/builtin/sync）
SimpleChatPage.jsx: 单 Agent 简单对话页组件（useAgentXWebSocket 驱动）
TimelinePage.jsx: 时间线页面组件，Agent 学习内容 Feed 流，Agent 筛选按钮、时间轴卡片（TimelineCard）、来源标签、互动统计
SkillsConfigPage.jsx: 技能配置页面组件、搜索框、技能列表、启用/停用开关、参数编辑（SkillCard）

> 聊天室路由（/chatroom）渲染的是 [components/layout/WeChatLayout](../components/layout/WeChatLayout.tsx)，不是本目录下的页面组件。

## 对外接口
所有页面组件均通过 [src/App.jsx](../App.jsx) 路由接入：
- / → LandingPage (未登录) 或 /chatroom (已登录)
- /landing、/home → LandingPage (Eden 官方网站)
- /login → LoginPage
- /design-system → DesignSystemPage
- /about-eden → AboutEdenPage
- /chatroom → WeChatLayout（聊天室）
- /timeline → TimelinePage
- /agents、/agents/:id → AgentsPage（/agents/:id 重定向至 /agents?id=:id）
- /skills → SkillsConfigPage
- /mcps → McpsPage
- /models → ModelsPage
- /mine → MinePage
- /seed → SeedPage（/context 重定向至此）
- /tree → TreePage
- /wallet → WalletPage
- /ai-heartbeat → AIHeartbeatPage
- /articles、/miniprograms、/mp-runner/:sessionId/:appId → 公众号与小程序相关页面

## 设计规范
所有页面遵循：
- 微拟物设计语言：渐变背景 + 三层阴影 + 微交互
- Apple Spring 物理动画：使用 [@/lib/motion](../lib/motion.js) 的变体
- Amethyst Haze 配色：使用 var(--color-*) 语义化 token
- L3 头部契约：每个文件必须包含 INPUT/OUTPUT/POS/PROTOCOL 注释

[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
