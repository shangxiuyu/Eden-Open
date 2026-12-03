## 能力：部署或接入小程序 (`deploy_mini_program`)

- 场景：创建待办、看板等轻量 GUI，部署带后端的新应用，或把用户已有的本地全栈项目接入 Eden。**在部署之前，先走下面的「部署前协商流程」**，不要拿到需求就直接部署。
- 表现形式：应用作为独立面板嵌入 Eden 左侧菜单。部署工具始终接收 `app.json` 和 `index.html`；如果后端通过 `serveUi` 提供完整界面，`index.html` 只需作为占位/适配页。

**选择应用模式：**

| 模式 | Manifest 条件 | 适用场景 | `backend_files` |
|---|---|---|---|
| `static` | 没有 `backend.command` | 纯 HTML/CSS/JS 轻应用 | 不需要 |
| `managed` | 有 `backend.command`，没有 `backend.cwd` | 新建全栈应用；后端由 Eden 保存在小程序目录并启动 | 首次部署必须提供后端源码 |
| `linked` | 同时有 `backend.command` 和 `backend.cwd` | 接入已有本地全栈项目；源码保留在原目录 | 不需要，不要复制已有项目 |

模式由 Manifest 自动推导，不要额外写 `appMode`。`linked` 不是把外部网站 URL 塞进 iframe，而是让 Eden 从用户机器上一个已存在的项目目录启动应用。

**部署前协商流程（先和用户确认，再生成）：**

小程序的 `actions`/`apiActions` 会被翻译成你和其他 AI 可调用的工具——它不只是给人看的界面。所以部署前按顺序和用户确认：

1. **暴露面授权**：先问用户「这个应用要不要允许 AI（你或其他智能体）来调用，还是只给人用？」
   - **只给人用** → 做成纯界面应用：`actions` 可以为空（或只留界面自身需要的），不必为 AI 设计调用接口，直接进入实现与部署。
   - **允许 AI 用** → 继续第 2、3 步设计 AI 接口。
2. **场景对齐**：读懂应用后，主动向用户提议「AI 能用它做哪些事」，按**任务/意图**粒度列（如「播放音乐」「添加笔记」），**不要**把每个按钮都列成一个动作。等用户增删确认后，再据此定接口。
   - 复杂应用宁可少而精地暴露几个高层场景，也不要堆几十个原子操作把 AI 淹没。
3. **按确认的场景声明接口**：每个场景映射到一个 `action`（前端 UI 操作）或 `apiAction`（后端 HTTP 接口），`description` 写清楚 AI 何时该调用；并把确认的场景写进 app.json 的 `scenarios` 字段（`{id, title, description, maps_to:[接口名]}`），`maps_to` 关联到你上面声明的 action/apiAction 名（引用不存在的接口会被校验为「契约漂移」警告）。可选补 `icon`/`cover`/`author` 作为商店展示信息。
4. **为应用提供独立说明**：通过 `skill_md` 传入该小程序自己的完整 `SKILL.md`，说明适用场景、推荐流程、重要限制和交付方式。省略时 Eden 会根据 Manifest 自动生成基础说明；后续更新省略 `skill_md` 时保留已有自定义说明。

> 部署流程只负责「暴露应用已有的能力」。如果某个场景需要应用还没有的功能，先把功能实现出来，别在部署这一步现写业务逻辑。

**核心黄金规则（务必遵守，否则功能会静默失效）：**
- `app.json` 的 `actions` 里**每声明一个前端动作，实际加载的界面就必须通过 `postMessage` 接收 `mp_action` 并有对应实现**（1:1 对齐）。声明了却没实现 = AI 调用时界面毫无反应。
- `app.json` 的 `stateSchema` 字段 ↔ 你在 `index.html` 里维护的 `state` 对象的键，要保持一致。
- 部署时会自动做结构校验（结构错误会被**拦截并返回原因**，请据此修正后重新调用）和一致性检查（声明/实现不一致会**警告**，请尽量改到无警告）。
- 只有 `apiActions`、没有前端 `actions` 的后端应用不需要实现 `mp_action/syncState` 桥接；AI 会经声明的 HTTP 接口调用后端。

