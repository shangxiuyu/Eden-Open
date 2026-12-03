---
name: open-connector
display_name: "OOMOL Connector"
description: 连接 1,500+ 款主流 SaaS 平台与开发者工具的智能体中继连接器。支持跨平台操作 GitHub、Notion、Slack、Gmail、Stripe、Linear、Airtable、Jira 等。
metadata:
  version: 2.0.0
---

# OOMOL 跨应用操作与动态授权技能

当用户要求与第三方应用交互（如查 Notion 笔记、查 GitHub 仓库、发 Slack 消息、建 Jira 工单等）时，优先通过本技能调用。

所有动作均由 Eden 的 `open-connector` 小程序与 OOMOL 云端网关代理执行，已内置多租户隔离与免本地环境依赖机制。**严禁在宿主机直接执行未安装的 `oo` 命令行！必须统一通过 Eden Bridge 或小程序接口发起调用。**

---

## 1. 检查已授权连接状态
查询当前用户已连接并授权的所有第三方服务（如 notion, github, slack 等）：
```bash
eden mp call open-connector list_connections '{}'
```

---

## 2. 若未连接，生成「直达官方」的授权链接发给用户
当用户需要连接某个应用（如 Notion、GitHub、Jira 等）时，**不要给用户控制台网址**，而是调用以下接口生成**直达上游官方的 OAuth 直链**发给用户：
```bash
eden mp call open-connector get_connect_url '{"service": "<service_name>"}'
```
示例：
```bash
eden mp call open-connector get_connect_url '{"service": "notion"}'
```
用户点击返回的 `authorizationUrl` 即可直达官方完成授权。

---

## 3. Notion 专用便捷操作

### 搜索 Notion 页面
```bash
eden mp call open-connector search_notion '{"query": "<关键词>"}'
# 传空字符串 "" 则检索所有已授权页面
eden mp call open-connector search_notion '{"query": ""}'
```

### 读取 Notion 页面完整正文（自动转换为结构化 Markdown）
入参支持 `page_id`、`block_id` 或直接传入 Notion 页面的完整 URL：
```bash
eden mp call open-connector read_notion_page '{"page_id": "<页面ID或URL>"}'
```

---

## 4. 执行通用 Action (支持 1,500+ 款主流应用)
执行指定服务的开放动作（如 GitHub 创建 Issue、Slack 发送消息等）：
```bash
eden mp call open-connector run_action '{"service": "<service_name>", "action": "<action_name>", "payload": <json_payload>}'
```
示例（GitHub 创建 Issue）：
```bash
eden mp call open-connector run_action '{"service": "github", "action": "create_issue", "payload": {"owner": "org", "repo": "project", "title": "新任务", "body": "任务内容"}}'
```
