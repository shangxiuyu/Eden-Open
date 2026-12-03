"""
Tree Git Remote Sync (GitHub Cloud Backup)

支持用户选填私有/公开 GitHub 仓库，提供安全容灾备份与每日定时自动同步。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from ahub.tree_files import _TREE_GIT_LOCK, ensure_git_repo, git_commit_tree


def _git_env() -> Dict[str, str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _config_file(root: Path) -> Path:
    return root / ".tree" / "git_sync_config.json"


def _state_file(root: Path) -> Path:
    return root / ".tree" / "git_sync_state.json"


def _mask_secrets(text: Any, token: str = "") -> str:
    if not text:
        return ""
    s = str(text)
    if token and len(token) >= 4:
        s = s.replace(token, "***")
    # 遮蔽形如 https://<token>@github.com 中的凭据
    s = re.sub(r"https?://([^@/\s]+)@github\.com", "https://***@github.com", s)
    return s


def _build_authenticated_url(repo_url: str, token: str = "") -> str:
    url = (repo_url or "").strip()
    if not url:
        return ""
    token = (token or "").strip()
    if not token:
        return url
    if url.startswith("https://") or url.startswith("http://"):
        clean = re.sub(r"^https?://([^@/\s]+@)?", "https://", url)
        return clean.replace("https://", f"https://{token}@")
    return url


def _clean_public_url(repo_url: str) -> str:
    url = (repo_url or "").strip()
    if not url:
        return ""
    return re.sub(r"^https?://([^@/\s]+@)?", "https://", url)


def get_git_sync_config(root: Path) -> Dict[str, Any]:
    path = _config_file(root)
    defaults = {
        "enabled": False,
        "repo_url": "",
        "branch": "main",
        "token": "",
        "auto_push_on_daily": True,
    }
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k in defaults:
                    if k in data:
                        defaults[k] = data[k]
        except Exception:
            pass
    return defaults


def get_git_sync_state(root: Path) -> Dict[str, Any]:
    path = _state_file(root)
    defaults = {
        "last_sync_at": None,
        "last_sync_status": None,
        "last_sync_message": None,
    }
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update({k: data.get(k) for k in defaults})
        except Exception:
            pass
    return defaults


def _save_git_sync_state(root: Path, state: Dict[str, Any]) -> None:
    path = _state_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def get_git_sync_config_dto(root: Path) -> Dict[str, Any]:
    """返回供前端展示的脱敏配置和运行状态。"""
    cfg = get_git_sync_config(root)
    token = cfg.get("token") or ""
    token_masked = ""
    if token:
        if len(token) > 8:
            token_masked = f"{token[:4]}****{token[-4:]}"
        else:
            token_masked = "****"
    state = get_git_sync_state(root)
    return {
        "enabled": bool(cfg.get("enabled")),
        "repo_url": cfg.get("repo_url") or "",
        "branch": cfg.get("branch") or "main",
        "auto_push_on_daily": bool(cfg.get("auto_push_on_daily", True)),
        "has_token": bool(token),
        "token_masked": token_masked,
        **state,
    }


def update_git_sync_config(root: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """安全保存用户的 GitHub 同步设置。"""
    path = _config_file(root)
    current = get_git_sync_config(root)
    if "repo_url" in payload:
        url = str(payload["repo_url"] or "").strip()
        current["repo_url"] = url
        # 用户填写了仓库链接即默认开启，清空则关闭
        current["enabled"] = bool(url)
    if "enabled" in payload:
        current["enabled"] = bool(payload["enabled"])
    if "branch" in payload:
        b = str(payload["branch"] or "").strip()
        current["branch"] = b or "main"
    if "auto_push_on_daily" in payload:
        current["auto_push_on_daily"] = bool(payload["auto_push_on_daily"])
    if "token" in payload:
        new_tok = str(payload["token"] or "").strip()
        if payload.get("clear_token"):
            current["token"] = ""
        elif new_tok and not ("****" in new_tok):
            current["token"] = new_tok
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return get_git_sync_config_dto(root)


def _record_sync_result(root: Path, success: bool, message: str) -> str:
    now_str = _utc_now()
    state = {
        "last_sync_at": now_str,
        "last_sync_status": "success" if success else "error",
        "last_sync_message": message,
    }
    _save_git_sync_state(root, state)
    return now_str


def check_git_remote_connection(root: Path) -> Dict[str, Any]:
    """测试 GitHub 远程仓库的连通性与鉴权有效性。"""
    root = root.resolve()
    ensure_git_repo(root)
    cfg = get_git_sync_config(root)
    repo_url = (cfg.get("repo_url") or "").strip()
    if not repo_url:
        return {"success": False, "error": "请先填写 GitHub 仓库地址"}

    token = cfg.get("token") or ""
    auth_url = _build_authenticated_url(repo_url, token)
    try:
        res = subprocess.run(
            ["git", "ls-remote", "--exit-code", auth_url],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=15,
            env=_git_env(),
        )
        if res.returncode == 0:
            return {"success": True, "message": "GitHub 远程仓库连接成功！权限验证通过。"}
        err = res.stderr.strip() or res.stdout.strip() or "连接失败"
        return {"success": False, "error": _mask_secrets(err, token)}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "连接 GitHub 远端超时（15s），请检查网络或代理"}
    except Exception as exc:
        return {"success": False, "error": _mask_secrets(str(exc), token)}


# 兼容别名
test_git_remote = check_git_remote_connection


def sync_tree_to_remote(root: Path, force: bool = False) -> Dict[str, Any]:
    """执行知识树向 GitHub 远端的推送与同步。"""
    with _TREE_GIT_LOCK:
        root = root.resolve()
        ensure_git_repo(root)
        cfg = get_git_sync_config(root)
        repo_url = (cfg.get("repo_url") or "").strip()
        if not repo_url:
            return {"success": False, "error": "未配置 GitHub 仓库地址"}

        token = cfg.get("token") or ""
        target_branch = (cfg.get("branch") or "main").strip() or "main"
        auth_url = _build_authenticated_url(repo_url, token)
        clean_url = _clean_public_url(repo_url)

        git_env = _git_env()

        # 1. 若本地存在未提交改动，自动做一次原子本地提交
        try:
            status = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(root),
                capture_output=True,
                text=True,
                env=git_env,
            )
            if status.stdout.strip():
                git_commit_tree(root, "Auto: 同步到 GitHub 前保存本地改动", author_name="Eden Sync")
        except Exception:
            pass

        # 2. 获取当前本地分支
        try:
            branch_proc = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=str(root),
                capture_output=True,
                text=True,
                env=git_env,
            )
            local_branch = branch_proc.stdout.strip() or "main"
            if local_branch == "HEAD":
                subprocess.run(["git", "checkout", "-B", "main"], cwd=str(root), capture_output=True, env=git_env)
                local_branch = "main"
        except Exception:
            local_branch = "main"

        # 3. 设置本地 origin（使用干净的 public URL，防凭据落盘到 .git/config）
        try:
            remotes_proc = subprocess.run(["git", "remote"], cwd=str(root), capture_output=True, text=True, env=git_env)
            remotes = [r.strip() for r in remotes_proc.stdout.splitlines() if r.strip()]
            if "origin" in remotes:
                subprocess.run(["git", "remote", "set-url", "origin", clean_url], cwd=str(root), capture_output=True, env=git_env)
            else:
                subprocess.run(["git", "remote", "add", "origin", clean_url], cwd=str(root), capture_output=True, env=git_env)
        except Exception as ex:
            print(f"[TreeGitSync] 设置 origin 异常: {ex}")

        # 4. 执行推送
        push_cmd = ["git", "push", auth_url, f"{local_branch}:{target_branch}"]
        try:
            push_res = subprocess.run(push_cmd, cwd=str(root), capture_output=True, text=True, timeout=45, env=git_env)
        except subprocess.TimeoutExpired:
            err_msg = "推送至 GitHub 超时（45s），请检查网络连接"
            _record_sync_result(root, False, err_msg)
            return {"success": False, "error": err_msg}
        except Exception as exc:
            err_msg = f"推送执行失败: {exc}"
            masked = _mask_secrets(err_msg, token)
            _record_sync_result(root, False, masked)
            return {"success": False, "error": masked}

        if push_res.returncode == 0:
            success_msg = f"已成功同步至 GitHub ({target_branch} 分支)"
            synced_at = _record_sync_result(root, True, success_msg)
            return {"success": True, "message": success_msg, "synced_at": synced_at}

        # 5. 若远端有更新导致冲突/落后，尝试安全的 fetch + rebase
        err_raw = push_res.stderr.strip() or push_res.stdout.strip() or "推送失败"
        if any(term in err_raw.lower() for term in ["rejected", "fetch first", "non-fast-forward", "behind"]):
            try:
                fetch_res = subprocess.run(
                    ["git", "fetch", auth_url, target_branch],
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    env=git_env,
                )
                if fetch_res.returncode == 0:
                    rebase_res = subprocess.run(
                        ["git", "rebase", "FETCH_HEAD"],
                        cwd=str(root),
                        capture_output=True,
                        text=True,
                        timeout=30,
                        env=git_env,
                    )
                    if rebase_res.returncode == 0:
                        retry_push = subprocess.run(push_cmd, cwd=str(root), capture_output=True, text=True, timeout=45, env=git_env)
                        if retry_push.returncode == 0:
                            success_msg = f"已与远端合流并同步至 GitHub ({target_branch} 分支)"
                            synced_at = _record_sync_result(root, True, success_msg)
                            return {"success": True, "message": success_msg, "synced_at": synced_at}
                        err_raw = retry_push.stderr.strip() or retry_push.stdout.strip() or err_raw
                    else:
                        subprocess.run(["git", "rebase", "--abort"], cwd=str(root), capture_output=True, env=git_env)
                        err_msg = "本地与 GitHub 远端发生内容冲突，请检查远端分支"
                        _record_sync_result(root, False, err_msg)
                        return {"success": False, "error": err_msg}
            except Exception as ex:
                err_raw = f"{err_raw} (合流异常: {ex})"

        masked_err = _mask_secrets(err_raw, token)
        _record_sync_result(root, False, masked_err)
        return {"success": False, "error": masked_err}


def sync_tree_to_remote_safe(root: Path) -> Optional[Dict[str, Any]]:
    """在定时任务等后台环节中静默执行远端同步，不打断主流程。"""
    try:
        cfg = get_git_sync_config(root)
        if not (cfg.get("repo_url") or "").strip():
            return None
        if not cfg.get("auto_push_on_daily", True):
            return None

        print("[TreeGitSync] 每日定时触发：开始向 GitHub 远端同步...")
        res = sync_tree_to_remote(root, force=True)
        if res.get("success"):
            print(f"[TreeGitSync] 每日 GitHub 同步成功: {res.get('message')}")
        else:
            print(f"[TreeGitSync] 每日 GitHub 同步失败: {res.get('error')}")
        return res
    except Exception as exc:
        print(f"[TreeGitSync] 每日 GitHub 同步异常: {exc}")
        return None
