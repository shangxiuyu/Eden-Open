# 使用已安装的小程序

小程序是 Eden 中用户与 AI 共同操作的 Agent-Native App。官方和用户安装的小程序使用完全相同的加载方式。

### 常用小程序速查
- `excalidraw`（Excalidraw 白板）：手绘风多画布白板，用于架构图/流程图绘制与方案示意。
- `doc`（Word 文档）：沉浸式 A4 排版工作台，用于方案报告撰写与 Markdown 导入导出。
- `sheet`（Excel 表格）：多工作表电子表格，用于数据多维统计、公式计算与数据管理。
- `slide`（PPT 演示文稿）：现代演示文稿，支持代码化自由视觉排版与幻灯片展示。
- `ipage`（iPage 卡片笔记）：人机共用白板流，用于灵感收集、卡片连线与知识发散整理。
- `calendar`（日历中枢）：人机协同日程规划与待办时间块（Time-blocking）排程。
- `feedflow`（FeedFlow 智阅流）：RSS 情报中心，追踪 AI 前沿动态与开源资讯。
- `open-connector`（OOMOL）：1,500+ 款主流应用（Notion、GitHub、Slack、Gmail、Stripe 等）连接与跨平台操作中枢。
- `vault`（密钥保险箱）：环境变量与 API Key 安全中枢。

## 工作流

1. 列出允许 AI 调用的小程序：

   ```bash
   eden mp list
   ```

2. 根据用户意图选择一个应用，并加载该应用自己的独立 `SKILL.md`：

   ```bash
   eden mp describe <app_id>
   ```

3. 只使用说明中列出的后端接口：

   ```bash
   eden mp call <app_id> <action_name> '<json参数>'
   ```

4. 需要用户打开界面时分享卡片：

   ```bash
   eden mp share <app_id> '{"message":"已完成，点开查看："}'
   ```

外部 Agent 只能调用小程序公开的 `apiActions`；会话内前端 `actions` 由 Eden 原生 Agent 工具处理。不要猜测未列出的应用、接口或参数，也不要同时加载多个无关应用。

