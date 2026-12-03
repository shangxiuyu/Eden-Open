---
name: calendar
description: Eden 智能人机协同日历与时间管理中枢。支持 AI 自主排期与待办（AI 像真人一样给自己设定跟进、反思重写与异步长任务）、每日定时任务（如每日 08:30 微信群摘要）、创建人 (Creator) 与执行人 (Assignee) 双角色指派、后台静默自治执行与交付产物归档、待办时间块（Time-blocking）、公历/农历/节气/节假日视图与 .ics 导出。
---

# Calendar (日历与人机协同调度中枢)

日历小程序是 Eden 平台的核心时间与任务协作中枢，它不仅是人类记录会议的日程表，更是 **AI 像真人一样规划自己未来行为的手账本**，以及**每日定时任务的透明仪表盘**。

## 🎯 核心场景矩阵

| 场景模式 | 创建人 (`creator`) | 执行人 (`assignee`) | 行为模式与业务价值 |
|---|---|---|---|
| **① AI 自主排期与待办任务** | 🤖 某个 Agent (如 Claude / 管家) | 🤖 该 Agent 自身 | **【真人感核心】** 当回答不满意、需要 2 小时后跟进关怀用户、或大任务跨期执行时，AI 主动调用 `schedule_self_task` 给自己定日程，到达时间系统后台自动静默执行并交付结果。 |
| **② 每日定时任务流水线** | 👤 用户 / 系统 | 🤖 专属 Agent (如微信小微) | 设定周期性任务（如每天 08:30 自动提炼微信核心群与公众号精华）。任务每天自动作为时间块投影在日历上，到点后台自动触发执行并沉淀结果。 |
| **③ 用户派发给 AI** | 👤 用户 (`user`) | 🤖 指定 Agent | 用户指定 AI 在特定时间块执行调研、编写代码、生成总结，并回写交付物。 |
| **④ AI 主动建议排期** | 🤖 某个 Agent | 👤 用户 (`user`) | AI 在阅读完用户任务、共读心得或行程规划后，主动为用户创建日程建议。 |
| **⑤ 经典自我规划** | 👤 用户 (`user`) | 👤 用户 (`user`) | 经典的个人会议、工作专注与生活时间块管理。 |

## 🛠️ API 端点与工具接口

### 1. `schedule_self_task` (AI 自主定时排期与待办)
- **路径**: `POST /api/agent/schedule-self-task`
- **核心执行准则（何时主动建待办）**:
  1. **承诺了未来动作**：在回复中说了“稍后给你整理”、“晚点发你”、“等跑完我来看”等，当场建待办，杜绝空头支票；
  2. **对话出现明确未来节点**：用户提到了会议、出行、重要节点、任务截止等，到点需要跟进、核对或推进下一步；
  3. **不宜当场硬等的事情**：任务需要外部耗时（状态刷新、长耗时调研、跨系统处理），主动排一个延后检查待办；
  4. **对话态度**：顺口自然交代一句（如“我记在日程上了，下午4点我来看结果”），杜绝客服腔请示；当场能解决的当场搞定，闲聊无后续不建。
- **参数**:
  - `title`: 任务标题 (必填)
  - `intent`: 排程意图 (`self_followup` | `deep_refinement` | `async_research` | `task_reminder`)
  - `delay_minutes`: 延后多少分钟执行 (如 `120`)，与 `execute_at` 二选一
  - `execute_at`: 具体执行时间 (`YYYY-MM-DD HH:MM`)
  - `duration_minutes`: 占用日历时间块时长 (默认 30)
  - `agent_id`: 执行的 Agent ID
  - `agent_name`: Agent 昵称
  - `ai_prompt`: 到期执行的具体指令
  - `notes`: 给用户查看的事项说明

### 2. `manage_automations` (每日/每周定时自动化流水线)
- **查询自动化列表**: `GET /api/automations`
- **创建/更新自动化**: `POST /api/automations`
  - 参数: `title`, `cron_time` (如 "08:30"), `recurrence` ("daily"|"workdays"|"weekends"), `duration_minutes`, `ai_prompt`, `assignee`
- **切换启用/停用**: `POST /api/automations/toggle` (参数: `id`)
- **删除自动化**: `POST /api/automations/delete` (参数: `id`)

### 3. `list_events` (查询日程与时间块)
- **路径**: `GET /api/events`
- **参数**:
  - `start_date`: 起始日期 (`YYYY-MM-DD`)
  - `end_date`: 结束日期 (`YYYY-MM-DD`)
  - `task_type`: 过滤类型 (`all` | `user` | `ai_self_task` | `automation`)
  - `category`: 标签 ID (`work` | `meeting` | `important` | `study` | `personal`)
  - `query`: 搜索关键词
- **特性**: 会自动将每日定时流水线虚拟展开到所查日期的每一个时间块中。

### 4. `create_event` (创建常规人机协同日程)
- **路径**: `POST /api/events`
- **参数**: `title`, `start_time`, `end_time`, `category`, `creator`, `assignee`, `ai_prompt`, `description`

### 5. `execute_ai_event` (手动触发 AI 执行并回写交付物)
- **路径**: `POST /api/events/execute-ai`
- **参数**: `id` (事件ID), `prompt` (可选指令)

### 6. `get_pending_ai_tasks` (查询 AI 待执行任务)
- **路径**: `GET /api/agent/pending-tasks`
