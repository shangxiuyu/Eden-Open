# AHub PC 独立桌面客户端

这是一个为 AHub 精心定制的 PC 独立桌面客户端。基于 **Electron** 开发，为用户提供纯粹的原生窗口体验、一键化后台管理以及极其流畅的智能体交互。

## 🌟 核心特性
* 🚀 **全自动生命周期管理**：双击启动，在后台全自动唤醒 AHub Python 本地服务（并进行 8000 端口防冲突清理与精密心跳就绪检测）。
* 🎨 **极具科技感的 Splash Screen**：半透明毛玻璃质感启动屏，内置精美呼吸 Logo 和脉冲动画，告别传统白屏等待。
* 💎 **原生 Frameless 无边框融入**：去掉冗余菜单，无标题栏设计，将 macOS 标志性的红绿灯控制完美融入 AHub 主题色。
* 🛡️ **退出时进程彻底销毁**：关闭应用时强力清除整条 Python 后代进程树，绝不占用系统端口，绿色环保。

---

## 🛠️ 本地运行指南

要运行桌面客户端，请确保您的系统中已安装了 **Node.js** 和 **Python 3**（并确保 `pip3 install -r requirements.txt` 后端依赖已成功安装）。

### 1. 安装桌面端依赖
```bash
# 进入桌面端目录
cd ahub-desktop

# 安装 Node.js 依赖（包含 electron、tree-kill 等）
npm install
```

### 2. 启动桌面应用
```bash
# 在 ahub-desktop 目录下运行启动命令
npm run start
```
应用将会立刻拉起**毛玻璃启动小窗口**，在检测到后台 Python 服务完全启动就绪后（通常只需 2 秒），就会平滑淡入切换到 **AHub 独立桌面主窗口**！

### 3. 前端热更新开发
```bash
# 在 ahub-desktop 目录下运行
npm run dev:desktop
```
该命令会启动 Vite 和 Electron。修改 `ahub/frontend/src` 后，Eden 窗口会自动热更新，无需重新构建或打包应用。修改 Electron 主进程、Preload 或 Python 后端时，重新运行该命令即可。

---

## 📦 独立打包指南 (Desktop Packaging)

您可以直接将客户端打包成可双击安装运行的本地独立可执行程序（如 Mac 平台下的 `.dmg` 或 `.app` 包，以及 Windows 平台下的 `.exe` 安装程序）。

先在项目根目录准备桌面发布环境并生成内置后端。该运行时会包含固定版本的 Hermes 和 ACP，新用户安装后无需再联网安装 Python 依赖：

```bash
python3 -m venv .venv-build
.venv-build/bin/python -m pip install -r ahub-desktop/requirements-build.txt
.venv-build/bin/python ahub-desktop/scripts/build_backend_runtime.py
```

然后在 `ahub-desktop` 目录下运行：

```bash
# 一键自动打包当前平台包
npm run build

# 专门打包 macOS 平台（.dmg 与 .app）
npm run build:mac

# 专门打包 Windows 平台 (.exe)
npm run build:win
```

打包完成后，所有的生成物都将输出在 `ahub-desktop/dist/` 目录下。

---

## 📂 目录结构与关键文件
* **`main.js`**：主进程。控制 Electron 原生生命周期、多窗口管理及 Python 子进程的拉起与递归进程杀死。
* **`splash.html`**：启动屏视图。使用毛玻璃 (Glassmorphism) 与炫酷的 CSS 渐变、脉冲微动画。
* **`icon.png`**：桌面端的高清应用图标。
