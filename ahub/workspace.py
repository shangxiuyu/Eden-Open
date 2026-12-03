"""Workspace and directory helpers for Eden user environments."""

import os
from pathlib import Path
from typing import Optional


def _raw_default_workspace_dir() -> str:
    workspace = os.environ.get("EDEN_DEFAULT_WORKSPACE")
    if not workspace:
        workspace = str(Path.home() / "eden工作台")
    return workspace


def get_default_workspace_dir() -> str:
    """获取 Eden 默认用户工作台目录（默认为 ~/eden工作台）。
    
    自动保证该目录存在并自动归拢历史遗留系统文件。
    """
    workspace = _raw_default_workspace_dir()
    try:
        os.makedirs(workspace, exist_ok=True)
        cleanup_workspace_internal_files(workspace)
    except Exception as exc:
        print(f"[Workspace] Failed to create default workspace '{workspace}': {exc}", flush=True)
    return workspace


def get_eden_runtime_dir() -> str:
    """获取 Eden 内部系统与 AI 运行时隐藏根目录（默认为 ~/.eden）。"""
    eden_home = os.environ.get("EDEN_HOME")
    if not eden_home:
        eden_home = str(Path.home() / ".eden")
    try:
        os.makedirs(eden_home, exist_ok=True)
    except Exception as exc:
        print(f"[Workspace] Failed to create runtime dir '{eden_home}': {exc}", flush=True)
    return eden_home


def get_eden_sessions_dir() -> str:
    """获取 CLI 会话映射文件的隐藏存储目录（~/.eden/sessions）。"""
    sessions_dir = os.path.join(get_eden_runtime_dir(), "sessions")
    try:
        os.makedirs(sessions_dir, exist_ok=True)
    except Exception as exc:
        print(f"[Workspace] Failed to create sessions dir '{sessions_dir}': {exc}", flush=True)
    return sessions_dir


def get_session_mapping_file(filename: str, legacy_dir: Optional[str] = None) -> str:
    """获取 session 映射文件的存储路径。
    
    如果工作目录是默认的 eden 工作台（或未指定），则归拢到隐藏目录 ~/.eden/sessions/ 下，
    并自动将用户工作台中的旧映射文件平滑迁移过来。
    如果工作目录是自定义/测试独立目录（非默认工作台），则保留在独立工作目录中以保持隔离。
    """
    default_ws = os.path.abspath(_raw_default_workspace_dir())
    
    if legacy_dir:
        abs_legacy = os.path.abspath(legacy_dir)
        if abs_legacy != default_ws:
            return os.path.join(legacy_dir, filename)

    sessions_dir = get_eden_sessions_dir()
    target_path = os.path.join(sessions_dir, filename)
    
    # 平滑迁移：如果默认工作区中存在旧文件，迁移合并到新位置并清理
    if legacy_dir:
        legacy_path = os.path.join(legacy_dir, filename)
        if os.path.isfile(legacy_path) and os.path.abspath(legacy_path) != os.path.abspath(target_path):
            try:
                if not os.path.exists(target_path):
                    import shutil
                    shutil.move(legacy_path, target_path)
                else:
                    try:
                        import json
                        with open(legacy_path, "r", encoding="utf-8") as f_old:
                            old_data = json.load(f_old)
                        with open(target_path, "r", encoding="utf-8") as f_new:
                            new_data = json.load(f_new)
                        if isinstance(old_data, dict) and isinstance(new_data, dict):
                            for k, v in old_data.items():
                                if k not in new_data:
                                    new_data[k] = v
                            with open(target_path, "w", encoding="utf-8") as f_new:
                                json.dump(new_data, f_new, indent=2, ensure_ascii=False)
                        os.remove(legacy_path)
                    except Exception:
                        pass
            except Exception as exc:
                print(f"[Workspace] Migration for {filename} failed: {exc}", flush=True)
                
    return target_path


