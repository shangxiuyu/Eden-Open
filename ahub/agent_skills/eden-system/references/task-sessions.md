# 专项任务会话

当讨论已经形成明确任务，需要在干净会话中执行时创建 Task 会话：

```bash
eden chat create-task <<'JSON'
{
  "title": "专项任务标题",
  "task_content": "### 目标\n...\n### 约束\n...\n### 验收标准\n...",
  "target_agent_id": "可选的真实 Agent ID",
  "initial_prompt": "请按 Task 规约开始执行"
}
JSON
```

Task 是一个完整功能，专项会话、右侧栏 Task 入口和规约属于同一能力；便签只是其存储和展示机制。创建前应明确目标、交付物和验收标准。需要其他 AI 接手时，先查 Agent 名录，不要猜 ID。

