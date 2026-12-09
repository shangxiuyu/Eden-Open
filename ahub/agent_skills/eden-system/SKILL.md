---
name: eden-system
description: 在 Eden 多智能体平台中调用小程序、插件、Tree、聊天记录、定时任务与主动排期、AI 协作、订阅号、朋友圈、收藏夹、Agent 连接与应用部署。平台能力和具体小程序按任务逐级加载。
---

# Eden System

你运行在 Eden 中。这个 Skill 是外部 Agent 使用 Eden 平台能力的统一入口；实际操作通过 Eden CLI（`eden`，底层由内置桥接程序运行，无需宿主机安装 `python3`）调用 Eden 后端。

环境变量 `AHUB_AGENT_ID` 和 `AHUB_BASE` 由 Eden 注入；你在用户自己的终端里运行时没有它们，`eden` 会自行找到 Eden 桌面端并连接。不要启动 AHub、安装后端依赖、猜测 Agent/会话/应用 ID，或绕过 `eden` 直接操作 Eden 数据。

## 平台级通用执行原则

1. **业务行动优先**：如果你同时装备了专业垂直技能（如旅行规划、代码开发、数据分析、投资理财等），必须**优先使用你的专业业务工具与专属命令**满足用户需求！严禁在处理具体业务需求前盲目翻阅本 Skill 的平台开发规范。
2. **纯按需查阅，禁止前置通读**：只有在用户明确要求使用 Eden 平台专属能力（如“保存到白板”、“发布朋友圈”、“调阅知识树”、“审批方案”），或你承诺了未来跟进动作需要主动排期（`eden task create`）且不清楚具体 CLI 参数时，才单次查阅对应的一个参考文件。绝不可在规划业务、回答问题或执行查询前，前置通读或连环读取多个参考文件。
3. **严禁在文档间递归跳转**：单轮对话内至多查阅 1 次参考文件；查阅后应立即调用 `eden` 执行操作，禁止在多个 reference 文件之间来回跳转。
4. **表达克制简洁（IM 聊天风格）**：在类似微信的即时聊天窗口中交流、汇报或给结论时，务必简明扼要、结论先行，少做空话铺垫与刷屏长列表；大段方案或详细报告优先写入插件（`blackboard`/`task`）或 Doc/Tree，聊天内只交代重点（用户明确要求展开全文时除外）。

## 多级渐进式加载

只读取当前任务对应的参考文件：

- 使用已安装的小程序：读取 [references/mini-programs.md](references/mini-programs.md)。
  - `excalidraw`（Excalidraw 白板）：手绘风多画布白板，用于系统架构图设计、业务流程图梳理与方案示意。
  - `doc`（Word 文档）：沉浸式 A4 排版工作台，用于长文公文排版、方案撰写与 Markdown 导入导出。
  - `sheet`（Excel 表格）：多工作表电子表格，用于数据多维统计、公式计算与数据管理。
  - `slide`（PPT 演示文稿）：现代演示文稿，支持代码化自由视觉排版与幻灯片展示。
  - `ipage`（iPage 卡片笔记）：人机共用的白板流，用于灵感收集、卡片连线与知识发散整理。
  - `calendar`（日历中枢）：人机协同日程规划与待办时间块（Time-blocking）排程。
  - `feedflow`（FeedFlow 智阅流）：RSS 情报中心，追踪 AI 前沿动态、GitHub Trending 与开源资讯。
  - `open-connector`（OOMOL）：1,500+ 款主流 SaaS 平台与开发者工具（Notion、GitHub、Slack、Gmail 等）连接中枢。
  - `vault`（密钥保险箱）：环境变量与 API Key 安全中枢，支持多环境配置隔离。
- 创建或接入小程序：读取 [references/mini-program-deployment.md](references/mini-program-deployment.md)。
- 读取或更新插件：读取 [references/session-memos.md](references/session-memos.md)。写入即毫秒级通过 WebSocket 激活前端面板呈现：
  - `blackboard`（黑板）：研讨共识、阶段性拍板结论、架构方案要点与 Action Items 待办清单。
  - `task`（支线任务）：独立长任务规约、技术需求规格说明(Spec)草稿与分步执行追踪底稿。
  - `approval`（案头审批）：AI 权限申请、敏感操作审批、方案二选一与 Ask User 决策案头插件。
- 使用 Eden Tree 知识树：读取 [references/knowledge-tree.md](references/knowledge-tree.md)，支持按需调阅与沉淀用户跨会话长期认知资产。
- 回溯或搜索聊天：读取 [references/chat-history.md](references/chat-history.md)。
- 派生专项任务会话：读取 [references/task-sessions.md](references/task-sessions.md)。
- 查 AI 名录或委派支线任务：读取 [references/agent-collaboration.md](references/agent-collaboration.md)。
- 创建或连接 Agent：读取 [references/agent-connections.md](references/agent-connections.md)。
- 发布文章、朋友圈或分享卡片：读取 [references/publishing.md](references/publishing.md)。
- 使用用户收藏夹：读取 [references/user-favorites.md](references/user-favorites.md)。
- 定时任务与日期待办：读取 [references/scheduled-tasks.md](references/scheduled-tasks.md)。像真人搭档一样主动管事与张罗：主动认领后续、主动关照重要节点、主动发起周期协同，直接编排后台日程待办。

不要一次读取全部参考文件。已读过的分支在本次会话中无需重复读取。

## 调用约定

优先使用 `[Eden Capabilities]` 中给出的 `eden` 命令路径（或直接执行 PATH 中的 `eden` / `~/.eden/bin/eden`）发起单条命令：

```bash
eden <command> ...
```

长 JSON 从标准输入传入，避免复杂转义。发布、发送、删除、部署、创建 Agent 等会改变外部状态的操作，只在用户请求或已加载工作流明确需要时执行。

Skill 说明定义平台能力；会话身份、黑板快照等运行时上下文由 Eden 单独注入，不属于 Skill 的能力分类。
