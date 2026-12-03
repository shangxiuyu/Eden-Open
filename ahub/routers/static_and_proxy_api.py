"""Static asset mounts, upload file serving, mini-program reverse proxy, and OTA frontend update routes."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from ahub.http_errors import error_response
from ahub.frontend_updater import (
    apply_frontend_bundle_update,
    check_for_frontend_update,
    get_active_frontend_info,
    get_builtin_frontend_dir,
    get_cached_frontend_dir,
    resolve_frontend_dist,
)
from ahub.security import is_local_dev_mode


def resolve_upload_path(upload_path: str, uploads_root_getter: Callable[[], str]) -> Optional[str]:
    if not upload_path or os.path.isabs(upload_path):
        return None
    root = Path(uploads_root_getter()).resolve()
    candidate = (root / upload_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    return str(candidate)


def mount_frontend_static_dirs(app: FastAPI, base_dir: str) -> None:
    """Mount public/dist static asset directories onto the FastAPI app."""
    static_mounts = (
        ("/icons", "frontend/public/icons", "frontend/dist/icons", "icons"),
        ("/avatars", "frontend/public/avatars", "frontend/dist/avatars", "avatars"),
        (
            "/moments-backgrounds",
            "frontend/public/moments-backgrounds",
            "frontend/dist/moments-backgrounds",
            "moments-backgrounds",
        ),
        ("/eden", "frontend/public/eden", "frontend/dist/eden", "eden"),
        ("/sdk", "frontend/public/sdk", "frontend/dist/sdk", "sdk"),
        (
            "/custom_plugins",
            "frontend/public/custom_plugins",
            "frontend/dist/custom_plugins",
            "custom_plugins",
        ),
    )
    for route_prefix, public_rel, dist_rel, name in static_mounts:
        pub_dir = os.path.join(base_dir, public_rel)
        dist_dir = os.path.join(base_dir, dist_rel)
        if os.path.exists(pub_dir):
            app.mount(route_prefix, StaticFiles(directory=pub_dir), name=name)
        elif os.path.exists(dist_dir):
            app.mount(route_prefix, StaticFiles(directory=dist_dir), name=name)

    static_dir = os.path.join(base_dir, "frontend/static")
    if os.path.exists(static_dir):
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

    builtin_assets = get_builtin_frontend_dir() / "assets"
    if builtin_assets.is_dir():
        app.mount("/builtin-assets", StaticFiles(directory=str(builtin_assets)), name="builtin-assets")


def create_static_and_proxy_router(
    *,
    hub_getter: Callable[[], Any],
    uploads_root_getter: Callable[[], str],
    resolve_upload_path_fn: Callable[[str], Optional[str]],
    current_user_id_fn: Callable[[Request], str],
    scope_fn: Callable[[Optional[str]], Optional[str]],
    publish_tenant_event_fn: Callable[[Optional[str], dict], Awaitable[int]],
    is_local_dev_mode_fn: Callable[[], bool] = is_local_dev_mode,
) -> tuple[APIRouter, dict[str, Callable[..., Any]]]:
    router = APIRouter()

    @router.get("/uploads/{upload_path:path}")
    async def serve_upload(upload_path: str, request: Request):
        if is_local_dev_mode_fn():
            resolved = resolve_upload_path_fn(upload_path)
            if resolved:
                return FileResponse(resolved)
            try:
                import httpx

                from ahub.cloud_config import get_cloud_gateway_url

                cloud_url = f"{get_cloud_gateway_url()}/uploads/{upload_path}"
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(cloud_url)
                    if resp.status_code == 200:
                        media_type = resp.headers.get("content-type", "application/octet-stream")
                        return Response(content=resp.content, media_type=media_type)
            except Exception:
                pass

        raise HTTPException(status_code=404, detail="Upload not found")

    @router.get("/api/uploads/{object_id}")
    async def get_upload_object(object_id: str, request: Request):
        from ahub.object_storage import S3ObjectStorage, get_upload, storage_from_environment

        tenant_id = scope_fn(current_user_id_fn(request)) or "local-default"
        record = await get_upload(tenant_id, object_id)
        if not record:
            raise HTTPException(status_code=404, detail="Upload not found")
        storage = storage_from_environment(uploads_root_getter())
        if isinstance(storage, S3ObjectStorage):
            from fastapi.responses import StreamingResponse

            try:
                stream = storage.get_stream(record.object_key)
            except Exception:
                raise HTTPException(status_code=404, detail="Upload not found")
            return StreamingResponse(
                stream.iter_chunks(),
                media_type=record.mime_type,
                headers={
                    "Content-Disposition": f'inline; filename="{record.original_name}"',
                },
            )
        path = storage.get_path(record.object_key)
        if not path:
            raise HTTPException(status_code=404, detail="Upload not found")
        return FileResponse(path, media_type=record.mime_type, filename=record.original_name)

    @router.api_route("/assets/{asset_path:path}", methods=["GET", "HEAD"])
    async def serve_frontend_asset(asset_path: str):
        cached_asset = get_cached_frontend_dir() / "assets" / asset_path
        if cached_asset.is_file():
            return FileResponse(str(cached_asset))
        builtin_asset = get_builtin_frontend_dir() / "assets" / asset_path
        if builtin_asset.is_file():
            return FileResponse(str(builtin_asset))
        raise HTTPException(status_code=404, detail="Asset not found")

    @router.api_route("/moments-backgrounds/{asset_path:path}", methods=["GET", "HEAD"])
    async def serve_moments_background(asset_path: str):
        clean_rel = os.path.normpath(asset_path).lstrip("/")
        if clean_rel.startswith(".."):
            raise HTTPException(status_code=404, detail="Invalid background path")
        for base in (
            get_cached_frontend_dir() / "moments-backgrounds",
            get_builtin_frontend_dir() / "moments-backgrounds",
            Path(__file__).resolve().parents[1] / "frontend" / "public" / "moments-backgrounds",
        ):
            candidate = base / clean_rel
            if candidate.is_file():
                return FileResponse(str(candidate), headers={"Cache-Control": "public, max-age=86400"})
        from fastapi.responses import RedirectResponse
        from ahub.cloud_config import get_cloud_gateway_url

        cloud_base = (get_cloud_gateway_url() or "").rstrip("/")
        if not cloud_base:
            raise HTTPException(status_code=404, detail="Background asset not found")
        return RedirectResponse(f"{cloud_base}/moments-backgrounds/{clean_rel}", status_code=307)

    @router.api_route("/mp/{app_id}/{asset_path:path}", methods=["GET", "HEAD"])
    async def serve_mini_program_asset(app_id: str, asset_path: str):
        hub = hub_getter()
        manager = getattr(hub, "mini_program_manager", None)
        path = manager.static_asset_path(app_id, asset_path or "index.html") if manager else None
        if not path:
            raise HTTPException(status_code=404, detail="Mini-program asset not found")
        return FileResponse(
            path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    @router.api_route(
        "/mp-api/{app_id}/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    )
    async def proxy_mini_program_backend(app_id: str, path: str, request: Request):
        import httpx
        from ahub.miniprogram_api import _backend_execution_permitted, _request_can_access_app

        if not _backend_execution_permitted():
            return error_response(request, 403, "Mini-program backends are disabled in hosted mode")

        hub = hub_getter()
        runtime = getattr(hub, "mini_program_runtime", None)
        manager = getattr(hub, "mini_program_manager", None)
        mp_app = manager.get_app(app_id) if manager else None
        if not mp_app or not await _request_can_access_app(request, app_id):
            return error_response(request, 404, "Mini-program not found")

        port = runtime.port_for(app_id) if runtime else None
        if not port:
            if runtime and mp_app and getattr(mp_app, "has_backend", False):
                status = await runtime.start(mp_app)
                port = status.get("port")
                if port:
                    await publish_tenant_event_fn(
                        scope_fn(current_user_id_fn(request)),
                        {
                            "type": "mp_runtime_status",
                            "data": status,
                        },
                    )
            if port is None:
                detail = None
                if runtime:
                    try:
                        detail = runtime.status(app_id)
                    except Exception:
                        detail = None
                return JSONResponse(
                    status_code=503,
                    content={
                        "error": f"小程序 '{app_id}' 的后端未运行，自动启动失败。",
                        "runtime": detail,
                    },
                )

        target = f"http://127.0.0.1:{port}/{path}"
        body = await request.body()
        fwd_headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in ("host", "content-length", "connection")
        }
        if callable(getattr(runtime, "request_headers", None)):
            fwd_headers.update(runtime.request_headers(app_id))
        try:
            async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
                upstream = await client.request(
                    request.method,
                    target,
                    params=dict(request.query_params),
                    content=body,
                    headers=fwd_headers,
                )
        except Exception as e:
            return JSONResponse(status_code=502, content={"error": f"后端代理失败: {e}"})

        resp_headers = {
            k: v
            for k, v in upstream.headers.items()
            if k.lower() not in ("content-length", "transfer-encoding", "connection")
        }
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=resp_headers,
            media_type=upstream.headers.get("content-type"),
        )

    @router.get("/api/system/frontend-info")
    async def api_frontend_info():
        return get_active_frontend_info()

    @router.post("/api/system/check-frontend-update")
    async def api_check_frontend_update():
        has_update, info = await check_for_frontend_update()
        return {"has_update": has_update, "info": info}

    @router.post("/api/system/apply-frontend-update")
    async def api_apply_frontend_update():
        has_update, info = await check_for_frontend_update()
        if not has_update or not info:
            return {"success": False, "message": "当前已是最新版本或无可用更新"}
        success = await apply_frontend_bundle_update(info)
        return {"success": success, "version": info.get("version")}

    @router.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            return {"error": "Not Found", "path": full_path}

        active_dist = resolve_frontend_dist()
        index_file = os.path.join(active_dist, "index.html")
        if os.path.exists(index_file):
            return FileResponse(
                index_file,
                headers={
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Pragma": "no-cache",
                    "Expires": "0",
                },
            )
        return {"error": "Frontend build (index.html) not found"}

    return router, {
        "serve_upload": serve_upload,
        "get_upload_object": get_upload_object,
        "serve_frontend_asset": serve_frontend_asset,
        "serve_mini_program_asset": serve_mini_program_asset,
        "proxy_mini_program_backend": proxy_mini_program_backend,
        "api_frontend_info": api_frontend_info,
        "api_check_frontend_update": api_check_frontend_update,
        "api_apply_frontend_update": api_apply_frontend_update,
        "serve_spa": serve_spa,
    }
