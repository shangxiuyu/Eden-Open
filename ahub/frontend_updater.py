"""Frontend OTA Updater for Eden Desktop / Local Backend.

Allows updating the frontend React application dynamically from the cloud gateway
without requiring users to re-download or reinstall desktop packages (.dmg/.exe).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import httpx

logger = logging.getLogger("ahub.frontend_updater")

_UPDATE_LOCK = asyncio.Lock()


def get_user_data_dir() -> Path:
    """Resolve the stable user data directory across platforms."""
    # 1. Environment variable override
    db_path = os.environ.get("AHUB_DB_PATH")
    if db_path:
        return Path(db_path).resolve().parent

    user_data = os.environ.get("EDEN_USER_DATA_DIR")
    if user_data:
        return Path(user_data).resolve()

    # 2. Platform default
    home = Path.home()
    if os.name == "nt":
        app_data = os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")
        return Path(app_data) / "ahub-desktop"
    elif sys_platform := getattr(os, "uname", lambda: None)():
        if sys_platform.sysname == "Darwin":
            return home / "Library" / "Application Support" / "ahub-desktop"
    return home / ".config" / "ahub-desktop"


def get_cached_frontend_dir() -> Path:
    """Directory where downloaded frontend bundles are stored."""
    target = get_user_data_dir() / "frontend_bundle"
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_builtin_frontend_dir() -> Path:
    """Directory containing the frontend shipped with the backend/install package."""
    return Path(__file__).resolve().parent / "frontend" / "dist"


_SENTINEL_DEV_VERSIONS = {"9999.99.99.9999", "0.0.0", "builtin", "local-dev"}


def _parse_version_tuple(version: Optional[str]) -> Optional[Tuple[int, ...]]:
    """Parse dot-separated numeric version strings (e.g. '2026.11.12.1941')."""
    if not isinstance(version, str):
        return None
    cleaned = version.strip().lstrip("vV")
    if not cleaned or cleaned in _SENTINEL_DEV_VERSIONS:
        return None
    parts: list[int] = []
    for seg in cleaned.split("."):
        if not seg.isdigit():
            return None
        parts.append(int(seg))
    return tuple(parts)


def _compare_versions(left: Optional[str], right: Optional[str]) -> Optional[int]:
    """Compare two version strings numerically. Returns -1, 0, 1, or None if incomparable."""
    l_tuple = _parse_version_tuple(left)
    r_tuple = _parse_version_tuple(right)
    if l_tuple is None or r_tuple is None:
        return None
    width = max(len(l_tuple), len(r_tuple))
    l_padded = l_tuple + (0,) * (width - len(l_tuple))
    r_padded = r_tuple + (0,) * (width - len(r_tuple))
    if l_padded < r_padded:
        return -1
    if l_padded > r_padded:
        return 1
    return 0


def resolve_frontend_dist() -> str:
    """Determine the active frontend dist directory.

    Priority:
    1. Bundled frontend inside ahub/frontend/dist if it is newer than the cache
    2. Valid cached OTA bundle in userData/frontend_bundle (if index.html exists)
    3. Bundled frontend inside ahub/frontend/dist
    """
    cached = get_cached_frontend_dir()
    cached_index = cached / "index.html"
    builtin = get_builtin_frontend_dir()
    builtin_index = builtin / "index.html"

    if cached_index.is_file():
        # Compare versions if available
        builtin_version = None
        cached_version = None
        builtin_version_file = builtin / "version.json"
        cached_version_file = cached / "version.json"

        if builtin_version_file.is_file():
            try:
                with open(builtin_version_file, "r", encoding="utf-8") as f:
                    builtin_version = json.load(f).get("version")
            except Exception:
                pass

        if cached_version_file.is_file():
            try:
                with open(cached_version_file, "r", encoding="utf-8") as f:
                    cached_version = json.load(f).get("version")
            except Exception:
                pass

        # If newly installed bundled frontend has equal or newer version than the cached OTA bundle,
        # or if the file modification time is newer, invalidate the stale cache.
        if builtin_index.is_file():
            cmp_result = _compare_versions(builtin_version, cached_version)
            if cmp_result is not None and cmp_result >= 0:
                shutil.rmtree(cached, ignore_errors=True)
                return str(builtin)
            if builtin_version and _parse_version_tuple(builtin_version) is not None and not cached_version:
                shutil.rmtree(cached, ignore_errors=True)
                return str(builtin)
            if builtin_index.stat().st_mtime > cached_index.stat().st_mtime:
                shutil.rmtree(cached, ignore_errors=True)
                return str(builtin)
        return str(cached)

    if builtin_index.is_file():
        return str(builtin)

    # Fallback to builtin even if not yet compiled
    return str(builtin)


def get_active_frontend_info() -> Dict[str, Any]:
    """Inspect current active frontend version."""
    active_path = Path(resolve_frontend_dist())
    version_file = active_path / "version.json"
    is_ota = active_path == get_cached_frontend_dir()

    if version_file.is_file():
        try:
            with open(version_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                data["is_ota"] = is_ota
                data["path"] = str(active_path)
                return data
        except Exception:
            pass

    return {
        "version": "builtin",
        "is_ota": False,
        "path": str(active_path),
        "build_time": None,
    }


from ahub.cloud_config import get_cloud_gateway_url


def get_cloud_base_url() -> str:
    """Retrieve the cloud gateway base URL."""
    return get_cloud_gateway_url()


async def check_for_frontend_update() -> Tuple[bool, Optional[Dict[str, Any]]]:
    """Check if the cloud gateway offers a newer frontend bundle."""
    cloud_base = get_cloud_base_url()
    if not cloud_base:
        return False, None

    url = f"{cloud_base}/api/version/frontend"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return False, None
            data = resp.json()
    except Exception as e:
        logger.debug(f"[FrontendUpdater] Check failed: {e}")
        return False, None

    cloud_version = data.get("version")
    if not cloud_version:
        return False, None

    current = get_active_frontend_info()
    current_version = current.get("version")

    # Skip update if already on a local dev sentinel version or the same/newer version
    if current_version:
        if current_version.strip().lstrip("vV") in _SENTINEL_DEV_VERSIONS:
            return False, data
        if current_version == cloud_version:
            return False, data
        cmp_result = _compare_versions(cloud_version, current_version)
        if cmp_result is not None and cmp_result <= 0:
            return False, data

    return True, data


async def apply_frontend_bundle_update(bundle_info: Dict[str, Any]) -> bool:
    """Download and unpack the frontend bundle into userData/frontend_bundle."""
    bundle_url = bundle_info.get("bundle_url")
    if not bundle_url:
        return False

    cloud_base = get_cloud_base_url()
    if not bundle_url.startswith("http://") and not bundle_url.startswith("https://"):
        bundle_url = f"{cloud_base}/{bundle_url.lstrip('/')}"

    async with _UPDATE_LOCK:
        try:
            logger.info(f"[FrontendUpdater] Downloading bundle from {bundle_url}...")
            async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
                resp = await client.get(bundle_url)
                if resp.status_code != 200:
                    logger.error(f"[FrontendUpdater] Download failed with HTTP {resp.status_code}")
                    return False
                zip_bytes = resp.content

            # Write to a temporary file
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_file:
                tmp_zip_path = Path(tmp_file.name)
                tmp_file.write(zip_bytes)

            tmp_extract_dir = Path(tempfile.mkdtemp(prefix="eden_frontend_"))
            try:
                with zipfile.ZipFile(tmp_zip_path, "r") as zf:
                    zf.extractall(tmp_extract_dir)

                # Find index.html inside extracted folder (support nested dist/ or root)
                root_target = tmp_extract_dir
                if not (root_target / "index.html").exists():
                    sub_dist = tmp_extract_dir / "dist"
                    if (sub_dist / "index.html").exists():
                        root_target = sub_dist

                if not (root_target / "index.html").is_file():
                    logger.error("[FrontendUpdater] Downloaded bundle has no index.html")
                    return False

                # Write version info into extracted directory
                with open(root_target / "version.json", "w", encoding="utf-8") as f:
                    json.dump(bundle_info, f, ensure_ascii=False, indent=2)

                # Swap into userData/frontend_bundle atomically
                cache_dir = get_cached_frontend_dir()
                # Clear old cache items
                for item in cache_dir.iterdir():
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        try:
                            item.unlink()
                        except Exception:
                            pass

                # Copy extracted files to cache_dir
                for item in root_target.iterdir():
                    dst = cache_dir / item.name
                    if item.is_dir():
                        shutil.copytree(item, dst, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, dst)

                logger.info(f"[FrontendUpdater] Successfully updated frontend to version {bundle_info.get('version')}!")
                return True
            finally:
                shutil.rmtree(tmp_extract_dir, ignore_errors=True)
                try:
                    tmp_zip_path.unlink()
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"[FrontendUpdater] Failed to apply update: {e}", exc_info=True)
            return False


async def background_frontend_auto_update_task():
    """Background task to run once shortly after backend launch."""
    await asyncio.sleep(3.0)  # Do not block or slow down instant app launch
    try:
        has_update, info = await check_for_frontend_update()
        if has_update and info:
            logger.info(f"[FrontendUpdater] New frontend available: v{info.get('version')}. Applying in background...")
            await apply_frontend_bundle_update(info)
    except Exception as e:
        logger.debug(f"[FrontendUpdater] Background auto-update error: {e}")
