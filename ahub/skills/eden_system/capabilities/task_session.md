# 专项任务会话 (`task_session`)

当当前讨论已经形成明确任务，需要在干净会话中交由当前或其他 Agent 执行时，创建专项任务会话。

## 可用工具

- `list_my_agents(query?, capability?, include_self?)`：查看当前 Eden 用户下有哪些可协作 AI、各自 ID、能力和状态。
- `create_task_session(title, task_content, agent_id?, initial_prompt?, source_session_id?)`：创建新会话，挂载 Task 与黑板，并把任务规约写入 Task 入口。

Task 是一个完整任务功能：专项会话、右侧栏 Task 入口和任务规约属于同一能力。它会复用会话插件作为存储与展示机制，但不因此归入通用插件 CRUD。

## 使用规则

- 只在任务范围、交付物和验收标准已经足够明确时创建。
- `task_content` 应包含目标、已知背景、约束、交付物和验收标准，不要复制无关聊天流水账。
- 指派其他 Agent 前先使用 `list_my_agents` 确认真实 ID 和能力，不要猜名称。
- 新会话建立后，后续进度属于新会话；原会话保留来源锚点。
