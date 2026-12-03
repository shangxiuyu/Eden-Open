# Excalidraw 整体布局规划与 `diagram` 实战指南

> 本指南所有字段与 [layout.py](../layout.py) 引擎严格对齐，调用 `create_scene` / `set_scene` 时直接通过 `diagram` 参数传入即可自动排版、避障连线并生成 `layoutReport`。

---

## 一、选型决策表：什么场景用哪种 `diagram.type`

| 用户需求场景 | 推荐 `diagram.type` | 核心结构特点 | 阅读动线 |
|---|---|---|---|
| **系统架构 / 微服务 / 模块分层** | `"architecture"` | 分组容器（`groups`）+ 内部网格卡片（`items`）+ 跨组连线 | 从左到右 / 从上到下分层 |
| **业务流程图 / 状态机 / 数据链路** | `"graph"` | Sugiyama 自动分层拓扑，支持 `"LR"` / `"TB"` 自动避障 | 单向主链路推进 |
| **混合图文工作台 / 产品全景 / 非标布局** | `"flex"` | 自由嵌套 `row` / `column` / `grid` + `card` + `illustration` | 像网页 Flexbox 一样自由组合 |
| **技术选型 / 竞品对比 / 方案优劣** | `"comparison"` | 等宽多列卡片墙 + 顶部徽章 + 要点列表 | 横向逐列对比 |
| **演进路线 / 里程碑 / 发展史** | `"timeline"` | 温和 S 型曲线时间轴 + 节点卡片 | 从左到右叙事 |
| **主题发散 / 知识大纲** | `"mindmap"` | 中心辐射式节点 + 曲线分支 | 中心向四周发散 |
| **单焦点概念图 / 封面主视觉** | `"hero"` | C 位核心视觉区 + 周围支撑说明 | 聚焦中心 |

**可用语义色系（`color` 字段）**：`"blue"`、`"green"`、`"purple"`、`"orange"`、`"yellow"`、`"teal"`、`"pink"`。
> **色彩节制原则**：同一张图最多使用 **2~3 种**色系，不要每个卡片都换颜色；用 `"blue"`/`"teal"` 表示常规模块，`"purple"`/`"orange"` 突出关键处理/外部依赖，`"yellow"` 用于备注/批注。

---

## 二、五大高频 `diagram` 完整示例（可直接套用）

### 1. `flex`：自由组合布局（非标架构、图文工作台首选）
支持 `row`（横向排列）、`column`（纵向排列）、`grid`（网格，`cols` 指定列数）、`card`（节点卡片，可带 `id`、`title`、`subtitle`、`icon`、`illustration`、`color`）。容器节点也可以写 `title`、`subtitle`、`color` 自动生成分组底框。

```json
{
  "title": "实时对话系统工作台",
  "subtitle": "客户端 → 网关路由 → 模型推理与持久化",
  "diagram": {
    "type": "flex",
    "title": "实时对话系统工作台",
    "subtitle": "客户端 → 网关路由 → 模型推理与持久化",
    "root": {
      "type": "row",
      "gap": 36,
      "children": [
        {
          "type": "column",
          "title": "接入层",
          "color": "blue",
          "gap": 16,
          "children": [
            { "id": "web", "title": "Web / Desktop", "subtitle": "React + WebSocket", "icon": "globe" },
            { "id": "gateway", "title": "API Gateway", "subtitle": "鉴权与限流", "icon": "shield" }
          ]
        },
        {
          "type": "column",
          "title": "核心引擎",
          "color": "purple",
          "gap": 16,
          "children": [
            { "id": "llm", "title": "Agent Runtime", "subtitle": "流式推理与工具编排", "illustration": "agent_collab" }
          ]
        },
        {
          "type": "column",
          "title": "存储层",
          "color": "teal",
          "gap": 16,
          "children": [
            { "id": "redis", "title": "Redis Pub/Sub", "subtitle": "在线状态与队列", "icon": "server" },
            { "id": "pg", "title": "PostgreSQL", "subtitle": "消息与会话持久化", "icon": "database" }
          ]
        }
      ]
    },
    "connections": [
      { "from": "web", "to": "gateway", "label": "WSS" },
      { "from": "gateway", "to": "llm", "label": "Dispatch" },
      { "from": "llm", "to": "redis", "label": "Stream Chunk" },
      { "from": "llm", "to": "pg", "label": "Async Save", "dashed": true }
    ],
    "annotations": [
      { "author": "架构师", "color": "orange", "target_id": "llm", "text": "单轮工具调用复用同一 messageId" }
    ]
  },
  "appState": { "gridSize": 20 }
}
```

### 2. `architecture`：分组分层架构图
适合清晰的水平分层/模块分组架构，引擎自动计算组框大小和内部多列（`cols`: 1~3）。

