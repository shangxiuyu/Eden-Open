"""Local-desktop-only filesystem and native picker API.

These routes deliberately live outside the hosted composition root.  Every
handler enforces the capability again so an authenticated hosted request cannot
reach a filesystem primitive through a legacy URL.
"""

from __future__ import annotations

import mimetypes
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ahub.security import CapabilityDenied, require_capability


router = APIRouter()


def _require_local_filesystem() -> None:
    try:
        require_capability("local_filesystem")
    except CapabilityDenied as exc:
        raise HTTPException(
            status_code=403,
            detail="This endpoint is available only in local mode",
        ) from exc


def _path_within(root: str, target: str) -> bool:
    try:
        root_real = os.path.realpath(root)
        target_real = os.path.realpath(target)
        if target_real == root_real:
            return True
        prefix = root_real if root_real.endswith(os.sep) else root_real + os.sep
        return target_real.startswith(prefix)
    except Exception:
        return False


def _expand(path: str) -> str:
    return os.path.realpath(os.path.expanduser(path))


def _resolve_target_path(path: str, root_real: str = "") -> str:
    expanded = os.path.expanduser(path.strip())
    if os.path.isabs(expanded):
        direct = expanded
    elif root_real:
        direct = os.path.join(root_real, expanded)
    else:
        direct = expanded
    return os.path.realpath(direct)


def _within_requested_root(path_real: str, root_real: str) -> bool:
    """Enforce the optional caller-supplied browsing root after symlink resolution."""
    return not root_real or _path_within(root_real, path_real)


def _find_matches(root: str, requested: str, limit: int = 50) -> List[str]:
    if not root or not os.path.isdir(root):
        return []
    requested_parts = [part for part in requested.replace("\\", os.sep).strip(os.sep).split(os.sep) if part]
    if not requested_parts:
        return []
    target_name = requested_parts[-1]
    results: List[str] = []
    skipped = {".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv", "dist", "build", ".next", ".nuxt", ".cache", ".pytest_cache"}
    visited = 0
    root_real = os.path.realpath(root)
    for directory, directories, files in os.walk(root_real):
        directories[:] = [name for name in directories if name not in skipped and not name.startswith(".")]
        for name in files + directories:
            visited += 1
            if visited > 50_000:
                return results
            if name != target_name:
                continue
            full_path = os.path.join(directory, name)
            relative_parts = [part for part in os.path.relpath(full_path, root_real).split(os.sep) if part]
            if len(requested_parts) > 1 and relative_parts[-len(requested_parts):] != requested_parts:
                continue
            results.append(os.path.realpath(full_path))
            if len(results) >= limit:
                return results
    return results


@router.get("/api/select-directory")
def select_directory(current: str = ""):
    _require_local_filesystem()
    if sys.platform != "darwin":
        return {"path": None}
    try:
        default_location = ""
        if current and os.path.isdir(current):
            safe_current = current.replace("\\", "\\\\").replace('"', '\\"')
            default_location = f' default location (POSIX file "{safe_current}")'
        script = f'POSIX path of (choose folder with prompt "请选择本地工作文件夹:"{default_location})'
        executable = "/usr/bin/osascript" if os.path.exists("/usr/bin/osascript") else "osascript"
        result = subprocess.run(
            [executable, "-e", script], capture_output=True, text=True, timeout=180
        )
        return {"path": result.stdout.strip() if result.returncode == 0 else None}
    except (subprocess.TimeoutExpired, OSError):
        return {"path": None}