DEFAULT_WORKSPACE_README = """# 🌿 Eden 工作台 (Eden Workspace)

欢迎使用 Eden！这里是你的个人工作空间与人机协作基地。

---

## 🧭 给 AI 智能体的工作规范 (Instructions for AI Agents)

如果你是正在当前工作目录下执行任务的 AI 智能体（Codex、Hermes、Claude、Kimi 等），请严格遵循以下工作台准则：

1. **保持根目录整洁**：
   - 严禁在工作台根目录散落内部临时文件、运行缓存或调试脚本。
2. **项目与工程组织**：
   - 当为用户编写完整项目、多文件工程或小程序时，请创建独立的子文件夹（例如 `./project-name/`）。
3. **输出归档**：
   - 生成的图文/文章请归入 `articles/` 目录；
   - 需与用户直接交互的文件可归入 `shared/` 目录。
4. **尊重用户资产**：
   - 未经用户明确要求，切勿修改或删除工作台内的既有项目与历史文件。

---

*Eden - 让好想法，长成好作品。*
"""


def ensure_workspace_readme(workspace_dir: str) -> str:
    """确保工作台根目录下存在 README.md 说明文件。"""
    readme_path = os.path.join(workspace_dir, "README.md")
    if not os.path.exists(readme_path):
        try:
            with open(readme_path, "w", encoding="utf-8") as f:
                f.write(DEFAULT_WORKSPACE_README)
        except Exception as exc:
            print(f"[Workspace] Failed to write README.md in '{workspace_dir}': {exc}", flush=True)
    return readme_path


def cleanup_workspace_internal_files(workspace_dir: Optional[str] = None) -> None:
    """扫描并清理用户工作台根目录下的内部系统与配置文件，迁移至 ~/.eden/。
    保证用户工作台根目录纯净（仅保留 README.md 与用户自身资产），
    同时清理无用空占位目录，并确保 README.md 存在。
    """
    ws = workspace_dir or _raw_default_workspace_dir()
    if not os.path.isdir(ws):
        return
    try:
        eden_home = get_eden_runtime_dir()

        # 1. 迁移 sessions 映射文件 (*_sessions.json) -> ~/.eden/sessions/
        for entry in os.listdir(ws):
            if entry.endswith("_sessions.json") and os.path.isfile(os.path.join(ws, entry)):
                get_session_mapping_file(entry, legacy_dir=ws)

        # 2. 迁移系统级配置文件 (ahub.yaml, llm_config.yaml 及备份文件) -> ~/.eden/
        for entry in os.listdir(ws):
            entry_path = os.path.join(ws, entry)
            if not os.path.isfile(entry_path):
                continue
            is_config = (
                entry in ("ahub.yaml", "llm_config.yaml")
                or entry.startswith("ahub.yaml.bak")
                or entry.startswith("llm_config.yaml.bak")
            )
            if is_config:
                target_path = os.path.join(eden_home, entry)
                try:
                    import shutil
                    if not os.path.exists(target_path):
                        shutil.move(entry_path, target_path)
                        print(f"[Workspace] Migrated {entry} to {target_path}", flush=True)
                    else:
                        if os.path.getmtime(entry_path) > os.path.getmtime(target_path):
                            shutil.copy2(entry_path, target_path)
                        os.remove(entry_path)
                        print(f"[Workspace] Cleaned up legacy {entry} from workspace", flush=True)
                except Exception as exc:
                    print(f"[Workspace] Failed to migrate {entry}: {exc}", flush=True)

        # 3. 清理旧版遗留的无用空目录（如空的 logs, scripts, mini_programs）
        for empty_candidate in ("logs", "scripts", "mini_programs"):
            dir_path = os.path.join(ws, empty_candidate)
            if os.path.isdir(dir_path) and not os.listdir(dir_path):
                try:
                    os.rmdir(dir_path)
                except Exception:
                    pass

        # 4. 确保工作台初始有一份指引说明 README.md
        ensure_workspace_readme(ws)
    except Exception as exc:
        print(f"[Workspace] Failed to cleanup internal files in '{ws}': {exc}", flush=True)