```json
{
  "title": "Eden 多智能体平台架构",
  "diagram": {
    "type": "architecture",
    "title": "Eden 多智能体平台架构",
    "subtitle": "前端交互 · 调度网关 · 沙盒执行",
    "groups": [
      {
        "id": "g_ui",
        "title": "前端工作区",
        "color": "blue",
        "cols": 1,
        "items": [
          { "id": "chat", "title": "实时对话窗", "subtitle": "流式气泡与过程追踪", "icon": "message" },
          { "id": "wb", "title": "Excalidraw 白板", "subtitle": "多画布协同预览", "icon": "layers" }
        ]
      },
      {
        "id": "g_core",
        "title": "Agent 调度核心",
        "color": "purple",
        "cols": 2,
        "items": [
          { "id": "eve", "title": "Eve Adapter", "subtitle": "多气泡对话", "icon": "sparkle" },
          { "id": "claude", "title": "Claude Wrapper", "subtitle": "代码与工具执行", "icon": "terminal" },
          { "id": "mcp", "title": "MiniProgram MCP", "subtitle": "本地能力挂载", "icon": "plug" },
          { "id": "tree", "title": "Knowledge Tree", "subtitle": "记忆蒸馏沉淀", "icon": "book" }
        ]
      }
    ],
    "connections": [
      { "from": "chat", "to": "eve", "label": "WS 消息" },
      { "from": "mcp", "to": "wb", "label": "实时推送", "dashed": true }
    ]
  }
}
```

### 3. `graph`：有向流程图 / 状态机
适合节点多、存在分支汇合的流程。`direction` 可选 `"LR"`（从左到右，推荐）或 `"TB"`（从上到下）。

```json
{
  "title": "用户请求处理链路",
  "diagram": {
    "type": "graph",
    "title": "用户请求处理链路",
    "direction": "LR",
    "nodes": [
      { "id": "n1", "title": "接收用户输入", "subtitle": "解析意图与上下文", "icon": "message", "color": "blue" },
      { "id": "n2", "title": "检索记忆树", "subtitle": "召回历史事实", "icon": "search", "color": "teal" },
      { "id": "n3", "title": "调用外部工具", "subtitle": "MCP / 小程序执行", "icon": "plug", "color": "purple" },
      { "id": "n4", "title": "流式输出回复", "subtitle": "图文卡片交付", "icon": "rocket", "color": "green" }
    ],
    "edges": [
      { "from": "n1", "to": "n2", "label": "Query" },
      { "from": "n2", "to": "n3", "label": "Context" },
      { "from": "n3", "to": "n4", "label": "Result" },
      { "from": "n1", "to": "n4", "label": "直出简单问答", "dashed": true }
    ]
  }
}
```

### 4. `comparison`：多方案对比墙
```json
{
  "title": "三种排版方式对比",
  "diagram": {
    "type": "comparison",
    "title": "三种排版方式对比",
    "subtitle": "选择最适合当前信息结构的引擎",
    "columns": [
      {
        "id": "c1",
        "title": "Flex 自由排版",
        "color": "blue",
        "icon": "layers",
        "points": ["row/column/grid 任意嵌套", "支持插画与批注", "适合图文工作台与非标架构"]
      },
      {
        "id": "c2",
        "title": "Graph 拓扑图",
        "color": "purple",
        "icon": "workflow",
        "points": ["自动分层防重叠", "支持 LR / TB 双方向", "适合复杂流程与状态机"]
      },
      {
        "id": "c3",
        "title": "手写 Elements",
        "color": "orange",
        "icon": "code",
        "points": ["需手算全部 x/y 坐标", "极易重叠与比例失衡", "仅用于局部微调"]
      }
    ]
  }
}
```

---

## 三、常见烂图反模式 vs 正确做法

| 常见烂图问题 | 正确做法 |
|---|---|
| 手算 30 个矩形坐标，结果字溢出框外、盒子互相压叠 | 用 `diagram`（`flex` / `graph` / `architecture`），交给引擎自动测量与避障 |
| 每个框塞 50 字长段落，密集恐惧症 | 节点只写 **短标题（≤10 字）+ 1 句副标题（≤16 字）**，细节放聊天正文或 `annotations` |
| 五颜六色彩虹图，看不出重点 | 最多选 **2~3 种** `_PALETTES` 色系，核心链路高亮，次要节点统一浅色 |
| 所有箭头都用实线且交叉穿过盒子 | 主路径用实线，异步/旁路/降级用 `dashed: true`；超过 12 个节点拆分为两张画布 |
| 画完直接结束，不看 `layoutReport` | 只要 `layoutReport.ok` 为 `false` 或长宽比 `> 2.8` / `< 0.45`，立即调整行列方向后重绘 |