@router.get("/api/fs/open")
def fs_open(path: str, root: str = ""):
    _require_local_filesystem()
    if not path:
        return {"success": False, "error": "path is required"}
    root_real = _expand(root) if root else ""
    real_path = _resolve_target_path(path, root_real)
    if not _within_requested_root(real_path, root_real):
        return {"success": False, "error": "access denied"}
    if not os.path.exists(real_path):
        return {"success": False, "error": "path does not exist"}
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", real_path])
        elif sys.platform.startswith("linux"):
            subprocess.Popen(["xdg-open", real_path])
        elif sys.platform.startswith("win"):
            os.startfile(real_path)  # type: ignore[attr-defined]
        else:
            return {"success": False, "error": "unsupported platform"}
        return {"success": True, "path": real_path}
    except OSError as exc:
        return {"success": False, "error": str(exc)}


@router.get("/api/fs/list")
def fs_list(path: str, root: str = ""):
    _require_local_filesystem()
    path_real = _expand(path)
    root_real = _expand(root) if root else ""
    if not _within_requested_root(path_real, root_real):
        return {"error": "access denied", "path": path_real, "root": root_real, "entries": []}
    if not os.path.isdir(path_real):
        return {"error": "not a directory", "entries": []}
    entries = []
    try:
        for name in os.listdir(path_real):
            full_path = os.path.join(path_real, name)
            try:
                is_directory = os.path.isdir(full_path)
                entries.append({"name": name, "is_dir": is_directory, "size": 0 if is_directory else os.path.getsize(full_path)})
            except OSError:
                continue
    except PermissionError:
        return {"error": "permission denied", "entries": []}
    entries.sort(key=lambda entry: (not entry["is_dir"], entry["name"].lower()))
    return {"path": path_real, "root": root_real, "entries": entries}


@router.get("/api/fs/resolve")
def fs_resolve(path: str, root: str = ""):
    _require_local_filesystem()
    root_real = _expand(root) if root else ""
    expanded = os.path.expanduser(path)
    direct = expanded if os.path.isabs(expanded) else os.path.join(root_real, expanded) if root_real else expanded
    direct_real = os.path.realpath(direct)
    if root_real and not _within_requested_root(direct_real, root_real):
        return {
            "path": None,
            "root": root_real,
            "is_dir": False,
            "matches": [],
            "error": "access denied",
            "requested_path": path,
            "expanded_path": expanded,
            "attempted_path": direct_real,
        }
    if os.path.exists(direct_real):
        is_dir = os.path.isdir(direct_real)
        size = 0 if is_dir else os.path.getsize(direct_real)
        return {"path": direct_real, "root": root_real or os.path.dirname(direct_real), "is_dir": is_dir, "size": size, "matches": [direct_real], "requested_path": path, "expanded_path": expanded, "attempted_path": direct_real}
    search_path = expanded
    if os.path.isabs(expanded) and root_real:
        search_path = os.path.relpath(expanded, root_real) if _path_within(root_real, expanded) else os.path.basename(expanded)
    matches = _find_matches(root_real, search_path) if root_real else []
    first_match = matches[0] if len(matches) == 1 else None
    first_is_dir = os.path.isdir(first_match) if first_match else False
    first_size = os.path.getsize(first_match) if (first_match and not first_is_dir and os.path.isfile(first_match)) else 0
    return {"path": first_match, "root": root_real, "is_dir": first_is_dir, "size": first_size, "matches": matches, "error": None if matches else "not a file", "requested_path": path, "expanded_path": expanded, "attempted_path": direct_real, "searched_path": search_path}


@router.get("/api/fs/read")
def fs_read(path: str, root: str = ""):
    _require_local_filesystem()
    root_real = _expand(root) if root else ""
    path_real = _resolve_target_path(path, root_real)
    if not _within_requested_root(path_real, root_real):
        return {"error": "access denied", "requested_path": path, "expanded_path": os.path.expanduser(path), "attempted_path": path_real, "root": root_real}
    if os.path.isdir(path_real):
        return {"is_dir": True, "path": path_real}
    if not os.path.isfile(path_real):
        return {"error": "not a file", "requested_path": path, "expanded_path": os.path.expanduser(path), "attempted_path": path_real}
    try:
        size = os.path.getsize(path_real)
        with open(path_real, "rb") as handle:
            raw = handle.read(512 * 1024 + 1)
    except OSError as exc:
        return {"error": str(exc)}
    truncated = len(raw) > 512 * 1024
    raw = raw[: 512 * 1024]
    if b"\x00" in raw:
        return {"path": path_real, "is_binary": True, "size": size, "content": "", "truncated": truncated}
    return {"path": path_real, "is_binary": False, "size": size, "content": raw.decode("utf-8", errors="replace"), "truncated": truncated}


