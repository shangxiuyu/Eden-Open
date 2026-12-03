# 会话便签与案头看板系统 (`session_memo`)

Eden 在聊天室右侧栏提供了通用的**会话便签/案头看板系统 (Session Memo)**，用于人机活文档协同、结论沉淀与轻量扩展。

## 核心设计理念：数据驱动与 AI 优先
- **AI 拥有全量读写能力**：便签读写不受前端开关限制。用户前端开关仅用于控制右侧面板的折叠与展开。
- **只要有数据，把手自动亮起**：无论用户最初是否开启某个便签，一旦 AI 或用户调用工具写入了实质内容，前端右侧的便签把手与开关会自动开启并呈现，保证核心成果“抬头即见，免翻记录”。

---

## 4 大核心便签能力矩阵与决策指南 (When to use What)

| 便签名称 | 规范 ID / 别名 | 角色定位 | 核心适用场景 (When to Use) | 默认内容格式 |
| :--- | :--- | :--- | :--- | :--- |
| **黑板** | `eden.builtin.blackboard`<br>（简写 `blackboard`） | 会话纪要、结论拍板与 Action Items 案头看板 | **当研讨达成阶段性共识、需要整理会议纪要、列出分工排期与 Action Items 待办、或拍板定案时使用**。让用户抬头即见核心大纲，免去回翻滚屏。 | `text/markdown` |
| **支线** | `eden.builtin.task`<br>（简写 `task`） | 支线任务规约与执行追踪底稿 | **当主线讨论衍生出独立长任务，或需要维护一份专用的技术需求规格说明(Spec)、执行底稿与阶段追踪时使用**。实现主支线上下文解耦。 | `text/markdown` |
| **Tree 维基** | `eden.builtin.tree`<br>（简写 `tree`） | 本地知识树与跨会话提炼库 | **当讨论沉淀出值得跨会话长期固化、团队/个人可复用的 SOP、通用代码规范、设计模式或知识页面时使用**。右侧栏与 `read_tree_page` 工具协同。 | `text/markdown` |
| **审批** | `eden.builtin.question`<br>（简写 `approval` / `question`） | 权限审批、高危确认与 Ask User 决策案头便签 | **当遇到高危操作/执行敏感指令需权限授权、关键技术方案二选一/多选一、或意图模糊需向用户发起阻塞性 Ask User 确认时使用**。悬浮提示，支持一键批准、拒绝或补充意见。 | `application/json` |

---

## 可用工具

### 1. `list_session_memos(session_id?)`
列出当前会话（或指定会话）中所有已挂载和可用的便签元数据字典。
- 返回每个便签的 `name`、`memoId`、`defaultRole`、`whenToUse`、`scenarios` 以及当前是否有内容。
- 当你不确定当前会话有哪些便签时，先调用此工具获取全貌。

### 2. `read_session_memo(memo_id="blackboard", session_id?)`
读取指定便签的完整内容与当前版本。
- `memo_id`：支持简写（`"blackboard"`、`"task"`、`"tree"`、`"question"`）或完整 ID。
- 返回便签正文、版本号、最后更新人与时间。

### 3. `save_session_memo(memo_id="blackboard", content="...", mode="overwrite", session_id?)`
写入或修改便签内容。**写入成功后毫秒级通过 WebSocket 广播给前端，且会自动激活前端侧边把手呈现**。
- `memo_id`：便签标识（如 `"blackboard"` 或 `"task"`）。
- `content`：Markdown 文本或 JSON 字符串。
- `mode`：写入模式：
  - `"overwrite"`（全量覆盖）：适用于重新总结黑板大纲或整体重写方案。
  - `"append"`（末尾追加）：适用于在原有结论后追加一条新的 Action Item 或阶段记录。
  - `"patch"`（局部智能合并）：支持传入 JSON 键值对或特定小节，局部无损更新状态或字段。

---

## 最佳工作流建议

1. **研讨与方案共识达成时**：
   - 积极主动地将核心要点通过 `save_session_memo(memo_id="blackboard", content=...)` 写入黑板。
   - 结构建议：`### 核心结论` -> `### 方案架构` -> `### Action Items 待办清单`。
2. **需要接续前序讨论继续工作时**：
   - 先调用 `read_session_memo(memo_id="blackboard")` 获取已知共识，避免重复确认用户已知信息。
3. **主线会话拆分子任务时**：
   - 将子任务规约写入 `save_session_memo(memo_id="task", content=...)`，配合 `create_task_session` 建立干净的专项任务上下文。
