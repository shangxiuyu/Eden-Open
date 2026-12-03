---
name: feedflow
description: AHub 智能信息聚合与 RSS 情报中心。支持获取每日 24 小时精选早报简报、查询 AI 与开源技术资讯、检索文章详情与 30 秒 AI 核心要点 (TL;DR)、以及添加与管理自定义 RSS 订阅源。
---

# FeedFlow (智阅流 - AI 驱动的情报与 RSS 订阅中心)

FeedFlow 是 AHub 平台的核心资讯与情报中枢，旨在为用户和 Agent 提供高信噪比、去噪音的结构化阅读体验。

## 🎯 核心场景矩阵

| 场景 | 用户指令示例 | 对应 Agent 行为与工具 |
|---|---|---|
| **① 每日早报 / 晚报** | “今天有什么重要的科技要闻？” / “帮我生成一份今日 AI 简报” | 调用 `get_daily_digest` 获取 24 小时聚合情报并直接在聊天中输出结构化摘要。 |
| **② 行业与开源动态检索** | “看看 GitHub Trending 最近有什么火爆的项目” | 调用 `fetch_articles(category="开源技术", q="Trending")` 检索最新文章与要点。 |
| **③ 深入解析特定文章** | “详细讲讲 OpenAI 刚才发布的关于 Agentic 架构的文章” | 调用 `fetch_articles(q="OpenAI")` 定位文章后调用 `get_article_detail` 获取全文与要点。 |
| **④ 订阅管理** | “帮我订阅一下这个博客的 RSS: https://...” | 调用 `add_feed(url="...")` 自动解析并沉淀进用户的 FeedFlow 订阅库。 |

## 🛠️ API 工具列表

### 1. `get_daily_digest` (获取今日情报简报)
- **路径**: `GET /api/digest`
- **说明**: 返回 Markdown 格式的 24 小时精选情报早报，包含各大频道的头条与速读金句。

### 2. `fetch_articles` (检索文章列表)
- **路径**: `GET /api/articles`
- **参数**:
  - `category`: 分类过滤（如 `AI 前沿`、`开源技术`、`效率工具`、`商业资讯`）
  - `q`: 搜索关键词
  - `unread`: 是否仅查看未读
  - `starred`: 是否仅查看星标
  - `limit`: 返回数量，默认 20

### 3. `get_article_detail` (获取文章详情与速读)
- **路径**: `GET /api/articles/{article_id}`
- **说明**: 获取文章完整 HTML 正文及 AI 生成的 30 秒核心要点。

### 4. `add_feed` (添加订阅源)
- **路径**: `POST /api/feeds`
- **参数**:
  - `url`: RSS / Atom 链接 (必填)
  - `category`: 分类名称
  - `title`: 自定义频道标题
