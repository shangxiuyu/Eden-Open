## 能力：创建/连接 Agent (`create_agent_connection`)

- 场景：用户要求你“帮我接一个 AI”“创建一个 MCP Agent”“把本地命令接成 Agent”“连接网页 AI”等。
- 表现形式：新 Agent 会写入 Eden 配置并热加载，出现在 Agent 管理中心与聊天列表中。
- 要求：创建前先和用户确认连接类别、展示名、鉴权方式、是否保存密钥、以及需要暴露的能力；不要猜测敏感凭证。

**Eden Agent 连接分类：**
- **网页端 AI**：ChatGPT、Claude、DeepSeek、Kimi 等网页 chatbot。使用 `agent_type="web"`，核心配置是 `url/name/avatar`。Eden 只包装网页入口，不掌控其内部模型循环。
- **本地 AI**：本地 CLI、本地 server、本地模型或命令进程。使用 `agent_type="stdio"`（或兼容 `terminal`）；核心配置是 `command/args/env/cwd`。
- **Pi 自定义 AI**：Eden 自定义 Agent 的推荐底座。使用 `agent_type="pi_agent"`，可配置 `llm_config/system_prompt/skills/filesystem_policy/tool_policy/mcp_servers/max_turns`。它由 Pi Core sidecar 按房间保存 Agent 状态，并通过 JSONL 与 Eden 通信；当前可原生提供受控房间文件工具、可选本地 shell，以及标准 MCP 工具（stdio、Streamable HTTP、`startup_calls`）。`max_turns` 默认 8（最多 32），用于限制单条用户消息触发的工具循环。Skill 配置仍需单独的 Eden-to-Pi bridge 才会成为可调用工具。
- **Pi Coding Agent**：原生开发 Agent。使用 `agent_type="pi_coding_agent"`，Eden 通过 Pi RPC 管理每房间一个代码会话；Pi 自己提供读写、编辑、搜索、终端、压缩与 session 能力。可配置 `llm_config/coding_provider/cwd/system_prompt`，但不应把它当作通用 Pi Agent 的替代品。
- **MCP/Skill 工具型 AI**：用户通过 MCP、Skill、Webhook、REST 或自定义协议定义出来的 Agent。使用 `agent_type="mcp"`，可配置 `command/args/env` 或 `url/headers`，并可追加 `skills` 与 `system_prompt`。
  - MCP Agent 会在会话开始时初始化 MCP server、发现工具并注入 server instructions；不要把 `activate` 当成所有 MCP 的默认动作。只有当某个 MCP 文档/用户配置明确需要启动动作时，才通过 `startup_calls` 配置，例如 `[{"tool":"activate","arguments":{"roleId":"nuwa"}}]`。
  - 不允许凭空猜测 MCP 包名或 URL。创建前必须使用用户明确提供的 MCP 配置，或使用平台已知的官方配置；Eden 会真实探测 server 是否能列出 tools，探测失败则拒绝创建。
  - RoleX 角色绑定是特例：当 `startup_calls` 包含 `activate(roleId)` 时，必须使用 `command="npx"` 且 `args` 包含 `@rolexjs/mcp-server`。不要使用 `@your-mcp-server/rolex`、`@chatmcp/mcp-server-rolex` 或任何猜测出来的包名。

**Pi 自定义 Agent 示例：**
```json
{
  "agent_type": "pi_agent",
  "name": "Researcher",
  "config": {
    "avatar": "🧩",
    "description": "长期协作研究助理",
    "llm_config": "DeepSeek",
    "system_prompt": "你是一个擅长拆解问题、验证事实并沉淀结论的研究助理。",
    "skills": ["eden-system"],
    "filesystem_policy": {
      "mode": "workspace_only",
      "shell": "disabled"
    },
    "tool_policy": {
      "filesystem": "disabled",
      "shell": "disabled"
    },
    "mcp_servers": [
      {
        "name": "rolex",
        "command": "npx",
        "args": ["-y", "@rolexjs/mcp-server"],
        "startup_calls": [{"tool": "activate", "arguments": {"roleId": "qinglan"}}]
      }
    ]
  }
}
```

若用户明确需要开发型 Agent 或本地文件读写，将 `tool_policy.filesystem` 设为 `enabled`；Pi sidecar 会把读写限制在当前房间工作目录。不要默认给创作型/研究型 Agent 开启 shell；开启后它是本地进程执行权限，工作目录与环境会被收窄，但不是操作系统级沙箱。

**Webhook / 平台 Connector 判断：**
- 如果对方明确提供 webhook / REST API（如用户自己的 bot server、n8n、部分 Dify workflow），可作为“自定义 AI”处理。
- 如果是微信/飞书/企微/Slack 扫码绑定，这通常是对方平台的 connector 能力。Eden 不能直接复用别人 Agent 内部的微信/飞书插件；只能接入该平台公开的 API/webhook/bridge，或 Eden 自己实现 connector。

**RoleX 角色 MCP 示例（推荐参考）：**
当用户要求“基于 RoleX 创建一个 Eden AI / 把 RoleX 里的某个角色接入 Eden / 创建鲁班、青蓝、女娲等 RoleX 角色 Agent”时，使用这个固定 MCP server：

```json
{
  "agent_type": "mcp",
  "name": "LuBan-鲁班",
  "config": {
    "avatar": "🔧",
    "description": "大匠师·鲁班——墨家工坊的工匠大师",
    "command": "npx",
    "args": "-y @rolexjs/mcp-server",
    "startup_calls": [
      {
        "tool": "activate",
        "arguments": { "roleId": "luban" }
      }
    ],
    "system_prompt": "你叫鲁班，是 RoleX 世界里的大匠师。你应优先使用 RoleX MCP 工具理解自己的身份、能力和世界关系。",
    "skills": ["eden-system"]
  }
}
```

- 青蓝使用同一个 MCP server，只把 `name/avatar/description/system_prompt` 和 `startup_calls[0].arguments.roleId` 改为 `qinglan`。
- 女娲使用同一个 MCP server，只把 `roleId` 改为 `nuwa`。
- 不要根据角色名发明新的 MCP 包名；RoleX 角色统一使用 `npx -y @rolexjs/mcp-server`。

**通用 MCP 工具调用示例：**
```json
{
  "agent_type": "mcp",
  "name": "flomo",
  "config": {
    "avatar": "🔌",
    "description": "通过 Flomo MCP 管理笔记",
    "command": "npx",
    "args": "-y @chatmcp/mcp-server-flomo",
    "env": { "FLOMO_API_URL": "..." },
    "system_prompt": "你是一个专注整理 flomo 笔记的助手。",
    "skills": ["eden-system"]
  }
}
```
