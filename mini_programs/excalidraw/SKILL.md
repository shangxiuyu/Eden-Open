---
name: excalidraw-whiteboard
description: 在 AHub「Excalidraw 白板」小程序里直接画手绘风的架构图/流程图/示意图，实时展示给用户，用户也能在同一张画布上手动编辑。当用户想要一张图、要你画个示意图/流程图/架构图、或想和你协作编辑一张白板时使用。
---

# Excalidraw 白板 · 能力说明

这是一个**多画布**白板：不同主题的图各画在各自独立的一张画布上（互不覆盖），你（AI）通过后端提供的排版引擎或标准 Excalidraw 元素 JSON 推送到某张画布，用户界面会**实时**显示出来；用户也能直接在画布上手绘/拖拽/编辑，你随时可以 `get_scene` 读回当前真实内容再继续加工。用户可以在小程序左上角的画布切换器里看到所有画布、切换、新建、删除。

## 白板设计哲学与空间规范（画任何新图前必读）

参考 GitHub 高赞 Excalidraw Skill（`mcp_excalidraw`、`coleam00/excalidraw-diagram-skill`、`improved-excaldrawing`）的实战总结，完整规范见 [references/visual-design.md](references/visual-design.md)，核心原则：

1. **内容决定形式（禁止套模板、禁止教条一刀切）**：
   - 布局应该充满创意，根据用户真实场景灵活选择最贴切的视觉形式，**严禁把所有图都画成同一种模板**：
     - **概念发散 / 头脑风暴**：中心辐射**思维导图（Mindmap）**；
     - **速查清单 / 维度并列 / 工具箱**：高对比**卡片墙 / 四象限速查表（Cheat Sheet）**；
     - **方法论全景 / 流程+知识点混合**：**编号丝带彩色虚线分区 + 区内微图 + 金句便签**；
     - **极简核心洞察 / 强观点反差**：**大留白强反差隐喻图**（少字、重几何对比）；
     - **系统架构 / 数据流**：**正交折线分层拓扑**。
2. **图要“论证”，逻辑关系清晰**：无论选哪种构图，都要让位置、大小、连线或分区色块一眼表达出概念之间的真实关系（因果、对比、并列、包含或循环），避免无意义的杂乱堆砌。如果是课程/科普类图，优先用**一条真实故事线**串联，讲人话而非堆术语。
3. **定制小 SVG 插画 + 去卡片墙（标配）**：
   - 遇到树、梯子、天平、反光镜、人物、器物等具象隐喻时，**不要用基础矩形/椭圆硬拼**，直接用 `{ "type": "image", "svg": "<svg ...>...</svg>" }` 嵌入透明底小 SVG 插画（规范见 [references/svg-craft.md](references/svg-craft.md)），搭配 Excalidraw 原生可编辑文字与连线；
   - **克制装框（装框文字占比建议 < 35%）**：标题、旁白、步骤说明直接用无框自由文字，只给核心焦点、警报或最终破局结论加框，拒绝满屏方框卡片墙。
4. **现代几何信息图质感 + 深浅色高对比（默认非手绘）**：
   - **默认 `roughness: 0` + `fontFamily: 2`（无衬线正体）**，仅当用户明确要求“手绘草图风”时才用 `roughness: 1`；
   - **主次清晰、色彩克制**：用有限的语义色系搭配高辨识度 `naive_icons` 矢量图标（少用深色模式下容易发灰的原生 Emoji）；辅助线与虚线节点保持足够对比度，避免在深色背景下“隐身”。
5. **空间防坑铁律（通用底线）**：
   - 留足呼吸感与箭头间距（层间 **80–120px**，有标签的箭头 **120px+**）；
   - **禁止跨区长斜线**穿过中间区域；节点宽度 `max(160, 中文字符数 * 22 + 40)` 防止折行掉单字。

**选择画法**：
- 优先根据场景选用最合适的构图形式：自由构图，或直接调用 `diagram` 引擎（`flex` / `architecture` / `graph` / `mindmap` / `comparison` / `timeline` / `hero`），见 [references/layout-guide.md](references/layout-guide.md)。

