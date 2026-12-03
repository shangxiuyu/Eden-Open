# 用户收藏夹 (`user_favorites`)

Eden 为每个用户提供了统一的「收藏夹」，用户通常在其中保存有价值的聊天记录切片、技术文章链接、灵感便签或关键文档。

通过本能力，你可以帮助用户检索已有的收藏资产，或主动将本次对话中的优质方案、核心架构或代码片段沉淀保存到用户的收藏夹中。

## 可用工具

- `list_favorites(query?, tag?, kind?, limit=50)`：检索并列出用户的收藏项列表。支持按关键词（`query`）、标签（`tag`，如 `"AI"`、`"架构"`）或类型（`kind="chat"|"text"|"link"`）进行过滤。
- `add_favorite(title, content, kind="text", tags=[], summary?)`：为用户新增一条收藏。
  - `title`：简明标题（如“微服务架构重构方案草案”）。
  - `content`：正文内容（支持 Markdown 或文本）。
  - `kind`：类型，默认为 `"text"`。
  - `tags`：标签列表（如 `["架构", "2026"]`），便于用户分类筛选。
  - `summary`：可选的一句话摘要。
- `delete_favorite(fav_id)`：删除指定的收藏项。

## 使用建议

- 当用户询问“我之前收藏过某个关于 XX 的内容”时，使用 `list_favorites(query="XX")` 进行快速定位。
- 当完成了重要创作、重大代码重构方案或精妙设计时，可提示用户并调用 `add_favorite` 帮助沉淀。
