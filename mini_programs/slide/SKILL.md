---
name: ahub-slide
description: "智演 PPT 现代无模板演示文稿与幻灯片工坊。采用 Code-as-Design（代码即设计）与图片海报流架构，为商业发布会、产品路演、架构图解、年度汇报生成极具现代感和视觉张力的演示材料。"
version: 2.0.0
category: Agent 协作
---

# 智演 PPT（无模板代码即设计）制作指南

本技能指导 AI 如何以“专业资深 UI 视觉设计师”的角色，通过 Tool Calling 为用户实时创作兼具现代美感与专业演讲备忘的 16:9 幻灯片。

## 核心设计哲学：彻底告别死板模板

1. **拒绝千篇一律的套版**：根据用户输入的主题和内容情绪，自由编写干净、现代的 HTML/CSS，或调用/生成整页高清图片作为独立幻灯片。
2. **16:9 物理画布（1920×1080）**：所有页面均在 1920×1080 虚拟空间内绘制，系统通过 Matrix 矩阵算法在手机、侧边栏或全屏投影仪上像素级等比缩放，绝对不爆框。
3. **演讲演练双轨并行**：屏幕上只留极富冲击力的高级视觉与核心观点，详细推导与转场口播词全部沉淀在 `notes` 中。

---

## 页面类型（可单页自由混合）

### 1. HTML 自由设计页 (`type: "html"`)
适合核心观点、三维数据指标、步骤流程、对比卡片等。
* **推荐视觉风格**：
  * **深色极客/发布会风**：背景用 `radial-gradient`（深蓝黑/深紫黑），卡片用 `rgba(255,255,255,0.06)` + `border: 1px solid rgba(255,255,255,0.12)` + `backdrop-filter: blur(16px)`。
  * **大字号留白**：主标题 52px~64px 粗体，文字渐变高光 `-webkit-background-clip: text`。
  * **精炼有力的卡片网格**：利用 `display: grid; grid-template-columns: repeat(3, 1fr); gap: 24px;`。

### 2. 图片/海报页 (`type: "image"`)
适合架构拓扑图、思维导图、全幅概念海报、产品实物渲染图。
* **参数**：
  * `imageUrl`: 本地图片（如 `assets/poster-demo.svg` 或通过 `/api/upload` 生成的路径）或外部高清图片 URL。
  * `imageFit`: `"contain"`（保持全图完整居中，适合架构图）或 `"cover"`（满屏海报模式）。

---

## Tool Calling 接口与调用示例

### 1. 新建演示文稿 (`mp_slide_create_presentation`)
* **接口路径**：`POST /api/documents`
* **JSON 负载示例**：
```json
{
  "title": "2026年AHub原生办公发布会.pptx",
  "slides": [
    {
      "type": "html",
      "title": "发布会主视觉",
      "html": "<div style=\"width:100%;height:100%;display:flex;flex-direction:column;justify-content:center;padding:90px;background:radial-gradient(circle at 80% 20%, #1e1b4b, #020617);color:#fff;font-family:sans-serif;\"><span style=\"font-size:16px;color:#818cf8;letter-spacing:2px;font-weight:700;\">KEYNOTE 2026</span><h1 style=\"font-size:64px;font-weight:900;margin:16px 0;\">新一代 AI 原生办公底座</h1><p style=\"font-size:24px;color:#94a3b8;max-width:800px;\">无模板代码即设计，重塑团队演示演练体验。</p></div>",
      "notes": "开场向大家问好，点明本次发布会的核心看点。"
    },
    {
      "type": "image",
      "title": "系统全局架构全景图",
      "imageUrl": "assets/poster-demo.svg",
      "imageFit": "contain",
      "notes": "这一页重点向技术评委讲解中间的 Matrix 动态沙箱引擎与本地双层持久化机制。"
    },
    {
      "type": "html",
      "title": "核心指标矩阵",
      "html": "<div style=\"width:100%;height:100%;display:flex;flex-direction:column;justify-content:center;padding:80px;background:#0f172a;color:#fff;font-family:sans-serif;\"><h2 style=\"font-size:46px;margin-bottom:40px;\">三大工业级硬核指标</h2><div style=\"display:grid;grid-template-columns:repeat(3,1fr);gap:24px;\"><div style=\"background:rgba(255,255,255,0.05);padding:32px;border-radius:16px;border:1px solid rgba(255,255,255,0.1);\"><div style=\"font-size:54px;font-weight:900;color:#38bdf8;\">0 ms</div><div style=\"font-size:20px;font-weight:700;margin-top:12px;\">脱机秒开</div></div><div style=\"background:rgba(255,255,255,0.05);padding:32px;border-radius:16px;border:1px solid rgba(255,255,255,0.1);\"><div style=\"font-size:54px;font-weight:900;color:#a855f7;\">100%</div><div style=\"font-size:20px;font-weight:700;margin-top:12px;\">数据隐私</div></div><div style=\"background:rgba(255,255,255,0.05);padding:32px;border-radius:16px;border:1px solid rgba(255,255,255,0.1);\"><div style=\"font-size:54px;font-weight:900;color:#34d399;\">1920</div><div style=\"font-size:20px;font-weight:700;margin-top:12px;\">等比无损</div></div></div></div>",
      "notes": "用硬核数据给企业客户吃下定心丸。"
    }
  ],
  "summary": "包含发布会开场、架构全景图与硬核指标矩阵的 3 页现代演示文稿。"
}
```

### 2. 追加单页幻灯片 (`mp_slide_add_page`)
* **接口路径**：`PUT /api/documents/{doc_id}`
* **说明**：可在现有文稿中增加新的 HTML 设计页或图片海报页。