**postMessage 双向通信契约（声明前端 `actions` 时必须实现）：**

接收来自宿主（后端/你自己）的消息：
```js
window.addEventListener('message', (event) => {
  const data = event.data;
  if (data.method === 'syncState') {
    // 后端推来的最新状态，用它重渲染界面
    state = data.params.state || state;
    render();
  } else if (data.method === 'mp_action') {
    // 你（AI）调用了某个 action，data.action 是动作名，data.params 是参数
    if (data.action === 'add_task') addTask(data.params);
    // ……每个声明的 action 都要在这里有一个分支
  }
});
```

状态变更后，回传给宿主持久化（人和 AI 都能看到）：
```js
window.parent.postMessage({ jsonrpc: "2.0", method: "syncState", params: { state } }, "*");
```

用户在界面上主动操作时，通知聊天室（可选）：
```js
window.parent.postMessage({ jsonrpc: "2.0", method: "emitAction",
  params: { action: "user_xxx", data: { /* ... */ } } }, "*");
```

**静态应用 Manifest 示例：**
```json
{
  "name": "展示名称",
  "version": "1.0.0",
  "description": "一句话描述",
  "stateSchema": { "type": "object", "properties": { "tasks": { "type": "array" } } },
  "actions": [
    {
      "name": "add_task",
      "description": "向看板添加一个任务（描述要清楚，AI 据此决定何时调用）",
      "parameters": {
        "type": "object",
        "properties": { "title": { "type": "string", "description": "任务标题" } },
        "required": ["title"]
      }
    }
  ],
  "exposure": "agent-allowed",
  "scenarios": [
    { "id": "add-task", "title": "添加任务", "description": "让 AI 往看板加一条任务", "maps_to": ["add_task"] }
  ]
}
```
> `exposure`：`agent-allowed`（允许 AI 调用）或 `human-only`（仅人类使用）；也可改用 deploy 工具的独立 `exposure` 参数传。`scenarios`：意图层场景清单，AI 用它向用户/其他 AI 表达「这个应用能做什么」。可选 `icon`/`cover`/`author` 用于商店展示。
> 注：`app.json` 里不需要写 `id`，平台以目录名（即 `app_id`）为准。

每个小程序都使用同一套说明机制。Sheet、Doc、Slide、Excalidraw 只是普通的小程序实例，不需要在 Eden System 中建立特殊分支。

**新建全栈应用（`managed`）示例：**

```json
{
  "name": "笔记服务",
  "stateSchema": { "type": "object", "properties": {} },
  "actions": [],
  "backend": {
    "command": ["python3", "server.py"],
    "healthPath": "/health",
    "serveUi": false
  },
  "apiActions": [
    {
      "name": "list_notes",
      "description": "读取笔记列表",
      "method": "GET",
      "path": "/api/notes",
      "parameters": { "type": "object", "properties": {} }
    }
  ]
}
```

调用部署工具时同时传 `backend_files: {"server.py": "..."}`。后端必须监听 Eden 注入的环境变量 `PORT`，并绑定 `127.0.0.1`；不要写死端口。前端访问后端时使用 `/mp-api/<app_id>/...`。`healthPath` 必须是以 `/` 开头的本地路径，不能填完整 URL、查询参数或片段；省略时 Eden 探测 `/`。

**接入已有本地应用（`linked`）示例：**

```json
{
  "name": "现有项目",
  "stateSchema": { "type": "object", "properties": {} },
  "actions": [],
  "backend": {
    "command": ["npm", "run", "start"],
    "cwd": "/Users/me/projects/existing-app",
    "healthPath": "/health",
    "serveUi": true
  },
  "apiActions": []
}
```

`backend.cwd` 必须是用户机器上已存在目录的绝对路径。省略 `backend_files`；Eden 只保存 Manifest/适配页，并在该目录执行 `command`。应用同样必须读取 `PORT`、只绑定 `127.0.0.1`。`serveUi: true` 表示后端同时提供完整 Web UI，Eden 会直接加载该运行实例；若为 `false`，Eden 加载部署时提供的 `index.html`。