**双闭环自检（必做）**：每次写入后：
1. **结构自检**：读取返回的 `layoutReport`，确保 `ok == true`（无意外重叠与失衡）；注：`designWarnings` 中的“卡片墙/框套框”仅作参考提醒，若当前场景本就适合卡片墙或彩色分区，无需教条迎合；
2. **视觉回看闭环**：调用 `export_image` 导出成图并实际查看，专门排查**自由文字是否压在斜线/箭头上**、**是否有单字折行**、**深浅色模式下线条/图标是否清晰**，确认无误后再交付。

## 画布（board）管理

- **`list_boards()`**：列出所有已存在的画布（id/标题/元素数/更新时间）。**新建前先看一眼**，如果已有相关主题的画布，优先在上面继续画（用 `add_elements`），不要每次都新建一张导致画布越堆越多。
- **`create_scene(title, elements, appState?)`**：新画一张完整图时的首选动作。它会原子地创建、填充并激活画布；成功后用户界面会切到新图。不要用手动启动 `server.py` 或直接请求端口，必须走 AHub 暴露的动作。
- **`create_board(title, activate?)`**：仅在需要分步构造内容时新建空画布。默认会激活它，返回 `{id, title}`；后续所有操作都传同一个 `board_id`。
- **`delete_board(board_id)`**：彻底删除一张画布，不可恢复，谨慎使用（通常应由用户决定要不要删）。

## 画图与导出动作（都带 `board_id` 参数）

- **`set_scene(board_id?, elements, appState?)`**：整体替换某张画布，适合"画一张新图"。会清空该画布旧内容，不影响其它画布。
- **`add_elements(board_id?, elements)`**：按 `id` 去重追加/更新元素，不影响该画布已有内容，也不影响其它画布，适合"在现有图上继续补充"。
- **`get_scene(board_id?)`**：读取某张画布完整场景（含用户手动做的编辑），修改前先看一眼现状。
- **`clear_scene(board_id?)`**：清空某张画布（画布本身还在，只是变空）。
- **`export_image(board_id?, element_ids?, theme?)`**：**将画布或局部选定元素导出为图片直出给用户**。
  - **核心用途**：
    1. 画完图后**主动交付**：画完架构图后调用此接口，并在聊天里输出 `![图标题](url)`，用户在聊天消息气泡里就能立刻看图；
    2. **局部截图分享**：当用户说“把刚才画的XXX部分截个图发我”，传入特定图形的 `element_ids` 即可只导出该部分；
    3. **用户索要图片**：用户要求“把白板上的图发我”时调用。
  - **参数**：
    - `board_id`（可选，默认当前最新画布）
    - `element_ids`（可选，只导出特定元素的 id 数组，会自动联动关联文本和容器）
    - `theme`（`"light"` 或 `"dark"`，默认 `"light"`）
  - **返回**：包含 `url`、`width`、`height`、`markdown`（格式如 `![标题](/mp-api/excalidraw/api/export/xxx.svg)`），直接将其贴在你的最终回复中即可渲染出图片卡片。

`board_id` **强烈建议每次都显式传**（来自 `create_board` 或 `list_boards`）。不传时后端会兜底选"最近更新的那张"（一张都没有则新建一张），这个兜底只是为了不报错，容易选到跟你想画的主题不相关的画布，正常工作流程不要依赖它。

## 元素 JSON 格式（务必遵守）

### 必填字段（所有元素）
`type`、`id`（唯一字符串）、`x`、`y`、`width`、`height`

### 视觉样式属性字典（AI 均可完全自定义控制）
所有用户可在左侧工具栏调节的视觉能力，AI 在 JSON 中都可以直接指定：