@router.api_route("/api/fs/raw", methods=["GET", "HEAD"])
def fs_raw(path: str, root: str = ""):
    _require_local_filesystem()
    root_real = _expand(root) if root else ""
    path_real = _resolve_target_path(path, root_real)
    if not _within_requested_root(path_real, root_real):
        raise HTTPException(status_code=403, detail="access denied")
    if not os.path.isfile(path_real):
        raise HTTPException(status_code=404, detail="Resource not found")
    media_type = mimetypes.guess_type(path_real)[0]
    if not media_type:
        ext = os.path.splitext(path_real)[1].lower()
        media_types = {
            ".mp4": "video/mp4",
            ".m4v": "video/mp4",
            ".mov": "video/quicktime",
            ".webm": "video/webm",
            ".ogg": "video/ogg",
            ".ogv": "video/ogg",
            ".mp3": "audio/mpeg",
            ".wav": "audio/wav",
            ".m4a": "audio/mp4",
            ".aac": "audio/aac",
            ".flac": "audio/flac",
        }
        media_type = media_types.get(ext, "application/octet-stream")
    return FileResponse(
        path_real,
        media_type=media_type,
        content_disposition_type="inline",
        filename=os.path.basename(path_real),
    )


class FsCreateRequest(BaseModel):
    path: str
    root: str = ""


class FsRenameRequest(BaseModel):
    path: str
    new_name: str
    root: str = ""


class FsWriteRequest(BaseModel):
    path: str
    content: str
    root: str = ""


class FsDeleteRequest(BaseModel):
    path: str
    root: str = ""


@router.post("/api/fs/write")
def fs_write(payload: FsWriteRequest):
    _require_local_filesystem()
    if not payload.path or not payload.path.strip():
        return {"success": False, "error": "文件路径不能为空"}
    root_real = _expand(payload.root) if payload.root else ""
    path_real = _resolve_target_path(payload.path, root_real)
    if not _within_requested_root(path_real, root_real):
        return {"success": False, "error": "拒绝访问：路径超出根目录范围"}
    if os.path.isdir(path_real):
        return {"success": False, "error": "目标是目录，无法写入"}
    try:
        parent_dir = os.path.dirname(path_real)
        if parent_dir and not os.path.exists(parent_dir):
            os.makedirs(parent_dir, exist_ok=True)
        with open(path_real, "w", encoding="utf-8") as f:
            f.write(payload.content)
        size = os.path.getsize(path_real)
        return {
            "success": True,
            "path": path_real,
            "name": os.path.basename(path_real),
            "size": size,
        }
    except OSError as exc:
        return {"success": False, "error": str(exc)}


@router.post("/api/fs/create-file")
def fs_create_file(payload: FsCreateRequest):
    _require_local_filesystem()
    if not payload.path or not payload.path.strip():
        return {"success": False, "error": "文件路径不能为空"}
    root_real = _expand(payload.root) if payload.root else ""
    path_real = _resolve_target_path(payload.path, root_real)
    if not _within_requested_root(path_real, root_real):
        return {"success": False, "error": "拒绝访问：路径超出根目录范围"}
    if os.path.exists(path_real):
        return {"success": False, "error": "同名文件或文件夹已存在"}
    parent_dir = os.path.dirname(path_real)
    try:
        if parent_dir and not os.path.exists(parent_dir):
            os.makedirs(parent_dir, exist_ok=True)
        with open(path_real, "w", encoding="utf-8") as f:
            f.write("")
        return {
            "success": True,
            "path": path_real,
            "name": os.path.basename(path_real),
            "parent": parent_dir,
        }
    except OSError as exc:
        return {"success": False, "error": str(exc)}


