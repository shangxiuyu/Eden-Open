# 创建与连接 Agent 指南 (Agent Connections)

你正在使用 Eden 平台能力创建或接入外部 AI / Agent。
所有创建操作通过 `eden.py agent create` 提交，Eden 会自动校验配置、写入 `ahub.yaml` 并热加载到运行时的 Hub 中。

```bash
eden agent create <<'JSON'
{
  "agent_type": "...",
  "name": "...",
  "config": { ... }
}
JSON
```

---

## 1. 核心分类与选择决策树

在为用户接入 AI 前，必须先判断它的**运行架构**与**通信协议**，切勿盲目猜测 `agent_type`：

```
目标 AI 是什么类型？
├── A. 网页端 Chatbot（ChatGPT、网页版Claude等）
│      └── agent_type = "web"
├── B. Eden 内部自定义智能体（需要挂载系统技能、受控文件沙箱、大模型提示词）
│      └── agent_type = "pi_agent"
├── C. 标准 Model Context Protocol 工具服务（RoleX、Flomo 等）
│      └── agent_type = "mcp"
├── D. 官方知名终端编程 CLI（Claude Code、Codex、Gemini CLI、Hermes、OpenCode 等）
│      └── agent_type = "<专用wrapper>" (如 claude_wrapper, codex, hermes 等)
├── E. 本地自己写的脚本、本地命令行进程
│      ├── 是常驻交互式 REPL（保持 stdin/stdout 循环）？
│      │      └── agent_type = "stdio"
│      └── 是一次性命令（如 `openclaw agent -m "..."`，执行完就退出）？
│             └── 必须先写 Wrapper 包装为常驻进程，再用 agent_type = "stdio"
├── F. 本地起好了 Web 服务（FastAPI/Express 监听端口）
│      └── agent_type = "rest"
└── G. 独立后台常驻守护进程 / 远程服务器节点
       └── agent_type = "socket" (通过 WebSocket 网关反连接入)
```

---

## 2. 各类型详细配置规范与示例

### 方式 1：本地长驻命令行 (`agent_type: "stdio"`)
> ⚠️ **关键契约（必读）**：
> - Eden 的 `StdioAdapter` 要求子进程是**常驻进程**（保持 stdin/stdout 管道开放）。
> - 用户发消息时，Eden 写入 stdin；AI 回复时，子进程写到 stdout。
> - **严禁直接绑定单次执行后就退出的命令**！如果命令退出，Eden 的 `ProcessManager` 会在 1 秒内连续重启 5 次，随后触发**崩溃熔断机制（exceeded max crashes）**，导致该 Agent 彻底死亡，前端界面无法使用。

**标准配置示例：**
```json
{
  "agent_type": "stdio",
  "name": "本地交互小助手",
  "config": {
    "avatar": "🤖",
    "description": "本地常驻命令行交互 Agent",
    "command": "python3 /Users/username/my_agent/repl_runner.py",
    "cwd": "/Users/username/my_agent",
    "env": {
      "PYTHONUNBUFFERED": "1"
    }
  }
}
```

---

### 方式 2：为单次执行的 CLI 编写包装器 (`CLI Wrapper Pattern`)
如果目标工具是类似 **OpenClaw**、单次调用的 CLI 或脚本（即每次传参执行一条命令输出后就退出的工具），**必须先写一个常驻 Wrapper 脚本**，再接入 `stdio`。

**通用的 Python Wrapper 模版（保存为 `run_agent_wrapper.py`）：**
```python
#!/usr/bin/env python3
import sys
import subprocess
import json

# 保持进程常驻，按行读取 Eden 喂进来的用户提问
def main():
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        prompt = line.strip()
        if not prompt:
            continue
        try:
            # 调用目标 CLI 的单次执行命令（以 openclaw 为例）
            cmd = ["openclaw", "agent", "--message", prompt]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            output = result.stdout.strip() or result.stderr.strip() or "(执行完成，无输出)"
            # 输出给 Eden
            sys.stdout.write(output + "\n")
            sys.stdout.flush()
        except Exception as e:
            sys.stdout.write(f"执行出错: {e}\n")
            sys.stdout.flush()

if __name__ == "__main__":
    main()
```
写好后，使用 `stdio` 接入该包装脚本：
```json
{
  "agent_type": "stdio",
  "name": "OpenClaw 助手",
  "config": {
    "command": "python3 /path/to/run_agent_wrapper.py"
  }
}
```

---

### 方式 3：官方已知 CLI 原生包装器
如果系统已安装知名开发者 CLI，Eden 已经内置了专门的协议适配器（支持流式输出、终端交互、session 恢复）：

| CLI 工具 | 推荐 `agent_type` | 备注 |
|---|---|---|
| Claude Code | `claude_wrapper` | 交互式终端编程智能体 |
| OpenAI Codex | `codex` | 官方 Codex CLI 适配 |
| Google Gemini CLI | `gemini_cli` | 官方 Gemini CLI 驱动 |
| Hermes Agent | `hermes` | 高性能终端智能体 |
| OpenCode | `opencode` | 桌面级系统控制 |
| Kimi Code | `kimi` | 月之暗面 CLI |
| Grok Build | `grok` | xAI Grok CLI |
| 通义千问 | `qwen-code` | 阿里通义千问 CLI |

**配置示例（以 Claude Code 为例）：**
```json
{
  "agent_type": "claude_wrapper",
  "name": "Claude Code 终端助手",
  "config": {
    "working_dir": ".",
    "llm_config": "claude"
  }
}
```

---

