# 部署或接入小程序

部署前先与用户确认：

1. 应用仅供人使用，还是允许 AI 调用；分别对应 `human-only` 和 `agent-allowed`。
2. AI 应能用它完成哪些任务。按用户意图设计少而清晰的 `scenarios`，再映射到实际 `actions`/`apiActions`。

模式由 Manifest 自动推导：

- `static`：没有 `backend.command`，纯前端应用。
- `managed`：有 `backend.command`、没有 `backend.cwd`，后端源码通过 `backend_files` 部署。
- `linked`：同时有 `backend.command` 和绝对路径 `backend.cwd`，直接连接现有本地项目，不复制项目。

每个应用都应通过 `skill_md` 携带自己的完整 `SKILL.md`，说明场景、流程、限制和交付方式。省略时 Eden 会根据 Manifest 生成基础说明；更新已有应用时会保留原说明。

```bash
eden deploy <<'JSON'
{
  "app_id": "my-app",
  "name": "应用名称",
  "description": "一句话说明",
  "exposure": "agent-allowed",
  "app_json": "{...}",
  "index_html": "<!doctype html>...",
  "skill_md": "---\nname: eden-mini-program-my-app\n..."
}
JSON
```

前端声明的每个 `action` 必须在实际页面的 `mp_action` 分支中一一实现，并处理 `syncState`。后端必须读取 Eden 注入的 `PORT`、绑定 `127.0.0.1`；`healthPath` 必须是本地绝对路径片段（以 `/` 开头），不能是完整 URL。

