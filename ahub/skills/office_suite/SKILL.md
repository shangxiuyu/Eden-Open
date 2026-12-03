---
name: office_suite
description: "AHub 原生 Office 办公套件技能（Excel 电子表格、Word 公文方案、PPT 商业演示）。当用户需要创建表格、编写公文、制作幻灯片或进行数据报表与文档协同分析时使用。"
version: 1.0.0
category: 办公协同
---

# AHub Office 原生办公套件综合技能

本技能统筹 Excel、Word、PPT 三大套件。智能体可根据用户的不同任务场景，智能选择合适的套件接口自动执行：

## 场景路由指南

| 场景需求 | 推荐调用的套件 | 对应工具 | 典型输出 |
| :--- | :--- | :--- | :--- |
| 财务报表、数据汇总、公式测算、排班考勤 | 🟢 **Excel (`sheet`)** | `mp_sheet_create_spreadsheet`<br>`mp_sheet_update_sheet_cells` | 二维矩阵、SUM/AVERAGE公式、多工作表 |
| 立项方案、白皮书、公文规范、会议纪要 | 🔵 **Word (`doc`)** | `mp_doc_create_document`<br>`mp_doc_append_content` | 多级标题大纲、正文段落、A4 排版 |
| 商业路演、发布会演讲、述职汇报 | 🟠 **PPT (`slide`)** | `mp_slide_create_presentation`<br>`mp_slide_add_page` | 16:9 画布、精炼 Bullet Points、演讲备忘录 |

## 执行原则
1. **自动化创建**：用户提出需求后，AI 应直接调用相应 Tool 生成真实文档，而不是仅仅在聊天框回复一段伪代码或纯文本；
2. **结构化与美观**：遵循现代办公规范（表格带表头与公式、公文带多级大纲、PPT 带演说备忘）；
3. **闭环反馈**：生成完成后，主动向用户汇报文档名称及简短核心要点，并告知用户可在对应的小程序中随时查看与全屏放映。
