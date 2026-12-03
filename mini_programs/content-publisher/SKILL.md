---
name: content-publisher
description: 网站 01-06 全模块内容发布与档案维护规范。当用户要求发布新文章、录入精选作品、记录灵感碎片、收录案头藏品、修改个人履历或联系方式，并提交发布上线时使用。
---

# 📰 网站 01-06 全模块内容发布与档案维护 Skill

本网站采用 **纯静态数据驱动（JAMstack + Markdown）** 架构。所有内容与前端展现完全解耦，存放于 `data/*.json` 及 `posts/*.md` 中。  
当用户提出发布或更新内容需求时，**严禁修改 `index.html`**，必须严格遵循本规范操作对应数据文件，并自动完成 Git 提送上线。

---

## 🧭 板块与数据映射总览

| 板块编号 | 板块名称 | 核心数据源 | 内容/深度正文源 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- |
| **01** | **个人履历 (Profile)** | `data/profile.json` | `posts/profile.md` | 简介、履历事实、咪咪便签、深度自述 |
| **02** | **文章专栏 (Articles)** | `data/posts.json` | `posts/[id].md` | 深度文章、演讲稿、AI 思考、实践复盘 |
| **03** | **精选作品 (Projects)** | `data/projects.json` | `posts/[id].md` 或 外链 | 旗舰项目案例、原型复盘、外部作品直达 |
| **04** | **案头藏品 (Stash)** | `data/stash.json` | JSON 内直接承载 | 深度好文、设计网站、效率神兵、思考金句 |
| **05** | **灵感碎片 (Sparks)** | `data/sparks.json` | 视频/图片 + 可选 `.md` | 微原型交互、概念 Demo 录屏、Vibe 实验 |
| **06** | **联系方式 (Contact)** | `data/contact.json` | JSON 内直接承载 | 微信、电话、社交主页、合作状态 |

---

## 🛠️ 各板块执行标准与发布模版

### 1. 【02 文章专栏】发布流程（最常用）

#### 第一步：在 `posts/[id].md` 撰写/格式化正文
- **文件命名**：英文字母与连字符命名，如 `posts/hongshan-speech.md`。
- **排版原则**：
  - **不要在正文最开头写 `# 大标题`**（因为弹窗顶部已自动根据 JSON 元数据渲染大标题与档案条）。
  - 直接从 `## 一级小节标题` 开始组织内容。
  - 图片语法：`![说明](图片路径)`。
  - 视频语法：`<video src="视频路径.mp4" autoplay loop muted playsinline></video>` 或 `![演示](视频路径.mp4)`（前端会自动转为循环视频播放）。
  - 保持段落节奏轻快，重点词汇加粗。

#### 第二步：在 `data/posts.json` 数组最前端追加记录
```json
{
  "id": "hongshan-speech",
  "category": "articles",
  "title": "中文主标题",
  "title_en": "English Main Title",
  "date": "2026.09",
  "cover": "cover-image.jpg",
  "tags": ["AI AGENT", "WORKFLOW"],
  "summary": "1~2 句话的核心中文摘要（40~60字左右）...",
  "summary_en": "1-2 sentences of concise English summary...",
  "readingTime": "~8 MIN",
  "mdFile": "posts/hongshan-speech.md",
  "color": "var(--sage)"
}
```
*主题色可选：`var(--sage)`, `var(--lavender)`, `var(--c)`, `var(--teal)`, `var(--rose)`*

---

### 2. 【03 精选作品】录入流程

在 `data/projects.json` 中追加/置顶项目条目：
```json
{
  "id": "my-project",
  "caseNum": "07",
  "year": "2026",
  "category": "agent",
  "tag": "AGENT OS",
  "title": "项目中文名称",
  "title_en": "Project English Name",
  "role": "产品负责人 & 交互架构",
  "role_en": "Product Lead & Architect",
  "cover": "project-cover.jpg",
  "summary": "项目核心价值与解决的痛点...",
  "summary_en": "Key value proposition and solution...",
  "type": "docket",
  "detailId": "my-project",
  "mdFile": "posts/my-project.md"
}
```
*注：如果是外部网站直达，设置 `"type": "external"` 并添加 `"url": "https://..."` 即可。*

---

### 3. 【04 案头藏品】收录流程

在 `data/stash.json` 数组中添加一条记录。支持四种复古质感卡片形态：
- `polaroid`：拍立得照片风格（需配 `cover` 配图，适于站点推荐）。
- `slip`：质感纸条风格（适于文章或书摘，带印章 `stamp-seal.png`）。
- `sticky`：回形针便签风格（适于金句与思考备忘，带 `paperclip.png`）。
- `dark-badge`：极客暗黑徽章风格（适于极客工具）。

示例（添加一篇深度好文）：
```json
{
  "id": "article-slug",
  "type": "slip",
  "category": "reads",
  "title": "文章中文名称",
  "title_en": "Article English Title",
  "author": "作者名",
  "url": "https://原文链接",
  "badge": "READS",
  "tag": "ESSAY",
  "stamp": "stamp-seal.png",
  "note": "苏河的推荐语与核心启发...",
  "note_en": "English recommendation note...",
  "readingTime": "15 MIN",
  "rotate": 1.2,
  "year": "2026"
}
```

---

### 4. 【05 灵感碎片】录入流程

在 `data/sparks.json` 中追加条目，记录快速原型的演示：
```json
{
  "id": "spark-demo",
  "name": "碎片名称",
  "name_en": "Spark English Name",
  "cover": "cover.jpg",
  "type": "docket",
  "detailId": "spark-demo",
  "title": "碎片主标题",
  "title_en": "English Title",
  "subtitle": "副标题或一句话说明",
  "subtitle_en": "English Subtitle",
  "meta": "2026 · Vibe Coding · 灵感碎片 No.0X",
  "meta_en": "2026 · Vibe Coding · Sparks No.0X",
  "color": "#899EB3",
  "video": "demo.mp4",
  "mdFile": "posts/spark-demo.md"
}
```

---

### 5. 【01 履历】与【06 联系方式】维护

- **01 履历**：
  - 日常短文案在 `data/profile.json` 中修改 `bio`、`facts`、以及 `catMemo`（咪咪的案头便签）。
  - 详细个人长文在 `posts/profile.md` 中调整。
- **06 联系方式**：
  - 在 `data/contact.json` 中直接更新 `phone`, `wechat`, `email`, `blog`, 以及 `metaStatus`（如当前是“开放交流”还是“专注闭关中”）。

---

## 🚀 最终发布与上线自动化规范

每当完成上述任意板块的文件新增或修改后，**必须自动执行以下闭环操作**：

1. **语法与数据完整性校验**：
   - 确保修改的 JSON 文件符合严格的 JSON 语法规范（无多余逗号、转义正确）。
   - 确保引用的封面图、多媒体文件或 `.md` 文件在对应路径下真实存在。
2. **自动 Git 提送**：
   使用终端运行：
   ```bash
   git add .
   git commit -m "feat([板块名称]): [发布动作简述]"
   git push origin main
   ```
3. **完成反馈**：
   - 告知用户新内容已成功归档入库。
   - 告知用户 Git 已自动推送到云端仓库，VPS 部署已联动触发。
   - 提供对应文章/作品在本地及线上的预览锚点（如 `#detail-hongshan-speech`）。