| 工具栏选项 | 对应 JSON 字段 | 可选值及效果说明 | 默认值 |
|---|---|---|---|
| **描边颜色** | `strokeColor` | 任意 16 进制颜色，如 `"#1e1e1e"`, `"#22d3ee"`, `"#e03131"`, `"#ffffff"` | `"#1e1e1e"` |
| **背景填充色** | `backgroundColor` | 任意 16 进制颜色或 `"transparent"`，如 `"#a5d8ff"`, `"#d0bfff"` | `"transparent"` |
| **填充样式** | `fillStyle` | `"solid"`（实色纯色）、`"hachure"`（斜线手绘画笔）、`"cross-hatch"`（交叉网格）、`"zigzag"`（Z字折线） | `"solid"` |
| **描边粗细** | `strokeWidth` | 数值：`1`（细）、`2`（中）、`4`（粗） | `2` |
| **边框线条样式** | `strokeStyle` | `"solid"`（实线）、`"dashed"`（虚线）、`"dotted"`（点线） | `"solid"` |
| **线条风格/手绘度** | `roughness` | `0`（严谨建筑师风/完全平直不抖）、`1`（标准艺术家手绘风）、`2`（卡通涂鸦/强手绘感） | `1` |
| **边角圆润度** | `roundness` | `{ "type": 3 }`（圆角/自适应弧度）、`null` 或省略（直角锐角） | `null` |
| **字体** | `fontFamily` | `1`（Virgil 手绘风，中文自动匹配手写体）、`2`（Helvetica 无衬线正体）、`3`（Cascadia 代码等宽体） | `1` |
| **字号大小** | `fontSize` | 数值：`16`（S 小字/注释）、`20`（M 节点正文）、`28`（L 大标题）、`36`（XL 特大标题） | `20` |
| **不透明度** | `opacity` | 数值 `0` ~ `100`（如 `50` 为半透明，用于背景框/遮罩） | `100` |
| **文字对齐** | `textAlign` / `verticalAlign` | `textAlign`: `"left"` / `"center"` / `"right"`；`verticalAlign`: `"top"` / `"middle"` / `"bottom"` | `"center"` / `"middle"` |

### 风格选择指南（根据场景灵活选择）

- **正式架构图 / 技术流程图 / 正式汇报图（推荐）**：
  - 线条：`"roughness": 0`（建筑师风格，线条平直规整不抖动）
  - 字体：`"fontFamily": 2`（Helvetica / 无衬线现代正体）
  - 边框：`"strokeWidth": 2`, `"strokeStyle": "solid"`, 矩形加圆角 `"roundness": { "type": 3 }`
- **灵感草图 / 创意脑图 / 轻松示意图**：
  - 线条：`"roughness": 1`（标准手绘风）
  - 字体：`"fontFamily": 1`（手写手绘风）
- **代码 / 数据结构 / 终端流**：
  - 字体：`"fontFamily": 3`（等宽代码字体）

### 元素类型

**矩形**：`{ "type": "rectangle", "id": "r1", "x": 100, "y": 100, "width": 200, "height": 100, "roughness": 0 }`
- 圆角：`"roundness": { "type": 3 }`；填充：`"backgroundColor": "#a5d8ff", "fillStyle": "solid"`

**椭圆 / 菱形**：把 `type` 换成 `"ellipse"` / `"diamond"`，字段同矩形。

**带文字的形状（容器绑定）** —— 这是最容易出错的地方：

> **警告**：不要用 `"label": { "text": "..." }`，这不是合法的 Excalidraw 属性，会被静默忽略，产出空白形状！必须用下面的容器绑定写法。

形状需要 `boundElements` 指向文字，文字需要 `containerId` 指回形状：
```json
{ "type": "rectangle", "id": "r1", "x": 100, "y": 100, "width": 200, "height": 80,
  "roundness": { "type": 3, "value": 10 }, "backgroundColor": "#a5d8ff", "fillStyle": "solid",
  "roughness": 0,
  "boundElements": [{ "id": "t_r1", "type": "text" }] },
{ "type": "text", "id": "t_r1", "x": 105, "y": 110, "width": 190, "height": 25,
  "text": "架构模块", "fontSize": 20, "fontFamily": 2, "strokeColor": "#1e1e1e",
  "textAlign": "center", "verticalAlign": "middle",
  "containerId": "r1", "originalText": "架构模块", "autoResize": true }
```
- 适用于 rectangle / ellipse / diamond
- `originalText` 应与 `text` 一致；架构图推荐 `"fontFamily": 2`（无衬线正体）或根据需要选择 `1`/`3`

