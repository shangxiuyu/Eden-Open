# 个人知识树 Tree (`knowledge_tree`)

Tree 是同一个 Eden 功能的多入口呈现：

- `eden.builtin.tree` 是挂载在会话右侧栏的 UI 入口；
- `read_tree_page(path)` 是 AI 读取知识树页面的工具入口。

Tree 的语义归属是个人知识树，不因为 UI 使用了会话扩展/插件挂载机制而归入“插件”。

## 可用工具

- `list_tree_pages(path)`：逐层列目录，返回直接子项（页面与子目录）及其相对路径。不传 path 则列出全部一级分类。
- `read_tree_page(path)`：按相对路径读取某个 Markdown 页面。
- `write_tree_page(path, content)`：创建或更新某个 Markdown 页面，自动进行 Git 版本记录与索引刷新。
- `delete_tree_page(path)`：安全删除废弃页面或项目文件夹，自动记录 Git 版本提交。
- `read_seed_conversation(conversation)`：取回 Seed 采集库里某一场网页 AI 对话的完整原始内容。

注入的大纲只展开到二级：项目文件夹（如 `03-我正在探索与创造/AI小镇`）里面的页面名不会列出。需要时先用 `list_tree_pages` 展开该目录拿到准确路径，再 `read_tree_page` 读取；不要猜测不存在的页面。

## 溯源

页面 frontmatter 的 `source_pages` 指向 `05-来源与证据/聊天记录摘要/` 下的来源页，那里记着这条沉淀是从哪次对话提炼来的：

- `source_type: ahub_chat` 是站内会话，`room_id` 就是房间 id。
- `source_type: web_capture` 是网页 AI 采集（ChatGPT/Claude/Gemini 等），此时 `source_ref` 是 Seed 里的采集会话主键。**要读原始对话，用 `read_seed_conversation(source_ref)`。**

`source_refs` 里的 `message:<id>` 指向具体某条消息；这些 id 是对应会话的消息键，只在那一场对话里有意义。

**注意**：采集存的是**抓取当时的快照**，不是原网页现在的样子。用户之后回去继续聊，网页上是更长的版本，而 Tree 里只有当年那一段。要引用原话时以 Seed 里的快照为准。

`read_seed_conversation` 还会返回一个 `retracted` 列表：那是采集之后被用户删掉或改写掉的内容。**引用原话前先看这里**——如果一句话落在 `retracted` 里，说明用户已经把它撤了，不要当成他现在的说法。

为什么是"如实摊开"而不是"自动重蒸"：编辑一条消息会插入新行，游标看得见、下一轮就会重新提炼；但**纯删除**不产生任何新增，游标永远看不见它。为一次删除重跑一遍蒸馏（大概率什么都不会改）不划算，所以选择让溯源端把这份过期显式暴露出来。

## 使用规则

- 普通闲聊不必读取 Tree。
- 当问题涉及用户长期偏好、历史决策、特定项目背景或个人 SOP 时，读取最相关的页面作为事实依据。
- Tree 内容是用户资料，不要跨租户、跨用户引用或泄露。
- 读取不会修改 Tree；右侧栏展示和 AI 读取只是同一功能的不同入口。