@router.post("/api/fs/create-dir")
def fs_create_dir(payload: FsCreateRequest):
    _require_local_filesystem()
    if not payload.path or not payload.path.strip():
        return {"success": False, "error": "文件夹路径不能为空"}
    root_real = _expand(payload.root) if payload.root else ""
    path_real = _resolve_target_path(payload.path, root_real)
    if not _within_requested_root(path_real, root_real):
        return {"success": False, "error": "拒绝访问：路径超出根目录范围"}
    if os.path.exists(path_real):
        return {"success": False, "error": "同名文件或文件夹已存在"}
    try:
        os.makedirs(path_real, exist_ok=False)
        return {
            "success": True,
            "path": path_real,
            "name": os.path.basename(path_real),
            "parent": os.path.dirname(path_real),
        }
    except OSError as exc:
        return {"success": False, "error": str(exc)}


@router.post("/api/fs/rename")
def fs_rename(payload: FsRenameRequest):
    _require_local_filesystem()
    if not payload.path or not payload.path.strip():
        return {"success": False, "error": "路径不能为空"}
    new_name = payload.new_name.strip()
    if not new_name:
        return {"success": False, "error": "新名称不能为空"}
    if "/" in new_name or "\\" in new_name or new_name in (".", ".."):
        return {"success": False, "error": "新名称不能包含路径分隔符"}
    root_real = _expand(payload.root) if payload.root else ""
    old_path_real = _resolve_target_path(payload.path, root_real)
    if not _within_requested_root(old_path_real, root_real):
        return {"success": False, "error": "拒绝访问：路径超出根目录范围"}
    if not os.path.exists(old_path_real):
        return {"success": False, "error": "指定的文件或文件夹不存在"}
    if root_real and old_path_real == root_real:
        return {"success": False, "error": "不能重命名工作区根目录"}
    parent_dir = os.path.dirname(old_path_real)
    new_path_real = os.path.join(parent_dir, new_name)
    if not _within_requested_root(new_path_real, root_real):
        return {"success": False, "error": "拒绝访问：目标路径超出根目录范围"}
    if os.path.exists(new_path_real):
        return {"success": False, "error": f"名称“{new_name}”已存在"}
    try:
        os.rename(old_path_real, new_path_real)
        return {
            "success": True,
            "old_path": old_path_real,
            "new_path": new_path_real,
            "name": new_name,
            "parent": parent_dir,
            "is_dir": os.path.isdir(new_path_real),
        }
    except OSError as exc:
        return {"success": False, "error": str(exc)}


@router.post("/api/fs/delete")
def fs_delete(payload: FsDeleteRequest):
    _require_local_filesystem()
    if not payload.path or not payload.path.strip():
        return {"success": False, "error": "路径不能为空"}
    root_real = _expand(payload.root) if payload.root else ""
    path_real = _resolve_target_path(payload.path, root_real)
    if not _within_requested_root(path_real, root_real):
        return {"success": False, "error": "拒绝访问：路径超出根目录范围"}
    if root_real and path_real == root_real:
        return {"success": False, "error": "不能删除工作区根目录"}
    if not os.path.exists(path_real):
        return {"success": False, "error": "指定的文件或文件夹不存在"}
    try:
        is_directory = os.path.isdir(path_real)
        if is_directory:
            shutil.rmtree(path_real)
        else:
            os.remove(path_real)
        return {
            "success": True,
            "path": path_real,
            "name": os.path.basename(path_real),
            "parent": os.path.dirname(path_real),
            "is_dir": is_directory,
        }
    except OSError as exc:
        return {"success": False, "error": str(exc)}
