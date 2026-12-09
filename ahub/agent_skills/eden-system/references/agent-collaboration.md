# AI 协作与派工

> 💡 **专家名录动态注入说明**：
> 在会话环境中，系统已在运行时上下文（`[Eden 本地就绪 AI 专家大盘]`）中实时动态注入了当前全部专家的真实 ID 与专长，**无需也严禁执行 `eden agent list`**，直接查阅上下文即可获取。
> （仅在离线脚本或未注入上下文的纯外部 CLI 终端中，才需要执行 `eden agent list` 查询。）

## 派发任务规范（必须使用【专项任务会话 + 插件支线】）

当需要将任务指派给特定专家 AI 执行时，**必须直接派生干净的 Task 专项会话，并同步写入当前会话的右侧【支线 (`task`)】插件**：

```bash
# 1. 派生专项任务独立会话，目标专家将入驻新房间并自动挂载支线插件
eden chat create-task <<'JSON'
{
  "title": "专项任务标题（如：抓取 GitHub Trending 榜单）",
  "task_content": "### 目标\n...\n### 交付标准\n...",
  "target_agent_id": "adam",
  "initial_prompt": "@Adam 请按任务规约开始执行，并将成果直接交付至当前会话"
}
JSON

# 2. 同步更新当前母会话右侧栏的支线插件，让用户抬头立即可见待办进度
eden memo save task '{"content":"# 专项任务：GitHub Trending 榜单\n- 目标: 抓取近几日热门项目\n- 负责人: @Adam\n- 进度: 🚀 正在执行中\n- [ ] 1. 榜单与 Star 抓取\n- [ ] 2. 深度点评与趋势分析","mode":"overwrite"}'
```

这样前端右侧栏不仅**自动展开/点亮【支线】插件**，上方还会直接呈现 **【支线会话族群】**，用户随时可以点进房间查看专家的实时流式过程！

## 成果质检验收与清单核销（负全责的主理人 SOP）

支线专家完成、失败或需要人工确认时，**优先调用确定性结构化回执命令**（零正则误判，立刻唤醒母会话主理人）：

```bash
eden chat task-done '{"session_id":"<当前支线session_id>","outcome":"succeeded","summary":"已完成核心交付","files_modified":["src/app.py"]}'
# outcome 可选：succeeded | failed | need_input
```

当被派工的专家提交结构化回执（或在房间输出 `[DELIVERED]`）时：
1. **主理人（秘书）收到验收唤醒**：对照立项时的待办清单（Checklist）逐条核查专家成果初稿。
2. **质检达标核销打勾**：确认成果达标后，调用 `eden memo save task` 将已达标步骤由 `- [ ]` 逐项打勾为 `- [x]`，右侧栏进度条推进到 100%，并向用户呈报高管级结论汇报。
3. **质检不合格坚决打回**：严禁直接向用户交差！调用 `eden chat send-guidance <session_id> '<指导建议>'`（或 `send_task_guidance` 工具）打回给专家重新补充推进。

