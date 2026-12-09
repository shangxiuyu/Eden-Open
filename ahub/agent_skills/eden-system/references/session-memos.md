# 会话插件

插件是当前会话右侧栏的持久化信息入口（写入即毫秒级通过 WebSocket 自动激活前端面板呈现）：

- **`blackboard`（黑板）**：研讨共识、阶段性拍板结论、架构方案要点与 Action Items 待办清单。
- **`task`（支线任务）**：独立长任务规约、技术需求规格说明(Spec)草稿与分步执行追踪底稿。
- **`approval`（案头审批）**：AI 权限申请、敏感操作审批、方案二选一与 Ask User 决策案头插件。
- **`tree`（知识树案头）**：跨会话长期认知资产在右侧栏的快捷挂载。

```bash
# 列出当前会话插件
eden memo list

# 读取黑板或 Task
eden memo get blackboard
eden memo get task
eden memo get approval

# 1. 覆盖或追加黑板/任务 Markdown 内容
eden memo save blackboard '{"content":"### 结论\n- ...","mode":"overwrite"}'

# 2. 发起审批与决策（approval 案头插件，前端会自动置顶渲染并提供可点击的审批按钮）：
eden memo save approval '{"content":"{\"question\":\"【权限申请】是否允许执行相应操作？\",\"detail\":\"⚠️ 风险提示：此操作将变更关键数据。\",\"options\":[{\"label\":\"✅ 批准执行\",\"isRecommended\":true},{\"label\":\"❌ 拒绝授权\",\"isRecommended\":false}]}","mode":"overwrite"}'
```

审批插件规范说明：
- `approval`（`eden.builtin.question`）为 JSON 结构，`content` 必须是包含 `question`、`detail`（可选）与 `options` 选项数组（每个选项含 `label` 与可选的 `isRecommended`）的 JSON 字符串。
- 写入后系统会通过 WebSocket 实时广播，前端将自动点亮右侧栏「审批」并浮现置顶卡片供用户直接点击决策。
- 用户做出裁决后，AI 再次 `memo get approval` 即可拿到 `status`（如 `approved`/`rejected`）、`decidedOption` 与 `feedback`。

