# Eden 纯净工程架构与启动指南

本目录（`/path/to/user/Desktop/eden`）是由原项目经过全面深度梳理、去冗余、规范化归类后生成的**高纯净度完整工程版本**。

总大小已从原项目的 **20GB+** 深度精简至 **约 43MB**，剔除了所有历史打包备份、本地调试数据库、运行时日志与缓存。

---

## 📁 核心目录结构

```text
eden/
├── ahub/                   # 后端 Python / FastAPI 核心业务逻辑与 API
│   ├── agent_adapters/     # 各模型及 CLI Agent 适配器 (Claude, DeepSeek, Grok 等)
│   ├── agent_skills/       # 系统级 Agent 技能库与内置系统工具
│   ├── frontend/           # React + Vite 前端完整源码工程
│   │   ├── src/            # 前端业务组件、状态管理与页面
│   │   └── public/         # 静态资源 (头像预设 presets、朋友圈背景、SDK等)
│   ├── pi_runtime/         # Node.js 扩展运行时桥接 (Pi Coding Bridge)
│   ├── services/           # 核心领域服务 (会话、收藏夹、群聊编排等)
│   └── server.py           # FastAPI 服务主入口
│
├── ahub-desktop/           # Electron 桌面端核心工程
│   ├── main.js             # Electron 主进程逻辑
│   ├── main_preload.js     # 桌面端主注入桥接
│   └── package.json        # 桌面端依赖与打包配置
│
├── mini_programs/          # 内置微应用与小程序生态
│   ├── doc/                # 智能文档
│   ├── sheet/              # 智能表格
│   ├── slide/              # 智能演示文稿
│   ├── flow/               # 流程编排
│   ├── vault/              # 密码/保险库
│   ├── calendar/           # 智能日历
│   ├── excalidraw/         # 白板绘图
│   ├── feedflow/           # 信息流管理
│   ├── healthai/           # 健康助手
│   └── ...                 # 其它内置独立应用
│
├── ahub-mobile/            # 移动端 Expo / React Native 工程
├── packages/               # 独立 SDK / CLI 工具包 (ahub-channel-sdk 等)
├── agent_registry/         # Agent 注册元数据
├── specs/                  # 系统功能规格与技术规范
├── tests/                  # 自动化测试用例套件
├── scripts/                # 运维、质量门禁与辅助脚本
├── docs/                   # 项目文档与技术规格
│   ├── design_docs/        # 原根目录下散落的 30+ 篇技术设计文档已统一归类至此
│   └── screenshots/        # 运行演示截图
│
├── ahub.yaml               # 核心服务配置文件
├── llm_config.yaml         # LLM 服务提供商配置
├── requirements.txt        # Python 后端依赖清单
├── alembic.ini             # 数据库迁移配置
├── pytest.ini              # 单元测试配置
├── main.py                 # 后端命令行启动入口
├── start_ahub.sh           # 后端快速启动脚本
└── restart_eden_backend.sh # 后端服务重启脚本
```

---

## 🚀 快速启动指引

### 1. 后端服务 (Python)
```bash
cd /path/to/user/Desktop/eden

# 1. 建议创建并激活虚拟环境 (可选)
python3 -m venv .venv
source .venv/bin/activate

# 2. 安装核心依赖
pip install -r requirements.txt

# 3. 启动服务 (默认端口 8000)
./start_ahub.sh
# 或直接运行：python3 main.py
```

### 2. 前端开发服务 (Vite)
```bash
cd /path/to/user/Desktop/eden/ahub/frontend

# 安装前端依赖
npm install

# 启动开发服务器
npm run dev
```

### 3. 桌面端应用 (Electron)
```bash
cd /path/to/user/Desktop/eden/ahub-desktop

# 安装桌面端依赖
npm install

# 启动桌面客户端
npm start
```

---

## 🧹 清理与优化清单说明

1. **剔除巨型冗余目录**：
   - 彻底移除了 `Eden-app-backups`（约 12GB 的历史旧包备份）。
   - 移除了打包临时目录 `.eden-dev`（2.4GB）、`.build`（540MB）、`.venv-build`（200MB）。
   - 移除了所有子工程下的 `node_modules` 与 `dist` 产物（可随时通过 `npm install` 干净安装）。
2. **剔除动态运行与隐私数据**：
   - 剔除了旧的 SQLite 数据库文件（`*.db`、`*.db-wal`、`*.bak*`）及日志文件（`*.log`）。在首次启动时系统会自动根据迁移脚本生成干净的初始库。
   - 移除了运行时由 Agent 自动生成的 2300+ 篇公众号草稿（`articles/`）及本地聊天上传附件（`uploads/`）。
   - 移除了小程序运行时生成的内部数据库与缓存音频（`mini_programs/*/data/`）。
3. **消除重复资源**：
   - 根目录下重复拷贝的 `icons/`（87MB）与 `朋友圈背景/`（13MB）已剔除，统一收录在前端工程的标准静态目录 `ahub/frontend/public/` 中。
4. **规范化文档结构**：
   - 根目录下 30 余篇零散的 `*_DESIGN.md` 设计草案已全部归档至 `docs/design_docs/`，根目录恢复极简清爽。