**带文字的箭头**：同样的容器绑定写法，`containerId` 指向箭头 id。

**独立文字**（仅用于标题/注释，不带容器）：
```json
{ "type": "text", "id": "t1", "x": 150, "y": 138, "text": "系统总览", "fontSize": 28,
  "fontFamily": 2, "strokeColor": "#1e1e1e", "originalText": "系统总览", "autoResize": true }
```
- `x` 是左边缘。居中于 `cx`：`x = cx - (文字长度 * fontSize * 0.5) / 2`；不要依赖 `textAlign`/`width` 定位

**箭头**：
```json
{ "type": "arrow", "id": "a1", "x": 300, "y": 150, "width": 200, "height": 0,
  "points": [[0,0],[200,0]], "endArrowhead": "arrow" }
```
- `points` 是相对元素 `x`/`y` 的偏移量；`endArrowhead`: `null`/`"arrow"`/`"bar"`/`"dot"`/`"triangle"`
- `strokeStyle`: `"solid"`(默认)/`"dashed"`/`"dotted"`

**箭头绑定到形状**（连线吸附）：
```json
{ "type": "arrow", "id": "a1", "x": 300, "y": 150, "width": 150, "height": 0,
  "points": [[0,0],[150,0]], "endArrowhead": "arrow",
  "startBinding": { "elementId": "r1", "fixedPoint": [1, 0.5] },
  "endBinding": { "elementId": "r2", "fixedPoint": [0, 0.5] } }
```
`fixedPoint`：上`[0.5,0]`/下`[0.5,1]`/左`[0,0.5]`/右`[1,0.5]`

### 绘制顺序（z-order）
数组顺序 = 图层顺序（先画的在下面）。按"背景区块 → 形状 → 该形状的绑定文字 → 相关箭头 → 箭头文字 → 下一个形状"逐个推进，不要把所有矩形堆一起再堆所有文字。

### 尺寸规范
- 正文/标签字号最小 16，标题最小 20，次要注释最小 14，禁止小于 14
- 带文字的矩形/椭圆最小 120x60，元素间留 20-30px 间距，宁可少而大不要多而小

### 配色（保持全图一致）
| 用途 | 填充色 |
|---|---|
| 主体/输入 | `#a5d8ff` 浅蓝 |
| 成功/输出 | `#b2f2bb` 浅绿 |
| 警告/外部 | `#ffd8a8` 浅橙 |
| 处理/特殊 | `#d0bfff` 浅紫 |
| 错误/关键 | `#ffc9c9` 浅红 |
| 备注/决策 | `#fff3bf` 浅黄 |
| 存储/数据 | `#c3fae8` 浅青 |

### 其它注意
- 白底上文字颜色不要用浅灰，最低 `#757575`，保证对比度
- 文字里不要用 emoji（Excalidraw 字体不支持渲染）
- 复杂图先 `get_scene` 看现状，再决定用 `set_scene` 重画还是 `add_elements` 追加，避免覆盖用户刚编辑的内容
- 新话题先 `list_boards` 看一眼有没有相关画布，别每次都 `create_board` 导致画布越堆越多

### 进阶能力：SVG 插画贴纸 + 曲线时间轴（Claude 白板风格）

**1. 卡片内嵌矢量插画与场景图（`image` 语法糖）**
不需要手写 base64！直接在元素里写 `"type": "image"` 并附带 `"icon"`（`64×64` 小图标）、`"illustration"`（`180×110` 扁平手绘风场景插画）或自定义 `"svg"` 字符串，后端会自动编码进 `files`：
```json
{ "type": "image", "id": "img1", "x": 120, "y": 110, "width": 52, "height": 52, "icon": "rocket" }
{ "type": "image", "id": "img2", "x": 200, "y": 110, "width": 180, "height": 110, "illustration": "knowledge_tree" }
{ "type": "image", "id": "img3", "x": 420, "y": 110, "width": 180, "height": 110, "svg": "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 180 110' width='180' height='110' style='background:transparent'>...</svg>" }
```
- 内置 `icon`（支持 `bot`/`sparkles`/`mcp`/`api`/`ai`/`db` 等别名，并已随包内置 **731 枚**手绘复古风 `naive-icons`，开箱即用无需联网）：
  - 核心高频：`brain`, `robot`, `rocket`, `truck`, `lock`, `chart`, `database`, `code`, `book`, `map`, `shop`, `users`, `sparkle`, `clock`, `shield`, `layers`, `box`, `target`, `message`, `flame`, `server`, `cloud`, `terminal`, `workflow`, `globe`, `search`, `plug`, `doc`, `bell`。
  - 完整 731 枚手绘图标清单（如 `airplane`, `coffee`, `alarm-clock`, `cpu`, `folder`, `lightbulb` 等）见 [references/naive-icons.md](references/naive-icons.md)。