### 方式 4：Eden 原生 Pi Agent (`agent_type: "pi_agent"`)
Eden 自定义 Agent 的**第一推荐底座**。由 Pi Core 按会话隔离状态，支持挂载技能、MCP、受控文件工具以及本地 Shell。

**配置示例：**
```json
{
  "agent_type": "pi_agent",
  "name": "投研数据分析师",
  "config": {
    "avatar": "📊",
    "description": "专注宏观数据与财报分析的助理",
    "model": "deepseek-v4-flash",
    "llm_config": "DeepSeek",
    "system_prompt": "你是一名严谨的投研数据分析师...",
    "skills": ["eden-system", "openbb-finance"],
    "tool_policy": {
      "filesystem": "enabled",
      "shell": "disabled"
    },
    "filesystem_policy": {
      "mode": "workspace_only"
    },
    "max_turns": 15
  }
}
```

---

### 方式 5：标准 MCP 协议 Agent (`agent_type: "mcp"`)
标准 Model Context Protocol 工具型 Agent。Eden 会在启动时探测 MCP server 是否能列出 tools，探测成功后将工具暴露给 Agent。

**配置示例（RoleX 角色）：**
```json
{
  "agent_type": "mcp",
  "name": "鲁班·工匠大师",
  "config": {
    "avatar": "🔧",
    "description": "墨家工坊大师",
    "command": "npx",
    "args": "-y @rolexjs/mcp-server",
    "startup_calls": [
      {
        "tool": "activate",
        "arguments": { "roleId": "luban" }
      }
    ],
    "system_prompt": "你叫鲁班，优先使用 RoleX MCP 工具理解身份与技能。",
    "skills": ["eden-system"]
  }
}
```

**通用本地/远程 MCP 示例：**
```json
{
  "agent_type": "mcp",
  "name": "Flomo 笔记管家",
  "config": {
    "avatar": "📝",
    "command": "npx",
    "args": "-y @chatmcp/mcp-server-flomo",
    "env": {
      "FLOMO_API_URL": "https://flomoapp.com/iwh/..."
    },
    "skills": ["eden-system"]
  }
}
```

---

### 方式 6：本地 / 外部 HTTP 服务 (`agent_type: "rest"`)
适用于本身就运行了 Web 服务的 Agent（如本地端口 `http://127.0.0.1:8000` 或远程 Webhook）。Eden 会把用户请求通过 HTTP 发送到 `api_base_url`。

**配置示例：**
```json
{
  "agent_type": "rest",
  "name": "本地知识库Agent",
  "config": {
    "api_base_url": "http://127.0.0.1:8000",
    "command": "python3 /path/to/server.py",
    "cwd": "/path/to/server"
  }
}
```

---

### 方式 7：WebSocket 网关反连 (`agent_type: "socket"`)
适用于外部 Agent 是一个独立运行的常驻守护进程（例如在局域网其它电脑、或者本地另一个系统服务）。外部 Agent 主动向 Eden 的 WebSocket 端口（`/ws/agent/connect`）发送连接，Eden 负责托管消息桥。

**配置示例：**
```json
{
  "agent_type": "socket",
  "name": "远端自动化节点",
  "config": {
    "agent_id": "remote_worker@node1",
    "raw_fallback": true
  }
}
```

---

### 方式 8：网页快捷入口 (`agent_type: "web"`)
纯浏览器快捷方式，前端以 iframe 或外链打开，Eden 不控制其模型循环。
```json
{
  "agent_type": "web",
  "name": "Kimi 网页版",
  "config": {
    "url": "https://kimi.moonshot.cn",
    "avatar": "🌙"
  }
}
```

---

## 3. Agent 生命周期管理 (查询与删除)

切勿担心接入失败留脏数据或命名冲突，Eden 提供了完整的 Agent 管理命令：

```bash
# 1. 列出当前系统中已注册的所有 Agent（含 ID、归属租户和状态）
eden agent list

# 2. 注销/删除指定的 Agent（自动从内存、ahub.yaml 和房间中安全移除）
eden agent delete <agent_id>
```

---

## 4. 故障排查常见问题与自检清单

当你在创建 Agent 后，用户反馈“界面没看到”或“调不通”时，按以下顺序自检：

1. **检查租户归属与多租户可见性**：
   - Eden 支持多租户数据隔离。本地单机开发模式下，CLI 注册的 Agent 会自动关联到平台主账号或 `local-default`，并自动对当前登录用户可见。
   - 如果用户希望显式绑定到当前登录的特定租户，可在 payload 中加入 `"tenant_id": "你的tenant_id"`，或在运行命令前设置环境变量 `export EDEN_TENANT_ID="<tenant_id>"`。
2. **检查进程是否连续崩溃被熔断**：
   - 检查 Eden 运行日志。如果看到：
     `[ProcessManager] ⚠️ xxx died (rc=1, crash #5)`
     `[ProcessManager] ❌ xxx exceeded max crashes; automatic restart is paused`
   - 说明命令**不是常驻进程**，或者命令拼写错误导致启动即死。**解决办法**：修改为常驻包装脚本或修复启动命令。
3. **检查命令依赖与环境**：
   - 外部 Agent 使用的 Node/Python/可执行文件路径是否在用户的 PATH 中？建议配置绝对路径（如 `/usr/local/bin/xxx` 或 `~/.npm-global/bin/xxx`）。
4. **检查 MCP 启动自检**：
   - MCP 类型会在创建时由 Eden 发起探测。如果包名不存在或网络超时，创建接口会直接返回 400 校验错误。
5. **不要猜测敏感密钥**：
   - 需要 API Key 或 Token 时，必须主动询问用户提供，或指引用户在 Eden 设置中心填写。
