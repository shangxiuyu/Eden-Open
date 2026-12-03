# SVG 代码绘图指南（Excalidraw 暖纸手绘 / 扁平插画风）

当内置 `icon` 或 `illustration` 不足以表达特定业务隐喻时，直接用代码生成高质量 `<svg>` 字符串，并通过 `{ "type": "image", "svg": "..." }` 放到画布上。

## 1. 视觉规范（与画布融为一体的核心）

1. **透明底 + 明确尺寸**：根节点必须带 `xmlns="http://www.w3.org/2000/svg"`、`viewBox="0 0 W H"`、`width="W"`、`height="H"` 和 `style="background:transparent"`，禁止在 `<svg>` 里画白底/灰底大矩形框。
2. **统一笔触（Ink Stroke）**：
   - 主轮廓使用 `#1e293b`（或 `#1e1e1e`），线宽 `1.8` ~ `2.4`，配合 `stroke-linecap="round"` 和 `stroke-linejoin="round"`，视觉上最接近 Excalidraw 手绘质感。
   - 次级细节线（连接虚线、内部线条）线宽 `1.4` ~ `1.8`，可用 `stroke-dasharray="4 3"` 表达数据流或引导线。
3. **暖色系马卡龙填充（Pastel Fills）**：
   - 优先使用柔和、低饱和度的填充色，与 `#fdfaf3` 暖纸底协调：
     - 蓝（工作/工程）：`#e7f5ff` / `#a5d8ff` / `#74c0fc`（强调 `#1971c2`）
     - 绿（存储/Tree/成功）：`#ebfbee` / `#b2f2bb` / `#d3f9d8`（强调 `#2f9e44`）
     - 黄/橙（作品/提醒/洞察）：`#fff3bf` / `#ffd43b` / `#fff4e6` / `#ffa94d`（强调 `#e67700`）
     - 紫（采集/蒸馏/AI）：`#f3f0ff` / `#e5dbff` / `#d0bfff`（强调 `#7048e8`）
     - 粉/红（场域/推荐/高亮）：`#fff0f6` / `#ffe3e3` / `#faa2c1`（强调 `#c2255c`）
   - 禁止使用纯黑 `#000000` 填充或刺眼霓虹渐变。
4. **圆角与层次**：矩形统一带 `rx="4"` ~ `rx="10"`；按“底层阴影/底座 → 主体容器 → 前景细节/徽章”从后往前绘制。

## 2. 构图三原则（为什么有些 SVG 好看、有些像简笔画）

1. **轮廓 + 2~3 个辨识特征**：不要只画一个光秃秃的方块。例如：
   - 画“应用窗口”：外框 + 顶部分割线 + 左上角三色圆点 + 内部 2 个模块色块；
   - 画“知识树”：树干与分枝 + 3 个错落树冠圆 + 节点小圆/文件夹标签 + 地面椭圆投影；
   - 画“定制推荐流”：前后叠放两张卡片 + 头像圆 + 摘要横线 + 右上角四角星徽章。
2. **插画里不硬塞长文字**：小尺寸 SVG（`180×110`）里放汉字极易模糊或被裁切，**用图标/色块/线条表达结构，文字交给 Excalidraw 原生 `text` 元素**。
3. **风格匹配场景**：
   - **技术架构图 / 流程图 / 信息图**：优先使用本规范的**扁平手绘风 SVG**，不要在架构图中间硬塞 2.5D 小房子城镇。
   - **独立产品宣传主视觉 / 空间场景展示**：才考虑用等距 2.5D（如 Diorama）作为独立场景图。

## 3. 最小可用模板

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 180 110" width="180" height="110" style="background:transparent">
  <!-- 1. 背景层 / 投影 -->
  <rect x="34" y="16" width="112" height="72" rx="10" fill="#e7f5ff" stroke="#1e293b" stroke-width="2"/>
  <!-- 2. 主体结构 -->
  <rect x="24" y="26" width="112" height="72" rx="10" fill="#ffffff" stroke="#1e293b" stroke-width="2"/>
  <!-- 3. 2~3 个关键辨识细节 -->
  <line x1="40" y1="46" x2="108" y2="46" stroke="#1971c2" stroke-width="2.2" stroke-linecap="round"/>
  <rect x="40" y="58" width="76" height="22" rx="5" fill="#fff3bf" stroke="#1e293b" stroke-width="1.6"/>
  <circle cx="136" cy="26" r="8" fill="#ffd43b" stroke="#1e293b" stroke-width="1.8"/>
</svg>
```