- 内置 `illustration`（架构/产品图专用）：`knowledge_tree` (`tree`), `seed_distill` (`seed`), `agent_collab` (`agents`), `miniapp_mcp` (`mcp`), `curated_feed` (`feed`), `api_gateway` (`gateway`), `cloud_cluster` (`cloud`), `security_guard` (`security`), `data_pipeline` (`pipeline`), `user_journey` (`journey`), `feedback_loop` (`loop`), `timeline_roadmap` (`roadmap`)。
- 需要手写定制 `<svg>` 时，请先阅读 [references/svg-craft.md](references/svg-craft.md)（暖纸手绘笔触 `#1e293b`、马卡龙填充、透明底、零文字硬塞原则）。

**2. 自由组合排版与拓扑引擎（突破固定模板限制，强烈推荐）**
画任意结构图时，优先在 `create_scene` / `set_scene` 中直接传入 `diagram`（配合 `appState: {"gridSize": 20}` 开启方格纸背景），由引擎自动计算无重叠坐标与避障连线，并可附带 `annotations` 生成**多 Agent 协同便利贴批注**：
- `type: "flex"`（**无模板限制，自由组合**）：像写 Flexbox 一样自由嵌套 `row` / `column` / `grid` 容器、`card`、`illustration` 节点，并用 `connections: [{ from, to, label, dashed }]` 自动生成正交避障连线。适合任意非标产品架构、混合布局、图文工作台。
- `type: "graph"`（**Sugiyama 分层拓扑自动排版**）：只传 `nodes: [{ id, title, subtitle, icon, color }]`、`edges: [{ from, to, label }]` 与 `direction: "LR" | "TB"`，引擎自动按拓扑层级排布并避障连线，适合任意复杂有向流程图/状态机。
- 常用预设：`timeline`（S 型时间线）、`architecture`（分组架构图）、`mindmap`（中心辐射导图）、`comparison`（多列对比墙）、`hero`（C 位主视觉）。
- `annotations`（任意模板通用）：`[{ author: "产品经理", color: "blue", target_id: "...", text: "批注内容" }]`，自动生成彩色光标与虚线便利贴！

**3. 空间质量自检闭环（`layoutReport`）**
每次调用 `create_scene` / `set_scene` / `add_elements` 都会返回 `layoutReport`（含 `ok`、`warnings`、`overlapCount`、`aspectRatio`）。若 `layoutReport.ok` 为 `false`，必须先根据 `warnings` 调整布局或改用 `flex`/`graph` 重排，再交付给用户。

**4. 嵌入活的 HTML5 交互卡片（`embeddable` 语法糖）**
可在画布上直接嵌入交互式网页/图表/小组件：写入 `"type": "embeddable"` 并附带 `"html": "<!doctype html>..."`（或直接写 `"link": "..."`），后端会自动托管为同源微件 URL 并在白板里以真实可交互卡片渲染：
```json
{ "type": "embeddable", "id": "w1", "x": 80, "y": 120, "width": 400, "height": 280, "html": "<html>...</html>" }
```

**5. 自动排版与防碰撞**
后端会在写入时自动完成三件事：`containerId` ↔ `boundElements` 双向绑定补全、绑定文字溢出时容器宽高自适应扩展、以及 `startBinding`/`endBinding` 箭头端点精确吸附到容器边缘。
