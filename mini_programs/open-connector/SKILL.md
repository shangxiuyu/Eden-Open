---
name: open-connector
description: Eden 应用连接中心（OpenConnector / OOMOL 网关）。让 AI 智能体可以查询用户已连接的第三方应用（如 GitHub、Notion、Slack、Gmail、Stripe 等），并直接代表用户安全执行跨应用操作。
---

# OOMOL (应用连接中心)

本小程序由 OOMOL 云端网关驱动，负责为 Eden 平台接入超过 1,500 款主流 SaaS 与开发者工具。

## 可用 API Actions (通过 Eden Bridge 调用)

### 1. 搜索 Notion 知识库
```bash
eden mp call open-connector search_notion '{"query": ""}'
```

### 2. 读取 Notion 页面完整正文（自动转换为结构化 Markdown）
可直接传入 `page_id`、`block_id` 或 Notion 页面完整 URL：
```bash
eden mp call open-connector read_notion_page '{"page_id": "38e8c58d-3933-81d8-a9ea-de64cacc49da"}'
# 或直接传 URL
eden mp call open-connector read_notion_page '{"page_id": "https://app.notion.com/p/App-38e8c58d393381d8a9eade64cacc49da"}'
```

### 3. 查询已授权应用列表
```bash
eden mp call open-connector list_connections '{}'
```

### 4. 生成官方直达 OAuth 授权链接
当用户需要绑定新应用（如 Notion、GitHub 等）时，**直接生成官方授权直链**发给用户：
```bash
eden mp call open-connector get_connect_url '{"service": "notion"}'
```

### 5. 执行通用 Action
```bash
eden mp call open-connector run_action '{"service": "notion", "action": "list_block_children", "payload": {"block_id": "38e8c58d-3933-81d8-a9ea-de64cacc49da"}}'
```
